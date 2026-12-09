# Sugar Goal Seal — 저장한 진척과 목표 변경의 실제 구분

기준: `da4bce187ead90236a5bd12cf4e152bbd63aafb8`. 기존 습관 위젯은 저장된 횟수도 편집 중 목표를 분모로 삼았다. 예를 들어 4/8에서 목표를 4로 변경하면 아직 저장되지 않아도 실선 막대가 100%가 되고 pending segment가 없다. 이는 실제 저장된 진척이 아니다.

## 표현
- [Apple HIG Accessibility](https://developer.apple.com/design/human-interface-guidelines/accessibility)의 색 외 모양·텍스트 상태 구분과 HIG 저장 확인 규약에 맞춰, 저장된 값과 목표의 실제 비율을 먼저 구한다.
- 기존 실선과 pending outline을 유지하되 목표 변경은 작은 다이아몬드, 순수 횟수 변경은 기존 +/−. 비율이 같아 outline이 없더라도 상태 문구는 횟수/목표 저장 중을 표시한다.
- 접근성 설명은 저장/제안 횟수와 목표, 변경 유형을 함께 전달한다. 추가 타이머나 애니메이션 없음. 기존 입력, 저장 소유권·실패 복구·achievementConfirmed는 보존.

## 검증
원격 JS 기존/신규 테스트 본문 V8: RED 1 → GREEN 4 tests / 37843 assertions. 실제 Qt 위젯 fixture에 목표 단독/동시 변경과 rollback, 실선/outline/모양/문구 회귀 추가. Qt/Node runner/CI/실기기 미실행.
