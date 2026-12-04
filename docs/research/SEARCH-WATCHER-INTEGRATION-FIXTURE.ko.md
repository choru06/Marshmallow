# 공개 기술 연구 34 — 실제 inotify → SQLite FTS5 통합 복구

2026-12-04 · WATCH-02/03, SR-D03 · [연구 23](FTS-PERSISTENCE-CONSISTENCY.ko.md) · [연구 30](INOTIFY-INDEX-RECONCILIATION.ko.md)
환경: Linux 6.18.64, Python 3.13.5, SQLite 3.46.1. 실제 임시 폴더, inotify, 파일 기반 WAL DB, FTS5 trigram을 한 fixture로 연결. 사용자 폴더/실제 마시멜로 검색 provider는 사용하지 않았다.

## 관측

| 단계 | 실제 index 상태 |
| --- | --- |
| 초기 scan | 블렌더.txt |
| rename + create | incremental 4 events, 모델링.txt / 텍스처.txt |
| delete | incremental 1 event, 텍스처.txt |
| 외부 파일 symlink | index에서 제외 |
| 실제 큐 overflow | 한도 16384, 읽은 이벤트 16385, full reconcile |
| overflow 동안 마지막 create/delete | 최종파일.txt만 남음 |
| FTS MATCH "최종파일" | 최종파일.txt |
| DB close/reopen | 실제 폴더 목록과 일치 |

위 모든 assertion 통과. 이전 독립 실험에서 확인한 overflow와 FTS5를 연결하여 복구 결과까지 관측했다. overflow 시 기존 증분 처리를 버리고 실제 범위를 재대조한다. 본 fixture는 단일 flat scope 및 단일 writer이고 scan 중 외부 동시 변경을 발생시키지 않았다.

## 재현 코드

```python
import os,ctypes,struct,sqlite3,tempfile,pathlib
lib=ctypes.CDLL(None,use_errno=True)
lib.inotify_add_watch.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_uint32]
CREATE=0x100;DELETE=0x200;FROM=0x40;TO=0x80;CLOSE=8;OVERFLOW=0x4000
fd=lib.inotify_init1(os.O_NONBLOCK|os.O_CLOEXEC);assert fd>=0
try:
    with tempfile.TemporaryDirectory() as d:
        p=pathlib.Path(d);scope=p/'scope';scope.mkdir()
        (scope/'블렌더.txt').write_text('x')
        wd=lib.inotify_add_watch(fd,os.fsencode(scope),CREATE|DELETE|FROM|TO|CLOSE);assert wd>=0
        db=sqlite3.connect(p/'search.db');db.execute('pragma journal_mode=wal')
        db.execute('create virtual table idx using fts5(name, tokenize="trigram")')
        def scan():
            return sorted(x.name for x in scope.iterdir() if x.is_file() and not x.is_symlink())
        def reconcile():
            with db:
                db.execute('delete from idx')
                db.executemany('insert into idx(name) values(?)',[(s,) for s in scan()])
        def rows():
            return [x[0] for x in db.execute('select name from idx order by name')]
        def drain():
            a=[]
            while True:
                try:b=os.read(fd,65536)
                except BlockingIOError:return a
                pos=0
                while pos<len(b):
                    w,m,c,n=struct.unpack_from('iIII',b,pos);pos+=16
                    name=os.fsdecode(b[pos:pos+n].split(b'\0',1)[0]);pos+=n
                    a.append((w,m,name))
        def update():
            ev=drain()
            if any(m&OVERFLOW for w,m,n in ev):
                reconcile();return 'reconcile',len(ev)
            with db:
                for w,m,n in ev:
                    if w!=wd or not n:continue
                    db.execute('delete from idx where name=?',(n,))
                    f=scope/n
                    if f.is_file() and not f.is_symlink():
                        db.execute('insert into idx values(?)',(n,))
            return 'incremental',len(ev)
        reconcile();assert rows()==scan();print('initial',rows())
        (scope/'블렌더.txt').rename(scope/'모델링.txt')
        (scope/'텍스처.txt').touch()
        print('rename/create',update(),rows());assert rows()==scan()
        (scope/'모델링.txt').unlink()
        print('delete',update(),rows());assert rows()==scan()
        (p/'external.txt').write_text('private')
        (scope/'외부.txt').symlink_to(p/'external.txt')
        update();assert rows()==scan();print('symlink excluded',rows())
        limit=int(pathlib.Path('/proc/sys/fs/inotify/max_queued_events').read_text())
        assert limit<=100000
        for i in range(limit//3+100):
            f=scope/f'burst{i}';f.touch();f.unlink()
        (scope/'최종파일.txt').touch();(scope/'텍스처.txt').unlink()
        mode,count=update()
        print('overflow',limit,mode,count,rows())
        assert mode=='reconcile' and rows()==scan()
        assert db.execute('select name from idx where idx match ?',('"최종파일"',)).fetchall()==[('최종파일.txt',)]
        db.close();db=sqlite3.connect(p/'search.db')
        assert rows()==scan();print('reopen matches',rows());db.close()
finally:os.close(fd)
```

## 적용 범위와 다음 gate

- [inotify(7)](https://man7.org/linux/man-pages/man7/inotify.7.html), [SQLite FTS5](https://www.sqlite.org/fts5.html), [SQLite WAL](https://www.sqlite.org/wal.html). 이벤트는 변경 힌트일 뿐 전체 원본 상태를 보증하지 않는다. 이름의 현재 존재를 확인한 뒤 색인한다.
- fixture의 path.is_file / is_symlink는 동시에 경로가 교체되는 상황에 대한 보안 경계가 아니다. 생산에서는 scope identity/dirfd 기반 검증과 사용자 권한 확인을 별도로 수행. 파일 본문 읽기 없음.
- 실제 서비스에서는 recursive watch 및 mount, IN_IGNORED, rename cookie, scope 변경, crash/ENOSPC, DB index version과 UI freshness generation을 연결한다. reconcile 동안 기존 결과를 stale로 표시하거나 숨기고 새 scan/이벤트에 따른 원자적 publish 후 ready. scan 중 새 overflow는 다시 dirty 처리한다.
- WATCH-I01: 여러 폴더·rename·symlink·권한 변화 및 scan 중 event 경쟁. WATCH-I02: 10k/100k 실제 합성 파일의 incremental/reconcile 시간과 PSS 측정. WATCH-I03: 사용자 승인 scope 및 실제 search provider 연동. 사용자 파일을 삭제하는 복구 정책 금지.

생산 코드에는 변경을 하지 않았으며 실제 desktop 통합은 미검증이다.
