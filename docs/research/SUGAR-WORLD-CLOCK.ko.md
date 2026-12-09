# Sugar World Clock — 시각의 연속성
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 Repeater 모델은 분마다 재생성된 WorldClock.rows 배열이므로 도시 delegate를 매번 교체할 수 있습니다. 시각은 id별 readout으로, delegate model은 도시 선택 id로 분리. 좁은 폭/큰 글꼴은 실제 readout 폭을 기준으로 2→1열 재배치, 시간 숫자는 잘리지 않게 wrap. 복사 동작은 표시된 payload+generation을 press 시점에 보존하며 분/도시/DST/철회 및 복구 시 재시도 안내. 값이 동일한 고정 변환은 계속 복사 가능. 기존 minute clock과 WorldClock 시간 계산/서머타임 및 키보드 사용 유지. 신규 timer/Canvas 없음. V8 960 배치 조합, Node 3개 및 실제 Qt fixture 회귀 추가. 실제 Qt/CI 전 Draft.

2026-12-09 Wave 5B: 실제 WSL Qt 6.12.1 offscreen/software에서 everyday_tools 66개 통과, 경고 0개. 분 갱신 중 delegate 정체성·누른 동안 복사 무효화·고정 변환 유지·좁은 폭 재배치 회귀를 포함한다. 물리 화면/Wayland 세션은 검증하지 않았다.
