# IME 후보 및 입력기 표시 문자열의 UTF-16 절단 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. QML 길이는 UTF-16 code unit이므로 기존 20/24/256 상한은 유지합니다. 기존 combining()은 zero-class spacing/enclosing marks, regional-indicator flags, emoji tag, Hangul L-L 등의 내부 경계를 놓쳤습니다. method_label regex의 24 codepoint 선절단도 후속 결합 문자 확인을 불가능하게 했습니다.

[Unicode UAX #29](https://unicode.org/reports/tr29/)의 Hangul 연결 및 RI parity 규칙을 적용하고 표준 라이브러리 category로 mark 계열 보호를 확장. ZWJ 기존 보수적 규칙, ZWNJ, halfwidth kana marks, emoji tags, CRLF 보호. RI는 연속 전체가 아닌 2개씩 짝을 보존. 정규식은 전체 label을 bounded에 넘깁니다. 새로운 의존성 없이 제한된 cutoff 근처만 검사. 전체 UAX #29 conformance(Indic conjunct, Prepend 등)는 주장하지 않습니다. 문자열 내용, 후보 index, revision/owner 계약 및 UTF-16 예산 보존.

회귀: 11개 대표 조합의 모든 내부 UTF-16 cutoff, 연속 국기, 실제 method label 선절단. 로컬 Python 결과는 후속 기록. 실제 Fcitx/Wayland/Qt 글꼴 렌더링 미검증.
