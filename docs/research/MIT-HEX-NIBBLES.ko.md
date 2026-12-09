# MIT 색상 nibble 변환 — 2026-12-10

기준: `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 실제 MIT 소스: [@kurkle/color src/hex.ts](https://github.com/kurkle/color/blob/83b07109628a774bed2728084db9f1340a9c23e7/src/hex.ts), [LICENSE](https://github.com/kurkle/color/blob/83b07109628a774bed2728084db9f1340a9c23e7/LICENSE) (Jukka Kurkela, 2018–2024). 같은 고정 커밋의 파일과 라이선스 확인. 비교 후보: [three.js MathUtils.js](https://github.com/mrdoob/three.js/blob/0af9729d0c143a86a1d725d6e2c3ad83301f3f34/src/math/MathUtils.js) (MIT, UUID용 256바이트 인코딩 테이블, RGB 검증 기능 없음), [color-string index.js](https://github.com/Qix-/color-string/blob/247fb2c0e76cc88408cc2834df2843a1ed078b60/index.js) (MIT, 기존과 유사한 slice/parseInt). kurkle의 nibble 결합/분리 방식만 채택. 짧은 HEX, alpha, RGBA 객체, 다른 색상 형식, 모듈 의존성은 이식하지 않음.

기존 validHex가 정확히 6개 ASCII hex digit만 허용한다는 조건에서 generic parseInt 3회와 substring 생성을 없앰. 잘못된 문자열을 0으로 조용히 변환하는 upstream 사용법은 금지하고, 기존 검증 실패의 검정 반환을 유지. 인코딩은 clamping/Math.round 이후 nibble 변환; 기존 NaN의 NAN 문자열, 6자리 대문자, array map/join을 보존. 색상 계산, 명암비, 캐시, QML 화면, 라이선스 영역 변화 없음.

## 검증

- 실제 GitHub 소스에서 QML pragma/import만 제거하여 V8의 Function으로 실행. 기존 tests/test_theme_numeric_shades.js의 실제 세 테스트 본문 실행: 기준 2/3, 신규 3/3, 133100 assertions. 기준 실패는 generic parseInt 호출 수. Node test/assert 및 파일 로더는 harness 대역이므로 실제 Node runner 검증과 구분한다.
- 65,536개의 색상/채널 조합, malformed 입력, 비정상 및 반올림 경계, 기존 1,000개 shade oracle. 96개 palette mode/contrast/material/dark 조합을 기준과 정확히 비교.
- 31회 alternating pair, 3회 warmup, 매 palette cache 초기화, V8 Date.now (1ms 해상도), 96개 cold palette/batch. p50/p95 ms: 기준 32/36 → 후보 31/37. 원시 배열: `{"baseline":[34,31,33,34,36,30,31,32,32,32,32,33,33,32,31,30,32,32,32,31,34,31,32,33,33,33,38,30,32,31,32],"candidate":[29,31,30,31,29,30,30,31,32,30,32,31,29,29,30,30,28,31,30,38,33,29,32,30,34,33,33,37,31,32,31]}`. 작은 효과/측정 잡음에 유의; Qt QV4, frame time, GPU 및 실제 UI 성능 개선은 미확인.
- 실제 Node 전체 검사 및 Qt CI 필요. 네트워크 DNS 실패로 clone 불가, PySide6 없음. 자동 병합하지 않음.

재현: `node --test tests/test_theme_numeric_shades.js tests/test_theme_palette_work.js tests/test_theme_catalog.js` 및 기존 palette benchmark (QML import 처리에 맞춰 실행). 
