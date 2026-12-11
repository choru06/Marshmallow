# 부위별 광학 렌더 증거

기존 Atelier paired fixture는 전역 광택과 레시피 적용은 검사하지만 surfaceOptics의 역할별 실제 렌더 차이는 직접 검증하지 않았다. 기존 CI 아티팩트 #1828 (run 48435281253)는 세 시나리오 PNG 및 빈 binding_errors를 보존했지만 baseline/candidate의 기존 장면 PNG가 동일했다. 새 기능의 픽셀 비교를 대신할 수 없다.

새 독립 fixture는 실제 Config와 MaterialSurface 네 개를 같은 푸딩 재질 및 고정된 위치/크기로 렌더링한다. 밝은 화면, 어두운 화면, 고대비+투명도 감소 각각에서 네 역할의 광택/질감 중 하나를 명시적 0으로 조정하고 다시 상속(-1)으로 복원한다. 저장은 각 수정당 정확히 1회이며 전역 65/75 값은 유지한다. 실제 Canvas의 gloss/texture를 읽고 역할별 RGBA crop의 픽셀 차이를 센다. 일반 정책에서는 고른 영역만 달라지고 다른 세 영역은 같아야 한다. 고대비에서는 마감 raster가 요청되지 않아야 하며 모든 crop이 동일해야 한다. 복원 후 전체 역할 영역이 초기값과 정확히 일치해야 한다.

기존 CI의 별도 baseline/candidate checkout으로 실행하고 역할별 PNG, paint notification 수, readback 및 8회 timing 분포를 보존한다. 렌더 안정화를 위한 대기는 timing에 포함하지 않으며 이는 Qt software offscreen readback, GPU/frame latency가 아니다. 표본 8개이므로 tail 값은 탐색적 지표다. 실제 초기 artifact와 새 fixture CI는 구별한다. 새 fixture의 Qt 실행 결과는 PR CI 확인 전 미검증이다.

재현: `python tests/render_role_optics.py --repo . --candidate --output-dir /tmp/role-optics` (기존 Atelier fixture와 동일 PySide6-Essentials 및 qml_fixtures 환경).
