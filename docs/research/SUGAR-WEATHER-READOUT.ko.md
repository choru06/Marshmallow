# Sugar Weather Readout — 온도의 실루엣과 읽기 우선순위
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 날씨 위젯은 52px 장식 glyph와 48px 새로고침을 고정한 채 온도를 elide하며 30/36px 고정 폰트로 textScale을 무시합니다. 실제 측정된 온도 글자 폭에 따라 3→2→1열로 재배치하고, textScale 기반 typography 및 tabular 숫자 적용, 극소 폭에서 줄바꿈으로 숫자 보존. 같은 refresh/glyph 인스턴스 사용, 기존 observation/accessibility summary와 provider·애니메이션 계약 유지. 상세 정보 큰 글꼴에서도 1열로 전환. 추가 clock/Canvas 없음. V8 420 배치 조합, Node 회귀 및 실제 Qt fixture 추가. 실제 Qt/CI/화면 검증 전 Draft. #1452는 provider 별도 수정.

2026-12-09 Wave 5B: 실제 WSL Qt 6.12.1 offscreen/software에서 weather 38개 통과, 경고 0개. #1452의 응답 lease와 Plasma 생성 미러도 함께 통합했다. 2열 고정 자식이 넓어진 영역을 제한하지 않도록 reading row의 Layout.maximumWidth를 열어 3열 복원을 검증했다. fixture는 생성 인자로 theme/weather를 주입하여 자기 속성 바인딩을 방지한다. 물리 화면/Wayland 세션은 검증하지 않았다.
