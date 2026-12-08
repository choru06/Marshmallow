# Syrup Level — 액체처럼 이어지는 조작

음량·밝기 공통 LevelBar의 실측값과 페인트 좌표계를 분리한다. 정규화된 논리 위치 하나만 보간하고 픽셀 크기는 직접 계산한다. 드래그·숨김·비활성·방향 변경에서 이전 보간을 중단한다. RTL에서는 채움, 클릭, 드래그 방향, 그립 및 양쪽 레이블의 위치를 함께 반전한다. 포인터 접촉 중 다른 키·접근성 step·휠 누적이 섞이지 않게 한다. 기존 장치 echo/취소/전송 정책은 유지한다. 그립의 변형은 기존 stretch와 공간 모션 허용 정책에 따르며 투명도 줄이기에서 장식은 끈다.

검증: 실제 변경 LevelGeometry.js와 신규 테스트의 본문을 JS 런타임에서 실행해 37704개 단언 통과. 기존 CI node --test tests/test_*.js 및 Qt LevelBar 테스트에 연결. RTL 입력, 직접 페인트, 입력 소유권, 투명도 정책에 대한 실제 QML 테스트 추가. 로컬 Qt/Wayland 부재로 실제 UI·GPU·입력 지연 미측정.

자체 리뷰: 기존 tst_accessibility의 reduced-motion held marker(26px)는 의미 상태 표현이므로 즉시 유지한다. 공간 모션 허용 시에만 레시피 stretch의 크기로 변형하며, reduced-motion에서 크기 애니메이션은 없다.
