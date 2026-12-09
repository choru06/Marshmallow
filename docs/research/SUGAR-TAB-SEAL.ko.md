# Sugar Tab Seal — 선택의 촉각적 각인
기준 8c1df618aee53ad01af8330087ff28e29db6db86. Gallery 및 메모/휴지통·정렬 탭의 공통 MallowTabButton은 기존 checked 배경/텍스트 색만 바뀌므로 선택과 hover를 색 외 형상으로 구별하기 어렵습니다. 기존 입력 영역·레이아웃·TabBar checked 계약을 유지하며 하단 패딩에 3px 둥근 설탕 각인을 넣습니다. 기존 pressure progress로 폭 24→30px, 즉시 checked marker, reduced/high contrast/disabled 시 정적. 레이블과 같은 대비 검증 토큰, 별도 타이머·Canvas·레이어 없음. 극단적으로 작은 padding에서는 marker를 숨깁니다.
실제 기준에는 marker가 없음(RED), 후보 QML 함수 V8 4704 경계 조합 및 3 policy 사례 통과. Node 및 Gallery Qt 회귀 추가. 실제 QML 실행/CI/시각 증거 전 Draft.


## Wave 4B 통합 검증 (2026-12-09)

HEAD의 disabled checked 테두리, pressure motion, 키보드 실행과 theme ink 계약을 유지했다. 새 Qt 회귀에서는 background의 Python wrapper를 유지해 자식 item 검사 중 조기 해제를 방지했다. Node 2개(4704 경계 조합 및 motion policy), Qt 선택/키보드/고대비/disabled 회귀 통과. Qt 6.12.1 offscreen/software에서 Gallery 560×760의 밝은/어두운 모드를 실제 렌더링하고 각인을 육안 확인했으며 양쪽 QML 경고는 0개였다. 물리 화면/Wayland compositor 검증은 하지 않았다.

전체 `test_qml.py` 201개가 451.751초에 통과했다. 확대 검사 중 디스크 테스트 대기 함수의 부모 없는 활성 타이머가 worker-thread GC에서 파괴되는 Qt 진단과 SIGSEGV를 재현했다. 소유 테스트 파일 안에서 대기 loop/timer를 host의 owner-thread 수명에 연결하고, 대기 종료 시 timer 정지·loop deferred deletion을 수행해 전체 회귀를 통과시켰다.
