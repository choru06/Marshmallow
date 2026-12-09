# 창 명령의 등록·완료 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. [Qt QML signals](https://doc.qt.io/qt-6/qtqml-syntax-signals.html). #1502는 사용자 press/release에서의 창 이동 intent, 본 변경은 StandaloneWindowMonitor가 검증된 명령을 daemon에 전달할 때의 별도 경계다. 기존 send()는 pending을 먼저 공개하고 후속 필드에 접근하며 연결 세대도 그 뒤에 읽는다. 동기적인 signal handler가 연결을 교체하면 새 epoch를 이전 target에 붙일 수 있다. clearPending()도 pending=0을 먼저 공개하고 다음 명령의 메타데이터·deadline을 덮을 수 있다.

비알림 객체로 등록·완료를 예약, 검증 당시 snapshot에 연결 세대를 고정한다. metadata/undo/timeout 게시 후 snapshot/slot/transport 일치 확인, 불일치 시 전송하지 않는다. 기존 radio 슬롯은 독립, 프로토콜 및 권한 동일. 완료는 이전 timer·metadata 정리 후 idle 공개; actionFinished는 예약 해제 후 발생. 정상 요청 및 별도 재시도 계약 유지.

검증: 실제 QML 함수 본문과 실제 StandaloneLogic 함수 V8 격리 실행 main 107/161 불일치 → 후보 161/161 통과. 창 닫기·작업 공간 전환·이동 각각 5개 속성 교체, 완료 중 재진입 및 새 요청 metadata/epoch. 실제 Qt Python fixture 2개 추가, Qt/전체 Node/Wayland/실기기 미실행. 기존 CI 대상. #1548과 같은 QML 파일이지만 수정 범위는 disjoint.
