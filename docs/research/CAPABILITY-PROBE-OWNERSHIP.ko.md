# Capability discovery terminal ownership

기준 6e0fc25924f6a6250a04f371ccce7c80951d0bc1. BridgeProcess.complete는 active=false를 게시한 뒤 completionGate를 해제하고 finished를 emit한다. CapabilityMonitor가 request.running만 추적하면 runningChanged observer의 refresh가 이 gap에서 start(false)를 받아 실제 이전 성공을 synthetic failure로 대체하거나 retry를 중복 예약할 수 있다. 논리 probePending + non-notifying phase gate로 launch/terminal을 보유하고, state/timer/pending의 동기 observer refresh는 한 번의 후속 probe로 합친다. 기존 standalone 권한 폐기, Plasma capability union, backoff 및 완료 시 자동 중지 유지.

실제 QML 함수의 V8 fixture: base 1 pass/4 fail → candidate 5 pass/0 fail, 27 assertions. 기존 start recovery test 1/1 통과. 실제 Qt signal fixture 추가(미실행). Draft, Qt integration/실기기 미검증.
