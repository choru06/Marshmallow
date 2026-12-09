# MIT 고정 배경 대비 탐색 — 2026-12-10

기준 `4b3b9bbfd13fa006c166804aba5b97acb65d2b2f`. [Lodash baseSortedIndexBy](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/lodash.js)의 lower-bound loop 및 [LICENSE](https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/LICENSE)를 같은 고정 커밋에서 확인했다. OpenJS Foundation 및 Underscore 저작권, MIT 전문을 배포 소스에 포함. 임의 배열/iteratee/타입 정렬 대신 기존 RGB 8-bit 단계의 implicit integer search로 변형했다. 신규 의존성 없음.

## 알고리즘과 계약

검정 또는 흰색 방향의 8-bit 반올림 RGB는 채널별 단조이며 양의 가중치 sRGB luminance도 단조다. 고정 ground와 대비 조건에서 현재 후보가 실패하면 해당 ground의 forbidden interval에 있다. 그 이후 단조 경로의 동일 조건은 false→true로만 바뀔 수 있으므로 첫 성공까지 안전하게 건너뛴다. pole도 실패하면 해당 경로에는 성공이 없다. 계산된 실제 ratio를 그대로 비교하여 곱셈으로 변형한 threshold의 반올림 차이를 피한다. 다른 고정 ground를 차례로 다시 확인하고 동적으로 변하는 hover/selected background는 건너뛰기 근거로 쓰지 않는다. 처음부터 통과하는 경우 기존 한 후보 평가, sparse ground 배열과 nonstandard minimum/steps의 기존 동작 보존. fallback은 기존 pole이다. 색상 선택·명암비·캐시·디자인 및 GPL 경계 불변.

## 검증

- 실제 tests/test_theme_numeric_shades.js 본문과 저장소 소스를 QML pragma/import 제거 및 Node test/assert 대역을 통해 V8 Function에서 실행: 기준 4/5 → 후보 5/5, 141104 assertions. 신규 RED는 고정 배경 후보 66회(기대 12 이하), 후보 9회.
- 별도 기준/후보 40069 비교: 20,000 조합 × 두 탐색 함수, sparse/malformed, 가변 최소비, 비정수/0 steps, 96개 palette batch 완전 일치.
- 31 paired cold-cache batches, 3 warmup, V8 Date.now 1ms 해상도. 96 palette/batch. p50/p95(ms) 30/34 → 17/19. raw: `{"baseline":[30,30,30,30,30,30,31,30,31,30,31,30,30,30,31,30,30,30,31,30,29,30,29,30,29,29,30,30,30,34,40],"candidate":[17,17,16,16,17,16,17,16,16,17,16,17,16,17,17,17,17,17,17,17,17,16,17,18,17,16,17,16,18,24,19]}`. 이는 JavaScript resolver만의 측정이며 실제 Qt frame 시간이나 GPU 성능으로 확대 해석하지 않는다.
- 재현: `node --test tests/test_theme_numeric_shades.js tests/test_theme_palette_work.js tests/test_theme_catalog.js`. Node runner 및 Qt/전체 CI는 미실행. DNS 제약으로 clone 실패, Draft.
