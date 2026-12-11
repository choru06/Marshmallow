# KineticDriver의 동기 runningChanged 재진입

기준 `cd6e95371edb592c25500a3e45a91b89a428ec21`. [실제 CI 실패](https://github.com/choru06/Marshmallow/actions/runs/48476645208/job/148913729808): MotionRecipes::test_kinetic_driver_restart_from_running_observer에서 running binding loop와 최신 run 검증 실패. `running: driving`이라는 계산 binding이 자체 notify 중에 관찰자가 start/stop을 실행하여 driving을 다시 갱신하면 재평가할 수 없다. 이전 세대 보호 로직은 실제 JavaScript 실행 순서에는 충분하지만 QML binding의 평가 상태까지 해소하지 못한다.

[Qt QML property alias 설명](https://doc.qt.io/qt-6.10/qtqml-syntax-objectattributes.html#property-aliases)에 따라 동일 driving storage의 readonly alias를 노출한다. 별도 계산식이나 변경 가능한 공개 상태를 도입하지 않는다. 기존 logical run/clock 구분, 세대별 retirement와 terminal sample, velocity, timing 및 시각 디자인은 유지한다. 외부 코드 이식 없음.

검증: 기존 tests/test_kinetic_driver_lifecycle.js에 실제 CI와 일치하는 계산 binding 재진입 억제 모델을 추가하여 실제 QML JavaScript 메서드를 실행했다. 기준 3/6, 후보 6/6, 26 assertions. 이는 Qt engine 대역의 모델 검증으로 실제 alias notify 동작을 증명하지는 않는다. 기존 QtTest 재시작 회귀를 변경하지 않고 running=true에서 동기 stop 재진입 검사를 추가했다. PySide6/Qt runtime 및 checkout 제약으로 실제 QtTest 미실행; CI에서 Qt6.8/6.10 및 전체 모션 소비자 테스트 필요. Draft.
