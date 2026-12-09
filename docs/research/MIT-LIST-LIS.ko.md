# MIT Vue LIS append 경로 — ListSync

기준 `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. `ListSync.keyedPatch`는 최장 증가 부분수열로 최소 단일 행 move를 결정한다. 기존 binary search가 이미 증가하는 old position에도 반복 Map lookup을 수행한다. [Vue v3.5.26 getSequence](https://github.com/vuejs/core/blob/c68bebfa6da687c2f734dac1aa2c5b51126c3ff0/packages/runtime-core/src/renderer.ts)의 tail append fast path를 이식하고, tail의 old position을 숫자 배열로 보관한다. 신규 row 구분, lower-bound tie, stationary index, dense Fenwick planner, delegate identity 및 ListModel 호출 계약은 보존. Vue 런타임은 추가하지 않으며 실제 배포 JS에 MIT 전문과 출처를 포함한다.

## PR #1652 기존 검증 기록

아래 수치와 raw 표본은 PR에서 전달된 과거 기록이며 이번 통합 환경에서 얻은 수치와 구분한다.

V8 production baseline/candidate 15,000 small + 20 dense exact edit plan 비교, nonstring/identity keys 4개 비교. 신규 RED 1 fail → GREEN 3/3. 기존 ListSync 및 ordered test 본문 15/15, 120956개 단언 통과 (V8 Node API 대역). 대표 8k 인접 교환의 모든 Map.get 호출 103822→16000. 5 paired AB/BA, 1 warmup, Date.now ms, checksums exact.

|작업|반복/표본|baseline p50|candidate p50|
|---|---:|---:|---:|
|8k 인접 교환|65|1004|370|
|8k dense shuffle|22|565|499|
|512 shuffle|500|480|435|
|8k unchanged|100|48|48|

raw: near (1036,370),(933,362),(1004,406),(1015,381),(925,353); dense (578,497),(557,532),(551,474),(565,499),(724,588); small (500,463),(479,444),(469,424),(580,435),(480,413); unchanged (48,48),(50,48),(50,49),(48,49),(47,47). benchmark script advances the same deterministic stream through the 15,020 comparison cases before shuffling. 합성 JS planner 수치이며 실제 Qt ListModel/QML 프레임 측정이 아님. 전체 checkout 및 Qt CI 미실행.

```sh
node --test tests/test_list_lis.js tests/test_list_sync.js tests/test_list_sync_ordered.js
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:companion-shell/ListSync.js | node tests/benchmark_list_lis.js -
```

## wave8-merge 통합 검증 · 2026-12-09

통합 기준 HEAD는 `4d4b578c0edb288b818e547f083b5eb7b2aa47d6`이다. 이 HEAD의 `ListSync.js`는 PR 분기점과 동일했다. LIS 변경과 MIT 고지만 이식했으며 unchanged/ordered 경로, dense Fenwick planner, 연속 삽입·삭제 배치 및 identity 처리를 보존했다. `THIRD_PARTY.md`의 기존 HEAD 내용 전체를 유지한 뒤 Vue 고지를 추가했다. 벤치마크는 기존 파일 인자를 지원하면서 `-`로 기준 소스를 표준입력에서 읽도록 확장해 임시 파일을 쓰지 않는다.

Windows PowerShell, Node v24.11.1에서 실행했다. 구현 전 `node --test tests/test_list_lis.js`는 Map.get 103822회로 성능 회귀 검사 1개가 실패하고 나머지 2개는 통과했다. 이식 후 같은 명령은 3/3 통과했으며, `node --test tests/test_list_lis.js tests/test_list_sync.js tests/test_list_sync_ordered.js`는 18/18 통과했다. 결정적 15020개 입력과 non-string/identity 입력 4개의 편집 계획이 기존 lower-bound 구현과 일치했다. 별도 계측에서 8k 인접 교환의 Map.get은 103822→16000, 편집은 양쪽 모두 move 1개였다. 줄바꿈을 정규화한 배포 소스가 PR 소스와 일치하며 기존 HEAD 출처 문서 전체가 접두부로 보존되는 것도 확인했다.

실행 명령: `git show HEAD:companion-shell/ListSync.js | node tests/benchmark_list_lis.js -`. 기준은 위 HEAD의 원래 구현이며 결과는 stdout에만 출력했다. 각 입력의 편집 계획을 먼저 비교하고, 1회 warmup 후 5회 AB/BA 표본의 checksum을 확인했다. 단위는 반복 묶음당 ms, 측정은 Date.now 기반이다.

|작업|반복/표본|baseline p50|candidate p50|
|---|---:|---:|---:|
|8k 인접 교환|65|396|346|
|8k dense shuffle|22|307|228|
|512 shuffle|500|271|266|
|8k unchanged|100|30|29|

raw: near (335,187),(336,182),(396,413),(848,346),(590,455); dense (546,120),(284,282),(325,297),(307,134),(257,228); small (300,271),(254,232),(260,234),(275,266),(271,275); unchanged (27,26),(32,29),(29,29),(34,30),(30,29). 공유 작업 환경의 시간 편차가 커 일반적인 속도 향상률로 해석하지 않는다. 실제 Qt ListModel/QML·Wayland 검사는 실행하지 않았고, 전체 통합 검사는 main 작업자가 수행한다.

후속 main 전달 결과: 필수 조합 검사(mascot 10개 + LIS 3개)는 13/13 통과했으나, 전체 Node 검사에는 이번 담당 범위와 관련 없는 실패 17개가 있다. 이 결과는 main의 보고이며 이 작업자가 전체 검사를 별도로 재실행하거나 실패 항목을 개별 확인한 것은 아니다. 전체 Node 검사가 통과했다는 주장은 하지 않으며, 범위 밖 실패는 수정하지 않았다.
