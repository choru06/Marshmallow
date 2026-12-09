# 이전 창 붙여넣기 준비 트랜잭션

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [selection protocol](https://wayland.freedesktop.org/docs/book/Protocol.html)은 keyboard focus와 selection 관측을 연결한다. [Qt signal handlers](https://doc.qt.io/qt-6/qtqml-syntax-signals.html)에서 속성 변경은 핸들러를 호출하므로 준비 과정의 공개 필드는 재진입 경계다. 기존 ClipboardPasteGate의 handoff는 pending 해제 시에만 재진입을 차단한다. arm()은 target/expected/armedAt 등 공개 속성 쓰기 전에 예약하지 않으므로 관측된 privacy/history/focus/clipboard 변경을 놓치거나 다른 arm이 교차한다.

준비 의도를 임시 객체로 예약하고 관측된 변경 시 monotonic retire. 정리 중에도 예약 유지. 실패는 false 반환 및 민감 텍스트·대상·시간·타이머 제거, 성공은 기존 2초·대상 검증/Wayland unobservable empty clipboard/handoff 정책 유지. helper/키 주입 권한이나 프로토콜 변경 없음.

실제 QML 함수 본문과 기존/신규 JS 테스트를 동일 V8 assertion 대역에서 실행: main 116/220 불일치 → 후보 3 tests 220 assertions 통과. 6 공개 속성×5 관측/재진입 경계, 정상 1회 dispatch 및 이전 handoff 테스트 유지. 실제 Qt fixture 추가, Qt/Wayland/전체 Node suite 미실행. 실기기 latency 수치 주장 없음.

## 취소 경계 추가 검토

일반 cancel()에서도 pending=false가 먼저 노출되면 새 arm()을 수락한 뒤 이전 취소가 새 상태를 덮어쓸 수 있다. 취소 예약을 정리 완료까지 유지하며, 여섯 공개 속성 각각에서 재진입을 거절하고 취소 이후 새 요청은 정상 전송하는 회귀 테스트를 추가했다. 이전 후보에서 신규 테스트 실패(pending: true !== false), 개선 후보에서 실제 함수 본문 V8 대역 4 tests / 280 assertions 통과. Qt 런타임 및 전체 CI 미실행.
