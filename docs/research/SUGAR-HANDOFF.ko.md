# Sugar Handoff — 표시 수명과 모션 클록 교체 분리

기준 main 1199a3e6a600bcc38a12ead63092616beeb23bd9. ScreenShell의 dock.visible 및 캡처 상태는 dockTransition.running을 사용한다. 기존 MotionTransition.moveToTarget은 실행 중인 clock을 stop하고 다음 clock을 시작한다. 동기 running=false가 그 사이에 발행되어 표시 소유권을 중간에 내려놓고 restingClosed를 잘못 세울 수 있다. settle도 final pose 전에 idle을 알렸다.

- 이미 실행 중인 경우에만 handoff 동안 논리 presentation을 유지. 마지막 clock/정확한 terminal pose를 갱신한 뒤 guard를 반환한다. 중첩 settle은 외부 guard를 제거하지 않는다. 최초 disabled/resting 전환에 가짜 busy pulse를 추가하지 않는다.
- 기존 curve, momentum, duration, gesture, paintVelocity 및 finite clock 유지. 추가 animation/timer 없음.
- 실제 QML 함수 + 동기 clock/property adapter: baseline 2/5, candidate 5/5 (23 assertions). 실제 Qt motion suite에 ordinary/kinetic reverse, settle의 running observer 회귀 2 data rows 추가.
- 로컬 Qt/Wayland runtime 부재, 실제 native visibility 및 렌더링 CI 미확정. draft. 이 변경은 모든 가능한 reentrant pose writer를 해결한다고 주장하지 않는다.
