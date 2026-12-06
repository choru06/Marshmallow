# VKMS를 이용한 DRM/KMS 검증

Stage 1의 실제 atomic commit 및 page flip 이벤트 경로를 검증하는 수동 통합 시험입니다. 가상 KMS 장치를 가진 **전용 Linux 테스트 VM**에서만 실행합니다. 일반 데스크톱의 GPU를 사용하지 마십시오.

1. Linux 커널에 VKMS 모듈이 있는지 확인한 뒤 테스트 VM에서 `sudo modprobe vkms`를 실행합니다.
2. `/sys/class/drm/card*/device/driver` 및 `--probe-drm` 출력으로 VKMS card와 connector를 확인합니다. card 번호와 connector 이름을 가정하지 않습니다.
3. `cargo build --locked --manifest-path compositor/Cargo.toml`로 빌드합니다.
4. 예를 들어 VKMS가 card1, Virtual-1인 경우:

```sh
compositor/target/debug/marshmallow-compositor --probe-drm /dev/dri/card1
compositor/target/debug/marshmallow-compositor --test-drm /dev/dri/card1 Virtual-1
compositor/target/debug/marshmallow-compositor --verify-vkms /dev/dri/card1 Virtual-1
```

장치 접근 및 KMS commit 권한이 있는 테스트 계정이 필요합니다. 이미 사용 중인 장치에 강제로 DRM master를 획득하지 않습니다. 실제 모드 설정 경로는 커널 드라이버 이름이 정확히 vkms이고 CRTC, plane, connector가 비활성인 경우만 허용합니다. 테스트 VM의 다른 디스플레이 서버가 같은 VKMS 장치를 사용하지 않아야 합니다.

성공 기준: TEST_ONLY 통과, 초기 modeset, 두 XRGB8888 framebuffer 간 3회 nonblocking page flip, 각 completion의 CRTC/sequence/timestamp/plane FB 일치, 최종 output disable 및 임시 객체 해제. 이벤트 대기는 각 flip당 최대 3초입니다. 실패 시 nonzero exit status 및 cleanup 오류를 확인합니다.

이 시험은 물리 GPU 성능, GBM/EGL, libseat 또는 실제 Wayland scene의 native scanout을 검증하지 않습니다. GitHub 기본 CI는 컴파일/단위 시험만 실행하며 VKMS 실기기 시험은 별도 환경이 필요합니다.

## 실제 Wayland 장면 연동 시험

`--backend headless --no-autostart --vkms-output PATH CONNECTOR` 옵션은 실제 Wayland 서버를 실행하고 Pixman으로 합성한 화면을 XRGB8888 이중 framebuffer에 복사해 VKMS에서 표시합니다. 출력 크기/주사율은 DRM mode에서 선택합니다. 다른 GPU나 활성 VKMS는 거부하며, 기본 headless 동작에는 변화가 없습니다.

```sh
MARSHMALLOW_TEST_VKMS_DEVICE=/dev/dri/card1 \
MARSHMALLOW_TEST_VKMS_CONNECTOR=Virtual-1 \
cargo test --locked --manifest-path compositor/Cargo.toml --test headless \
  vkms_scanout_presents_real_wayland_commits -- --ignored
```

시험은 실제 Wayland 클라이언트의 색상 변경 commit 3회, frame callback 및 정상 종료를 검증합니다. scanout 경로 자체에서 page flip completion 및 plane framebuffer 일치를 검사하며 오류 시 서버를 종료합니다. 테스트 실행 계정에는 해당 VKMS 장치 접근 및 KMS 권한이 필요합니다. 수동 시험이므로 기본 CI에서 건너뜁니다. 이 단계의 live scanout은 calloop의 DRM fd readiness 이벤트로 completion을 처리합니다. 한 번에 한 프레임만 in-flight이며 3초 watchdog timeout에서 안전 종료합니다. wp_presentation은 해당 제출의 feedback만 보관했다가 완료 시 전달하고, 커널이 monotonic timestamp를 지원하면 이를 사용하며 그렇지 않으면 compositor monotonic clock으로 대체합니다. VKMS는 물리 하드웨어가 아니므로 HW_CLOCK/HW_COMPLETION은 주장하지 않습니다. 통합 시험은 presentation sequence 증가도 검사합니다. 별도의 --verify-vkms 진단 명령은 여전히 동기 방식입니다. libseat/libinput/GBM/EGL 및 하드웨어 cursor는 아직 미지원입니다.
