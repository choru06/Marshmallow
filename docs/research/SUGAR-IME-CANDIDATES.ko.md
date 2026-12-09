# Sugar IME candidates — 읽은 후보와 보낼 명령의 일치

기준 main `a71d92b0f9588771014f91f1316386182dcb86b1`. Fcitx가 소유하는 text context와 layer-shell no-keyboard-focus 계약 유지. 기존 bridge는 후보 변경 시 revision 증가, caret/cursor 갱신 시 같은 revision. 이전 QML은 매 JSON마다 rows array를 교체해 Repeater를 재생성하고, 같은 번호가 재연결에서 재사용될 때 session을 구분하지 않았다. 새 QML은 같은 table에서 rows reference를 보존, 동일 revision으로 후보/페이지 정책이 바뀌면 거부, session identity 및 로컬 1회 소비로 이전 버튼/중복 command 차단. popup의 pressed intent는 provider/session/revision/output/action/index/allowed를 보존하고 바뀌었다 되돌아와도 폐기한다.

후보창의 고정 폭 trailing sugar seal은 실제 Fcitx cursor에만 나타난다. 현재 후보가 스크롤 아래에 있으면 최소 거리로 보이게 하며 사용자가 드래그 중이면 끝날 때까지 보류. 새 타이머/애니메이션 없음. 다중 화면의 음수 원점과 작은 viewport/긴 목록에서 caret 아래/위 공간 중 실제 사용할 수 있는 쪽을 선택하고 가능한 경우 scrollable height로 제한한다. 일반 조작 48px 유지, 48px보다 작은 물리 화면에는 전체 버튼을 표시할 수 없음을 인정한다.

Pure JS 3 tests, 16201 V8 assertions (placement, scroll, table/intent). QML state 및 실제 분리된 후보뷰 QtTest 회귀 추가. Qt/Wayland/Fcitx 실세션 결과는 아직 미확인. 설치 목록에 신규 QML/JS 두 파일 등록.

## 실제 Node 및 증거
원격 production/test blob SHA c69658155082ed528a17af3264abc3e5a1ee8d07, 56bdf97ff4cc8197baaf13cd098d3050945d11e4를 로컬과 byte-for-byte 대조, Node v22.16.0 3/3 pass, 118.6ms. ControlTileMark 기존 체크 형상 재사용, 64px 미만에 추가 패딩 제거. 신규 evidence workflow는 실제 분리된 생산 후보뷰의 light/dark PNG, 7개 커서 변화 MP4, 12회 실제 클릭/모드 및 동일 delegate 확인, QML binding 경고 JSON을 수집한다. 기존 PanelWindow 구현은 동일 Qt stand-in으로 실행할 수 없어 candidate-only evidence임을 명시하고 거짓 paired baseline을 만들지 않는다. Fcitx/Wayland 실기기 및 GPU 측정 없음.
