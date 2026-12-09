# Shared device mutation lease reservation

기준 최신 main da4bce187ead90236a5bd12cf4e152bbd63aafb8 (Wave 7 통합 이후 #1602 반영 상태). 이전 수정의 read queue를 유지. beginMutation/beginScopedMutation에서 revision/owner/slot 변경 signal 전에 비통지 mutationGate 예약, 등록 도중 owner forget 또는 token retirement 관측 시 토큰을 반환하지 않고 full refresh. 동기 terminal 재진입을 같은 token에서 중복 거부, 다른 서비스는 한 terminal result를 FIFO로 보존하여 outer cleanup 이후 처리. scope별 비동기 동시 작업은 유지. 실제 CLI/daemon action 재시도 없음. pump가 mutation boundary를 통과하지 않도록 방어. #1557 PowerPolicyState와 별개 shared lease 경계.

실제 QML 함수 V8: 신규 fixture baseline 1 pass/4 fail → candidate 5 pass/0 fail (24 assertions), 기존 #1602 read-queue regression 5 tests/27 assertions pass. Qt Python 2개 추가(미실행). 전체 Qt/Quickshell/실기기 미실행, Draft.

자체 리뷰 후속: non-notifying mutationGate를 public canBeginScopedMutation UI binding predicate에서 제거하고 실제 registerMutation에서 검사한다. 동일 owner의 중첩 terminal이 다른 scope를 이미 제거했을 때 forget의 stale key도 안전하게 건너뛴다. 두 신규 회귀에서 초기 candidate 2 fail → 최종 7/7 tests, 30 assertions; 기존 read queue 5/5 tests, 27 assertions. Qt runtime 여전히 미실행.
