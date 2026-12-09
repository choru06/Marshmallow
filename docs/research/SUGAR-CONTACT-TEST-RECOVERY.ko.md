# Sugar Contact Test Recovery — 실제 입력과 캡처 디코드 검증 복구

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. #1717 Qt 6.10 job 148696150759의 4개 연쇄 실패를 분석했다. test_focus_reveal_waits_for_last_contact가 실제 token-based ScrollContactLock에서 반환값을 버리고 releaseScrollLock() 두 번을 호출한다. 생산 ScrollContactLogic.release는 무효 토큰을 거부하므로 이후 테스트에 두 개의 stale lease가 남는다. 이후 pointer test에서 실제 3 vs 기대 1이 관측되었다.

- 반환한 두 token을 저장하고 2→1→0의 실제 잠금 수를 검증. try/finally로 실패 경로에도 소유권 반환. pointer release도 finally.
- 키보드 reveal은 기존 동일한 화면 기하 assertion을 bounded tryVerify로 측정. 테스트 시간 고정 sleep에 의존하지 않음.
- #1719 everyday job 148699616919에서 캡처 실제 이미지 status private C++ enum 변환 실패. 실제 Image.Ready 기반 semantic bool을 production save/drag/overlay에 공통 사용. PySide는 bool로 검증하며 실제 decode 완료 후 동일한 좌표·크기 변경·저장 회귀를 진행. 늦게 도착한 preview는 false 확인.
- 실제 production JS lease 상태 RED(2 stale)→GREEN(0, unlock) 재현. Qt 6.10/6.12 및 capture Python suite 미실행, CI에서 검증. 네 실패 전부의 통과를 사전에 단정하지 않는다.
