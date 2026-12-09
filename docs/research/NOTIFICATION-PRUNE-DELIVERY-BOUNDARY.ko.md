# Notification history pruning and delivery ownership

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. #1593의 batch는 model insert 이후 한 번만 최종 상태를 present하지만 onTrackedChanged가 먼저 pruneHistory를 예약할 수 있다. arrivalOrder가 없는 새 ordinary row는 0으로 정렬돼 historyLimit에서 가장 오래된 것으로 제거된다. pending/flushing gate로 prune을 완결된 batch 이후로 유예한다. replacement, read revision, critical/resident lifetime, popup limit 및 deferred final-field 정책 유지. 동기 present observer가 직접 prune을 호출해도 중간 batch에서 삭제하지 않는다.

Qt fixture의 transientChanged는 실제 Quickshell 0.3.2 Notification의 notify signal에 맞춰 추가 (https://quickshell.org/docs/v0.3.2/types/Quickshell.Services.Notifications/Notification/). 테스트 대역 모델 삽입을 onNotification 반환 뒤로 이동하고 실제 event boundary에 flush, 다중 property 변경은 단일 batch 유지. 기존 #1635 CI job 148145336129의 undefined connect warning 근원도 해결하며 경고 필터를 완화하지 않는다.

검증: 실제 NotifyCenter QML 함수와 실제 NotificationPolicy.js를 사용한 V8 대역 테스트 기존 6 pass/2 fail -> 후보 8 pass/0 fail (23 assertions). 실제 QML test 2개 추가, Qt runtime 없음으로 미실행. #1677/#1708과 파일 중복 없음. Draft.
