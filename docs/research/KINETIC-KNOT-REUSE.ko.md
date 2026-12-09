# Legacy kinetic curve — Hermite knot 재사용

기준 `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. `kineticCurve`의 24 Hermite 구간은 이웃 구간의 끝값/접선을 공유하지만 기존 구현은 내부 23개 knot를 두 번 삼각함수 및 지수함수로 샘플링했다. 이미 같은 파일의 `mechanicalCurve`가 쓰는 한 번의 knot 샘플링 패턴을 적용한다. clamped monotone slope도 호출당 한 번 계산한다. 적분기/recipe/곡선 개수/제어점 연산 순서/초기 tangent/마지막 rest 강제/Qt API는 그대로다. 외부 코드·라이선스·의존성 추가 없음.

## 검증

V8 production baseline/candidate, 경계 grid 6,160 + seeded 25,000 = 31,160 curve 배열의 모든 수치를 Object.is 수준으로 동일 비교. 모든 shipped base/dessert/channel의 release/exit/zero-duration plan과 sample 비교도 동일. 신규 RED 1 fail → GREEN 3/3; 기존 HIG test 중 motion-only 7개, 108538 단언 통과(파일 기반 QML audit와 실제 Qt는 미실행). 대표 nonzero rebound 삼각·지수 호출 144→75 (48→25 samples), zero rebound 0→0. 벤치 2,000 seeded args ×30 = 60,000 curve calls, 5 AB/BA paired, warmup 1회, Date.now ms, checksum 동일. P50 2471→1349ms (1.83×). raw (2549,1349),(2367,1449),(2512,1339),(2420,1360),(2471,1321). 계획 생성 산술 비용이며 프레임/FPS/QV4/전력 효과 미검증. 전체 checkout DNS 제한, 실제 Node/Qt CI 대기.

```sh
git show da4bce187ead90236a5bd12cf4e152bbd63aafb8:companion-shell/motion.js >/tmp/motion-old.js
node --test tests/test_kinetic_knots.js tests/test_hig_motion.js
node tests/benchmark_kinetic_knots.js /tmp/motion-old.js
```
