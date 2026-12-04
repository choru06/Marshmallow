# 공개 기술 연구 01 — Mallow Search·파일·3D 에셋 인덱스

2026-12-04 · R-SRCH-02 / SRCH-01, KIT-01 · [상위 전략](../OS-TECHNOLOGY-STRATEGY.ko.md)
범위: 공개 API/소스 비교 및 실제 SQLite 합성 데이터 실험. REA·폐쇄 바이너리 없음. 구현 변경 없음.

## 1. 먼저 현재 구현을 재사용한다

[LauncherLogic.js @4c5c224](https://github.com/choru06/Marshmallow/blob/4c5c224cfbe725c6f09cb2514af867ab9d40baf3/companion-shell/LauncherLogic.js)에는 이미 NFKC/소문자 정규화, 앱 목록 변경 시 한 번 구축하는 검색 인덱스, 초성 검색, 두벌식 IME가 켜진 영문 검색 복구가 있다. 통합 검색을 위해 이 기능을 없애거나 새 SQL 엔진으로 교체할 이유가 없다. #16 MallowKit의 파일·메모 앱 계획과 연결하되 사용자 데이터의 저장 주체는 해당 앱에 둔다.

| 공개 근거 | 실제 확인한 기능 | 채택 방향 |
| --- | --- | --- |
| [Haiku BQuery](https://api.haiku.nz/system-overview/storage/query.html) | 인덱스 속성 조건 검색, live query 변화 통지, 초기 결과와 이벤트 동기화 필요 | 태그·프로젝트 기반 동적 컬렉션, snapshot/delta 계약 |
| [KRunner plugin](https://develop.kde.org/docs/plasma/krunner/) | 검색 match와 사용자가 선택한 결과의 실행을 분리, DBus 확장 가능 | 플러그인별 read/act 분리 |
| [Baloo Query](https://api.kde.org/baloo-query-members.html), [IndexerConfig](https://api.kde.org/baloo-indexerconfig.html) | 검색·폴더 범위/검색 허용 여부 | Plasma에서는 기존 opt-in 인덱스 우선, 사용자 설정 존중 |
| [SQLite FTS5](https://www.sqlite.org/fts5.html) | unicode61 단어 검색, trigram 부분 문자열 검색, external-content 동기화 책임 | 독립 세션/앱 메타데이터 인덱스 후보 |
| [freedesktop Thumbnail Standard](https://specifications.freedesktop.org/thumbnail/latest-single/) | XDG cache, canonical URI 기반 이름, 원본 mtime/URI 검사와 실패 캐시 | 기존 썸네일 상호운용 및 변경 감지 |
| [FileChooser Portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html) | 사용자 선택 파일에 한정한 sandbox 파일 접근 | 독립 파일/AI provider scope 제한 |

## 2. 실제 실험: 한국어 FTS5의 공백과 짧은 질의 한계

환경: Linux Python sqlite3, SQLite **3.46.1**, 메모리 DB, 실제 사용자 파일·검색 이력 미사용. 아래 8개 제목의 정규화된 문자열만 저장하고 두 tokenizer로 동일 질의를 실행했다. 성능 벤치마크가 아니라 검색 의미 확인이다.

| ID | 합성 제목 |
| ---: | --- |
| 1 | 블렌더 프로젝트 |
| 2 | 블렌더프로젝트 |
| 3 | 렌더링 결과 |
| 4 | 프로젝트 파일 |
| 5 | Blender Project |
| 6 | Ｂｌｅｎｄｅｒ 프로젝트 |
| 7 | 블렌더 텍스처 |
| 8 | 블렌더 OR 렌더링 |

| FTS5 MATCH 입력 | unicode61 결과 ID | trigram 결과 ID |
| --- | --- | --- |
| "블렌더" | 1,7,8 | 1,2,7,8 |
| "렌더" | 없음 | 없음 |
| "프로젝트" | 1,4,6 | 1,2,4,6 |
| "blender" | 5,6 | 5,6 |
| "블렌더 OR 렌더링" | 8 | 8 |
| "블렌"* | 1,2,7,8 | 없음 |
| "블"* | 1,2,7,8 | 없음 |

실행한 재현 코드:

```python
import sqlite3, unicodedata
db = sqlite3.connect(":memory:")
print(sqlite3.sqlite_version)
rows = [(1,"블렌더 프로젝트"),(2,"블렌더프로젝트"),(3,"렌더링 결과"),
        (4,"프로젝트 파일"),(5,"Blender Project"),(6,"Ｂｌｅｎｄｅｒ 프로젝트"),
        (7,"블렌더 텍스처"),(8,"블렌더 OR 렌더링")]
for tok in ["unicode61","trigram"]:
    db.execute(f'create virtual table {tok} using fts5(title,tokenize="{tok}")')
    db.executemany(f"insert into {tok}(rowid,title) values (?,?)",
        [(i,unicodedata.normalize("NFKC",s).casefold()) for i,s in rows])
    for q in ['"블렌더"','"렌더"','"프로젝트"','"blender"',
              '"블렌더 OR 렌더링"','"블렌"*','"블"*']:
        print(tok,q,[x[0] for x in db.execute(
            f"select rowid from {tok} where {tok} match ? order by rowid",(q,))])
```

**결론:** trigram은 3문자 이상의 공백 없는 한국어 부분 검색에 유용하지만 2문자 이하 MATCH는 보완 경로가 필수다. unicode61은 단어와 prefix에 유리하나 연결된 단어 내부를 찾지 못한다. 영문 전각은 양쪽 정규화로 맞는다. FTS MATCH는 자체 질의 언어이므로 SQL bind parameter만으로 OR/NEAR 등 해석을 막을 수 없다. 리터럴 질의 생성기로 각 토큰의 내부 큰따옴표를 이스케이프하고 명시적 prefix만 허용한다. raw 사용자 문장을 FTS 구문으로 직접 넘기지 않는다. JS의 locale lower와 Python casefold는 동일하다고 가정하지 말고 공통 normalization fixtures를 둔다. 검색 키 정규화로 원래 경로·desktop ID를 덮어쓰지 않는다.

## 3. 제안: 단계별 SearchProvider

```text
search(query, scope, generation, limit) -> results/delta or unavailable
activate(resultId, generation, userAction) -> typed outcome
cancel(generation)
```

- Apps/Settings: 현재 LauncherLogic 기반, 초성·두벌식 지원 유지. 결과의 exact ID를 사용; 검색 과정에서는 설정 변경·앱 실행 없음.
- Files: Plasma에서는 Baloo의 기존 검색 범위와 사용자 설정을 우선한다. 독립 세션은 사용자 선택 폴더 안의 메타데이터만 opt-in 색인. 1–2문자 질의는 범위 제한된 이름 prefix/substr/초성 후보, 3문자 이상은 trigram/단어 후보를 결합. 전체 홈 재귀 검색과 개인 문서 전문 색인은 기본 금지.
- Notes/Calendar: 앱이 노출하는 허용 엔티티만 검색한다. AI에게 일반 사용자의 검색 scope를 자동 공유하지 않는다. 검색 결과의 title/snippet은 명령이 아니다.
- 결과는 provider별 제한(초기 제안 20), 전체 50, deadline, query generation으로 오래된 응답 무시. 이름 정확 일치 > prefix > 태그 > 부분 문자열 > 본문 순서의 설명 가능한 점수부터 시작; 결과를 클릭한 뒤에도 존재/권한 재검증. 개인정보 검색 이력은 기본 저장하지 않음.
- Haiku식 live collection은 초기 snapshot 후 revision delta(추가/수정/삭제)와 gap 시 full resync. 저장된 컬렉션은 predicate/폴더 scope만 소유하고 실제 파일 복제 금지. event coalescing과 주기적 제한 reconcile, DB corruption 시 원본 파일 건드리지 않고 재구축.

## 4. Quick Look / 3D 파일 미리보기

표준 thumbnail URI/mtime 검증을 활용하되, 내부 캐시는 nanosecond mtime·크기·파일 identity·renderer version·설정 version도 키에 포함한다. 원본 삭제/교체/권한 철회 시 cache 무효화. MD5 URI 이름은 상호운용 목적이며 무결성/보안 해시가 아니다. 비공개 폴더는 global thumbnail 사용을 선택적으로 제한한다.

MVP는 디렉터리/이미지/PDF의 기존 지원 backend 우선, 3D는 GLB/glTF 등 검증된 parser를 별도 worker로 실행한다. 모델 외부 URI/텍스처 경로의 네트워크 및 폴더 탈출 금지. 파일 크기·텍스처 해상도·vertex/index 수·압축/할당·deadline 상한 설정, 화면이 닫히면 취소. 실행형 Blender 파일의 Python script/자동 실행으로 미리보기 생성하지 않는다. renderer failure는 기본 아이콘, 사용자에게 사유 제공. 정확한 3D 포맷별 library와 라이선스는 별도 PoC에서 결정.

## 5. 구현·검증 티켓

| ID | 작업 | 수용 기준 |
| --- | --- | --- |
| SR-01 | 앱/설정 provider 공통 타입 | 현재 초성, 영문 오타 보정, 한글 IME 회귀 유지 |
| SR-02 | Baloo 선택 adapter | 색인 꺼짐/미설치/폴더 제외/권한 철회 시 숨김 또는 안내, 시스템 설정 강제 변경 없음 |
| SR-03 | SQLite opt-in 메타데이터 | 위 14개 합성 질의, rename/delete/live delta, FTS 동기화, DB 손상 복구 |
| SR-04 | 동적 컬렉션 | 초기 snapshot/이벤트 경합, 삭제/권한 변경 후 오래된 결과 없음 |
| SR-05 | thumbnail/3D worker | 심볼릭 링크·악성 크기·외부 URI·timeout·원본 교체, 취소/캐시 무효화 |
| SR-06 | 측정 | 1k/10k/100k 합성 경로, cold/warm p50/p95, peak RSS, index bytes, 갱신 지연 기록; 목표는 baseline 비교 후 확정 |

본 문서는 SQLite 검색 의미만 직접 실행 검증했다. Baloo/Wayland/실제 파일 및 GPU/3D renderer 미실행. 공개 문헌과 현재 소스는 조사 시점의 참고이며 라이선스별 도입 검토는 후속 구현 PR에서 진행한다.
