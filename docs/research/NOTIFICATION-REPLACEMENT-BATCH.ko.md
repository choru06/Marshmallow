# 알림 교체의 일관된 delivery 관측

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Quickshell [Notification](https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Notifications/Notification/)은 replace 시 동일 객체의 여러 property를 갱신합니다. 기존 summary/body는 즉시 present하여 이후 urgency/transient 변경 전 quiet 정책으로 expire할 수 있고, urgency의 별도 deferred handler는 추가 delivery revision을 발행합니다. appName/actions/timeout만 바뀌면 delivery를 놓쳤습니다. [upstream signals](https://git.outfoxxed.me/quickshell/quickshell/src/commit/f90bef2d994c88f075dbc2fcd81140e160351328/src/services/notifications/notification.hpp) 참고.

한 event-loop batch에서 live object별 마지막 관측 순서로 한 번만 present. 최종 urgency/quiet/mute를 사용하고 retired/recycled id는 object membership으로 차단. batch 처리 중 들어온 갱신은 다음 turn에서 처리. 기존 새 notification은 즉시 present, 기존 retention/quiet/critical 계약 유지. 별도 타이머나 지속 캐시 없음. 완전히 동일한 property 값의 replace는 upstream이 신호를 emit하지 않으면 감지 불가능. #1571 UI press lifetime과 별도 서비스 수신 경계.

V8 실제 production 함수 회귀 3개/9 assertions 통과. Qt fixture 최종 urgency, action-only, id 재사용 regression 추가(미실행). 실제 D-Bus/Quickshell 테스트 및 런타임 알림 스택 검증 필요.
