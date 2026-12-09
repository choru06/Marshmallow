# Audio device selection transaction

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. AudioDeviceState의 pending/message/timer 변경은 동기 QML signal을 발생시킨다. 기존 check/clear는 아직 preference write가 시작되지 않은 요청을 폐기할 수 있고 기존 select는 이후 분리된 node에 write하거나 nested selection의 timer를 덮는다. 방향별 non-notifying gate 및 immutable request identity, 관측된 node loss의 비가역 retirement, timer 정리 후 pending 해제를 적용. 다른 방향은 동시 작업 가능, 일반적인 후속 선택은 여전히 이전 요청을 교체 가능. 기존 VolumeState의 quick selection 정책을 상세 panel의 독립 경계에 적용. #1604 표시 이름 변경과 별개이며 AudioDeviceLogic 변경 없음.

실제 QML 함수 V8 harness 기존 8 pass/3 fail → 후보 11 pass/0 fail, 88 assertions. Qt fixture 1개 추가. Qt/실 PipeWire 미실행; Node 전체 미실행. Draft.
