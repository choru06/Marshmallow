# 공개 기술 연구 54 — DMA-BUF 직접 합성 및 입력 fence 지원 검증

2026-12-07 · GPU-R03 / VKMS-R02 · [연구 50](EGL-READBACK-BASELINE-20261207.ko.md). 신규 [#444](https://github.com/choru06/Marshmallow/pull/444), head 0ec027081d26a44d929fe574a3bde9cedda22ec8, #432 기반. 실제 소스 정적 대조 및 EGL 확장 조회. /dev/dri, /dev/dma_heap, cargo 없음. 실제 DMA-BUF allocation/import, sync_file export 또는 KMS ioctl은 미실행.

## 현재 코드와 증거

- [backend/headless.rs](https://github.com/choru06/Marshmallow/blob/0ec027081d26a44d929fe574a3bde9cedda22ec8/compositor/src/backend/headless.rs) blob 37a380357cf9162485541dedb933e7f5db2ffdbe: render_direct는 정확한 back_index에 bind하고 age=0, 렌더의 SyncPoint를 present_rendered에 전달. #432의 copy_framebuffer/map_texture/RGBA 변환/CPU dumb mapping 없는 별도 경로다.
- [drm_probe.rs](https://github.com/choru06/Marshmallow/blob/0ec027081d26a44d929fe574a3bde9cedda22ec8/compositor/src/drm_probe.rs) blob d3ac9b119fc5d1159b63b00c482023a60d148499: 두 KMS target export, busy/poisoned 거부, 선택한 back index 확인. IN_FENCE_FD property 조회 및 sync.export 성공이면 fd를 atomic ioctl 완료까지 유지, 아니면 sync.wait() 후 제출. 완료 전 pending 보존. 제출 실패 시 poisoned.
- [Linux DMA-BUF](https://docs.kernel.org/driver-api/dma-buf.html), [Sync File](https://docs.kernel.org/driver-api/sync_file.html), [DRM KMS](https://docs.kernel.org/gpu/drm-kms.html): buffer 공유, CPU mapping의 cache coherency, producer/consumer fencing, page flip completion은 별도 계약이다. producer fence가 signal되었다고 현재 scanout buffer를 즉시 재사용할 수 있는 것은 아니다.

## 실제 EGL probe

Linux 6.18.64 x86_64 / Python 3.13.5 / Mesa EGL 1.5, LIBGL_ALWAYS_SOFTWARE=1, EGL_PLATFORM_SURFACELESS_MESA.

| 실제 조회 항목 | 결과 |
| --- | --- |
| EGL_EXT_image_dma_buf_import | 광고됨 |
| EGL_EXT_image_dma_buf_import_modifiers | 광고됨 |
| EGL_ANDROID_native_fence_sync | 광고 안 됨 |
| EGL_KHR_fence_sync / EGL_KHR_wait_sync | 둘 다 광고됨 |
| EGL_MESA_image_dma_buf_export | 광고 안 됨 |
| eglQueryDevicesEXT | 1 device |
| device extension | EGL_MESA_device_software, EGL_EXT_device_drm_render_node |
| queried DRM render node | null |

실제 display extension과 device query가 성공했어도 import 가능한 실제 buffer와 render node는 확보되지 않았다. native fence와 KHR fence는 동일한 FD export 기능이 아니다. eglQueryDeviceStringEXT가 render node extension을 광고하지만 NULL을 반환하는 것도 관측했다. software EGL에서 직접 scanout 지원을 보장한다고 표시하지 않는다.

```python
import ctypes as C,os
os.environ['LIBGL_ALWAYS_SOFTWARE']='1'
e=C.CDLL('libEGL.so.1');P=C.c_void_p;I=C.c_int;U=C.c_uint
def bind(n,r,*a):
    f=getattr(e,n);f.restype=r;f.argtypes=a;return f
get=bind('eglGetProcAddress',P,C.c_char_p)
def ext(n,r,*a):
    p=get(n.encode());return C.CFUNCTYPE(r,*a)(p) if p else None
qs=bind('eglQueryString',C.c_char_p,P,I)
d=ext('eglGetPlatformDisplayEXT',P,U,P,P)(0x31DD,None,None)
ma=I();mi=I()
assert bind('eglInitialize',U,P,C.POINTER(I),C.POINTER(I))(d,C.byref(ma),C.byref(mi))
try:
    s=(qs(d,0x3055) or b'').decode().split()
    print(ma.value,mi.value,qs(d,0x3053))
    for x in ['EGL_EXT_image_dma_buf_import','EGL_EXT_image_dma_buf_import_modifiers',
              'EGL_ANDROID_native_fence_sync','EGL_KHR_fence_sync','EGL_KHR_wait_sync','EGL_MESA_image_dma_buf_export']:
        print(x,x in s)
    q=ext('eglQueryDevicesEXT',U,I,C.POINTER(P),C.POINTER(I))
    ds=ext('eglQueryDeviceStringEXT',C.c_char_p,P,I);n=I();a=(P*16)()
    if q and ds and q(16,a,C.byref(n)):
        print('devices',n.value)
        for i in range(n.value):
            ex=(ds(a[i],0x3055) or b'').decode().split()
            print(ex,ds(a[i],0x3377) if 'EGL_EXT_device_drm_render_node' in ex else None)
finally:bind('eglTerminate',U,P)(d)
```

## 다음 검증 gate

GPU-D01: renderer/device identity, fourcc/modifier/plane count/pitch/offset, import 및 renderable target bind 성공, KMS TEST_ONLY 및 실제 commit의 단계별 결과. 지원하지 않는 explicit direct 요청은 명시적 실패. 기존 CPU/readback fallback은 별도 선택.
GPU-D02: producer sync export 성공/실패, IN_FENCE_FD 부재/실패, 실제 fence signal 전후 submit/completion, FD close 수명과 실패 정리. 현재 fallback의 sync.wait() 호출은 이벤트 루프를 지연할 수 있으므로 실제 duration 분포와 timeout 정책을 검증. 현재 3초 watchdog은 submit 성공 뒤 pending부터 시작하며 fallback wait에 대한 별도 deadline을 이 소스에서 확인하지 못했다. 실제 hang은 재현하지 않았다.
GPU-D03: lock/VT pause/hotplug/renderer loss와 recording/capture buffer lease가 겹칠 때 release 순서, late completion, explicit fence 및 scanout ownership. timeout 시 재사용 금지.
GPU-D04: #432와 #444 실제 동일 scene/present timing, CPU payload·PSS/GPU·전력 및 60/120/144Hz를 실측. #444의 경로는 compositor 합성에서 CPU readback 제거이며 client direct scanout 또는 물리 GPU zero-copy 전체를 의미하지 않는다.

기존 PR을 수정하지 않았다. 실제 GPU/KMS 지원은 opt-in VKMS 및 물리 장치에서 검증해야 한다.
