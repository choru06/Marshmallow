# 창 검색 쿼리 계획 재사용 및 로딩 계측

기준 main: `c3181f59b5610884e5301485bf55f58224fda83a`. LauncherLogic.windowMatches는 입력 한 번에 모든 창을 조회하며, 기존에는 각 창마다 동일한 검색어의 Unicode 정규화, 초성/키보드 변환 및 단어 분할을 반복한다. 후보는 검색 호출 단위의 지연 쿼리 계획으로 이를 공유하고, 일치 행의 정규화된 제목/검색 필드를 순위 계산에도 재사용한다. 창 ID 중복 정책과 반환 객체 동일성, 순위, 초성/오타 복구, 빈 검색 결과는 유지한다. 영구 캐시나 UI 변경 없음.

실행한 격리 V8 비교 (실제 main과 후보 JS 전문, 1000개 합성 행, 22개 쿼리, 개별 행 22000건 및 순서/객체 동일성 비교). 동일 프로세스에서 3회 준비 후 101회 교차 측정, 5개 쿼리/샘플, Date.now 밀리초 해상도. 원격 CI/Qt 및 물리 Wayland 미실행. 이 수치는 워밍된 JS 검색 CPU 구간이며 콜드 스타트나 화면 준비 지연이 아니다.

```json
{
  "cases": 22000,
  "rows": 1000,
  "queries": 5,
  "samples": 101,
  "clock": "Date.now milliseconds, V8 isolated",
  "before": {
    "p50": 42,
    "p95": 49,
    "p99": 54,
    "min": 32,
    "max": 56
  },
  "after": {
    "p50": 22,
    "p95": 27,
    "p99": 29,
    "min": 17,
    "max": 31
  }
}
```

재현 (Node 고해상도 시계 및 원시 샘플 포함):

```sh
git show c3181f59b5610884e5301485bf55f58224fda83a:companion-shell/LauncherLogic.js > /tmp/mm-baseline-launcher.js
node --test tests/test_launcher_logic.js tests/test_window_query_plan.js
node tests/benchmark_window_query_plan.js /tmp/mm-baseline-launcher.js
```

전체 로딩 100배는 검증되지 않았다. 독립 Wayland에서 compositor ready → shell first interactive frame, 기본 앱 실행 → 입력 가능 및 데이터/이미지 준비, 페이지 요청 → Loader 및 첫 프레임/입력, 검색 → 최종 모델, 서비스 요청 → 실제 준비를 각각 같은 조건의 cold/warm으로 측정해야 한다. 기존 shell_smoke의 IPC 관측은 첫 실제 present가 아니며 20ms 폴링 오차를 포함한다. GPU/디스크/메모리 및 기존 기능 회귀도 별도 측정한다. 기존 #517, #635, #753, #831의 캐시·목록·혼합 초성 작업과 동일 구현은 아니나 LauncherLogic 공유 파일 병합 검토 필요.

## 추가 격리 비교

동일한 5개 검색어 및 101회 교차 반복, 합성 창 20개(20번 검색 세트/샘플): p50/p95/p99 19/23/26→10/15/17ms. 100개(5번 검색 세트/샘플): 24/33/38→12/17/19ms. V8 밀리초 시계, 서로 다른 배치 크기 간 직접 비교 금지. 신규 테스트 3개는 V8에서 node:test/assert의 최소 대역으로 실행해 원본 2통과/1실패(계획 함수 부재), 후보 3통과. 실제 Node 러너와 Qt CI 미실행.

main 갱신 `892e4ed962b5922ae6c96242820e1a71bf5a1b0f`의 변경 8커밋은 컴포지터 영역으로 검색/측정 대상 4개 기존 파일의 blob이 불변이다. 따라서 실험 기준 소스는 동일하다.

## 계측기 보강

동일 harness의 공통 4개 화면을 양쪽의 `pageLoadState`로 비교한다(기본). 구 버전 호환용 `--endpoint pageState`를 명시할 수 있으나 두 기준을 섞지 않는다. 100회 미만의 p99는 null(속도비도 null), 100회 이상은 nearest-rank 및 원시 표본 수와 함께 보고한다. 표본 100개도 충분한 신뢰구간을 보장하지 않는다. `--runs 100 --repeats 10`은 각 리비전 100회 독립 프로세스와 화면별 반복 1000회로, OS 페이지 캐시를 초기화하지 않아 진짜 cold boot 측정은 아니다.

```sh
python3 -B tests/test_shell_latency.py
python3 -B tests/benchmark_shell_latency.py --baseline ../mm-baseline --candidate . --runs 100 --repeats 10 --poll-ms 10 --endpoint pageLoadState
```

`pageLoadState`도 Loader 준비일 뿐 물리 화면의 입력 가능·첫 present는 아니며, 10ms 폴링과 IPC 실행을 포함한다. `startupIpc` 역시 실제 바탕 화면 준비가 아니다. 100배 목표의 검증에 그대로 사용할 수 없다.

## 통합 검증
Marshmallow WSL의 합성 창 1,000개에서 검색 6회 묶음을 101회 교차 측정했습니다. 중앙값은 23.927ms에서 11.872ms, p99는 27.755ms에서 15.307ms로 줄었습니다. 양쪽 결과의 순서와 원본 행 참조는 일치했습니다. 독립 Wayland 화면 준비 시간은 측정하지 않았습니다.
