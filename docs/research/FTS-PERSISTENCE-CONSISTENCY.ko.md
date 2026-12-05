# 공개 기술 연구 23 — 파일 검색 인덱스 일관성·WAL 복구

2026-12-04 · SR-03/SR-04/SR-06 · [검색 규모 연구](SEARCH-SCALE-BENCHMARK.ko.md)
Linux 6.18.64 / Python 3.13.5 / SQLite 3.46.1. 실제 임시 파일 DB, WAL, 두 독립 연결과 별도 child 프로세스를 사용했다. 사용자 파일 및 제품 검색 provider는 사용하지 않았다.

## 공개 명세와 도입 경계

[SQLite FTS5 External Content](https://www.sqlite.org/fts5.html#external_content_tables)는 content table과 FTS index의 일관성 책임이 호출자에게 있음을 명시한다. 기존 행에 trigger를 나중에 추가하면 기존 행이 자동으로 색인되지 않는다. rebuild는 content table에서 인덱스를 다시 만든다. integrity-check에 rank=1을 주면 external content와 비교한다. [SQLite isolation](https://www.sqlite.org/isolation.html)에서 WAL reader는 snapshot isolation을 가진다. 검색 인덱스는 원본 앱의 문서 저장소와 분리한 재생성 가능한 metadata cache로 설계한다.

기존 main LauncherLogic의 한글 초성/두벌식 및 app catalog를 대체하지 않는다. Plasma에서는 Baloo 설정을 우선하며 독립 provider에 한해 SQLite를 검토한다.

## 실제 결과

| 실험 | 실제 관측 |
| --- | --- |
| content 기존 1행, 새 FTS/trigger만 설치 | prefix MATCH 0행, SQLITE_CORRUPT_VTAB |
| rebuild 후 | 기존 ID 1 검색, integrity-check ok |
| reader transaction 중 writer가 이름 변경/commit | reader는 기존 이름 ID 1 유지, 새 이름 0행 |
| reader transaction 종료 | 이전 이름 0행, 새 이름 ID 1 |
| insert 후 rollback | 삽입명 0행 |
| 별도 child가 insert 후 commit 없이 os._exit(73) | exit 73, 삽입명 0행 |
| 기존 행 delete/commit | 검색 0행, integrity-check ok |

즉 파일 목록 UI와 search index가 각각 다른 snapshot을 보여줄 수 있다. 결과 활성화 시 원본의 identity, 현재 존재/권한, query generation을 다시 확인해야 한다. WAL을 쓰는 것 자체가 파일 시스템과 DB를 함께 원자적으로 만드는 것은 아니다. child 종료는 실제 전원 차단 실험이 아니다.

## 재현

```python
import sqlite3,tempfile,pathlib,subprocess,sys
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)/'idx.db'; w=sqlite3.connect(p)
    w.execute('pragma journal_mode=wal')
    w.executescript("""
    create table files(id integer primary key,title text);
    insert into files values(1,'블렌더프로젝트');
    create virtual table idx using fts5(title,content='files',content_rowid='id',prefix='2 3');
    create trigger ai after insert on files begin
      insert into idx(rowid,title) values(new.id,new.title); end;
    create trigger ad after delete on files begin
      insert into idx(idx,rowid,title) values('delete',old.id,old.title); end;
    create trigger au after update on files begin
      insert into idx(idx,rowid,title) values('delete',old.id,old.title);
      insert into idx(rowid,title) values(new.id,new.title); end;
    """);w.commit()
    def hits(c,q):return c.execute('select rowid from idx where idx match ? order by rowid',(q,)).fetchall()
    def integrity():
        try:w.execute("insert into idx(idx,rank) values('integrity-check',1)");return 'ok'
        except sqlite3.DatabaseError as e:return e.sqlite_errorname
    print(hits(w,'"블렌"*'),integrity())
    w.execute("insert into idx(idx) values('rebuild')");w.commit()
    print(hits(w,'"블렌"*'),integrity());w.commit()
    r=sqlite3.connect(p);r.execute('begin');print(hits(r,'"블렌"*'))
    w.execute("update files set title='렌더링' where id=1");w.commit()
    print(hits(r,'"블렌"*'),hits(r,'"렌더링"'));r.commit()
    print(hits(r,'"블렌"*'),hits(r,'"렌더링"'))
    w.execute("insert into files values(2,'텍스처')");w.rollback();print(hits(w,'"텍스처"'))
    code="import sqlite3,sys,os;c=sqlite3.connect(sys.argv[1]);c.execute(\"insert into files values(3,'중단')\");os._exit(73)"
    proc=subprocess.run([sys.executable,'-c',code,str(p)])
    print(proc.returncode,hits(w,'"중단"'))
    w.execute('delete from files where id=1');w.commit()
    print(hits(w,'"렌더링"'),integrity());w.commit();r.close();w.close()
```

## 생산 계약

- 초기 migration에서 content/trigger/index version을 한 transaction으로 정의하고 기존 데이터 rebuild 후 검증. schema 중간 상태를 ready로 공개하지 않는다. writer는 단일 service로 시작하고 검색 reader의 transaction은 짧게 유지한다. 긴 reader에 의한 WAL checkpoint 지연과 disk growth를 계측한다.
- filesystem watcher는 변화 힌트다. overflow/누락/mount 변경에는 scope별 reconcile; 파일명 변경·삭제·권한 철회는 검색 결과에 반영하고 activation 직전 재검증. scope 변경 시 기존 index 결과를 즉시 비공개 처리한다.
- integrity 불일치면 index를 degraded로 표시. 원본 파일/앱 DB에 destructive repair 금지. metadata 재생성 및 정상본 교체, 취소, ENOSPC, DB lock, 새 schema 처리, FTS5 미지원 fallback을 테스트한다.
- SR-D01: external content migration 및 7개 관측 회귀. SR-D02: writer+reader burst, WAL 성장, checkpoint와 busy timeout. SR-D03: watcher overflow, 삭제/권한 철회, 재시작/재색인, 실제 disk cold/warm latency. SR-D04: 한글 ranking/초성 provider 통합 및 UI cancellation.

실제 SQLite 동작은 검증했으나 현재 마시멜로의 구현 결함으로 단정하지 않는다. 실제 filesystem watcher와 GUI는 미실행.
