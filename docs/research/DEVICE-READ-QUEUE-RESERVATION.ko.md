# 공유 기기 상태 read queue의 원자적 소비

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. DeviceState.pump는 activeRead를 게시한 후 pending/pendingFull을 각각 지운다. 동기 Qt signal handler가 mutation을 시작하거나 full refresh를 큐에 넣으면 이전 pump가 후속 요청을 지울 수 있다. BridgeProcess.start가 false이면 activeRead도 영구 잔류한다. 두 bool writer를 0/1/2 단일 queue 상태로 교체, non-notifying launch gate, generation/radio snapshot 고정, start 실패의 slot 반환 및 full recovery. 일반 timer/명시적 refresh를 재시도 경로로 유지해 tight loop 없음. 별개 service scoped write 동작 유지. provider loss 후 이미 진행 중이던 full mutation 성공은 새 fallback을 소비하지 않도록 mutationRevision을 비교한다. 기존 정책처럼 정상 full mutation은 queued read를 만족한다.

검증: 실제 QML 함수의 V8 대역 실행, main 1 pass/4 fail -> 후보 5 pass/0 fail, 27 assertions. reader registration 중 mutation, start rejection, glance dequeue 중 full request, provider loss/full completion, 일반 full mutation. 실제 Qt Python regression fixture 2개 추가; PySide6/Quickshell 미설치로 Qt/Node 전체/실기기 미실행. #1557 PowerPolicyState의 lease intent와 별개 DeviceState 경계. Draft.

후속 self-review: read queue만 원자화해도 write registration의 revision/owner/token 신호 중 같은 scope나 exclusive 요청이 중첩될 수 있다. registration gate와 token별 retirement guard 추가. forget은 owner 제거 시 아직 token이 게시되기 전에도 등록을 폐기; token 게시 직후 제거도 0 반환. 독립 scope의 정상 동시 실행은 유지한다. read completion의 중복 호출과 write transition 동안의 stale reset 차단. 추가 V8 회귀 이전 PR 5/9, 개선 9/9, 55 assertions. 실제 Qt fixture 한 개 추가(미실행).
