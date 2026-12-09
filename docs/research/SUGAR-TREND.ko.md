# Sugar Trend — 관측값이 자리 잡는 시스템 위젯
기준 8c1df618aee53ad01af8330087ff28e29db6db86. CPU/RAM sparkline은 두 번째 표본에서 visible이 되며 Row의 implicitWidth가 44px 늘어 Flow 내 다른 읽기 항목을 이동시킵니다. 숫자의 길이도 레이아웃 변화 원인입니다. 실제 폰트로 0~100% 문자열 폭을 미리 계산해 고정 슬롯을 예약하고, 좁은 화면에서는 숫자를 우선하여 그래프를 숨기고 줄바꿈합니다. RTL 슬롯 반전, 그래프 마지막 실제 표본의 작은 끝점. 가짜 중간값, 별도 모션 clock, 새 Canvas 없음. 초기에는 그래프 영역에 빈 공간을 의도적으로 예약합니다.
기준 Row/visible 조합 확인(RED); 후보 실제 JS metricLayout V8 5760 조합 통과, 실제 Qt Quick 위젯 회귀 및 Node 테스트 추가. 로컬 Qt 부재로 실제 시각/CI 전 Draft.

## 전후 증거
동일한 실제 SystemWidget QML을 밝은/어두운 모드에서 같은 표본 및 좁은 viewport로 렌더하는 paired CI를 추가. PNG/MP4 및 매 프레임 CPU/RAM 위치/폭, graph visibility/width, sample dispatch/state readback, QTest click dispatch 및 실제 frameSwapped intervals를 수집. PNG 인코딩은 timing pass에서 제외. 1회 프레임만 있는 표본은 cadence incomplete로 표시. 아직 실제 Qt 실행과 artifact 확인 전입니다.
