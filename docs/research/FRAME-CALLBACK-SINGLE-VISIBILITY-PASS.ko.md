# 프레임 콜백 visibility 단일 순회

Smithay Window/LayerSurface send_frame은 각 surface tree에 primary scanout 또는 throttle 조건을 적용한다. 기존 렌더 프레임은 send_occluded_frames를 먼저 호출하고 동일 창/레이어 visibility를 다시 평가했다. 이제 렌더 프레임에서 창 및 layer를 한 번만 순회하고 동일한 visibility 조건으로 기존 primary closure 또는 None closure를 선택한다. idle heartbeat용 send_occluded_frames는 변경하지 않는다. lock surface와 pointer overlays도 동일 경로를 유지한다. 창/레이어 개별 surface callback timestamp, 1초 throttle, viewport/overview/lock 조건은 변경하지 않는다. 서로 다른 surface tree 간 호출 순서만 바뀌며 wl_surface.frame의 동일 surface 순서는 Smithay가 유지한다.

공식 참고:
- Wayland wl_surface.frame: https://wayland.freedesktop.org/docs/html/apa.html#protocol-spec-wl_surface-request-frame
- Smithay send_frame: https://smithay.github.io/smithay/smithay/desktop/struct.Window.html#method.send_frame

검증: 독립 V8 모델 637923개 surface 조건에서 기존/변경 콜백 적격 여부 일치, visibility 평가 1275846→637923회. 이는 실제 compositor wall-clock 측정이 아닌 구조적 연산량이다. 실제 headless viewport/strip 회귀에 보이는 창의 연속 콜백과 숨은 창의 throttle 공존 검사를 추가했다. Rust/Wayland 런타임이 없어 cargo/headless 실행은 CI 필요. #1597의 idle maintenance 동작을 보존한다.
