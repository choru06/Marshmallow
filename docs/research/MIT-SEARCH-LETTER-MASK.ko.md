# MIT Fuzzysort 문자 비트마스크 — 검색 가속
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. [Fuzzysort v4.0.2 lowerInfoRemapped 및 query/target mask](https://github.com/farzher/fuzzysort/blob/ac4d42ec894a2125d78802ec9b5e74e43518d0fc/fuzzysort.js), [MIT 원문](https://github.com/farzher/fuzzysort/blob/ac4d42ec894a2125d78802ec9b5e74e43518d0fc/LICENSE) 직접 확인. 전체 퍼지 점수/ASCII remap/전역 캐시 대신 lowercase ASCII 26비트만 적용. 기존 NFKC/locale lower, 초성·두벌식·오타·키워드 tier 및 결과 순서 유지. 문자 존재는 필요조건일 뿐 부분 문자열 검사는 유지. 앱 목록 256 미만, 작업 인덱스 64 미만에는 마스크 생성하지 않음. 작업 인덱스는 기존 snapshot 수명 안에서만 lazy 계산.

## A/B (격리 V8)
5 paired AB/BA, Date.now ms, 결과 수 동일. 23 query/round; apps 30 rounds, tasks 300 rounds. 합성 앱 목록, tasks 실제 상한 100/160 UTF-16 이내.
| 경로 | 기존 중앙값 | 후보 중앙값 | 비고 |
|---|---:|---:|---|
| 128 apps | 53 | 50 | 마스크 미생성 |
| 256 apps | 76 | 74 | 미세 개선 |
| 1024 apps | 300 | 279 | 약 7% 감소; build 12→15ms |
| 100 tasks | 151 | 131 | 약 13% 감소 |
Raw query pairs: 128 (63,55),(45,47),(54,50),(53,53),(47,46); 256 (85,76),(86,78),(72,74),(76,69),(76,68); 1024 (300,279),(315,280),(291,278),(298,331),(306,266); tasks (169,123),(151,120),(142,131),(140,140),(157,133). 1024 catalogue에서 한 쌍 악화, 작은 목록 개선은 측정 변동 가능. 실제 앱/Qt QV4/IME 프레임 성능 미측정. 비용: 1 mask/record, build cost, 일부 query에서는 reject 없음.

신규 3 tests actual production JS V8 harness RED 2/GREEN 3; 296 rank comparisons 및 148 cached rank comparisons, 161 indexed/direct tasks. Node 전체/Qt는 DNS checkout 제한으로 미실행. 기존 CI가 tests/test_*.js 자동 실행.
```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/LauncherLogic.js >/tmp/LauncherLogic-old.js
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/TasksLogic.js >/tmp/TasksLogic-old.js
node --test tests/test_search_mask.js
node tests/benchmark_search_mask.js /tmp/LauncherLogic-old.js /tmp/TasksLogic-old.js
```
