# MIT Vue LIS append 경로 — ListSync

기준 `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. `ListSync.keyedPatch`는 최장 증가 부분수열로 최소 단일 행 move를 결정한다. 기존 binary search가 이미 증가하는 old position에도 반복 Map lookup을 수행한다. [Vue v3.5.26 getSequence](https://github.com/vuejs/core/blob/c68bebfa6da687c2f734dac1aa2c5b51126c3ff0/packages/runtime-core/src/renderer.ts)의 tail append fast path를 이식하고, tail의 old position을 숫자 배열로 보관한다. 신규 row 구분, lower-bound tie, stationary index, dense Fenwick planner, delegate identity 및 ListModel 호출 계약은 보존. Vue 런타임은 추가하지 않으며 실제 배포 JS에 MIT 전문과 출처를 포함한다.

## 검증

V8 production baseline/candidate 15,000 small + 20 dense exact edit plan 비교, nonstring/identity keys 4개 비교. 신규 RED 1 fail → GREEN 3/3. 기존 ListSync 및 ordered test 본문 15/15, 120956개 단언 통과 (V8 Node API 대역). 대표 8k 인접 교환의 모든 Map.get 호출 103822→16000. 5 paired AB/BA, 1 warmup, Date.now ms, checksums exact.

|작업|반복/표본|baseline p50|candidate p50|
|---|---:|---:|---:|
|8k 인접 교환|65|1004|370|
|8k dense shuffle|22|565|499|
|512 shuffle|500|480|435|
|8k unchanged|100|48|48|

raw: near (1036,370),(933,362),(1004,406),(1015,381),(925,353); dense (578,497),(557,532),(551,474),(565,499),(724,588); small (500,463),(479,444),(469,424),(580,435),(480,413); unchanged (48,48),(50,48),(50,49),(48,49),(47,47). benchmark script advances the same deterministic stream through the 15,020 comparison cases before shuffling. 합성 JS planner 수치이며 실제 Qt ListModel/QML 프레임 측정이 아님. 전체 checkout 및 Qt CI 미실행.

```sh
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:companion-shell/ListSync.js >/tmp/list-old.js
node --test tests/test_list_lis.js tests/test_list_sync.js tests/test_list_sync_ordered.js
node tests/benchmark_list_lis.js /tmp/list-old.js
```
