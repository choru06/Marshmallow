# Sugar Track Boundary — 미디어 위치의 서로 다른 좌표계 분리

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 일반적인 동일 곡 내 위치 변경은 기존 짧은 glide를 유지하지만, 새 곡·플레이어·길이 변경은 다른 좌표계이다. 기존 MediaSeekBar는 편집 중일 때만 duration 변경을 처리하고 idle 상태의 track 교체에서 이전 곡의 paintedPosition을 새 곡에 보간한다. 같은 event loop 안에서 metadata와 position이 순서대로 도착하면 서로 다른 곡을 잇는 가짜 seek처럼 보인다.

새 좌표계 변경 시 오래된 edit을 폐기하고 기존 position/pressure writer를 정착시킨다. 한 번의 소유된 0ms coalescer 동안 actual playhead/duration을 직접 반영한다. 새 press는 즉시 coalescer를 폐기하고 현재 좌표계의 input plane을 소유한다. 새 애니메이션·렌더 노드 없음, 항상 도는 타이머 없음. 취소/동일 곡 seek/저장 경로 변경 없음.

생산 QML 핸들러와 함수 추출 V8 RED 3 → GREEN 3/3, 26 assertions. 실제 Qt 회귀에서 곡과 길이 변경, 동일 곡의 glide, 새 press를 검사. Qt/CI/실제 캡처 미실행.