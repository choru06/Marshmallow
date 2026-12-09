# 뷰포트 밖에 주차된 창의 프레임 콜백 복구

기준 16a4d8c568bd56edc8df0052e80f53591b2b710f. Wayland [wl_surface.frame](https://wayland.freedesktop.org/docs/html/apa.html)에서는 숨은 surface에 정상 속도의 callback을 강제하지 않지만 Marshmallow는 lock/Overview에서 1초 throttle로 제한된 진행을 제공하고 있습니다. 기존 render::window_visible_in_scene은 viewport/strip hidden tile도 분류하지만 250ms maintenance의 service_occluded_frames는 lock/Overview에만 진입합니다. 숨은 tile callback-only commit이 throttle 만료 전에 처리되면 이후 출력이 idle이 되어 다음 callback이 정체됩니다.

기존 maintenance 진입 조건에 active viewport layout을 포함(continuous strip도 viewport_enabled). 기존 scene visibility, Smithay per-surface throttle 및 모든 visible callback 경로는 그대로. 새 타이머/강제 repaint 없음. 일반 floating workspace의 기존 idle fast path 유지. 이미 있는 #1489 secondary recovery와 같은 파일의 다른 독립 함수 수정; 통합 시 둘 다 보존 필요.

headless integration test는 viewport/strip 각각 1 column, 두 실제 Wayland 클라이언트, focus 이동 후 숨은 창의 연속 callback 두 건을 display.sync 없이 읽고 간격 >=1000ms 검증. 기존 render visibility/throttle 및 event loop heartbeat를 정적으로 확인했으나 Cargo/Rust runtime 및 실제 Wayland 테스트 실행하지 못함. Callback latency 실제 계측 및 viewport의 background CPU 비용 검증 필요.
