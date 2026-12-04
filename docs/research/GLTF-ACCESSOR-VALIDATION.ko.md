# 공개 기술 연구 21 — 3D 프리뷰의 실제 GLB 로더와 accessor 경계

2026-12-04 · CR-01 / CR-02 · [Creator Workspace](CREATOR-ASSET-PIPELINE.ko.md)
환경: Linux 6.18.64, Python 3.13.5, trimesh 4.11.1. 합성 box GLB 생성 및 실제 CPU mesh decode, 변형 metadata에 대한 독립 제한 검증. 외부 사용자 파일·네트워크·GPU 렌더·sandbox는 미실행.

## 1. 공개 명세와 후보 검증 도구

- [Khronos glTF 2.0 명세](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html) Data Alignment / GLB / Accessors: accessor가 bufferView 범위를 넘지 않아야 하고 component alignment 및 stride, vertex attribute의 4-byte 정렬, matrix column padding, sparse accessor 규칙이 있다. GLB BIN의 실제 길이는 선언 buffer 길이보다 padding으로 최대 3 bytes 클 수 있다.
- [Khronos glTF-Validator](https://github.com/KhronosGroup/glTF-Validator/blob/main/README.md)와 [오류 목록](https://github.com/KhronosGroup/glTF-Validator/blob/main/ISSUES.md): 참조 validator는 JSON/GLB, 링크, accessor 값, 지원 extension과 asset stats를 검사한다. 모든 extension이나 리소스 사용 안전을 보장하지 않으므로 production preview의 sandbox/budget과 별개.
- [trimesh glTF loader](https://trimesh.org/trimesh.exchange.gltf.html): Python metadata/mesh load 후보. 이번에는 환경에 이미 설치된 4.11.1을 실험에 사용했다. 배포 의존성으로 결정하지 않는다. Khronos validator는 설치되어 있지 않아 직접 실행하지 않았다.

## 2. 실제 정상 파일 생성 및 해석

trimesh.creation.box(extents=[1,2,3])를 GLB로 export 후 BytesIO로 로드했다. 생성 파일은 960 bytes, BIN chunk 240 bytes. accessor는 u32 scalar index 36개 및 float32 VEC3 위치 8개, bufferView는 각각 144/96 bytes. 로드 결과 Scene, geometry 1개, 정점 8개, 삼각형 12개, bounds=[[-0.5,-1,-1.5],[0.5,1,1.5]]. 실제 CPU decoder로 형상까지 읽은 결과이며 렌더링이나 색상 정확도 시험은 아니다.

## 3. 제한 preflight 실험

첫 단계에서 GLB envelope를 검증한다는 기존 연구 10의 전제 위에, 단일 embedded buffer 및 scalar/vector accessor의 작은 subset을 검사했다. 외부 URI, sparse, matrix 등은 미지원으로 보류하는 정책이다. 아래 fixture는 신뢰된 생성 파일의 JSON 복사본을 변형한다. 위험한 입력을 실제 loader에 넣지는 않았다.

```python
import io,trimesh,struct,json,copy
b=trimesh.creation.box(extents=[1.,2.,3.]).export(file_type="glb")
n=struct.unpack_from("<I",b,12)[0];d=json.loads(b[20:20+n])
bin_len,kind=struct.unpack_from("<I4s",b,20+n)
assert kind==b"BIN\0"
def preflight(d,actual):
    bs=d["buffers"];vs=d["bufferViews"];ac=d["accessors"]
    def uint(x):return type(x) is int and 0<=x<=2**31-1
    if len(bs)!=1 or "uri" in bs[0] or not uint(bs[0]["byteLength"]) or not bs[0]["byteLength"]<=actual<=bs[0]["byteLength"]+3:return "buffer"
    declared=bs[0]["byteLength"]
    for v in vs:
        start=v.get("byteOffset",0);size=v["byteLength"]
        if v["buffer"]!=0 or not uint(start) or not uint(size) or size==0 or start+size>declared:return "view"
    for a in ac:
        if "sparse" in a or a.get("type") not in ("SCALAR","VEC2","VEC3","VEC4"):return "unsupported"
        view=a.get("bufferView");count=a["count"];off=a.get("byteOffset",0)
        if not uint(view) or view>=len(vs) or not uint(count) or count==0 or not uint(off):return "accessor"
        if count>1000000:return "budget"
        comp={5120:1,5121:1,5122:2,5123:2,5125:4,5126:4}.get(a["componentType"])
        if comp is None:return "component"
        size=comp*{"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}[a["type"]]
        v=vs[view];stride=v.get("byteStride",size)
        if not uint(stride) or stride<size or stride%comp or off%comp or (v.get("byteOffset",0)+off)%comp:return "alignment"
        if off+(count-1)*stride+size>v["byteLength"]:return "bounds"
    return "ok"
tests=[
 ("valid",lambda x:None,"ok"),
 ("buffer",lambda x:x["buffers"][0].update(byteLength=999),"buffer"),
 ("view",lambda x:x["bufferViews"][1].update(byteLength=100),"view"),
 ("count",lambda x:x["accessors"][1].update(count=9),"bounds"),
 ("alignment",lambda x:x["accessors"][1].update(byteOffset=1),"alignment"),
 ("stride",lambda x:x["bufferViews"][1].update(byteStride=8),"alignment"),
 ("view index",lambda x:x["accessors"][1].update(bufferView=99),"accessor"),
 ("budget",lambda x:x["accessors"][1].update(count=1000001),"budget"),
 ("sparse",lambda x:x["accessors"][1].update(sparse={}),"unsupported"),
 ("external",lambda x:x["buffers"][0].update(uri="outside.bin"),"buffer")]
for name,mut,expected in tests:
    x=copy.deepcopy(d);mut(x);assert preflight(x,bin_len)==expected
scene=trimesh.load(io.BytesIO(b),file_type="glb")
print(len(b),bin_len,scene.bounds.tolist(),
      sum(len(g.vertices) for g in scene.geometry.values()),
      sum(len(g.faces) for g in scene.geometry.values()))
```

| 사례 | 실제 판정 |
| --- | --- |
| 정상 box | ok |
| buffer 길이 위조 | buffer |
| bufferView의 범위 초과 | view |
| accessor count 증가로 범위 초과 | bounds |
| 잘못된 byte offset | alignment |
| element보다 작은 stride | alignment |
| 존재하지 않는 view | accessor |
| count 상한 초과 | budget |
| sparse 포함 | unsupported |
| 외부 URI 포함 | buffer |

10/10 기대 판정 일치. 이 코드는 완전한 glTF validator가 아니다. JSON schema/type 누락·중복 키, vertex stride 범위/4-byte 정렬, matrix padding, sparse, required extension, index 실제 값, finite float, material/texture/node cycle, animation, 모든 chunk 및 total memory를 다루지 않는다. count 상한은 연구용 정책이며 모델의 유효성 일반 기준이 아니다. 실제 제품은 검증된 parser와 sandbox, 별도 resource cap을 사용하며 이 모델을 그대로 사용하지 않는다.

## 4. 다음 구현 gate

CR-V01: Khronos validator를 고정 release로 검증하고 정상/비정상 공식 asset fixture를 실행. validation report와 preview unsupported/invalid/over-budget을 구분.
CR-V02: 실제 decoder subprocess에 bounded input/read, memory/time/cpu cap, 외부 URI 및 network 제한, 취소·worker 죽음·출력 크기 제한. library의 resolver를 검증한다.
CR-V03: asset의 declared count와 실제 decode된 allocation/texture bytes, triangle/instance 수의 합산 budget. 단일 accessor 상한만으로 충분하지 않음.
CR-V04: CPU metadata/geometry 단계와 GPU preview render 분리. MIME/파일 크기만 신뢰하지 않으며 .blend script 자동 실행 금지.
CR-V05: 정상 box와 공식 샘플의 실제 geometry/thumbnail, 취소·캐시 invalidation·색 공간·파일 identity/권한 검증.

직접 실행한 정상 GLB CPU decode 및 10개 독립 fixture는 실제 증거다. Khronos validator/전체 포맷/실제 렌더 및 격리 검증은 다음 단계다.
