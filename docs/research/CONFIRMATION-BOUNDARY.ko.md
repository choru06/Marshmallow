# Confirmation Boundary — 공통 인라인 확인/펼침

보이지 않거나 비활성화된 확인 영역의 미확정 destructive action을 취소하고, 재표시할 때 이전 질문을 되살리지 않는다. ask 중복은 epoch나 deadline을 변경하지 않으며 누른 시점과 현재 epoch가 다르면 click을 거부한다. 취소·확인 버튼은 실제 텍스트 폭에 따라 가로/세로 reflow하며 동일 객체와 포커스를 유지한다. 일반 펼침 영역은 논리 open을 보존하고 숨김에서 모션만 정착한다. RTL chevron과 접근성 제외 정책 일치. 기존 HIG QML 테스트에 숨김/비활성/좁은 화면/콘텐츠 유지 회귀 3건 추가. Qt 런타임 미실행.