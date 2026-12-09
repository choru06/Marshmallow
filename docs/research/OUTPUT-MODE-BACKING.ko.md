# Output Mode Backing — 발표된 모드와 실제 렌더 타깃 일치

기준 main `89803b18d0a8aba6cf74be668e802a0a3b59988d`. 새 TOML output 설정은 논리 Mode만 갱신한다. 가상 출력의 Pixman/GLES framebuffer는 초기 크기이고 FramePacer는 초기 refresh로 남는다. VKMS/DRM lease 및 winit도 native 판정만으로 다른 모드를 허용했다. 이 경우 compositor가 실제 지원하지 않는 해상도·주사율을 보고할 수 있다.

- KMS(일반, VKMS, lease, suspended) 및 winit은 실제 backend resize/modeset 없이는 다른 mode를 발표하지 않음. scale/transform/position 정책은 기존대로.
- 순수 headless는 먼저 새 Pixman/GLES buffer를 할당하고 성공한 경우에만 mode 게시. 최대 16M pixels(기존 screenshot budget과 동일). 실패하면 기존 mode/target/pacer 유지. 현재 geometry로 damage reset.
- 실제 프레임 주기를 변경하고 이미 예약된 timer는 최신 slower deadline을 재검사한다. 새 타이머 중복 없음. 기존 더 늦은 timer가 한 번 늦게 발화할 수는 있음.
- TestServer에서 실제 output mode 전환, render_frame 및 screenshot bytes, 과대 요청 이후 이전 모드 유지 검증 추가. FramePacer에서 예약된 timer의 slower period 검사 추가.
- 이 PR은 TOML 경로만 다룬다. wlr output management는 별도 #1683의 수정 영역이다. 로컬 Rust/Cargo 부재로 컴파일/실행 미확인; 실제 compositor CI 필요.
