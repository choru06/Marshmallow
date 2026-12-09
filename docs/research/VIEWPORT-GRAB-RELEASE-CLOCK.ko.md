# 뷰포트 모션: 입력 grab 해제 프레임의 시간 경계

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. 기존 viewport slide/strip settle은 grab 중 offset을 freeze하지만 매 dispatch의 tick만 갱신합니다. 이벤트 루프가 idle 상태에서 250ms 후 release를 받으면 grab이 이미 해제되어 그 250ms를 전환 경과시간에 포함합니다. 180ms slide는 첫 release frame에서 곧바로 끝나며 입력 local coordinate가 크게 뛰는 문제가 있습니다.

공통 AnimationClock은 현재 또는 직전 sample이 grab 중이면 delta=0을 반환합니다. 첫 release frame은 이전의 표시된 offset 유지, 다음 정상 frame부터 진행. 새 전환의 clock은 새로 초기화; 기존 논리 geometry와 render/hit-test shared offset 유지. 포인터 및 터치 모두 기존 grab 판정 재사용. 추가 타이머/렌더 부하 없음. 같은 dispatch 안에서 끝난 grab은 독립 표시 sample이 없으므로 별도 pause 처리하지 않습니다. #1523 설정 변경과 #1489 secondary recovery는 별도 경계.

순수 clock 회귀(1/16/250/500/30000ms gap), TestServer 실제 pointer grab viewport/strip 회귀 추가. Rust/Qt/GPU 로컬 미설치, 실제 cargo/실기기 실행 필요.
