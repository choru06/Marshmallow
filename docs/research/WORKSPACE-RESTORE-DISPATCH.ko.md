# 작업 공간 복원: 명령 게시 중 취소와 관측 보존

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 advance가 remaining을 제거한 뒤 pendingEntry/owner를 순서대로 게시합니다. 이 중 QML 동기 signal에서 stop() 또는 workspace snapshot 변경이 발생하면 pending 상태를 다시 생성하고 이미 폐기한 move를 보낼 수 있습니다. 기존 snapshot 검사에서 dequeue와 pending 사이에 대상이 잠시 빠지는 구간도 있습니다.

non-notifying dispatch gate와 candidate를 dequeue 이전에 보존. source/destination/session 관측을 신호에서 영구 폐기하고 각각의 게시 직후 및 backend call 직전 재검사. 이미 전송한 명령은 기존 ack owner 및 backend expected 계약 유지. finish는 상태 정리 후 idle을 게시하고 재진입을 방지. 외부 이동을 강제로 되돌리거나 재시도하지 않음. #1502 단일 창 버튼과 다른 checkpoint 복원 경로. [Qt synchronous signals](https://doc.qt.io/qt-6/signalsandslots.html).

V8 실제 production QML 함수 + WorkspacePresetLogic 3 tests/28 assertions, Qt Quick 회귀 2개 추가(미실행). 실제 Niri/Hyprland 및 Qt 검증 필요. restore 초기 UI 게시 및 backend 호출 이후 취소의 완전한 원자성을 주장하지 않음.

추가 자체 검토: restore 초기 publication도 동일 gate의 starting intent를 사용해 busy가 보이기 전의 재진입/stop과 transient source/epoch 변경을 영구 폐기합니다. 슬롯 조작도 publication 중 거부합니다. 추가 V8 회귀 포함 총 5 tests/86 assertions. Qt 실제 실행은 여전히 미확인.
