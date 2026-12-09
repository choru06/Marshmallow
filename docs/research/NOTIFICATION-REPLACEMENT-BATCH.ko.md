# 알림 교체의 일관된 delivery 관측

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Quickshell [Notification](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Notifications/Notification/)은 replace 시 동일 객체의 여러 property를 갱신합니다. 기존 summary/body는 즉시 present하고 urgency의 별도 deferred handler는 추가 delivery revision을 발행합니다. 정확한 [0.3.2 원본](https://github.com/quickshell-mirror/quickshell/blob/9b0f339b19057f4731bf3b48293307d7ef241671/src/services/notifications/notification.cpp#L113)은 property update group을 사용하므로 실제 제품에서 중간 urgency/transient를 관측했다고 주장하지 않습니다. 그러나 각 property 신호가 그룹 종료 중 발생하고 action list 변경 및 삭제가 이후에 이루어지므로 동기 present/expire는 이 스택에서 객체 수명을 변경할 위험이 있습니다. appName/actions/timeout만 바뀌면 delivery를 놓쳤습니다. 개별 property를 순차 변경하는 QML fixture는 방어적 회귀이며 실제 0.3.2 D-Bus 재현은 아닙니다. [upstream signals](https://git.outfoxxed.me/quickshell/quickshell/src/commit/f90bef2d994c88f075dbc2fcd81140e160351328/src/services/notifications/notification.hpp) 참고.

한 event-loop batch에서 live object별 마지막 관측 순서로 한 번만 present. 최종 urgency/quiet/mute를 사용하고 retired/recycled id는 object membership으로 차단. batch 처리 중 들어온 갱신은 다음 turn에서 처리. 새 알림도 동일 batch에 참여하여 기존 갱신과 순서 역전을 막습니다. [server.cpp](https://github.com/quickshell-mirror/quickshell/blob/9b0f339b19057f4731bf3b48293307d7ef241671/src/services/notifications/server.cpp#L200)에서 새 알림은 signal 반환 후 tracked model에 삽입하므로 enqueue와 flush 시 membership 검사를 구분합니다. 기존 retention/quiet/critical 계약 유지. 동일 action 객체의 textChanged를 별도로 관측하며 제거된 action은 연결 해제합니다. 별도 타이머나 지속 캐시 없음. 완전히 동일한 property 값의 replace는 upstream이 신호를 emit하지 않으면 감지 불가능. #1571 UI press lifetime과 별도 서비스 수신 경계.

V8 실제 production 함수 회귀 3개/9 assertions 통과. Qt fixture 최종 urgency, action-only, id 재사용 regression 추가(미실행). 실제 D-Bus/Quickshell 테스트 및 런타임 알림 스택 검증 필요.

자체 리뷰 보강: 실제 0.3.2의 action textChanged, model 삽입 순서 및 property update group 확인. 신규/기존 V8 생산 함수 회귀 5개/15 assertions 통과. Qt/DBus 미실행. Upstream crash 자체의 해결을 보장하지 않습니다.

추가 검토: QML 예약 식별자 id를 fixture의 일반 property로 선언하지 않도록 notificationId와 stable JS interface를 사용합니다. 실제 Qt parser/runner는 여전히 미실행입니다.
