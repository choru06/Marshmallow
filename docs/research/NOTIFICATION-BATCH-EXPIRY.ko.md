# Notification Batch Expiry

같은 이벤트 배치에서 잠시 팝업 4개 제한을 넘어간 transient가 뒤이어 새 전달로 다시 들어갈 수 있다. 이전에는 중간 popupPlan이 QObject를 expire하여 아직 처리되지 않은 교체 알림까지 제거했다. quiet/mute 억제도 동일한 경계에 포함한다.

만료 후보는 객체 identity Set에 모으고 batch/pending/expiry callback이 안정된 뒤 최종 popups, tracked membership, transient를 재검사한다. 만료 callback이 새 전달을 추가하면 나머지 결정을 보류한다. 명시적 닫기 동작 및 즉시 정책 적용(대기 배치가 없을 때)은 유지한다.

V8에서 실제 저장소의 QML 함수와 테스트 본문을 실행: RED 10/12, GREEN 12/12, 37 assertions. Node runner 자체 및 Qt/Wayland 미실행. 실제 Qt 회귀 추가.
