# 공개 기술 연구 30 — 실제 파일 변경 감시와 검색 인덱스 재동기화

2026-12-04 · SR-D03 / SR-04 · [FTS5 일관성](FTS-PERSISTENCE-CONSISTENCY.ko.md)
Linux 6.18.64, Python 3.13.5. 실제 inotify syscall을 libc/ctypes로 실행했다. 임시 디렉터리에만 합성 파일을 생성/삭제했으며 커널 설정을 변경하지 않았다.

## 명세와 관측

[inotify(7)](https://www.man7.org/linux/man-pages/man7/inotify.7.html)는 watch descriptor, rename cookie, queue overflow, IN_MOVE_SELF, IN_IGNORED의 의미 및 rename event pair의 비원자적 큐 삽입을 설명한다. 동일 이벤트는 coalescing될 수 있고, 이벤트는 실제 filesystem 상태의 완전한 journal이 아니다.

| 실제 시나리오 | 관측 |
| --- | --- |
| 감시 중인 a/old → b/new | IN_MOVED_FROM(wd1) / IN_MOVED_TO(wd2), 동일 nonzero cookie |
| b/new → 감시하지 않는 root/out | FROM만 |
| root/out → a/back | TO만 |
| a 디렉터리 자체 rename | wd1에 IN_MOVE_SELF |
| rename된 디렉터리에 파일 생성 | 여전히 wd1에 CREATE 및 CLOSE_WRITE |
| 큐 한도 16384에서 8292개 생성/삭제 (16584 events 요청) | 읽은 16385 events 중 IN_Q_OVERFLOW, wd=-1 |

실제 overflow를 재현했다. 기존 directory watch가 이름이 바뀐 뒤에도 inode를 따라가는 관측은 경로 기반 index map이 stale할 수 있음을 보여준다. cookie는 제한된 연결 보조이며 영구 파일 ID로 저장하지 않는다. overflow 이후 어떤 파일에 이벤트가 빠졌는지 이벤트 자체로 복원할 수 없다.

## 재현 코드

```python
import os,ctypes,struct,tempfile,pathlib
libc=ctypes.CDLL(None,use_errno=True)
libc.inotify_init1.argtypes=[ctypes.c_int]
libc.inotify_add_watch.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_uint32]
CREATE=0x100;DELETE=0x200;FROM=0x40;TO=0x80;SELF=0x800;OVERFLOW=0x4000;CLOSE=8
mask=CREATE|DELETE|FROM|TO|SELF|CLOSE
fd=libc.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC);assert fd>=0
def watch(p,m=mask):
    w=libc.inotify_add_watch(fd,os.fsencode(p),m);assert w>=0;return w
def read():
    a=[]
    while True:
        try:b=os.read(fd,65536)
        except BlockingIOError:return a
        off=0
        while off<len(b):
            wd,m,c,n=struct.unpack_from('iIII',b,off);off+=16
            name=os.fsdecode(b[off:off+n].split(b'\0',1)[0]);off+=n
            a.append((wd,m,c,name))
try:
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d);a=p/'a';b=p/'b';a.mkdir();b.mkdir()
        wa,wb=watch(a),watch(b)
        f=a/'old';f.write_text('x');read();f.rename(b/'new');events=read()
        x=[e for e in events if e[1]&FROM];y=[e for e in events if e[1]&TO]
        assert len(x)==len(y)==1 and x[0][2]==y[0][2]!=0 and x[0][0]==wa and y[0][0]==wb
        (b/'new').rename(p/'out');events=read()
        assert any(e[1]&FROM for e in events) and not any(e[1]&TO for e in events)
        (p/'out').rename(a/'back');events=read()
        assert any(e[1]&TO for e in events) and not any(e[1]&FROM for e in events)
        a.rename(p/'moved');events=read();assert any(e[0]==wa and e[1]&SELF for e in events)
        (p/'moved'/'later').write_text('y');events=read()
        assert any(e[0]==wa and e[3]=='later' and e[1]&CREATE for e in events)
        q=p/'burst';q.mkdir();watch(q,CREATE|DELETE)
        limit=int(pathlib.Path('/proc/sys/fs/inotify/max_queued_events').read_text())
        # Only a bounded fixture; do not change host kernel settings.
        if limit<=100000:
            for i in range(limit//2+100):
                f=q/str(i);f.touch();f.unlink()
            events=read();lost=[e for e in events if e[1]&OVERFLOW]
            print('overflow',limit,len(events),lost)
            assert lost and lost[0][0]==-1
        else:print('overflow skipped')
finally:os.close(fd)
```

## 생산 설계

- 사용자 승인 scope 내 directory에만 watch를 설치한다. recursive watch가 자동으로 제공되지 않는다. 초기 scan과 watch 설정 사이 경합을 buffered event 및 재대조로 처리한다. 새 하위 폴더 생성/이동 시 scope 재검증.
- watch key는 fd-instance generation + descriptor. 이동·IN_IGNORED·unmount·권한 철회 시 경로 및 identity 재검증. rename pair가 한 번의 read에 함께 도착한다고 가정하지 않는다.
- matching cookie가 없다면 짧고 제한된 pending map에 보관하다가 source/dest 각각 reconcile. 새 scope로 이동한 파일을 옛 scope의 권한으로 검색하거나 활성화하지 않는다.
- overflow는 그 inotify instance에 속한 모든 관련 scope의 신뢰를 낮춘다. incremental event만으로 ready를 복구하지 않는다. bounded rescan/reconcile 후 새 generation으로 publish; scan 중 추가 overflow면 다시 dirty. 사용자 파일 삭제 금지.
- 검색 결과는 SQLite revision과 별개로 실제 파일 존재·권한·identity 재확인. Linux mount 종류 및 네트워크 파일 시스템은 별도 지원 여부를 검토한다.
- WATCH-01: 위 6개 실제 사례, fd close/reopen 및 stale event. WATCH-02: scan 중 rename/permission change/overflow, 재대조 중 추가 이벤트. WATCH-03: persistent FTS5 metadata와 원자적 index update, rebuild/crash/ENOSPC, 검색 UI cancellation. WATCH-04: 실제 watch/queue limits, CPU/PSS, network mounts, symlink 및 범위 밖 이동.

실제 커널 이벤트를 확인했으나 마시멜로 검색 provider에 통합하지 않았고, 실제 사용자 폴더를 감시하지 않았다.
