# 캡처 실행 예약과 실제 dispatch의 수명 경계

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. 기존 startForOutput은 상태/설정 게시 중 재진입과 잠금 상태 변화를 놓칠 수 있고 beginCapture는 phase/command를 게시한 후 한 번만 검사하고 watchdog을 arm합니다. 해당 동기 signal 중 취소·세션 잠금·output 교체가 일어나면 이전 실행이 복원되거나 존재하지 않는 프로세스의 취소 대기 상태가 남습니다.

non-notifying launch gate를 최초 예약과 실제 dispatch에 각각 부여. session/출력/환경의 transient loss를 영구 폐기, exact request 및 화면 객체 확인, timer publication 직후 재검증. 시작 전 취소는 정상 종료 경로로 바로 정리. 실행된 worker의 기존 취소/저장 결과 수명은 그대로 유지. #1699 protocol 및 #1704 file publication과 별도 셸 경계.

V8 기존+신규 production 함수 23 tests/171 assertions 통과, Qt 실제 signal regression 추가(미실행). 실제 Wayland/portal 및 Qt 전체 suite는 미검증.

추가 검토: retry 제거보다 먼저 screen snapshot 확보, 지연 countdown→settling 전환도 같은 gate로 보호, waiting/settling 중 backend loss 즉시 폐기. V8 누적 26개/198 assertions 통과.

두 번째 리뷰: lastClockAt 갱신 이전부터 exact request를 reserve하고 prelaunch output/operation loss의 정리를 gate 소유자에게 위임. V8 누적 28개/210 assertions 통과.
