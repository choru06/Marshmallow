# 정밀 조절 입력과 설정 트랜잭션

## 문제
볼륨·밝기 LevelBar는 angleDelta만 소비하므로 pixelDelta 중심의 고해상도 장치에 불리하고, 한 조작의 잔여량이 다음 조작으로 넘어갈 수 있었다. AdjustRow는 지연된 release 처리 중 다른 설정 키나 범위로 바뀐 경우 이전 접촉을 안전하게 폐기하는 계약이 부족했다.

## 구현
- Qt가 제공한 pixelDelta 벡터가 존재하면 우선하고, 그렇지 않을 때 angleDelta를 사용한다. 40 logical px 또는 120 angle units가 한 단계다. 40px은 제품 감도 정책이며 물리 단위가 아니다.
- 장치, 축, 단위, 방향 반전 정책, 입력 방향이 달라지면 잔여량을 초기화한다. WheelHandler 비활성(0.25초 idle timeout), 대상 변경, 포커스 상실, 새 접촉에서도 초기화한다. 한 이벤트는 최대 8단계이며 초과 샘플의 잔여량은 폐기한다.
- 수정 키나 버튼이 눌린 휠 이벤트는 조절기로 처리하지 않는다. 키패드 보조 플래그는 허용한다. Qt의 기본 WheelHandler 방향 필터는 유지하므로 모든 수평 이벤트가 전달된다는 의미는 아니다.
- 증분의 기준을 from으로 통일하며 미확인 쓰기 목록의 동일 값 중복 저장을 방지한다. 숨김·비활성화·최소화 상태에서는 설정을 쓰지 않는다.
- AdjustRow 접촉 시작 시 설정 키·범위·간격·미러링·유효 폭·핸들 폭을 스냅샷한다. 계약 변경, passive grab 취소, 포커스 상실은 현재 세대를 무효화한다. 이전 계약이 복구돼도 같은 접촉은 재활성화하지 않는다.
- 지연 release/복구는 컴포넌트 소유 Timer로 처리하고 접촉 세대를 대조한다. 새 접촉이 먼저 시작하면 아직 확정되지 않은 이전 release는 폐기한다. 일반 좌우 화살표도 명시적인 조절 경로로 전달하고 접촉 중에는 차단한다. Home/End는 스텝 격자와 무관하게 정확한 끝값을 선택한다.
- 유효하지 않은 범위는 슬라이더 입력을 차단한다. 취소된 미확정 값은 보고된 값으로 되돌린다.

## 검증
- Node v22.16.0에서 실제 실행: `node --test tests/test_precision_level_input.js tests/test_level_geometry.js` → 10/10. 소스와 테스트, loader의 Git blob SHA를 원격 커밋과 대조했다.
- 신규 65,536개 휠 샘플 및 기존 100,000개 각도 샘플의 보존/범위 불변식, 10,000개 중복 쓰기 시퀀스를 확인한다.
- `test_adjust_foam.js` 5/5: 실제 QML 함수·핸들러 추출 및 V8 VM 대역으로 실행했다. Qt 통합 테스트와는 구별한다.
- Qt Quick Test: 휠 잔여량/장치 교체, 설정 키·범위 교체, 접촉 중 키보드 중재, 비정렬 최대 끝점 회귀를 작성했다. 현재 환경에 Qt 런타임이 없어 미실행이며 CI에서 검증해야 한다.
- 실기기 감도, 운영체제별 wheel phase, 플랫폼의 device identity 제공, 촉각·지연은 별도의 검증 대상이다.

참조: https://doc.qt.io/qt-6/qml-qtquick-wheelhandler.html , https://doc.qt.io/qt-6/qml-qtquick-wheelevent.html , https://doc.qt.io/qt-6/qml-qtquick-controls-slider.html .
