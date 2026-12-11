# Paired evidence recovery — actual Qt visual tree

기준 cd6e95371edb592c25500a3e45a91b89a428ec21. #1811의 3개 paired CI 로그는 실제 생산 QML을 로드했으나 fixture 오류로 중단됐다.
- [Beads](https://github.com/choru06/Marshmallow/actions/runs/48431732239/job/148759838147): pinned-test.app1 미발견. QObject 소유 관계와 시각적 childItems 관계는 다르다. QtTest의 QML findChild와 동일하게 시각적 tree에서 유일한 delegate를 찾도록 변경.
- [Ratio Frame](https://github.com/choru06/Marshmallow/actions/runs/48431732193/job/148759838028): QQuickItem의 top 이름과 QML 함수가 충돌. 구별된 이름 및 QMetaObject.invokeMethod 사용, 실패 시 중단.
- [Pin Continuity](https://github.com/choru06/Marshmallow/actions/runs/48431732214/job/148759838418): settings stub의 applications는 QtObject이므로 JS 객체로 대체할 수 없다. 기존 model의 values만 갱신.
- 새 공용 visual lookup의 누락/중복 검증은 Qt-free unit test로 추가. 실제 생산 모델·control·QTest input·PNG/MP4·timing validation은 유지한다.
- Qt 렌더링 결과는 새로운 CI에서 확인해야 한다. 기존 실패 artifact를 성공 근거로 사용하지 않는다.
