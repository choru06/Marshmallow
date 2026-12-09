# Sugar Type Fit — 빠른 도구의 글꼴과 조작 공간
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 ToolField/ToolChoice 높이는 52px로 고정, 선택 각인은 24px이고 내용의 가로 여백은 32px로 고정되었습니다. 글꼴 확대 시 글리프의 실제 높이와 조작 공간을 함께 확대합니다. Qt FontMetrics의 실제 font를 읽고 기존 52px 하한 유지, 선택 각인 크기와 RTL 예약폭 연동, 실제 창이 너무 좁으면 각인만 숨김(Accessible.selected 유지), ToolLabel 긴 토큰은 단어 경계 우선 줄바꿈. 기본 글꼴에서 기존 높이 유지, 매우 큰 글꼴에서는 공간 사용량 증가가 의도적. 신규 렌더러/clock 없음.
검증: 후보 실제 QML 수식 V8 160 조합 통과, Node 및 Qt Quick live font/RTL 회귀 추가. 실제 Qt/CI/화면 검증 전 Draft.
