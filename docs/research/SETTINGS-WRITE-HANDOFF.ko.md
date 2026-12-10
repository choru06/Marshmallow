# Settings Write Handoff

Config의 기존 queuedOptions → pendingOptions 전환은 pendingOptionsChanged 및 다른 동기 QML 알림 뒤에도 기존 queued metadata를 읽고 무조건 queuedOptions를 지웠다. 완료 중 pendingOptions를 null로 바꾸면 후속 FileView 요청이 기존 완료 콜백 안에서 시작해 기존 metadata 초기화와 충돌할 수 있었다.

- handoff entry를 모든 notifying property 변경 전에 스냅샷으로 캡처. queuedOptions identity가 같을 때만 비운다. pending/queued metadata는 해당 slot에 옵션이 있을 때만 유효하다.
- non-notifying phase gate로 queue 구성, handoff, 성공/실패 종료를 구분. 후속 정상 편집은 queue에 남고 실제 FileView 시작은 콜백 종료 이후 수행한다.
- 실패 rollback 중 아직 durable base가 복구되지 않은 재진입은 false 반환. 실패 terminal signal에서 명시적으로 재시도하면 durable options에서 합성하며 실패한 queued 설정을 다시 살리지 않는다.
- 파일 시작 예외는 현재 pending 소유권일 때 기존 실패 복구로 연결. 기존 identical-retry cache reload, settings/motion/theme history, optimistic UI 유지.
- Node 테스트는 실제 QML 함수 본문을 vm에서 동기 알림 stub으로 실행한다. Qt 통합 회귀도 추가했지만 native 실행은 CI 필요.
