# MIT fast-deep-equal의 JSON own-key 비교 이식

2026-12-09 · 기준 16a4d8c568bd56edc8df0052e80f53591b2b710f

Upstream [src/index.jst](https://github.com/epoberezkin/fast-deep-equal/blob/a8e7172b6c411ec320d6045fd4afbd2abc1b4bde/src/index.jst) (blob 5d4ee2fdb1197bd09eb76fc4fc774bec9ace667e), [LICENSE](https://github.com/epoberezkin/fast-deep-equal/blob/a8e7172b6c411ec320d6045fd4afbd2abc1b4bde/LICENSE) (blob 7f1543566f6abbbf75914db32651cf89919cabed). Copyright (c) 2017 Evgeny Poberezkin, MIT. 원문 고지는 새 JS 파일 안에 포함.

SettingsSchema와 ThemeCatalog의 중복 비교 코드를 하나의 QML JS 라이브러리로 모으고 upstream의 역방향 키 순회에서 두 루프를 하나로 합쳤다. 일반 객체 라이브러리를 그대로 가져오면 constructor/valueOf/toString 호출, NaN, 배열의 부가 프로퍼티 처리 등 기존 JSON 계약과 다르므로 해당 기능을 제외했다. own enumerable key와 strict primitive, array/object 구분은 유지한다. JSON 설정 전용이며 순환 그래프의 비교를 지원하는 것이 아니다. 기존 public sameValue 진입점을 유지하고 start.sh 파일 점검 목록에 새 모듈을 추가했다. npm이나 런타임 의존성 추가 없음.

## 비교 검증

Node v22.16.0, 로컬 원본 비교 함수 추출 및 후보 JS 함수/두 래퍼의 동일한 vm 격리·import fixture. 신규 세 테스트 통과(primitive pair 196개, 4000 seeded nested pairs, 특수 own keys/배열/프로토타입/변환 메서드 호출 방지). 전체 저장소 clone 불가로 실제 schema/catalog 전체 로딩 시험은 CI에서 수행해야 한다. 실제 파일을 import하도록 CI 테스트 작성. 기존 palette work의 수동 vm 로더도 공통 로더로 바꿈.

4000 pairs × 11 alternating measured runs (2 warmups), p50 ms:
- tiny 7.360 → 7.526 (2.3% 느림)
- nested 28.433 → 22.522 (20.8% 감소)
- 32-item array 200.591 → 156.620 (21.9% 감소)

중첩·배열에서 callback 생성 비용을 줄였고 작은 비교는 사실상 개선되지 않았다. 이 결과는 격리 Node 함수 비용이며 전체 설정 import나 Qt QV4 UI 응답 측정이 아니다. 주요 이점은 두 구현을 통합해 향후 검증 계약의 불일치를 줄이는 것이다.

재현: node --test tests/test_json_value_equal.js tests/test_theme_palette_work.js tests/test_theme_catalog.js tests/test_settings_schema.js tests/test_settings_migration.js tests/test_settings_bounds.js
벤치마크: node tests/benchmark_json_value_equal.js
