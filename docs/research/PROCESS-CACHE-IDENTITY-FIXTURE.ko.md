# 공개 기술 연구 70 — ProcessHost 파생 캐시와 실시간 프로세스 신원

2026-12-07 · RES-M02 / REC-P03. [#476](https://github.com/choru06/Marshmallow/pull/476) head 14b24ec2cc58cc312f425b2245db8c85f6f95991의 [process_host.py](https://github.com/choru06/Marshmallow/blob/14b24ec2cc58cc312f425b2245db8c85f6f95991/apps/native/process_host.py), blob 92d7bc84dcc1990108a1fab3a4b6e0b92503f0ea. #476은 generation별 tree_rows/select_processes 재사용 및 synchronous notify 전 generation 갱신을 이미 구현한다. rows는 매번 새 dict/selectionToken/stopAllowed/gpuDetailAllowed를 만들며 _view_rows만 cache. [#431](https://github.com/choru06/Marshmallow/pull/431)의 실제 종료 보호 및 승인 만료를 캐시된 view로 대체하지 않는다.

#476 본문은 4096개 합성 rows, 10 accesses batch에서 기존 25.763253ms → cache 2.421139ms의 별도 Python 측정을 보고한다. 이번 독립 연구에서는 해당 벤치마크를 반복하지 않았고 Qt를 실행하지 않았다.

## 실제 Linux 신원 fixture

Linux 6.18.64, Python 3.13.5. 별도 신뢰된 child의 comm을 'x ) worker'로 설정하고 실제 /proc/PID/stat을 읽었다. 마지막 ')' 뒤부터 파싱한 field22 starttime은 359437 ticks, 단순 whitespace split의 index21은 '1'이었다. CLK_TCK=100. 같은 child의 pidfd는 실행 중 10ms select에서 미준비, stdin으로 정상 종료 요청 후 readable, exit 0, reap 후 proc path 없음.

```python
import os,sys,subprocess,pathlib,select
p=subprocess.Popen([sys.executable,'-S','-u','-c',
    'import ctypes,sys;ctypes.CDLL(None).prctl(15,b"x ) worker",0,0,0);print("ready");sys.stdin.readline()'],
    stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
fd=None
try:
    assert p.stdout.readline().strip()=='ready'
    s=pathlib.Path(f'/proc/{p.pid}/stat').read_text()
    comm=s[s.find('(')+1:s.rfind(')')]
    start=int(s[s.rfind(')')+2:].split()[19])
    print(comm,start,s.split()[21],os.sysconf('SC_CLK_TCK'))
    fd=os.pidfd_open(p.pid);assert not select.select([fd],[],[],.01)[0]
    p.stdin.write('\n');p.stdin.flush()
    assert select.select([fd],[],[],2)[0] and p.wait()==0
    print('proc gone',not pathlib.Path(f'/proc/{p.pid}').exists())
finally:
    if fd is not None:os.close(fd)
    if p.poll() is None:p.kill();p.wait()
```

[proc_pid_stat(5)](https://man7.org/linux/man-pages/man5/proc_pid_stat.5.html)의 comm은 괄호로 묶인 문자열, starttime은 boot 이후 clock tick. [pidfd_open(2)](https://man7.org/linux/man-pages/man2/pidfd_open.2.html)는 process 참조. 이 시험은 실제 PID 재사용을 강제하지 않았고 마시멜로 parser/stop 실행도 아니다. 기존 parser가 잘못되었다고 주장하지 않는다.

## 다음 gate

PROC-V01: #476 generation cache의 모든 dependency(스냅샷, query, sort, tree, collapse, token)가 변경 시 invalidate. 동기 selectionChanged/resourcesChanged/snapshotChanged slot 재진입 시 새 세대와 일치. 캐시된 dict를 UI 쪽에서 수정하지 않도록 현재 fresh rows 계약 유지.
PROC-V02: PID와 starttime/UID, namespace 및 boot generation, pidfd identity를 구분. 실제 승인 직전과 종료 직전 live identity/권한/보호 대상 재확인. cached stopAllowed는 권한 자체가 아님. PID reuse 및 /proc disappear, comm 공백/괄호, permission error 및 context-only 행 회귀. PID를 문자열만으로 강제 종료하지 않는다.
PROC-V03: 실제 Qt QML rows getter/selection 경로의 CPU, PSS, signal count, 1k/10k/50k process synthetic tree 및 실제 proc snapshots. 파생 sort/tree와 QVariant 복사 비용을 분리 측정. #476 측정값을 제품 성능으로 일반화하지 않음.
PROC-V04: #431과 최신 통합 CI에서 자체 compositor/session protection, approval expiry, 종료 후 실제 exit와 fresh generation. 현재 원본 정적 분석 및 별도 child 실제 OS 검증만 완료.
