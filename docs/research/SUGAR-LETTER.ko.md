# Sugar Letter — 자소군 경계의 안전한 말줄임

기준: 96409d6e37b98b730ad64dd6fb5b0897316ff59d. 트레이 제목의 UTF-16 80-unit 예산은 그대로 유지하되, 말줄임 문자가 붙을 때 Unicode 16 extended grapheme cluster를 쪼개지 않는다. 기존 TextTools.js의 UAX #29 판별을 재사용한다. 검색 및 Accessible.name은 기존 전체 원문을 유지하며 정규화하거나 변경하지 않는다.

- 기존 결함: 78개 ASCII 뒤의 분해 한글/결합 악센트/키캡 등 79-unit 경계에서 부분 표시 가능. 기존 함수 재현 3/5 실패.
- 새 경계 탐색은 예산 + 2 UTF-16 unit만 읽고 기존 ASCII/Hangul 경로 및 Unicode 경계 규칙을 공유한다. 숨은 긴 제목이나 거대한 단일 cluster의 전체 순회/Unicode page 초기화를 피한다.
- 검증: V8에서 ICU Intl.Segmenter 경계 비교 등 3개 테스트 2671 assertion 통과, 기존 scan 통계 196개 조합 일치. 실제 QML 트레이 표시/접근성 원문/버튼 동일성 회귀 추가. 로컬 Qt 미설치로 QML 실행 및 화면 캡처는 CI 대기. 실측 프레임 성능 주장은 하지 않음.
- 근거: 기존 [접근성 및 자소군 연구](ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md), [Unicode UAX #29](https://www.unicode.org/reports/tr29/).
