# Sugar Curve — 실제 연속 곡률

기준 main 91080aca64e8e56641834fd1c80b22386376eee2. Dock의 창 미리보기 카드가 사용하는 SquircleSurface에 두 cubic 연결점의 접선 방향이 바뀌는 결함을 확인했다. 기존 0.18 제어점은 연결부 좌우 벡터가 (0.08,0.10), (0.10,0.08)로 약 12.68° 꺾인다. 두 값을 0.20으로 바꾸면 두 벡터가 (0.10,0.10)으로 일치하며 대칭성에 의해 부호 있는 곡률도 일치한다. 직선 경계의 영 곡률, 반경, stroke inset, 끝점과 대각선 위치는 그대로다. 이는 superellipse 자체가 아닌 G2 근사다.

- [Figma corner smoothing](https://help.figma.com/hc/en-us/articles/360050986854-Adjust-corner-radius-and-smoothing)과 [Qt Shape](https://doc.qt.io/qt-6/qml-qtquick-shapes-shape.html)의 CurveRenderer AA를 참고했다. 기존 path 요소 수와 layout, hit area, 모션을 유지하고 CurveRenderer를 선호한다(software에서는 Qt fallback). GPU preprocessing/프레임 비용은 검증 전 단정하지 않는다.
- 실제 QML 수식 평가 테스트: 기준 G2 신규 검사 실패, 수정 2/2 통과, 346865 assertions (V8 어댑터, Node runner 아님). 네 모서리, 좌우 접선/곡률, 직선 연결, convexity, 최대 반경, stroke inset 및 극소 크기 검증.
- Qt Quick Test에 리사이즈, collapse, 복원 검사 추가. 별도 paired workflow는 기준/후보의 실제 생산 SquircleSurface를 정지/리사이즈 PNG, MP4, 6회 frameSwapped/fixture dispatch로 기록한다. 제어된 resize fixture이며 실제 독이나 물리 입력 지연이 아니다. 공통 evidence 전체 사전 검사와 분리한다.
- 현재 GitHub checkout DNS 및 Qt 런타임 부재로 실제 픽셀, 영상, GPU/실기기 측정 미완료. CI 결과 전 draft.
