# 공개 기술 연구 63 — 희소 파일 복사 최적화 및 실제 cross-device 경계

2026-12-07 · COPY-I02/I03. [연구 62](FILE-COPY-PUBLICATION-CANDIDATES.ko.md)의 후속. 최신 main a976818edd3e0feafc6a40641b68d28797fbe3db. [#475](https://github.com/choru06/Marshmallow/pull/475) head 7ac80d5ccbbd06f035a8d3767aa4502293ede809은 #456/#463을 통합하는 후보로, #461 익명 staging/진행률 및 #454 탭은 미포함. [#468](https://github.com/choru06/Marshmallow/pull/468) head 488de665f8ff3f7e45e4e9b5db8301d58f06d985은 #461 기반 동일 filesystem move 후속. 이 연구는 그 코드와 중복 구현하지 않고 복사 방식의 OS capability만 실제 확인한다.

## 실제 Linux 시험

Linux 6.18.64 x86_64, Python 3.13.5, /tmp 임시 filesystem. 32MiB 원본의 처음 4 bytes와 마지막 4 bytes만 기록했다. SHA-256으로 성공한 복사본의 전체 bytes를 검증했다.

| 방식 | 논리 bytes | st_blocks × 512 | 내용 |
| --- | ---: | ---: | --- |
| 원본 | 33554432 | 8192 | 기준 |
| 1MiB read/write | 33554432 | 33554432 | 일치 |
| SEEK_DATA/SEEK_HOLE | 33554432 | 8192 | 일치 |
| copy_file_range (1MiB 반복) | 33554432 | 33554432 | 일치 |
| FICLONE | 미완료 | 미평가 | EOPNOTSUPP(95) |

SEEK_DATA/HOLE 실제 범위 [0,4096), [33550336,33554432). 별도 /dev/shm에 임시 디렉터리를 생성해 원본 /tmp의 st_dev=27, 대상 st_dev=26을 확인. 일반 os.rename은 EXDEV(18), 원본 존재 및 대상 없음. 별도 생성한 대상에 copy_file_range도 EXDEV(18). 실제 #468의 renameat2 함수는 실행하지 않았다. EXDEV가 주입 오류뿐 아니라 이 환경의 실제 서로 다른 filesystem에서도 발생함을 확인한 것이다. 실제 timings는 해시 계산을 포함하므로 성능 비교값으로 사용하지 않는다.

```python
import os,tempfile,pathlib,fcntl,errno,hashlib
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d);s=p/'source';size=32*1024**2
    with s.open('wb') as f:f.write(b'HEAD');f.seek(size-4);f.write(b'TAIL')
    def digest(p):
        h=hashlib.sha256()
        with p.open('rb') as f:
            while b:=f.read(1024**2):h.update(b)
        return h.hexdigest()
    for kind in ('dense','sparse','range','reflink'):
        t=p/kind
        try:
            with s.open('rb',buffering=0) as a,t.open('wb',buffering=0) as b:
                if kind=='dense':
                    while data:=a.read(1024**2):b.write(data)
                elif kind=='sparse':
                    pos=0
                    while pos<size:
                        try:start=os.lseek(a.fileno(),pos,os.SEEK_DATA)
                        except OSError as e:
                            if e.errno==errno.ENXIO:break
                            raise
                        end=os.lseek(a.fileno(),start,os.SEEK_HOLE);print('extent',start,end)
                        a.seek(start);b.seek(start);left=end-start
                        while left:
                            data=a.read(min(left,1024**2));assert data
                            b.write(data);left-=len(data)
                        pos=end
                    b.truncate(size)
                elif kind=='range':
                    left=size
                    while left:
                        n=os.copy_file_range(a.fileno(),b.fileno(),min(left,1024**2));assert n;left-=n
                else:fcntl.ioctl(b.fileno(),0x40049409,a.fileno()) # Linux x86_64 FICLONE
                os.fsync(b.fileno())
            assert digest(t)==digest(s);print(kind,t.stat().st_size,t.stat().st_blocks*512)
        except OSError as e:print(kind,e.errno)
    with tempfile.TemporaryDirectory(dir='/dev/shm') as e:
        a=p/'move';a.write_bytes(b'keep');b=pathlib.Path(e)/'move'
        print(a.stat().st_dev,b.parent.stat().st_dev)
        try:os.rename(a,b)
        except OSError as exc:print(exc.errno,a.exists(),b.exists())
        if a.exists():
            with a.open('rb') as x,b.open('wb') as y:
                try:print(os.copy_file_range(x.fileno(),y.fileno(),4))
                except OSError as exc:print(exc.errno)
```

독립 연구 fixture는 작은 local regular file에 한정한다. raw write의 partial write 및 race handling, production staging, cancellation을 대체하지 않는다. 실제 sparse extent는 filesystem마다 다르며 SEEK_HOLE을 지원해도 항상 hole을 구별하는 것은 아니다. [lseek(2)](https://man7.org/linux/man-pages/man2/lseek.2.html), [copy_file_range(2)](https://man7.org/linux/man-pages/man2/copy_file_range.2.html), [FICLONE](https://man7.org/linux/man-pages/man2/ioctl_ficlone.2.html).

## 적용 gate

COPY-S01: 같은 staging/identity/no-clobber/fsync 계약에서만 reflink → sparse extent → bounded copy의 명시적 capability 정책 검토. 실패한 staging을 reset하거나 새 stage를 만들고 partial bytes를 기존 파일에 이어쓰지 않는다. ENOSPC/EIO 등 실제 쓰기 오류를 무조건 fallback하지 않는다.
COPY-S02: 논리 진행률과 실제 할당량을 별도 표시, all-hole/empty/trailing-hole, concurrent truncation, extent 오류, filesystem별 fallback 및 해시 비교. FICLONE 성공/공유 block의 후속 쓰기 독립성은 지원 FS에서 검증.
COPY-S03: #475 통합 후보에서 #461의 publication durability와 #468의 move identity/EXDEV 정책을 재평가. cross-device move는 복사 후 안전한 게시·검증·원본 삭제라는 별도 transaction이며 현재 자동 구현 금지.
COPY-S04: 실제 Blender/VM 대형 파일의 cold/warm throughput, disk space, cancellation/ENOSPC, metadata 및 Qt UI. 이번 테스트는 실제 OS syscall과 allocation만 확인했으며 생산 코드/GUI/전원 장애 미검증.
