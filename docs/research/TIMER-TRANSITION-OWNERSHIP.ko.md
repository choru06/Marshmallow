# Timer transition ownership

기준 main 4068742b6841770d66a9997b00be68399993202e. QML의 propertyChanged 및 설정 저장 콜백은 동기적으로 재진입할 수 있다. 이전 tick은 remaining/finished/endsAt을 순차적으로 변경하면서 다른 timer action이 중간 상태를 변경할 수 있었다. 완료 신호의 재진입은 기존에 허용했지만 그 이전 property boundary는 보호하지 않았다.

모든 공개 상태 변경(시작, 종료, 일시정지, 재개, 추가/차감, reset, restore, retry)과 tick은 하나의 비통지 transaction gate를 소유한다. 내부 advanceTick은 동일 트랜잭션에서 실행하고 완료 event를 immutable snapshot으로 보관한다. Gate 해제 후 완료/소리 신호를 전달하므로 완료 처리에서 새 세션을 시작하는 기존 기능은 보존한다. 중간 동기 신호의 새 조작은 false로 거부한다.

V8 production source regression: 8/8, 225 assertions; 신규 reentry 테스트의 원본 실패 2건. Native Qt integration regression added, execution pending.
