# 공개 기술 연구 28 — 실제 NotesStore 저장·동시 편집·복구 검증

2026-12-04 · FILE-T04 / KIT-01 · [파일 저장 연구](FILE-TRANSACTIONS-AND-DATA.ko.md)
환경: Linux 6.18.64, Python 3.13.5, SQLite 3.46.1. #16 고정 head [cc714d4](https://github.com/choru06/Marshmallow/tree/cc714d48fba7597ed64ef7d90277acd60367c8e6)의 [apps/native/notes_store.py](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/apps/native/notes_store.py)를 connector에서 조회하고 임시 파일로 옮겼다. git hash-object 결과 72aab0f573cf73f30637709ca73359c791efdb48, 7642 bytes로 Git tree와 일치. 실제 원본 모듈을 실행했다. 사용자 메모/실제 GUI/네트워크는 사용하지 않았다.

## 실제 18/18 검증

| 시험 | 관측 |
| --- | --- |
| 신규 메모 | revision 1 |
| 목록 | body 필드 미포함 |
| 저장 mode | 0600 |
| 두 번째 연결의 저장 | revision 2 |
| 기존 revision으로 저장 | stale-revision |
| 충돌 후 원본 재조회 | winner의 내용 보존 |
| 휴지통 이동 | revision 3, 일반 목록 제외 |
| 휴지통 메모 저장 | stale-revision |
| 이전 revision 복원 | stale-revision |
| 정상 복원 | revision 4 |
| 별도 writer가 BEGIN IMMEDIATE 보유 | sqlite3.OperationalError SQLITE_BUSY |
| lock 해제 후 재시도 | revision 5 |
| lone surrogate 제목 | invalid-content |
| bool revision | invalid-revision |
| 닫고 다시 열기 | 정상 최신 내용 보존 |
| 예상하지 못한 table 추가 | unsupported-schema |
| symlink 저장 경로 | unsafe-storage |
| symlink 실제 대상 | 변경 없음 |

SQLITE_BUSY 발생까지 해당 실행에서 약 201.43 ms. 소스의 timeout=0.2s와 일치하는 관측이며 SLA나 반복 측정은 아니다. lock은 실제 두 연결에서 유지했다. 동일 UID 격리, 물리 장애·전원 차단, 교차 장치 파일 시스템, 악의적인 concurrent path 교체를 검증한 것은 아니다.

## 재현 코드 (고정 #16 checkout root)

```python
import tempfile,pathlib,sqlite3,time
from apps.native.notes_store import NotesStore,NotesError
n=0
def check(label,condition):
    global n
    assert condition,label
    n+=1;print(label,'PASS')
def denied(label,code,fn):
    try:fn()
    except NotesError as e:check(label,e.code==code);return
    raise AssertionError(label)
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)/'notes.db';a=NotesStore(p);b=NotesStore(p)
    x=a.save('',0,'한글 제목','secret');i=x['id'];check('create',x['revision']==1)
    check('list redacted','body' not in b.list()[0])
    check('mode',p.stat().st_mode&0o777==0o600)
    y=b.save(i,1,'새 제목','winner');check('second writer',y['revision']==2)
    denied('stale save','stale-revision',lambda:a.save(i,1,'old','loser'))
    check('winner intact',a.get(i)['body']=='winner')
    z=a.set_trashed(i,2,True)
    check('trash',z['revision']==3 and not b.list() and b.list(trashed=True)[0]['id']==i)
    denied('save trashed','stale-revision',lambda:b.save(i,3,'bad','bad'))
    denied('stale restore','stale-revision',lambda:b.set_trashed(i,2,False))
    z=b.set_trashed(i,3,False);check('restore',z['revision']==4 and a.list()[0]['id']==i)
    a.db.execute('BEGIN IMMEDIATE');t=time.monotonic()
    try:b.save(i,4,'locked','locked');raise AssertionError('expected busy')
    except sqlite3.OperationalError as e:
        check('busy',e.sqlite_errorname=='SQLITE_BUSY')
        print('busy_ms',round((time.monotonic()-t)*1000,2))
    a.db.execute('ROLLBACK');check('retry',b.save(i,4,'after','safe')['revision']==5)
    denied('surrogate','invalid-content',lambda:a.save(i,5,'\ud800','x'))
    denied('bool revision','invalid-revision',lambda:a.save(i,True,'x','x'))
    a.close();b.close();c=NotesStore(p);check('reopen',c.get(i)['body']=='safe');c.close()
    raw=sqlite3.connect(p);raw.execute('create table foreign_table(x)');raw.commit();raw.close()
    denied('foreign schema','unsupported-schema',lambda:NotesStore(p))
with tempfile.TemporaryDirectory() as d:
    p=pathlib.Path(d)/'notes.db';q=pathlib.Path(d)/'real'
    q.write_text('unchanged');q.chmod(0o600);p.symlink_to(q)
    denied('symlink','unsafe-storage',lambda:NotesStore(p))
    check('target intact',q.read_text()=='unchanged')
print('TOTAL',n,sqlite3.sqlite_version)
```

## 추가 설계

[SQLite transaction](https://www.sqlite.org/lang_transaction.html), [busy timeout](https://www.sqlite.org/c3ref/busy_timeout.html), [backup](https://www.sqlite.org/backup.html)의 의미를 구분한다. SQLITE_BUSY는 stale-revision과 다르다. 전자는 일시적으로 잠긴 저장소, 후자는 사용자가 수정한 최신 revision과 불일치. 자동 덮어쓰기하지 않고 사용자 초안을 보존하고 최신 snapshot을 읽은 후 충돌 선택지를 제공한다. 재시도 시 기존 기대 revision을 유지하고 실패를 완료로 표시하지 않는다. 실제 notes_host.py UI의 오류 및 draft 보존 동작은 후속 실행이 필요하다. list가 body를 생략하는 것은 AI에 대한 파일 권한 격리를 증명하지 않는다. 실제 제품의 메모 AI 미노출 계약을 유지한다.

NOTE-01: 위 실제 18개 시험을 기존 test_notes.py와 중복 여부 확인 후 회귀로 편입.
NOTE-02: DB busy, disk full, I/O 오류, schema reject 시 notes_host/QML의 미저장 초안·복구 UI 실행 검증.
NOTE-03: SQLite backup API, schema migration·복원 및 원본 보존 시험. 현재 journal mode 변경을 강제하지 않음.
NOTE-04: private_path는 동일 UID sandbox가 아님. 안전한 파일 identity 및 권한 테스트를 별도로 진행.

이번에는 원본 NotesStore의 offline 동작을 검증했다. 생산 코드 및 다른 PR을 수정하지 않았다.
