# 알림 승인 대상의 유일성 및 재진입 경계
기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 sameClearTargets의 길이+membership 비교는 [A,A]와 [A,B]를 같다고 판단할 수 있고 markRead/markUnread는 중복 ID 첫 항목을 승인한다. null readOrder에 markRead 호출 시 미확인 상태를 생성한다. Notifications.qml markSelectionRead는 focus transfer 뒤 최신 provider/selection 검증이 없다.

정확한 bijection(각 key 한 번 소비), 기존 SwitcherLayout.windowIndex의 모호한 키 null 처리 패턴을 공유 설계로 적용. 양방향 ack에 observation-local Map 사용, null/invalid targets no-op, 정확한 delivery revision/object/body/summary/urgency 검증 유지. scope/provider를 focus 이동 후 다시 확인. 대상 변경 시 중단. focus ABA 또는 Qt 실제 signal 타이밍 보장은 아니며 clearSelection의 기존 순차 개별 재검증 유지. 새 의존성/외부 코드 없음.

실제 원격 source와 QML 함수 body V8 실행: baseline 네 테스트 실패, candidate 네 통과. unique valid observations 2,000 differential markRead/markUnread 결과 및 no-op identity 동등. 합성 getter 확인으로 O(n+m) identity 접근. 5 paired AB/BA, Date.now ms, 동일 빈 map 결과:
| bulk unread | calls | 기존 중앙값 ms | 후보 중앙값 ms |
|---|---:|---:|---:|
| 100 rows | 2000 | 864 | 151 |
| 1000 rows | 100 | 3596 | 70 |
100 rows raw (867,138),(851,154),(838,153),(864,145),(877,151); 1000 rows (3596,67),(3674,71),(3479,69),(3560,71),(3764,70). 1000은 일반 알림 제한 외 합성 스트레스; UI는 주로 한 건 unread이며 단일 요청은 모호성 검사를 위해 전체 관측을 순회할 수 있다. 전체 알림 UI/Qt latency 개선 수치 아님.

```sh
git show 16a4d8c568bd56edc8df0052e80f53591b2b710f:companion-shell/NotificationPolicy.js >/tmp/NotificationPolicy-old.js
node --test tests/test_notification_delivery_approval.js
node tests/benchmark_notification_delivery.js /tmp/NotificationPolicy-old.js
```
DNS checkout 실패로 전체 Node/Qt/Wayland 미실행, CI 전 Draft. #1521 같은 정책 파일의 muteKey 별도 변경이며 충돌 검토 필요.
