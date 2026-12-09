# Cream Dialog — 모달의 조작·읽기 연속성
기준 a71d92b0f9588771014f91f1316386182dcb86b1. MallowConfirmDialog는 visible 시 안전한 취소 포커스를 설정하지만 onOpened에서도 무조건 다시 취소를 선택합니다. 긴 entrance 중 Tab/클릭/편집으로 이미 옮긴 사용자의 포커스를 되돌립니다. 실제 body/header/footer 조상 경로의 살아 있는 포커스를 유지하고 없다면 취소 기본값을 복구합니다. 새 세션의 안전한 초기 취소 포커스는 유지. 기존 메시지의 Text.Wrap은 이미 word-boundary-or-anywhere입니다. 제목도 같은 Text.Wrap으로 유지하고, 읽기 flick을 닫힐 때 및 새 세션 초기화 시 정지합니다. 기존 모션 엔진과 모달 lifetime, 입력/레이아웃, 키보드 동작 유지. 추가 clock/레이어 없음.
검증: 실제 helper V8 160 포커스 경로 조합, Node 및 실제 Gallery Qt 회귀 추가. 실제 Qt 실행과 CI 전 Draft. Qt Popup https://doc.qt.io/qt-6/qml-qtquick-controls-popup.html ; Text https://doc.qt.io/qt-6/qml-qtquick-text.html

후속 Qt API 검토: QML Text.Wrap은 이미 QTextOption::WrapAtWordBoundaryOrAnywhere에 해당합니다. Qt Quick의 공개 enum 이름을 사용하고 이미 적절한 wrap은 변경하지 않습니다. https://doc.qt.io/qt-6/qml-qtquick-text.html
