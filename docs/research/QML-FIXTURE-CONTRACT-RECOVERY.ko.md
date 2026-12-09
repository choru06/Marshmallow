# Qt 회귀 테스트 fixture의 현재 런타임 계약 복원

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. [실패한 Qt job](https://github.com/choru06/Marshmallow/actions/runs/48297535075/job/148280802880)의 반복 오류는 실제 UI 변경 이전에 fixture가 생산 코드와 다른 계약을 가진 데서 시작한다.

- NotifyCenter의 신규 transientChanged 구독을 기존 대역이 노출하지 않아 전체 알림 도착 경로가 중단된다. 일반/일회성 알림 모두 같은 안정된 proxy를 사용하며 실제 transientFlagChanged signal과 setter를 노출한다. 기존 알림 상태 검사를 보존하고 양방향 변화·signal 회귀를 추가한다.
- notifications의 reserved-name getter는 computed key로 표현한다.
- #1666 병합에서 유실된 queuedHabitGoal fixture 및 reset을 복원한다. 기존 목표 단독/복합 변경 테스트를 그대로 실행할 수 있게 한다.
- 설정 history의 readonly projection에 쓰지 않고 Config.clearThemeUndo를 사용한다. assertion으로 전체 history owner 초기화를 확인한다.

제품 코드 변경 없음. V8에서 실제 fixture 소스/표현 추출 RED 3 → GREEN 3/3. Qt runner는 현재 컨테이너에 없어 CI에서 실제 실행해야 한다. 다른 CI 차단을 담당하는 #1717, #1719, #1723과 별도 범위이다.