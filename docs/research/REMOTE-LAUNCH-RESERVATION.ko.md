# 원격 데스크톱 시작 취소와 payload 소유권

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. RemoteState.connect는 phase와 여러 공개 필드를 먼저 게시하고 실제 Process.running을 나중에 설정한다. 동기 phaseChanged/environmentChanged에서 disconnect를 호출하면 이전 launch가 그대로 진행할 수 있다. 또한 profile getter가 재진입하거나 표시 identity와 실제 payload를 다르게 만들 수 있다. non-notifying launch reservation, 단일 JSON snapshot, dispatch 직전 monotonic cancellation 확인, 미전송 payload 정리, timer 선행 arm으로 수정한다. 실제 dispatch 이후에는 기존 SIGTERM/terminal evidence 계약 유지. 비밀번호는 기존처럼 환경으로만 전달, 로그/새 파일 없음.

실제 QML 함수 V8 대역 테스트 main 1 pass/3 fail -> 후보 4 pass/0 fail, 28 assertions. phase/environment 동기 취소, getter 재진입 및 단일 identity, circular payload, 정상 dispatch. Qt fixture 1개 추가(미실행). 실제 FreeRDP/Qt 세션 미실행. Draft.
