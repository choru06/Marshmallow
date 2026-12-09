# 공통 키보드·컨트롤러 선택 계약

기준 `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. TouchButton은 기존 SemanticKeys를 사용하지만 ListRow는 Return/Enter만, Segmented는 별도 Return/Enter 처리만 제공한다. Qt.Key_Select의 공통 컨트롤러 계약을 설정 행과 선택 그룹에도 적용한다. 방향키/Home/End/Space/수정 키의 기존 정책 유지, autoRepeat 및 release 소비를 동일하게 처리한다. 새 입력 handler 종류/타이머/렌더링 없음.

생산 QML 핸들러 본문 및 기존 SemanticKeys 실제 JS로 V8 기준 1/2 → 후보 2/2, 1286 assertions. 독립 Qt fixture의 Select/Return/Enter 및 radio 방향키 회귀 추가. #1685의 ListRow 모션 변경과 별도 hunk이나 통합 시 확인 필요. Qt/CI 미실행.