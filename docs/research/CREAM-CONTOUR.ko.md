# Cream Contour — 네이티브 앱 입력 웰

기준 main `6e0fc25924f6a6250a04f371ccce7c80951d0bc1`. 기존 MallowInputWell은 상하 그라디언트만으로 깊이를 표현한다. focus/blur는 단일 lip clock을 쓰지만 live duration이 동일 theme 객체에서 바뀌거나 페인트 면적이 8px 미만이 되면 이전 writer를 정리하지 못한다. 색상만 바뀌어도 onThemeChanged에서 불필요하게 시각 상태를 snap한다.

공통 HIG의 상단 광원과 의미 있는 즉시 outline을 유지한다. 상·하·좌·우의 매우 얕은 확산광을 같은 논리 px 깊이에서 계산하고, 좁거나 작은 영역에서는 안전하게 제한한다. 기존 재질 strength 및 고대비/투명도/저품질 정책, read-only, reduced motion을 그대로 사용한다. 색상·라운딩만 변경될 때 현재 모션을 유지하며 실질적 정책 변경에서만 writer를 종료한다. 추가 clock/Canvas/셰이더/레이어 없음. 실제 텍스트·선택·IME·포커스 소유권은 Qt 컨트롤에 남는다.

검증: 생산 QML 메서드 및 테스트 본문 V8 RED 2 → GREEN 5 / 5289 assertions. native real Qt 회귀와 기존 paired Gallery evidence에 실제 입력 focus/rest/recovery PNG/영상 및 별도 field dispatch/frame cadence 시나리오 추가. 아직 Qt/실기기 및 실제 측정은 확인하지 못했다. `tests/render_mallowkit_touch.py`의 offscreen software 수치는 GPU render time이나 input-to-photon이 아니다.
