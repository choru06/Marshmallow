# 공개 기술 연구 32 — 전문 색 관리: ICC 변환·정밀도·OCIO 역할

2026-12-04 · CR-06 / MAT-P03 / CACHE-02 · [Creator Workspace](CREATOR-ASSET-PIPELINE.ko.md) · [그래픽 정밀도](RENDER-MOTION-PRECISION.ko.md)
환경: Linux 6.18.64, Python 3.13.5, Pillow 12.3.0, LittleCMS 2.19. 실제 ICC 변환 및 embedded profile PNG 저장/재조회, sRGB transfer 계산을 실행했다. PyOpenColorIO는 설치되어 있지 않아 OCIO는 공개 API 연구만 수행했다. HDR 출력/ICC 장치 보정/GPU/Qt 및 실제 앱 실행 없음.

## 1. 공개 기술과 경계

- [Pillow ImageCms](https://pillow.readthedocs.io/en/stable/reference/ImageCms.html)는 ICC profile/transform을 LittleCMS로 처리한다. sRGB, LAB 등의 profile 생성과 변환을 지원한다. 실제 monitor profile 및 renderer color-management와 별개다.
- [OpenColorIO Config](https://opencolorio.readthedocs.io/en/v2.5.0/api/config.html)는 color space role, display/view, look 및 scene/display reference를 구분한다. scene_linear는 특정 RGB primaries나 sRGB 이름을 뜻하지 않는다. 해당 config의 role을 확인한다.
- [Wayland color management](https://wayland.app/protocols/color-management-v1)는 surface image description과 compositor 변환을 위한 인터페이스다. compositor와 Qt backend가 지원하는 경계를 사용해야 한다. UI의 HCT palette seed/contrast는 전문 DCC의 color transform과 별개다.
- [Khronos glTF 2.0](https://registry.khronos.org/glTF/specs/2.0/glTF-2.0.html)의 material texture 의미를 따름. base color/emissive의 color channels는 sRGB transfer, normal/metallic/roughness 등 data는 linear 값으로 해석. alpha는 color channels와 같은 transfer를 적용하지 않는다.

## 2. 실제 ICC 변환 시험

8개 합성 RGB swatch를 생성하고 LittleCMS가 제공한 sRGB profile → 8-bit LAB 이미지 → sRGB RGB로 왕복했다. Lab 값은 Pillow LAB 모드의 저장 바이트이며 CIE L*a*b* 실수 좌표를 그대로 표시한 것이 아니다.

| 원본 RGB | LAB 저장 bytes | 왕복 RGB | 채널 최대 절대 차이 |
| --- | --- | --- | ---: |
| 0,0,0 | 0,128,128 | 1,0,1 | 1 |
| 255,255,255 | 255,128,128 | 254,255,254 | 1 |
| 128,128,128 | 137,128,128 | 128,128,128 | 0 |
| 255,0,0 | 138,209,198 | 251,5,4 | 5 |
| 0,255,0 | 224,49,209 | 13,254,14 | 14 |
| 0,0,255 | 75,196,16 | 22,7,252 | 22 |
| 240,180,200 | 202,153,127 | 240,179,199 | 1 |
| 100,150,200 | 153,121,97 | 99,150,199 | 1 |

전체 최대 채널 차이 22. 해당 8-bit 중간 저장/기본 transform 결과이며 LittleCMS의 일반 정확도, 색차 ΔE 또는 실제 눈에 보이는 차이를 평가하는 수치가 아니다. quantization, gamut boundary 및 변환 옵션이 영향을 준다. 반복 변환보다 source profile에서 필요한 target으로 한 번 변환하고, 고정밀도 내부 pipeline과 실제 output 테스트를 우선한다.

생성한 sRGB ICC profile 588 bytes를 PNG에 넣고 다시 열었을 때 embedded bytes가 일치했다. ICC metadata 보존과 올바른 색 변환 실행은 별도 검증 대상이다. 임의 사용자 ICC의 유효성/보안은 확인하지 않았다.

## 3. 합성 transfer 계산

흑/백을 50:50으로 encoded sRGB 코드값에서 섞으면 8-bit 값 약 128, linear light에서 섞은 뒤 sRGB로 encode하면 약 188이다. 색상 모델과 compositing 계약에 따라 결과가 달라지므로 모든 Qt shader에 임의 gamma correction을 덧붙이지 않는다. 기존 #11 premultiplied shader/Qt RHI texture format 및 renderer의 변환 소유권을 먼저 확인한다. 알파 합성, transfer decode/encode, display transform을 서로 다른 단계로 취급한다.

```python
import PIL,io
from PIL import Image,ImageCms,features
print(PIL.__version__,features.version('littlecms2'))
src=ImageCms.createProfile('sRGB');lab=ImageCms.createProfile('LAB')
colors=[(0,0,0),(255,255,255),(128,128,128),(255,0,0),
        (0,255,0),(0,0,255),(240,180,200),(100,150,200)]
im=Image.new('RGB',(len(colors),1));im.putdata(colors)
a=ImageCms.profileToProfile(im,src,lab,outputMode='LAB')
b=ImageCms.profileToProfile(a,lab,src,outputMode='RGB')
# Pillow 12.3 supports get_flattened_data; avoids getdata deprecation.
la=list(a.get_flattened_data());rb=list(b.get_flattened_data())
for s,l,r in zip(colors,la,rb):print(s,l,r,max(abs(x-y) for x,y in zip(s,r)))
print('max',max(abs(x-y) for s,r in zip(colors,rb) for x,y in zip(s,r)))
profile=ImageCms.ImageCmsProfile(src).tobytes()
buf=io.BytesIO();im.save(buf,format='PNG',icc_profile=profile);buf.seek(0)
print('ICC',len(profile),Image.open(buf).info['icc_profile']==profile)
print('encoded midpoint',255*.5,'linear midpoint',255*(1.055*.5**(1/2.4)-.055))
```

## 4. Mallow Creator Preview 계약

- Metadata 표시: embedded ICC 존재/유효성(별도 검증), declared color space, image mode/bit depth/alpha, data vs color texture, source provenance. 파일 확장자만으로 색 공간 추정 금지.
- thumbnail은 원본 bytes를 수정하지 않고 명시된 target preview color space로 변환. 알 수 없는 profile은 명시된 사용자/앱 정책(sRGB 가정 등)을 표시하고 원본의 정확한 색이라고 주장하지 않는다. ICC parser는 worker의 크기/시간 제한 안에서 실행.
- 프로젝트의 OCIO config/role/display/view/look를 저장하는 경우 config fingerprint 및 dependency를 포함. external LUT/reference는 사용자 선택 범위 및 실제 parser 지원 확인. arbitrary script 실행 금지. 지원하지 않으면 metadata-only/명시적 preview fallback.
- Shell UI 색/contrast, compositor HDR/ICC, RDP host HDR→SDR, Blender/Krita의 scene color/OCIO는 독립 영역. 앱/OS가 이미 변환한 출력에 또 같은 transform을 적용하지 않는다. 출력 변경 시 GPU cache key와 renderer generation을 갱신.
- 동일 GPU/Qt/Wayland/compositor 환경에서 기준 swatch, alpha edges, SDR/HDR, 고채도/저조도, color/non-color texture, external output과 캡처/원격 화면을 비교한다. 화면 보정에는 실제 측정 장비 및 프로파일이 필요하다.

COLOR-01: 위 ICC 8색 fixture와 profile 보존·손상/크기 제한 테스트.
COLOR-02: known ICC/OCIO config 및 16/32-bit float reference, rendering intent/gamut 차이, ΔE 지표 선정.
COLOR-03: Qt color space/texture format/Wayland capability 및 실제 swatch 출력; linear/premultiplied 경계 확인.
COLOR-04: Blender/glTF color/data texture, thumbnail cache invalidation, 실제 display profile/HDR 및 RDP 검증.

실제 ICC 변환 및 transfer 산술의 증거만 확보했다. OCIO 런타임·GPU·HDR·물리 색 정확도 및 기존 마시멜로의 색 관련 결함은 검증하지 않았다.
