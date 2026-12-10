# Process fixture PID 계약 복구

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [Runtime recovery](https://github.com/choru06/Marshmallow/actions/runs/48476645319/job/148913729788)의 pre-PID test는 kills=[9]를 관찰했다. Python QObject.setProperty로 0을 기록해도 QML running-dependent binding은 유지되며, running 변경으로 1234가 다시 계산된다. [Qt 공식 문서](https://doc.qt.io/qt-6.10/qtqml-cppintegration-interactqmlfromcpp.html)에서 QObject::setProperty와 QQmlProperty::write의 binding 제거 차이 확인. 외부 코드 차용 없음.

[Native package checks](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808)의 세 idle-inhibit test 실패는 prepare_imports가 공통 Process fixture 위에 settings-stubs Process를 덮어쓰는데 그 파일에는 processId 자체가 없다는 사실과 일치한다. 실제 helper의 양수 PID signal 경로를 테스트가 모델링하지 못하고 pre-PID 취소 경로로 들어간다.

두 fixture의 PID 계약을 일치시키고 시작 전 PID 상태를 명시적인 fixture 입력으로 분리한다. bridge test는 null/0을 시작 이후 직접 확인하고 signal 금지, timeout 결과와 양수 PID 재시작을 확인한다. controls test는 pre-PID 취소 뒤 양수 PID의 정상 SIGTERM 경로까지 검증한다. 배포 QML과 kill 보호 조건은 변경하지 않는다.

검증: 실제 `tests/test_bridge_lifecycle.js` 본문과 BridgeProcess.qml 메서드를 V8 Function, Node test/assert 대역으로 실행해 6/6, 65 assertions 통과. 이는 실제 Qt signal/binding 테스트가 아니다. PySide6/qmltestrunner 부재와 clone DNS 실패로 추가 Qt 검증은 CI에 위임한다. 다른 QML 실패는 이 PR의 범위가 아니다.
