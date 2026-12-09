# Sugar Lease — 접촉 소유권의 원자적 교체

기준 main 8bf1b298d5c00cc5e65776be7c55a4e3358fd084. PointerPull은 중첩 스크롤의 exact token을 저장하지만, holding과 lockedViews를 따로 발행한다. holding=false를 관찰한 동기 콜백이 새 hold를 시작하면 이전 unhold가 새 배열을 지우거나 새 token을 해제한다. acquireScrollLock 중 재진입 시 이전 hold가 새 hold에 token을 추가할 수도 있다.

- 하나의 leaseState에 고유 owner 객체와 views를 함께 발행한다. 이전 owner의 늦은 acquire 반환은 원래 token만 반납한다. 이전 unhold는 새 owner 발행 전에 확보한 기존 snapshot만 반환한다.
- 기존 scroll lock 지연, focus, 제스처/애니메이션, hit area, nested owner 계약은 유지한다. 파괴 중 재획득도 금지한다.
- 생산 QML 함수 실행 + 동기 property/ancestor 대역: baseline 2/6, 수정 6/6 (80 assertions). Qt 실제 신호 순서를 위한 독립 Qt Quick Test 3 data rows 추가. 기존 실제 mouse/touch tests는 그대로.
- 실제 Qt 및 Wayland 런타임은 현 환경에 없어 CI 전 통과를 단정하지 않는다.
