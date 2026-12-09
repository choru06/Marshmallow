# Sugar Pin Continuity
기준 a71d92b0f9588771014f91f1316386182dcb86b1. 빠른 앱의 6→4칸 재배치, 고정 목록 변경, 화면 가림으로 사용자 의도가 바뀌지 않도록 한다.

- 새 페이지와 행을 하나의 snapshot으로 발행, 생존 focus/첫 표시 앱으로 adaptive page를 결정. 명시적 pager/화살표는 지정 페이지 우선. 다른 영역의 focus는 빼앗지 않는다.
- 기존 ListSync key/객체 identity 유지. 삭제·교체·숨김·최소화·가림 중 stale launch를 막고 눌렀던 앱과 현재 앱을 대조한다. 새 타이머/그래픽 레이어 없음.
- Set으로 중복 핀 확인을 선형화. 실제 핀 순서 및 exact ID resolution은 보존.

검증: 원본은 8개 핀 중 index 4에서 compact로 바뀌면 기존 page 0에 index 4가 존재하지 않는다. 수정 후 page 1. 실제 JS 테스트 본문 10개, 1099185 assertions V8 호환 실행. Qt 회귀는 adaptive reflow/키보드 focus/가려진 입력 경계. Qt/Wayland·실기기 미실행.

## 실제 전후 evidence
`tests/render_sugar_pin_continuity.py` 및 전용 workflow를 추가했다. 원본/후보의 실제 Qt 입력·state readback, PNG/MP4, first frameSwapped 및 연속 callback 간격을 분리 수집한다. QML import는 단일 URI marker를 치환하고 engine warnings의 binding error를 실패 처리한다. 장면은 synthetic services이며 GPU render time/input-to-photon과 구분한다. 새 CI 결과는 아직 미확인.

자체 리뷰 후 가림 중 복원 애니메이션까지 즉시 정리하도록 보강했다. pager 역시 누른 page snapshot이 변경·가림되면 이전 release를 폐기한다. 실제 Qt 회귀에 pointer press→cover→restore→release 및 pager press→pin reorder→release 추가. 실제 Node v22.16.0에서 원격과 동일 blob a45402b22dca5252c4026317763db1b7e5986a81 및 기존 loader bd58a850fa1497c50baeb3f31da9747608771579을 대조한 독립 2개 테스트 통과(별도 local oracle, 전체 원격 test runner와 구분).
