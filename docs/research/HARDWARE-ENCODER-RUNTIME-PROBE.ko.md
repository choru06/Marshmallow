# 공개 기술 연구 61 — 하드웨어 영상 인코더 런타임 지원 확인

2026-12-07 · REC-V04 / GPU-D04 · [연구 55](RECORDING-ENCODER-TIMELINE-FIXTURE.ko.md). 실제 FFmpeg 7.1.5-0+deb13u1, Linux 6.18.64, Python 3.13.5. /dev/dri 및 /dev/dma_heap 없음. 사용자 화면이나 실제 GPU는 사용하지 않았다.

## 빌드 목록과 실제 초기화

ffmpeg -hwaccels 결과 vdpau,cuda,vaapi,qsv,drm,opencl,vulkan. -encoders에서 H264/HEVC/AV1의 NVENC, QSV, VAAPI 및 libvpx/VP9가 모두 발견됐다. [FFmpeg 문서](https://ffmpeg.org/ffmpeg.html)의 hwaccels는 build에 포함된 component 목록이며 hardware/driver runtime이 필요하다.

64×48, 15fps, 3개 합성 빨간 프레임, null muxer에 실제 encode 요청. VAAPI는 존재하지 않는 /dev/dri/renderD128을 명시하여 device probe 단계에서 실패. 다른 두 hardware encoder는 기본 device 선택. 각각 8초 subprocess timeout을 설정했다.

| encoder | 발견 | 실제 종료 코드 | 첫 원인 메시지 |
| --- | --- | ---: | --- |
| h264_nvenc | yes | 255 | Cannot load libcuda.so.1 |
| h264_qsv | yes | 171 | Error creating a MFX session: -9 |
| h264_vaapi | yes | 234 | No VA display found for device /dev/dri/renderD128 |
| libvpx | yes | 0 | 없음 |

FFmpeg 오류 코드/문구는 환경 의존. 실제 장치가 있는 환경에서도 실패한다고 일반화하지 않는다. null muxer는 실제 encode 경로를 시험하나 파일 publish/container/readback 품질은 검증하지 않는다. VAAPI 성공 시 필요한 hwupload/format의 end-to-end 경로는 미시험이다.

```python
import subprocess
for codec,args in [('h264_nvenc',[]),('h264_qsv',[]),
                   ('h264_vaapi',['-vaapi_device','/dev/dri/renderD128']),
                   ('libvpx',[])]:
    cmd=['ffmpeg','-hide_banner','-loglevel','error',*args,'-f','lavfi',
         '-i','color=c=red:s=64x48:r=15:d=0.2','-frames:v','3',
         '-c:v',codec,'-f','null','-']
    p=subprocess.run(cmd,capture_output=True,text=True,timeout=8)
    print(codec,p.returncode,p.stderr.splitlines()[:2])
```

## 적용 gate

ENC-H01: executable/version/registered codec, actual device/driver, exact input pixel format/size, encoder init, frame encode, container+decode, actual desktop performance를 서로 다른 capability 상태로 보고. supported라고 단정하지 않는다.
ENC-H02: 현재 #412의 VP8 WebM, 15fps, raw RGBA, backpressure/lock/cancel 및 publish 계약 유지. H264/HEVC/AV1은 container/codec 선택이 별도이며 WebM에 임의 H264 삽입 금지. 사용자가 codec/품질/호환성을 선택할 경우 확인.
ENC-H03: VA-API/NVENC/QSV에서 GPU frame import 및 synchronization, 색/alpha/HDR→YUV 변환, pitch/format/modifier, buffer ownership 및 fallback을 실기기 검증. GPU encoder가 지원돼도 CPU copy 없는 경로를 의미하지 않는다.
ENC-H04: 시작 전에 명시적 fallback 정책. 진행 중 encoder 실패는 완료되지 않은 파일을 성공으로 표시하지 않으며 다른 encoder로 자동 중복 작업을 실행하지 않는다. #404/#412 공유 lease, stall watchdog, 실제 파일 검증 유지.

기존 생산 코드를 변경하지 않았다.
