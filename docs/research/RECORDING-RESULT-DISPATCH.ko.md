# 녹화 결과의 검사·재생 명령 소유권

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. RecordingState.runResult는 target/kind/ticket을 따로 게시한 뒤 helper를 실행. 게시 중 allowed=false→true 또는 이력 row 제거→재등장, 동기 녹화 시작/다른 결과 실행이 발생하면 취소된 경로나 새로운 작업과 겹친 명령을 실행할 수 있습니다. 기존 완료 시점의 epoch/identity 검사만으로는 dispatch 자체를 막지 못합니다.

결과 작업의 non-notifying owner를 최초 게시 전 확보, allowed 및 정확한 row identity retirement를 영구 보존하고 실행 직전 재검사. 기존 녹화 시작과 상호 배제, 완료 중 cleanup 및 nested dispatch 차단. 기존 validation, BridgeProcess의 stdout/exit 계약과 파일 경로 검사 유지. 이미 시작된 외부 플레이어를 강제로 종료하지 않으며, helper의 실행 후 외부 작업 취소를 보장하지 않습니다. #1711 캡처 예약과 별도 경계.

V8 기존 녹화 시작 및 신규 결과 작업 생산 함수 9 tests/151 assertions 통과. 실제 Qt signal 회귀 2개 추가(미실행). 실제 player/lock session 미검증.

추가 검토: metadata publication 자체에서 row loss→return이 발생하거나 완료 뒤 record가 제거되면 resultInfo가 부활하지 않도록 clear. V8 기존/신규 10 tests/156 assertions 통과.
