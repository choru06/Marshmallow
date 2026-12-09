# 화면 식별 요청의 원자적 게시

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 DisplayIdentifyState.begin은 5개 QML property를 순차 게시하며 topology/allowed 변경 signal은 owner가 비어 있으면 무시했습니다. 중간 topology replacement 또는 cancellation이 발생하면 새/이전 화면의 snapshot 일부가 혼합되거나 늦은 cancel이 새 timer를 정리할 수 있습니다. #1548은 display geometry/duplicate 검증으로 별도 계층입니다.

단일 request object에 screen identity, rows, topology key 및 screen snapshot을 담아 게시, derived owner/active로 기존 외부 API 유지. non-notifying gate로 publication/cancel 중 reentry 차단, 관측된 topology loss는 A→B→A도 영구 폐기. timer restart 뒤에도 재검사. 실제 화면 구성을 변경하지 않으며 기존 5초 및 순서 무관 enumeration 유지. [Qt signals](https://doc.qt.io/qt-6/signalsandslots.html).

V8 실제 생산 함수와 기존/신규 regression 4개/34 assertions 통과. 실제 Qt synchronous signal regression 추가(미실행). Wayland 출력 제거/복원 및 live UI 미검증.
