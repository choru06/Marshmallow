# PointerPull 소유권 게시 중 재진입의 직렬화

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실제 CI](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)에서 PointerLeaseOwner::test_reentrant_hold_replacement(release)의 holding=false 관찰자 재획득이 실패했다. 이전 CI도 holding binding loop를 기록했다. leaseState의 원자적 snapshot/owner checks가 JavaScript reentry는 보호하지만, QML의 holding 및 lockedViews computed binding 자체의 재평가는 보호하지 못한다.

기존 snapshot/owner identity를 유지하고, snapshot 대입 중의 hold/unhold 요청만 FIFO로 저장한다. 해당 대입이 반환된 뒤 동기적으로 처리한다 (Qt.callLater나 프레임 지연 없음). acquisition/release 콜백 자체는 기존대로 즉시 처리되고, 기존 owner mismatch 검사와 stale token 반환은 그대로 유지된다. 같은 property notification에서 상태를 바꾸려는 호출의 효과는 그 notification이 반환된 뒤 적용된다는 의도적 내부 계약 변경이다. layout/hit target/motion/scroll lease token 정책 변경 없음. 외부 코드 이식 없음.

검증: 실제 hold/unhold/publishLease 메서드를 기존 JS fixture로 실행. Qt CI의 재진입 억제 동작을 모델링하도록 fixture 보강하고, holding/lockedViews 알림 순서 두 가지 및 views observer 교체를 추가. 기준 4/7 → 후보 7/7, 146 assertions. 실제 QtTest에 views replacement 행을 추가하고 기존 acquire/holding/release 행 유지. Qt runtime/checkout 미확보로 실제 QML binding notification 검증은 CI에 위임; 이 모델은 실제 Qt 실행을 대체하지 않는다.
