# Sugar Reference Continuity — 필터가 이미지 객체를 폐기하지 않도록

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 실제 #1700 native-reference CI run 48297892094, job 148282039931: test_board_qml.py line 214의 referenceCard0 객체 동일성 실패. query='other.png'로 첫 카드를 숨긴 뒤 query=''로 되돌리는 동안 기존 filtered model이 delegate를 삭제하고 재생성했다. 이전 metadata/preview 변경과 달리 필터에서는 실제 DB 삭제가 없었다.

- 모델의 존재는 전체 board id 집합, 시각/입력/접근성은 cardPresented 역할로 독립. 필터는 필요한 bool 역할만 바꾸고 카드의 이미지·객체·인덱스 유지.
- 숨긴 카드의 hit/focus/접근성 차단. 복원 시 새 카드 생성이나 source 재할당 없음. 실제 삭제 및 보드 교체는 기존 keyed diff로 구조 변경. 숨은 상태의 실제 preview 변경은 새 source로 갱신.
- 지연된 drag commit은 board 및 filter revision과 현재 visible ID를 확인. 사용자 필터 변경 이후 이전 좌표를 재사용하지 않음.
- 메모리 tradeoff: 기존 최대 64개 board-owned delegate/이미지 유지, 필터가 메모리를 해제하는 기능은 아니다. 숨긴 항목은 scenegraph paint에서 제외. GPU 메모리/시간 실측 미확인.
- 실제 production QML syncCards와 ListSync.js, 동일 기존+신규 테스트 본문 V8 RED 1 실패→GREEN 512250 assertions. 실제 Qt 회귀에 필터 전후 identity/visibility/focus를 추가. Qt CI 미확인. Board 저장소/PNG 연산 변경 없음.
