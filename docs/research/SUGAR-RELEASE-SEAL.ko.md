# Sugar Release Seal — 제스처 해제의 원자적 의미

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 공통 SwipeGesture는 기존 손가락 소유권·모션/행동 속도 분리·detent를 보존한다. 단, finish()의 finishing=true/tracking=false는 동기 signal을 발생시키고, 기존 cancel()은 finishing이면 아무것도 하지 않아 해당 구간의 숨김/정책 교체/취소가 무시될 수 있었다. 즉 최종 pose를 전달하는 과정에서 이미 폐기된 행동이 실행될 수 있다.

- 종료 상태를 발행한 뒤에도 presentation과 취소 여부를 재확인. 같은 turn 안에서 복원된 변경도 폐기한다.
- 취소를 이미 처리하는 동안 중복 신호를 만들지 않으며, 폐기된 release의 시각 속도는 0으로 정착. 정상 terminal handler는 이전과 같이 마지막 translation/progress/velocity를 읽을 수 있다.
- Window 숨김/최소화 및 호스트 교체도 기존 취소 경계에 포함. 모션 설정과 입력 정확도의 독립성 유지.
- 공통 부품으로 dock, island, sheet, notification, launcher의 drag-release 경계를 함께 보강. 새 프레임 작업·타이머 없음.

생산 QML 함수 본문을 V8에서 모의 동기 상태 publication과 실행: RED 2 실패 → GREEN 3 tests/11 assertions. 실제 Qt Quick 재진입 회귀 추가, 미실행. 전체 Node/Qt/Wayland CI 및 실기기 미확인.
