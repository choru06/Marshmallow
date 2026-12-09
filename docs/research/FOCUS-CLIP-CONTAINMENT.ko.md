# 포커스 수평 clipping 최적화 (Wave 7 재통합)

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. #1619와 중복되는 ancestor 사각형 최적화는 제외하고, 마지막 수평 viewport clipping에서 완전 포함된 다각형의 두 임시 배열 및 교차 계산을 생략합니다. Y 범위는 순회로 산출합니다. Wave 7의 localRect/caret 처리와 ancestor clipping은 유지합니다.

실제 production JS V8 실행: 8 tests / 98391 assertions, 독립 baseline 비교 42000개 일치. 50,000 calls/sample, warmup 3회, AB/BA 15쌍, Date.now ms. P50/P95:

- direct: 132→88 / 141→105
- contained: 717→660 / 743→688
- mixed: 325→321 / 361→328
- caret: 497→494 / 537→530

재현: `node tests/test_focus_geometry.js`, `node tests/benchmark_focus_geometry.js da4bce187ead90236a5bd12cf4e152bbd63aafb8`. 실제 Qt/GPU/FPS 측정은 아님. 최신 main을 merge parent로 포함하여 충돌 해소. 기존 PR의 ancestor 실험 결과는 이전 커밋 기록에 보존.
