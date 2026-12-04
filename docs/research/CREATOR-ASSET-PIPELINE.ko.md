# 공개 기술 연구 10 — Creator Workspace: 3D 미리보기·렌더 작업·색 관리

2026-12-04 · CREATOR-01 / KIT-01 / SRCH-01 · [전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [검색 연구](SEARCH-ASSET-INDEX.ko.md)
범위: Khronos glTF 명세, Blender handler, OCIO 공식 API 조사 및 GLB/메모리 합성 실험. Blender 실행, 실제 GPU 미리보기, 색 보정 실측은 아님.

## 1. 파일 관리자에 필요한 것과 DCC 앱에 남길 것

마시멜로가 Blender/Maya/ZBrush를 재구현할 필요는 없다. 파일 관리자의 thumbnail/metadata, 안전한 외부 참조 검사, 프로젝트 복원, 렌더 상태 표시를 공용 인터페이스로 구성한다. 본격적인 편집, material baking, render engine, OCIO 변환, DCC scene graph는 검증된 앱에 둔다.

| 공개 API | 채택할 계약 |
| --- | --- |
| [glTF 2.0 specification](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) | JSON + binary buffer, GLB header/chunk, 외부 URI 또는 data URI, accessor/bufferView, texture, animation, extensionRequired |
| [Blender application handlers 4.5](https://docs.blender.org/api/4.5/bpy.app.handlers.html) | render_init/pre/post/write/complete/cancel 등. 앱이 직접 보내는 이벤트를 shell에서 표시. handler thread와 Blender data 접근 경계 준수 |
| [OpenColorIO Config](https://opencolorio.readthedocs.io/en/latest/api/config.html) | config의 role, scene_linear 등 이름 간접 지정; 파일 확장자만으로 색 공간 판단 금지 |
| [freedesktop thumbnail](https://specifications.freedesktop.org/thumbnail/latest-single/) | 캐시 키/mtime/실패 표시; 3D 미리보기는 별도 worker |
| [Wayland tablet](https://wayland.app/protocols/tablet-v2) | tool/proximity/pressure/tilt/frame, 실제 드라이버/컴포지터/앱 지원 확인 |

## 2. GLB envelope 실험

GLB는 magic/version/total length와 chunk length/type을 포함한다. 잘못된 길이를 먼저 거절하면 파일이 주장하는 크기를 그대로 메모리에 할당하는 위험을 줄일 수 있다. 실제 실험은 Python bytes의 48-byte 정상 envelope 및 손상 fixture 4개로 했다. full glTF validator가 아닌 첫 헤더/JSON chunk 확인뿐이다.

```python
import struct,json
def glb(payload):
    b=json.dumps(payload,separators=(",",":")).encode()
    b+=b" "*(-len(b)%4)
    return struct.pack("<4sII",b"glTF",2,20+len(b))+struct.pack("<I4s",len(b),b"JSON")+b
def envelope(b):
    if len(b)<20: return "truncated"
    magic,ver,n=struct.unpack_from("<4sII",b)
    if magic!=b"glTF" or ver!=2: return "header"
    if n!=len(b): return "length"
    size,kind=struct.unpack_from("<I4s",b,12)
    if kind!=b"JSON" or size%4 or size>len(b)-20: return "chunk"
    return "envelope-ok"
x=glb({"asset":{"version":"2.0"}})
for name,b in [
    ("valid",x),("short",x[:10]),("truncated",x[:-1]),
    ("huge chunk",x[:12]+struct.pack("<I",0xfffffffc)+x[16:]),
    ("wrong type",x[:16]+b"BIN"+bytes([0])+x[20:])]:
    print(name,len(b),envelope(b))
```

| 사례 | bytes | 실제 모델 결과 |
| --- | ---: | --- |
| 최소 envelope | 48 | envelope-ok |
| 짧은 파일 | 10 | truncated |
| 마지막 1 byte 누락 | 47 | length |
| 거짓 대형 chunk | 48 | chunk |
| 첫 chunk type 변경 | 48 | chunk |

실제 parser는 전체 chunk boundary, JSON size/depth, duplicate key, bufferView/accessor stride/offset/count, 정수 overflow, sparse accessor, 인덱스 범위, node cycle, image dimensions, 지원하지 않는 required extension, 압축 후 크기 및 decoder timeout도 검증해야 한다. 이 코드를 production parser로 사용하지 않는다. 파일 전체를 무제한 read하지 않고 stat/fd 및 bounded read로 preflight. 검증된 glTF library/decoder를 별도 라이선스·보안 검토 후 채택한다.

외부 URI는 사전 승인한 프로젝트 폴더의 실제 파일만 선택적으로 읽는다. 네트워크/절대 경로/허용 범위 외 symlink/경로 탈출은 금지한다. percent encoding의 해석과 UTF-8 및 실제 canonical identity 검증은 URI library와 OS 권한 경계로 처리한다. data URI도 encoded size/decoded size를 제한하고 확장자가 아니라 실제 포맷을 검증한다. .blend를 미리보기 위해 자동 실행하지 않는다.

## 3. 실제 계산: 텍스처 크기와 mipmap budget

RGBA8, square texture, 완전한 mip chain, 각 레벨의 tight packing(4 bytes/texel) 가정. 정수 제곱합을 실행했다.

```python
for n in (1024,2048,4096,8192):
    size=sum(max(1,n>>i)**2*4 for i in range(n.bit_length()))
    print(n,size,size/1048576,5*size/1048576)
```

| 해상도 | 한 장 MiB | 5장 MiB |
| --- | ---: | ---: |
| 1K | 5.333 | 26.667 |
| 2K | 21.333 | 106.667 |
| 4K | 85.333 | 426.667 |
| 8K | 341.333 | 1706.667 |

이 수치는 실제 VRAM 사용량이 아니다. 압축 GPU 포맷, row pitch, sampler, 중복, staging, mesh/skin, render target, 드라이버와 cache는 제외했다. PNG/JPEG 파일의 디스크 크기가 decode 후 메모리 크기를 보장하지 않는다. 8K 5장을 원본 그대로 로드하는 방식은 작은 파일 preview에 과할 수 있다.

**제안:** 먼저 metadata-only를 제공하고, 사용자 요청 preview에서 제한된 thumbnail size·최대 texture dimension·총 decoded bytes·mesh count·time budget을 적용. 실제 target GPU에 맞춰 256/512/1024 preview 등 실험. 원본 텍스처를 변경하거나 모델의 실재 색/품질을 동일하다고 주장하지 않는다. asset별 budget과 모든 동시 preview의 aggregate budget을 분리한다.

## 4. 렌더 아일랜드와 프로젝트 복원

Blender opt-in add-on에서 render job의 opaque id, phase, frame/total(알려진 경우), renderer name, completed/cancelled/failed, monotonic update 및 revision만 전송한다. progress를 알 수 없으면 indeterminate. render_stats 문자열의 임의 포맷을 안정적인 백분율로 단정하지 않는다. handler는 빠르게 bounded queue에 기록하고 네트워크/blocking IO 또는 scene 변형을 피한다. 실제 host와 add-on의 연결이 끊기면 상태 stale/unknown; 사용자 작업을 자동 취소/다시 시작하지 않는다.

Project manifest는 파일 grant, 앱/플러그인 버전, renderer preference, 명시된 OCIO config fingerprint, window workspace recipe를 저장할 수 있다. 계정 비밀, 임의 startup script, 경로 외 파일 목록은 공유 manifest에 넣지 않는다. OCIO의 scene_linear, display/view/look, data/non-color texture를 구분한다. 같은 이미지라도 color transform에 따라 화면이 달라지므로 HDR·ICC·OCIO 및 실제 출력의 검증이 필수다. 색 정확도를 검증하지 않은 preview는 참고용이라고 표시한다.

## 5. 구현 티켓

- CR-01: metadata-only worker, GLB/GLTF 파일 경계 및 악성 fixture, 시간/메모리 제한.
- CR-02: 검증된 decoder/renderer의 라이선스 및 제한, 외부 URI grant, thumbnail invalidation.
- CR-03: Blender 공식 API를 사용하는 read-only render event add-on, 이벤트 종료/재연결/중복 처리.
- CR-04: render island와 파일 결과 미리보기, 실제 progress 미지원 처리, producer privacy.
- CR-05: project restore 및 환경 재현, missing dependency/권한/실패 정책.
- CR-06: ICC/OCIO/HDR, 압력/tilt/펜 버튼과 native Wayland/XWayland 앱의 동일 장치 비교.

실행 증거는 5개 GLB envelope 모델 사례 및 4개 texture resolution 산식이다. 실제 glTF loader와 GPU 렌더, Blender add-on, 색 정확도, tablet은 후속 실험이다.
