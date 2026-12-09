# 고대비 비활성 버튼 — 가독성과 조작 가능 상태의 분리

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. TouchButton의 기존 opacity 0.48은 고대비 사용자가 선택한 명도 보정을 다시 약화시키며, 설정 전환 중 기존 Behavior의 writer가 남을 수 있다. 디자인 기준은 본문/상태 4.5:1이며, 비활성 버튼도 이유와 이름을 읽을 수 있어야 한다.

일반 모드의 fade는 기존 recipe를 재사용하되 opacity의 독립된 amount로 관리한다. 고대비에서는 즉시 opacity 1, 강조 행동의 fill 대신 카드 색/얇은 outline, elevation 제거. accent selection은 유지한다. 고대비/숨김/설정 전환에서는 실제 root animation writer를 stop하고 목표에 정착한다. 외부 opacity binding, 48px hit target, 버튼의 disabled 의미, 기존 Accessible.description은 유지한다. 새 clock/paint node 없음(Behavior 교체).

검증: 생산 QML 함수 및 binding을 추출해 V8에서 기준 0/3 → 후보 3/3, 41 assertions. 실제 Qt fixture에서 고대비 전환, light/dark 네 팔레트 label 대비, 비활성 outline, 활성화/비활성 fade 취소를 검증하는 회귀 추가. 실제 Qt 및 화면 캡처는 대기 중.