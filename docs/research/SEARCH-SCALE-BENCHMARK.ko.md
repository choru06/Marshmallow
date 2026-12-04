# 공개 기술 연구 16 — 한국어 파일 검색 규모 및 FTS5 인덱스 비용

2026-12-04 · SR-03/SR-06 · [검색 연구](SEARCH-ASSET-INDEX.ko.md)
환경: Linux 6.18.64 x86_64, Python 3.13.5, SQLite 3.46.1, in-memory DB, 단일 연결·단일 프로세스. 합성 이름만 사용. 사용자 파일, 실제 GUI 및 디스크 I/O는 측정하지 않았다. 장치 간 비교나 제품의 성능 SLA가 아니다.

## 1. 방법

SQLite [FTS5](https://www.sqlite.org/fts5.html)의 unicode61, trigram 및 prefix index 기능을 비교한다. 기존 LauncherLogic의 한글 초성/두벌식 복구를 교체하지 않고 독립 파일 provider 후보만 측정한다.

1천/1만/10만 행을 생성한다. 5개 반복 제목(블렌더프로젝트, 렌더링 결과, 텍스처 파일, 모델링 작업, Blender Project)에 6자리 ID를 붙였다. 동일 제목 및 제한 20개 결과의 합성 corpus로 실제 파일명 분포와 다르다. files 테이블 생성 후 unicode61 및 trigram index 구축 시간을 측정했다. 각 질의 warm-up 1회 후 31회 실행하고 median과 nearest-rank p95를 계산했다. 저장 공간은 전체 DB page_count×page_size이며 RSS/실제 디스크 크기가 아니다.

## 2. 실제 관측 결과

| 행 수 | unicode61 구축 ms | trigram 구축 ms | DB 페이지 bytes |
| ---: | ---: | ---: | ---: |
| 1,000 | 2.11 | 2.53 | 188,416 |
| 10,000 | 15.65 | 18.89 | 1,339,392 |
| 100,000 | 195.61 | 200.09 | 18,518,016 |

각 칸: median / p95 (ms).

| 행 수 | unicode61 "블렌"* | trigram "프로젝트" | instr "렌더" LIMIT 20 | instr "없는검색어" LIMIT 20 |
| ---: | --- | --- | --- | --- |
| 1,000 | 0.014 / 0.023 | 0.008 / 0.009 | 0.008 / 0.008 | 0.053 / 0.069 |
| 10,000 | 0.068 / 0.137 | 0.008 / 0.013 | 0.008 / 0.014 | 0.534 / 0.686 |
| 100,000 | 0.453 / 0.614 | 0.020 / 0.029 | 0.008 / 0.008 | 5.335 / 5.944 |

앞의 세 질의는 모두 20개 결과, 없는검색어는 0개. 짧은 검색의 scan이 빠르게 보이는 것은 합성 corpus에서 초반에 충분한 일치 항목을 찾기 때문이다. 희소/미일치 질의는 전체 scan 비용을 보인다. 실제 GUI에서 debounce/cancel/deadline 및 범위 제한이 여전히 필요하다. 결과의 품질/랭킹, IME, async I/O는 측정하지 않았다.

## 3. 추가 실험: prefix='2 3' 인덱스

별도의 100k memory DB에서 같은 데이터로 unicode61 기본 및 prefix='2 3'을 순서대로 구축했다. warm-up 1회, 101회 동일 2문자 접두어 검색. 공간은 각 테이블 추가 전후 DB 페이지 차이로 측정했다.

| 모델 | 구축 ms | 추가 DB 페이지 bytes | median ms | p95 ms |
| --- | ---: | ---: | ---: | ---: |
| unicode61 기본 | 217.09 | 5,738,496 | 0.471 | 0.615 |
| prefix 2/3 | 238.79 | 7,114,752 | 0.012 | 0.021 |

이 run에서 2문자 prefix 질의의 median은 약 39배 빨랐고, index 구축 페이지 증가는 약 24%였다. 단일 합성 workload의 수치이고 실제 파일·디스크·검색 전체 속도를 보장하지 않는다. 짧은 접두어와 짧은 부분 문자열은 다른 검색이다. FTS5 trigram MATCH는 여전히 3자 미만 질의를 처리하지 못한다. prefix 인덱스는 해당 token 길이에만 유리하며 숫자·영문 토큰도 함께 저장되므로 실제 corpus 기준 재평가가 필요하다.

## 4. 재현 코드

```python
import sqlite3,time,statistics,math
def corpus(n):
    db=sqlite3.connect(":memory:")
    db.execute("create table files(id integer primary key,title text)")
    names=["블렌더프로젝트","렌더링 결과","텍스처 파일","모델링 작업","Blender Project"]
    db.executemany("insert into files values(?,?)",((i,f"{names[i%5]} {i:06d}") for i in range(n)))
    return db
def index(db,name,spec):
    before=db.execute("pragma page_count").fetchone()[0]
    t=time.perf_counter()
    db.execute(f"create virtual table {name} using fts5(title,{spec})")
    db.execute(f"insert into {name}(rowid,title) select id,title from files")
    elapsed=(time.perf_counter()-t)*1000
    after=db.execute("pragma page_count").fetchone()[0]
    return elapsed,(after-before)*db.execute("pragma page_size").fetchone()[0]
def measure(db,sql,q,repeats):
    count=len(db.execute(sql,(q,)).fetchall())
    samples=[]
    for _ in range(repeats):
        t=time.perf_counter_ns()
        db.execute(sql,(q,)).fetchall()
        samples.append((time.perf_counter_ns()-t)/1e6)
    return count,statistics.median(samples),sorted(samples)[math.ceil(.95*repeats)-1]
for n in (1000,10000,100000):
    db=corpus(n)
    print(n,index(db,"words","tokenize='unicode61'"),index(db,"tri","tokenize='trigram'"))
    print("total",db.execute("pragma page_count").fetchone()[0]*db.execute("pragma page_size").fetchone()[0])
    for sql,q in [
      ("select rowid from words where words match ? limit 20",'"블렌"*'),
      ("select rowid from tri where tri match ? limit 20",'"프로젝트"'),
      ("select id from files where instr(title,?)>0 limit 20","렌더"),
      ("select id from files where instr(title,?)>0 limit 20","없는검색어")]:
        print(measure(db,sql,q,31))
    db.close()
db=corpus(100000)
for name,spec in [("plain","tokenize='unicode61'"),("prefix","tokenize='unicode61',prefix='2 3'")]:
    print(name,index(db,name,spec))
    print(measure(db,f"select rowid from {name} where {name} match ? limit 20",'"블렌"*',101))
db.close()
```

## 5. 적용 및 다음 증거

- prefix 2/3은 파일명/앱 metadata에서 우선 PoC로 비교하고, 사용자 범위 내 짧은 부분 문자열에는 제한된 별도 후보 방식 사용. 초성·두벌식의 기존 순수 JS 검색 경로 유지.
- 외부 content FTS 테이블을 실제 도입할 경우 insert/update/delete, rename, trash, crash 후 rebuild의 동기화 계약과 migration을 검증한다. 검색 index는 원본 파일과 별개이며 재생성 가능해야 한다.
- 다음 benchmark: 현실적 synthetic corpus의 희소·빈번·미일치·혼합 한영·NFD/NFKC·초성·emoji, 100k/1M, persistent DB cold/warm, concurrent update, cancellation, ranked top-k, index bytes 및 peak RSS. 사용자 실제 파일은 별도 명시적 opt-in 없이는 사용하지 않는다.
- 검색 결과의 빠르기보다 읽기 scope, stale generation, UI 입력 응답성과 activation 대상 확인을 함께 gate로 둔다.

이번 연구는 실제 SQLite를 사용한 제한된 메모리 benchmark다. 기존 마시멜로 런타임 및 실제 검색 provider의 통합·사용성·디스크 성능은 미실행이다.
