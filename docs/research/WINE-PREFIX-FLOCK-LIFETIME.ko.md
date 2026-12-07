# 공개 기술 연구 65 — Wine 환경 협력 잠금과 실제 파일 수명

2026-12-07 · COMPAT-ID02 / RES-C03. [#452](https://github.com/choru06/Marshmallow/pull/452) merged 확인. 최신 main a976818edd3e0feafc6a40641b68d28797fbe3db의 [apps/compat/prefixes.py](https://github.com/choru06/Marshmallow/blob/a976818edd3e0feafc6a40641b68d28797fbe3db/apps/compat/prefixes.py#L190) blob 0e8562c502c9730f8dd0cea48632da971f536082. initialize/wait는 directory fd에 exclusive nonblocking flock, managed_launch_guard는 shared flock. init은 빈 managed prefix만, wait는 safe_to_backup=false, shared guard는 직접 invocation 동안만 유지한다. 실제 Wine 환경 초기화/실행을 하지 않고 커널 lock의 독립 경계를 확인했다.

## 실제 Linux 시험

Linux 6.18.64, Python 3.13.5, 임시 directory 및 별도 child. parent와 child는 각각 directory를 독립 open했다.

| parent 상태 | child 요청 | 관측 |
| --- | --- | --- |
| shared | shared | acquired |
| shared | exclusive | busy |
| shared fd를 dup 후 원래 fd close | exclusive | busy |
| 마지막 dup close | exclusive | acquired |
| exclusive | shared | busy |
| exclusive | exclusive | busy |
| exclusive | lock을 사용하지 않는 파일 쓰기 | 성공 |

[flock(2)](https://man7.org/linux/man-pages/man2/flock.2.html): local Linux의 advisory lock은 open file description에 결합되며 복제된 descriptor는 공유한다. 마지막 descriptor를 닫을 때 lock 해제(명시적 unlock 제외). 네트워크 FS 의미는 다를 수 있다. 실제 외부 writer의 비협력 접근을 막지 못했으므로 prefix를 보안 sandbox 또는 immutable backup으로 취급하지 않는다.

```python
import os,fcntl,tempfile,subprocess,sys
with tempfile.TemporaryDirectory() as d:
    fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY);dup=os.dup(fd)
    child='import os,fcntl,sys;fd=os.open(sys.argv[1],os.O_RDONLY|os.O_DIRECTORY);\ntry:fcntl.flock(fd,int(sys.argv[2])|fcntl.LOCK_NB);print("acquired")\nexcept BlockingIOError:print("busy")'
    def probe(mode):
        return subprocess.check_output([sys.executable,'-S','-c',child,d,str(mode)],text=True).strip()
    fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB)
    assert probe(fcntl.LOCK_SH)=='acquired' and probe(fcntl.LOCK_EX)=='busy'
    os.close(fd);assert probe(fcntl.LOCK_EX)=='busy'
    os.close(dup);assert probe(fcntl.LOCK_EX)=='acquired'
    fd=os.open(d,os.O_RDONLY|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        assert probe(fcntl.LOCK_SH)==probe(fcntl.LOCK_EX)=='busy'
        subprocess.run([sys.executable,'-S','-c','import pathlib,sys;pathlib.Path(sys.argv[1],"uncooperative").write_text("data")',d],check=True)
        assert os.path.exists(d+'/uncooperative')
    finally:os.close(fd)
```

## 다음 gate

WINE-L01: 실제 #452 원본의 managed launch/init/wait 테스트와 prefix identity, child exit/exception 및 flock release를 같은 head에서 회귀. 기존 외부 환경을 자동 초기화하거나 변경하지 않는다.
WINE-L02: 즉시 child의 종료와 detached Wine process/wineserver의 수명, shared runtime/external owner를 구분. 원본 wait의 safe_to_backup=false를 유지. 단순 flock 또는 wait 성공으로 자동 종료·삭제·backup 허가 금지.
WINE-L03: 실제 Wine 버전/architecture/engine binary identity 및 새 prefix에서 테스트 앱 launch, 파일 및 GPU/IME capability. 사용자 기존 prefix 미사용.
WINE-L04: backup/restore는 별도 opt-in transaction, 외부 writer를 배제할 수 없는 경우 일관된 snapshot이라고 주장하지 않는다. 실제 process sandbox와 Wine prefix는 독립.

이번 증거는 실제 Linux advisory lock과 현재 원본의 정적 대조이며 Wine 또는 실제 Mallow Compat의 실행 테스트는 아니다.
