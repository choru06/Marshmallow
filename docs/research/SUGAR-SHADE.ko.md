# Sugar Shade — 필요할 때만 그림자 렌더러 생성

기준 main 1199a3e6a600bcc38a12ead63092616beeb23bd9. 기존 SurfaceShadow의 Loader는 실제 표시·강도·품질과 무관하게 raster Canvas 또는 9개 scene graph Rectangle을 생성한다. 기존 정책은 paint만 억제하며 객체 생성은 막지 않았다.

- Qt [Loader](https://doc.qt.io/qt-6/qml-qtquick-loader.html)와 [Qt Quick 성능 가이드](https://doc.qt.io/qt-6/qtquick-performance.html)에 맞춰 실제 요청이 있을 때만 sourceComponent를 선택한다. MaterialSurface의 기존 next-turn 첫 사용 전략과 일치.
- 기존 backend 캐시를 동일 mode의 숨김·zero strength·simple 품질 변경에서 재사용. 숨겨진 backend 변경은 reveal 시에만 반영하며 stale mode의 paint를 허용하지 않는다.
- scene graph의 elevation 계산은 요청되는 경우에만 수행하고 계산 결과를 공유한다. 기존 그림자 band, 색, offset, padding, depth 및 shader 정책은 유지.
- 실제 생산 QML 함수 및 이전 eager source binding을 실행한 동기 harness: 기존 1/5 → 후보 5/5 (44 assertions). 실제 Qt Quick Test에는 숨김/강도 0/취소/동일 캐시/숨겨진 backend 변경을 raster 및 geometry 양쪽에서 검증하도록 추가.
- Qt 및 Wayland 런타임 부재로 실제 생성 비용, 최초 그림자 프레임, 성능·렌더링 확인은 미완료. 최초 표시가 다음 Qt timer turn까지 지연될 수 있으며 부하에 따른 실제 지연은 별도 측정해야 한다. CI 전 draft.
