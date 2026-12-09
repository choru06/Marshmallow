# Sugar Reading Session — 현재 알림의 읽기 의도
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 기존 같은 객체 replaces_id 갱신은 복사 피드백과 자동 만료를 갱신하지만 펼친 본문/높이/모션을 보존하여 새 짧은 알림도 자동 만료를 정지시킵니다. 또한 본문 펼침 버튼은 기존 deliveryAction 보호와 달리 release에서 현재 객체를 읽습니다. 이번 변경은 delivery revision과 body generation에 펼침 의도를 묶고 갱신 시 정확한 접힌 상태로 복원합니다. 펼침 버튼이 사라지는 경우 카드 안의 포커스를 복구; 외부 포커스는 변경하지 않습니다. hidden/disabled 구간은 기존 paint writer를 정지하고 누른 의도를 무효화합니다. 기존 Text.Wrap의 긴 URL/파일명 줄바꿈, 기존 3/6/24줄 제한과 명시적 swipe/닫기/자동 만료 정책 유지. 새 타이머 없음.
검증: 기존 실제 코드의 revision handler에는 body reset 없음. 후보 QML 함수 Node 회귀 3개 및 실제 Qt Quick input 회귀 2개 추가. 실제 Qt/CI 전 Draft.

후속 Qt API 검토: QML Text.Wrap은 이미 QTextOption::WrapAtWordBoundaryOrAnywhere에 해당합니다. Qt Quick의 공개 enum 이름을 사용하고 이미 적절한 wrap은 변경하지 않습니다. https://doc.qt.io/qt-6/qml-qtquick-text.html
