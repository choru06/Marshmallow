# 공개 기술 연구 55 — 실제 FFmpeg 녹화 타임라인 및 파이프 backpressure

2026-12-07 · GPU-R02 / REC-P03 · [#412](https://github.com/choru06/Marshmallow/pull/412) head 7d4e9918737a32aac9560ffa1d7a276d586dbcbc, #404 기반. Linux 6.18.64 / Python 3.13.5 / FFmpeg 7.1.5-0+deb13u1. 실제 VP8 WebM encode/decode와 실제 nonblocking Linux pipe를 별도 시험했다. 실제 사용자 화면은 수집하지 않았다.

## 코드 대조

[#412 recording.rs](https://github.com/choru06/Marshmallow/blob/7d4e9918737a32aac9560ffa1d7a276d586dbcbc/compositor/src/recording.rs) blob ce02c9c1e7b113e1f18faff23ea6f27c60d98660. encoder_args는 raw RGBA, 15fps, libvpx VP8, yuv420p, realtime, cpu-used 6, 4M, WebM. write_samples는 처음 수락된 frame으로 초기 누락 slot을 채우고, 이후 누락/unchanged slot은 이전 frame을 반복, 마지막 frame으로 tail 보간. next_slot은 ready CAS로 encoder 소유 중 readback하지 않으며 in_flight 5초 stall, finalize 별도 deadline. #412는 정지 화면에서 readback 생략하지만 원시 프레임의 pipe write/encode 비용 자체는 제거하지 않는다. [FFmpeg rawvideo](https://ffmpeg.org/ffmpeg-formats.html#rawvideo): 프레임 크기/format/rate를 명시해야 한다.

## 실험 A — 실제 encoder 및 decoder

64×48 RGBA, 총 15 slot, synthetic red/blue. 수락 sample (2,red),(3,unchanged),(5,blue),(10,unchanged)에서 독립 Python 모델로 초기/중간/마지막 gap을 채웠다. #412와 같은 encoder argv, stdout을 임시 파일로 전달.

| 실제 결과 | 값 |
| --- | --- |
| FFmpeg 종료 | 0 |
| ffprobe codec | VP8 |
| avg_frame_rate | 15/1 |
| 실제 디코드 프레임 수 | 15 |
| container duration | 1.000000 s |
| 처음 5 frames 첫 RGB pixel | (253,0,0) |
| 이후 10 frames 첫 RGB pixel | (0,0,254) |
| WebM 크기 | 1272 bytes |

원본 RGB와 완전 동일하지 않은 것은 해당 yuv420p 변환/손실 encoding 결과다. 크기/시간은 이 작은 fixture만의 값이며 실제 desktop encode 속도/품질/성능은 아니다.

```python
import subprocess,tempfile,pathlib,json
w,h=64,48;red=bytes([255,0,0,255])*w*h;blue=bytes([0,0,255,255])*w*h
frames=[];previous=None;written=0;total=15
for slot,frame in [(2,red),(3,None),(5,blue),(10,None)]:
    assert written<=slot<total
    current=frame if frame is not None else previous;assert current is not None
    while written<slot:
        frames.append(previous if previous is not None else current);written+=1
    frames.append(current);written+=1
    if frame is not None:previous=frame
while written<total:frames.append(previous);written+=1
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)/'test.webm'
    with p.open('wb') as out:
        r=subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-nostdin','-f','rawvideo',
          '-pixel_format','rgba','-video_size',f'{w}x{h}','-framerate','15','-i','pipe:0','-an',
          '-pix_fmt','yuv420p','-c:v','libvpx','-deadline','realtime','-cpu-used','6','-b:v','4M',
          '-f','webm','-y','/proc/self/fd/1'],input=b''.join(frames),stdout=out,stderr=subprocess.PIPE,timeout=10)
        assert r.returncode==0,r.stderr
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-count_frames','-show_entries',
      'stream=codec_name,nb_read_frames,avg_frame_rate:format=duration','-of','json',str(p)],timeout=5))
    raw=subprocess.check_output(['ffmpeg','-v','error','-i',str(p),'-f','rawvideo','-pix_fmt','rgb24','pipe:1'],timeout=10)
    n=w*h*3;colors=[tuple(raw[i*n:i*n+3]) for i in range(len(raw)//n)]
    assert len(colors)==15 and all(r>b+100 for r,g,b in colors[:5]) and all(b>r+100 for r,g,b in colors[5:])
    assert info['streams'][0]['nb_read_frames']=='15'
    print(info,colors,p.stat().st_size)
```

## 실험 B — 실제 pipe

```python
import os,fcntl,select
r,w=os.pipe2(os.O_NONBLOCK|os.O_CLOEXEC)
try:
    capacity=fcntl.fcntl(w,fcntl.F_GETPIPE_SZ);frame=b'x'*(capacity*2)
    n=os.write(w,frame);print(capacity,n)
    try:os.write(w,frame[n:]);raise AssertionError
    except BlockingIOError as e:print(e.errno)
    assert not select.select([],[w],[],.02)[1]
    assert os.read(r,n)==frame[:n]
    assert select.select([],[w],[],.1)[1]
    n2=os.write(w,frame[n:]);assert os.read(r,n2)==frame[n:n+n2]
    print('resumed',n2)
finally:os.close(r);os.close(w)
```

실제 용량 65536 bytes, 131072-byte write 요청의 첫 부분 65536, 이어서 EAGAIN(11), 읽기 후 나머지 65536 전송 성공. 4K RGBA 한 frame 33177600 bytes는 이 pipe 용량의 약 506.25배. pipe capacity는 시스템별로 다르며 pipe throughput과 같지 않다. rawvideo에는 자체 frame boundary header가 없으므로 partial write 후 frame 중간을 버리면 이후 byte alignment가 깨질 수 있다. drop은 아직 전송을 시작하지 않은 전체 frame slot에서만 하고, 이미 진행한 frame은 끝까지 전송하거나 encoder를 종료하고 불완전 파일을 폐기해야 한다. 실제 #412의 write_all은 worker에서 수행된다. 이번 실험은 합성 nonblocking pipe이지 실제 Rust write_all/5초 stall 동작 검증이 아니다.

## 검증 gate

REC-V01: #412 기존 repeat test, first frame 전 repeat 거부, slot ordering, 실제 WebM ffprobe/decode 및 타임라인, 장시간 drift.
REC-V02: 1-slot backpressure, partial write, 실제 encoder stop/kill/stderr, watchdog 중 pending buffer/lease 정리 및 file publish 실패. readback/convert/pipe/encode timing 분리.
REC-V03: lock/cancel/output geometry 변경 시 cache 폐기, 공유 lease 유지, 새 session에서 이전 frame 미사용. 메모리 secure erase를 보장하지 않는다.
REC-V04: 1080p/4K 실제 desktop에서 15fps, 정지/영상/Blender, CPU/PSS/프레임 지연, 실제 capture vs repeated sample 수 및 output quality. 하드웨어 인코더는 별도 capability 검사.

원본 Rust 및 실제 compositor 실행 없이 encoder와 OS pipe의 동작만 검증했다. 기존 생산 코드 수정 없음.
