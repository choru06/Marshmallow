# Sugar Scrub — 키와 물리 접촉의 탐색 소유권

기준 main 488c1b5c44d8f5bd26353a852bda0068526b7484. Qt 6.10 [QQuickSlider 소스](https://codebrowser.dev/qt6/qtdeclarative/src/quicktemplates/qquickslider.cpp.html#783)에서 keyReleaseEvent가 무관한 키에도 pressed를 false로 변경함을 확인. MediaSeekBar는 pressed=false에서 seek를 확정하므로 물리 스크럽 중 키 입력이 premature seek를 만들 수 있다. native arrows도 held pointer의 미확정 좌표를 바꿀 수 있다.

- native Left/Right의 step/RTL/preview 경로는 유지하되 시작한 키에만 종료 권한을 부여. auto-repeat release는 소비하고 실제 키 release에 한 번 확정. modifier가 붙은 native arrow는 로컬 write 방지.
- passive PointHandler는 native grab을 빼앗지 않으며 실제 물리 접촉 중 key release를 차단한다. 키 edit와 물리 접촉이 겹치면 기존 edit를 폐기하고 실제 release까지 quarantine. Home/End와 Escape의 기존 기능, duration/track guard, 고정 입력 영역 유지.
- 실제 QML key handler + Qt 6.10 native fallback 대역: baseline 1/7, 수정 7/7 (49 assertions). Qt Quick Test의 실제 mouse/touch와 18개 키·modifier 조합, keyboard owner 회귀 추가. Qt runtime 부재로 실제 이벤트 테스트 미실행.
