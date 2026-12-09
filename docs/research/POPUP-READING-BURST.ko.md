# Popup reading continuity across delivery bursts

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 기존 ToastStack은 첫 anchor가 동일 이벤트 루프 안에서 삭제되면 중간 layout의 좌표를 다시 읽었다. prepend/expire/replace가 연속되는 동안 기존 독서 위치가 이미 변경된 상태라 이후 살아남은 알림도 움직일 수 있다.

첫 model 변경 전 원래 viewport 안에 교차하는 모든 card key 및 offset을 스냅샷으로 유지한다. coalescer에서 최종 살아남은 원래 후보를 선택하고 기존 clamp를 적용한다. 맨 위/직접 스크롤/숨김에서는 기존처럼 고정하지 않는다. 새 타이머·애니메이션·렌더 노드 없음.

검증: V8에서 원격 JS 테스트 본문 RED 1 → GREEN 6/6, 1005048 assertions. 실제 Qt fixture에서 중간 Column.forceLayout 후 첫 anchor 삭제를 재현하는 회귀 추가. Qt 및 CI 미실행.