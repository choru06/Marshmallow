# Sugar Pearl Phase — 크기에 독립적인 탄성 스위치

기준 `ea85ec5a15775cec6fbdb750ffbe4d824bf0d967`. 기존 ListRow knob의 x는 물리 pixel 단위의 Behavior로 움직이고 track의 기하가 바뀔 때 Qt.callLater로 정착한다. 진행 중인 스위치가 화면 회전/레이아웃에 맞춰 좁아지면 과거 x를 새 track에 적용한 다음 snap하여 기존 탄성 시간축을 잃는다. 제거된 delegate의 지연 호출 위험도 있다.

기존 모션 recipe의 단일 clock을 무차원 논리 phase(0..1 + 제한된 overshoot)로 바꾸고 실제 x와 foam contour는 현재 track에서 계산한다. RTL 변화/정책/숨김/disabled에서 기존처럼 즉시 정착. 상태/접근성/클릭/기하 budget 및 면적 보존 유지. 새 애니메이션 수 0(Behavior 교체), 타이머/노드 0, 지연 호출 제거.

검증: 기존/신규 JS 본문 V8 RED 1 → GREEN 5/5, 207818 assertions. Qt 실제 ListRow에서 고정된 중간 phase의 52/32/16/80px resize 재투영 회귀 추가, 기존 click/reversal/hidden/reduced motion 테스트 유지. Qt 및 전체 CI 미실행.