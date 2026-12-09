# Sugar Choice — 선택 목록의 공간적 연속성
기준 8c1df618aee53ad01af8330087ff28e29db6db86. 기존 popup은 닫혀 있는 동안 delegateModel을 제거하므로 contentHeight 기반 크기가 열기 전 8px까지 축소될 수 있고, 사용자 popupWidth가 viewport보다 커도 제한하지 않습니다. 긴 메뉴는 선택된 항목을 명시적으로 reveal하지 않습니다. Qt Popup의 nonnegative margins와 ListView forceLayout/Contain 계약을 이용해 native focus/activation/Escape를 보존합니다.

- 전체 항목 수×고정 행 높이로 intrinsic size 계산, viewport에 상하좌우 여백 예약. lazy delegate 유지. 현재 선택을 최초 1회 reveal하며 이후 keyboard highlight도 완전히 보이도록 지정합니다. 선택 내용과 장식은 분리합니다. 픽셀 위치는 Qt overlay positioner에 위임하며 극단적으로 작은 창에서 48px 행을 완전히 보여줄 수는 없습니다.
- 실제 기준 수식 평가: closed 3행 높이 8→164, 200px 창 400→192, 36px 창 height 52→28. 후보 실제 QML 함수 V8 1176 조합 통과. JS 회귀 및 실제 Qt Quick 긴 메뉴/ESC/focus 회귀 추가. 로컬 Qt 런타임 미설치, 실제 배치/영상/CI는 아직 미검증입니다.
- Qt: https://doc.qt.io/qt-6/qml-qtquick-controls-popup.html ; https://doc.qt.io/qt-6/qml-qtquick-listview.html
