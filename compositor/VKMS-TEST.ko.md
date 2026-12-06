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
