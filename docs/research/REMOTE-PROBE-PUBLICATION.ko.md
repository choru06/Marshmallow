# RDP 프로필 탐색 완료와 변경 결과의 소유권

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 RemoteState.finishProbe는 loading=false를 먼저 게시. 동기 loadingChanged refresh가 새 probe의 superseded=false를 설정하면, 이미 관리 결과로 폐기된 이전 probe가 삭제된 프로필을 재게시. 정상 완료도 loading=false 시점의 UI가 이전 snapshot을 읽습니다. refresh의 loading=true 이전에 superseded 초기화가 이뤄지지 않아 해당 게시 중의 관리 완료 증거도 덮어쓸 수 있습니다.

non-notifying gate로 probe 시작 및 완료 경계를 예약하고, 이전 superseded 증거를 유지한 채 snapshot/error를 게시한 후 loading을 해제. 기존 probe/management 병렬 실행, helper command, 저장/삭제 및 오류 의미는 그대로입니다. 자동 재시도/새 프로세스 추가 없음. 동기 재진입 refresh는 거절하며 이후 명시적 refresh는 정상 동작.

V8 production function tests: main 1 pass/3 fail, candidate 4 pass/26 assertions. Qt signal 연결 회귀 추가(미실행). 실제 FreeRDP/keyring/Qt 미검증.
