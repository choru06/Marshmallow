# 화면 유휴 억제: 단조 경과시간 계약

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 Date.now() 화면 억제는 벽시계 역행만 보정하며 NTP/수동 시각 전진(예: +1시간)이 15/30/60분 요청을 조기 종료했습니다. 시스템 helper의 실제 lease는 이미 daemon이 소유하지만 UI readout 역시 wall-clock jump로 불일치했습니다.

Quickshell v0.1부터 제공되는 [ElapsedTimer](https://quickshell.org/docs/v0.1.0/types/Quickshell/ElapsedTimer/) (Qt [QElapsedTimer](https://doc.qt.io/qt-6/qelapsedtimer.html)) 사용. 요청 시작/시스템 ack마다 독립 경과시간 원점 reset, 잘못된 역행 sample 무시, 정확한 만료 비교. 별도 타이머/프로세스 추가 없음. 시스템 실제 종료는 여전히 daemon terminal/exit만 결정. Linux monotonic은 suspend를 포함하지 않을 수 있지만 기존 sessionAllowed lifecycle revocation이 suspend 경계를 소유합니다; suspend 감지가 누락된 경우의 보장은 추가하지 않습니다.

V8 production 함수 기반 기존/신규 9 tests, 105 assertions. 기존 Controls 테스트의 경과시간 주입 계약 유지. 실제 Qt fixture와 두 Quickshell stub 모듈 등록, Qt 미실행. 실제 시스템 suspend/Wayland 검증 필요.
