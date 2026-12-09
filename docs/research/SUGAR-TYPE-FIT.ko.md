# Sugar Type Fit — 빠른 도구의 글꼴과 조작 공간
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 ToolField/ToolChoice 높이는 52px로 고정, 선택 각인은 24px이고 내용의 가로 여백은 32px로 고정되었습니다. 글꼴 확대 시 글리프의 실제 높이와 조작 공간을 함께 확대합니다. Qt FontMetrics의 실제 font를 읽고 기존 52px 하한 유지, 선택 각인 크기와 RTL 예약폭 연동, 실제 창이 너무 좁으면 각인만 숨김(Accessible.selected 유지), ToolLabel은 이미 Text.Wrap으로 긴 토큰을 처리하므로 변경하지 않습니다. 기본 글꼴에서 기존 높이 유지, 매우 큰 글꼴에서는 공간 사용량 증가가 의도적. 신규 렌더러/clock 없음.
검증: 후보 실제 QML 수식 V8 160 조합 통과, Node 및 Qt Quick live font/RTL 회귀 추가. 실제 Qt/CI/화면 검증 전 Draft.

후속 Qt API 검토: QML Text.Wrap은 이미 QTextOption::WrapAtWordBoundaryOrAnywhere에 해당합니다. Qt Quick의 공개 enum 이름을 사용하고 이미 적절한 wrap은 변경하지 않습니다. https://doc.qt.io/qt-6/qml-qtquick-text.html

## 실제 QML 전후 증거
paired CI에서 밝은/어두운 테마, SettingsSchema의 1.0/1.3 배율 및 별도 2.8 배율 stress(제품 설정 범위 밖), RTL을 동일한 실제 ToolField/ToolChoice와 번들 글꼴에서 재현합니다. PNG/MP4, 실제 글자·입력·옵션·각인 기하, Space/Escape readback 및 4회 dispatch 표본을 수집. GPU/실기 입력 지연이 아닙니다. 2.8배는 제품 설정으로 추가하지 않습니다. 현재 원격 실행/시각 검토 전입니다.
