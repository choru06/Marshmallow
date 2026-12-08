# 공개 기술 연구 50 — 자체 컴포지터 EGL readback 실측 기준선

2026-12-07 · COMP-S06 / MAT-B05 / RES-M03 · [기존 프레임 연구](FRAME-SCHEDULING-AND-JANK.ko.md)
기준 main 366e7d930b05105d008fa31129c0ab59a4ca1d28, 진행 중인 [#432](https://github.com/choru06/Marshmallow/pull/432) head 618a37975bc8ae607cf4c66c435559a1d7e1ee29. 자체 Smithay 컴포지터가 등장했으므로 이전 외부 compositor 비교 연구와 별개로 직접 renderer의 비용을 연구한다.

## 실제 원본 코드 대조

[#432 headless.rs](https://github.com/choru06/Marshmallow/blob/618a37975bc8ae607cf4c66c435559a1d7e1ee29/compositor/src/backend/headless.rs) blob bf5f421c3444d4a0dca2fbd073b17f17d60a8a71의 render_target은 damage가 없으면 반환, VKMS에서는 전체 output region을 copy_framebuffer/map_texture 하고 GLES이면 RGBA→XRGB Vec를 만들어 present한다. #424 drm_probe의 present_inner는 back dumb buffer에 pitch를 고려해 복사한다. CPU readback/변환/복사를 사용하므로 이 경로를 zero-copy라고 부르지 않는다. 현재 작업은 VKMS에 제한되며 물리 출력 GBM scanout은 별도 단계. #432의 같은 head에 GitHub build-test와 msrv success를 확인했지만 전체 CI에는 취소/대기가 존재했다.

공개 근거: [Khronos GL synchronization](https://wikis.khronos.org/opengl/Synchronization), [Linux DRM/KMS](https://docs.kernel.org/gpu/drm-kms.html). CPU 대상 glReadPixels는 결과가 돌아오기 전에 필요한 GPU 작업을 기다릴 수 있다. PBO/fence의 지원과 실제 이득은 driver별 검증 대상. 현재 Smithay 경로의 mapping 구현과 동일하다고 가정하지 않는다.

## 실제 독립 EGL 실험

Linux 6.18.64 x86_64, Python 3.13.5, Mesa 25.0.7-2, EGL 1.5, OpenGL ES 3.2, renderer llvmpipe (LLVM 19.1.7, 256 bits). LIBGL_ALWAYS_SOFTWARE=1, surfaceless platform + pbuffer, RGBA8. /dev/dri 없음, Rust/cargo 미설치. 실제 EGL API를 통해 초기화하고 화면 아래쪽 빨강/위쪽 파랑을 scissor로 만든 후 RGBA readback 양 끝 픽셀을 검증했다. 세 크기 모두 성공. 이후 단색 clear→동기 readback 12회를 실행, CPU wall time 측정. clear 호출 시간 제외, 그 완료 대기가 포함될 수 있다.

| 해상도 | RGBA bytes | 12회 중앙값 ms | 최대 ms |
| --- | ---: | ---: | ---: |
| 64×64 | 16,384 | 0.067 | 0.247 |
| 1920×1080 | 8,294,400 | 1.668 | 2.027 |
| 3840×2160 | 33,177,600 | 7.253 | 8.152 |

OpenGL의 readback row order에서 첫 pixel red, 마지막 blue. 이미지 저장 및 KMS pitch/rotation이 포함된 최종 scanout 검증은 아니다. 단색 clear는 실제 scene의 복잡도를 반영하지 않으며 GPU 물리 성능, Qt/Smithay 실제 frame latency, PCIe 전송량, FPS를 의미하지 않는다. 4K의 이번 median만으로도 120Hz frame interval 8.333ms 중 약 87%에 해당하는 시간이므로 실제 측정 없이 readback 경로를 고주사율 기본값으로 선언하지 않는다.

## 전체 픽셀 stream 산술 예산

| 출력 | RGBA8 1 frame MiB | 60Hz 1 stream MiB/s | 120Hz 1 stream MiB/s |
| --- | ---: | ---: | ---: |
| 1920×1080 | 7.910 | 474.609 | 949.219 |
| 2560×1440 | 14.063 | 843.750 | 1687.500 |
| 3840×2160 | 31.641 | 1898.438 | 3796.875 |

width×height×4×fps/2^20, tight packing. 4K120의 RGBA readback, XRGB 변환 결과 쓰기, dumb buffer 쓰기라는 세 payload를 단순 합하면 11390.625 MiB/s 상당이다. 이는 실제 memory bandwidth/PCIe traffic 측정값이 아니고 각 pass의 읽기, write-back, padding, cache, DMA 및 synchronization을 분리하지 않은 논리적 payload 모델이다. damage 없음 skip 및 낮은 실제 갱신 빈도에 따라 감소한다.

## 재현 스크립트

```python
import ctypes as C, os, time, statistics
os.environ['LIBGL_ALWAYS_SOFTWARE']='1'
e=C.CDLL('libEGL.so.1'); P=C.c_void_p; I=C.c_int; U=C.c_uint; F=C.c_float
def bind(lib,name,ret,*args):
    f=getattr(lib,name);f.restype=ret;f.argtypes=args;return f
get=bind(e,'eglGetProcAddress',P,C.c_char_p)
def ext(name,ret,*args):
    p=get(name.encode());assert p,name;return C.CFUNCTYPE(ret,*args)(p)
d=ext('eglGetPlatformDisplayEXT',P,U,P,P)(0x31DD,None,None);assert d
ma=I();mi=I()
assert bind(e,'eglInitialize',U,P,C.POINTER(I),C.POINTER(I))(d,C.byref(ma),C.byref(mi))
assert bind(e,'eglBindAPI',U,U)(0x30A0)
conf=P();n=I()
a=(I*13)(0x3033,1,0x3040,4,0x3024,8,0x3023,8,0x3022,8,0x3021,8,0x3038)
assert bind(e,'eglChooseConfig',U,P,C.POINTER(I),C.POINTER(P),I,C.POINTER(I))(d,a,C.byref(conf),1,C.byref(n)) and n.value
ctx=bind(e,'eglCreateContext',P,P,P,P,C.POINTER(I))(d,conf,None,(I*3)(0x3098,2,0x3038));assert ctx
create=bind(e,'eglCreatePbufferSurface',P,P,P,C.POINTER(I))
make=bind(e,'eglMakeCurrent',U,P,P,P,P)
destroy=bind(e,'eglDestroySurface',U,P,P)
color=ext('glClearColor',None,F,F,F,F);clear=ext('glClear',None,U)
read=ext('glReadPixels',None,I,I,I,I,U,U,P)
string=ext('glGetString',C.c_char_p,U);err=ext('glGetError',U)
scissor=ext('glScissor',None,I,I,I,I);enable=ext('glEnable',None,U);disable=ext('glDisable',None,U)
for w,h in [(64,64),(1920,1080),(3840,2160)]:
    s=create(d,conf,(I*5)(0x3057,w,0x3056,h,0x3038));assert s and make(d,s,s,ctx)
    print(ma.value,mi.value,string(0x1F02),string(0x1F01))
    color(1,0,0,1);clear(0x4000);enable(0x0C11)
    scissor(0,h//2,w,h-h//2);color(0,0,1,1);clear(0x4000);disable(0x0C11)
    b=(C.c_ubyte*(w*h*4))();read(0,0,w,h,0x1908,0x1401,b)
    assert err()==0 and bytes(b[:4])==bytes((255,0,0,255)) and bytes(b[-4:])==bytes((0,0,255,255))
    times=[]
    for i in range(12):
        color(i%2,0,1-i%2,1);clear(0x4000);t=time.perf_counter_ns()
        read(0,0,w,h,0x1908,0x1401,b);times.append((time.perf_counter_ns()-t)/1e6);assert err()==0
    print(w,h,len(b),statistics.median(times),max(times));make(d,None,None,None);destroy(d,s)
bind(e,'eglDestroyContext',U,P,P)(d,ctx);bind(e,'eglTerminate',U,P)(d)
```

## 구현 gate

- GPU-R01: #432의 기존 software EGL 픽셀 CI 유지, 실제 render_target의 render/readback/map/convert/copy/submit/present 시점을 분리 계측. p50/p95/p99, idle 및 실제 damage 비율.
- GPU-R02: 재사용 가능한 변환 버퍼, pitch 및 부분 damage 실험. pending scanout buffer 또는 encoder가 읽는 버퍼의 조기 재사용 금지. damage history가 증명되지 않으면 full redraw.
- GPU-R03: PBO/fence와 GBM DMA-BUF direct scanout의 지원 여부 검증. renderer/export/import/modifier/plane format/explicit synchronization/출력별 색 관리 실패 시 검증된 fallback. 실제 KMS TEST_ONLY 및 완료 이벤트 필수.
- GPU-R04: 동일 실제 GPU/출력에서 60/120/144Hz, 1080p/4K, 영상·Blender·셸·락·녹화 동시 상황, 메모리·전력·present 측정. llvmpipe를 물리 GPU로 보고하지 않는다.

이 실험은 실제 EGL 소프트웨어 renderer의 독립 실행이며 마시멜로 자체 컴파일/실행은 아니다.
