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
cargo test --locked --manifest-path compositor/Cargo.toml --test multi_output \
  vkms_scanout_presents_real_wayland_commits -- --ignored
```

시험은 실제 Wayland 클라이언트의 색상 변경 commit 3회, frame callback 및 정상 종료를 검증합니다. scanout 경로 자체에서 page flip completion 및 plane framebuffer 일치를 검사하며 오류 시 서버를 종료합니다. 테스트 실행 계정에는 해당 VKMS 장치 접근 및 KMS 권한이 필요합니다. 수동 시험이므로 기본 CI에서 건너뜁니다. 이 단계의 live scanout은 calloop의 DRM fd readiness 이벤트로 completion을 처리합니다. 한 번에 한 프레임만 in-flight이며 3초 watchdog timeout에서 안전 종료합니다. wp_presentation은 해당 제출의 feedback만 보관했다가 완료 시 전달하고, 커널이 monotonic timestamp를 지원하면 이를 사용하며 그렇지 않으면 compositor monotonic clock으로 대체합니다. VKMS는 물리 하드웨어가 아니므로 HW_CLOCK/HW_COMPLETION은 주장하지 않습니다. 통합 시험은 presentation sequence 증가도 검사합니다. 별도의 --verify-vkms 진단 명령은 여전히 동기 방식입니다. libseat/libinput/GBM/EGL 및 하드웨어 cursor는 아직 미지원입니다.

## 독립 EGL/GLES 오프스크린 렌더러

기본 `--backend headless`는 기존 Pixman CPU 합성입니다. `--headless-gles`를 추가하면 호스트 Wayland/X11 창 없이 독립 EGL context 및 GPU renderbuffer로 동일한 Wayland scene을 합성합니다. 기본 EGL 장치는 Mesa surfaceless 플랫폼이 선택하며 소프트웨어 렌더링일 수 있습니다. 실제 render node를 지정하려면 `--render-node /dev/dri/renderD128`을 추가합니다(실제 장치 경로로 바꿔 사용). 일치하지 않거나 초기화할 수 없으면 오류로 종료하고 몰래 CPU로 fallback하지 않습니다.

```sh
marshmallow-compositor --backend headless --headless-gles --no-autostart --exit-after 3 --screenshot /tmp/mm-gles.png --screenshot-after 1
```

EGL이 지원하는 dma-buf import format이 있는 경우에만 해당 global을 광고하며 실제 GPU import 성공 여부에 따라 수락합니다. render node를 확인하면 기본 feedback을 함께 등록합니다. `--vkms-output PATH CONNECTOR`와 함께 사용하면 EGL 합성 결과를 RGBA8로 읽고 XRGB8888로 변환한 뒤 기존 비동기 KMS flip 경로에 전달합니다. VKMS는 계속 전용 비활성 가상 장치만 허용합니다. 이 경로는 GPU readback을 포함하므로 GBM zero-copy나 물리 모니터 출력이 아닙니다.

Mesa 소프트웨어 EGL로 실제 Wayland 앱/레이어를 합성하고 PNG의 색상과 상하 방향을 검사하는 CI:
```sh
LIBGL_ALWAYS_SOFTWARE=1 EGL_PLATFORM=surfaceless cargo test --locked --manifest-path compositor/Cargo.toml --test multi_output gles_screenshot_shows_window_contents -- --ignored --exact
```
실제 물리 render node와 VKMS를 조합한 검증은 전용 VM 또는 테스트 장치에서 별도 수행해야 합니다. EGL 초기화의 두 unsafe 호출은 Smithay display 소유권 및 이벤트 루프 단일 스레드 context 사용이라는 안전 조건을 좁은 함수에서만 허용합니다.

## DMA-BUF 직접 합성 (실험적, CPU readback 제거)

전용 테스트 VM에서만 실행:
```sh
marshmallow-compositor --backend headless --no-autostart \
  --headless-gles --render-node /dev/dri/renderD128 \
  --vkms-output /dev/dri/card1 Virtual-1 --vkms-direct
```
위 장치 경로는 예시입니다. `--render-node`를 생략하면 surfaceless EGL을 사용합니다.

이 모드는 VKMS KMS framebuffer에 연결된 두 linear XRGB8888 dumb buffer 자체를 PRIME DMA-BUF로 export하고 EGLImage/GLES renderbuffer로 bind합니다. 일반 프레임 제출 경로에 GPU readback, CPU 채널 변환 또는 CPU framebuffer 복사가 없습니다. 초기 black buffer 준비에는 CPU mapping이 사용됩니다. 두 target 모두 초기화 시 bind를 검사하고, 지원되지 않는 드라이버는 오류로 종료합니다. 자동 readback fallback은 없습니다.

GLES render fence를 export할 수 있고 plane에 IN_FENCE_FD가 있으면 atomic commit에 fence를 전달합니다. 그렇지 않으면 sync point를 CPU에서 기다립니다. 해당 fallback은 GPU 완료 대기로 이벤트 루프가 잠시 차단될 수 있습니다. Page flip completion 전에는 두 scanout buffer를 재사용하지 않습니다. 각 buffer가 몇 프레임 전에 그려졌는지(buffer age)를 기록해 Smithay damage tracker에 넘기므로, 바뀐 영역만 다시 그립니다. 처음 쓰는 buffer, damage tracker를 새로 만든 뒤(VT 복귀, KMS 오류 복구, 화면 재연결), 그리기·제출에 실패한 프레임 뒤, clear 색이 바뀐 프레임(잠금, 외형 변경)은 age 0으로 전체를 다시 그립니다. damage가 없어 아무것도 그리지 않은 프레임도 세므로 age는 실제보다 클 수만 있고, 그 경우 조금 더 넓게 다시 그릴 뿐입니다. 실기기에서 부분 갱신 화면이 깨지지 않는지와 GPU 사용량 변화는 확인하지 않았습니다.

```sh
MARSHMALLOW_TEST_VKMS_DEVICE=/dev/dri/card1 \
MARSHMALLOW_TEST_VKMS_CONNECTOR=Virtual-1 \
MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/renderD128 \
cargo test --locked --manifest-path compositor/Cargo.toml --test multi_output \
  vkms_direct_dmabuf_presents_real_wayland_commits -- --ignored --exact
```

시험은 실제 client commit, frame callback, page flip과 presentation sequence 진행 및 종료를 검사합니다. 물리 출력의 pixel readback이나 GPU 성능 측정은 아닙니다. PRIME export 및 cross-device EGL render import 지원이 필요하며 VKMS/드라이버 조합에 따라 실패할 수 있습니다. 아직 GBM allocator, tiled modifier negotiation, client direct scanout, 물리 GPU KMS, libseat/libinput은 구현되지 않았습니다.

## 물리 출력 검증: 호스트 DRM Lease (실험적)

이 기능은 독립 VT/session backend가 아니라, 신뢰할 수 있는 호스트 Wayland compositor가 wp_drm_lease_device_v1로 명시적으로 제공한 connector만 임대받아 실제 KMS 출력 경로를 검증하는 중간 단계입니다. 일반 데스크톱 모니터는 대개 lease 대상으로 광고되지 않습니다. 별도의 테스트용 디스플레이나 VR connector를 사용하십시오.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --render-node /dev/dri/renderD128 \
  --lease-output /run/user/1000/wayland-0 DP-1
```

장치/소켓/connector 경로는 예시이며 사용자가 실제 환경에서 명시적으로 확인해야 합니다. 호스트가 제공하지 않거나 같은 이름이 여러 장치에 존재하면 거부합니다. DRM lease FD를 수신한 뒤 커널 get_lease로 connector, CRTC, plane을 검사하고, 활성 상태인 출력은 거부합니다. enumeration FD는 즉시 닫고 primary node를 별도로 열거나 DRM master를 강제로 얻지 않습니다. 기존 linear dumb buffer PRIME export와 EGL render import가 모두 가능해야 하며, 미지원 시 오류로 종료합니다. Lease 취소/호스트 연결 종료 시 새 commit을 중단하고 프로세스를 실패 종료합니다. 정상 종료 시에는 output disable 이후 lease를 반환합니다. Wayland host에서 제공하는 lease는 출력 권한만 포함하며 입력 장치나 VT 전환 권한은 제공하지 않습니다.

장치가 없는 기본 CI에서는 host가 lease를 제공하지 않을 때의 거부 경로를 테스트합니다. 실제 임대 장치 테스트는 별도 실행합니다.
```sh
MARSHMALLOW_TEST_LEASE_SOCKET=/run/user/1000/wayland-0 \
MARSHMALLOW_TEST_LEASE_CONNECTOR=DP-1 \
MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/renderD128 \
cargo test --locked --manifest-path compositor/Cargo.toml --test multi_output \
  leased_output_presents_wayland_commits -- --ignored --exact
```
실제 장치에서 시험해야 하는 항목: 초기 modeset, 색상 및 방향, frame completion, lease 반환 및 host revocation. GBM allocator, libseat/libinput, native VT session 및 multi-output은 아직 구현되지 않았습니다.

## 독립 libseat 세션 (실험적, opt-in)

호스트 Wayland/X11 및 DRM Lease 없이 동작하는 단일 출력 native KMS 경로입니다. 기본 빌드에는 추가 시스템 라이브러리가 필요하지 않도록 `native-session` 기능을 명시적으로 활성화해야 합니다.

Ubuntu/Debian 빌드 의존성: `libseat-dev libinput-dev` (기존 compositor 의존성에 추가).
```sh
cargo build --locked --features native-session --manifest-path compositor/Cargo.toml
```

**활성 출력 인계:** libseat는 현재 활성 세션에만 DRM 장치를 넘기므로, 장치를 연 세션 소유자가 fbcon·Plymouth·로그인 매니저가 켜 둔 CRTC를 넘겨받는 것이 기본 동작입니다. 일반 TTY나 로그인 매니저에서 별도 옵션 없이 시작하며, 이때 같은 CRTC에 남은 이전 커서·오버레이 plane은 떼어 내고 primary plane 회전은 0도로 되돌리는 전체 modeset을 한 번의 Atomic commit으로 적용합니다. 다른 CRTC에서 쓰이는 connector와 plane은 건드리지 않습니다. 전용 테스트 seat에서 예전처럼 활성 CRTC/plane/connector가 있으면 거부하려면 `--require-idle-output`을 붙입니다(`--allow-active-takeover`와 함께 쓸 수 없음). `--allow-active-takeover`는 이전 실행 명령과의 호환을 위해 그대로 받지만 이제 기본값과 같습니다. 세션 관리자의 정상적인 장치 접근 권한이 필요하며 root 실행이나 DRM master 강제 획득을 권장하지 않습니다.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --render-node /dev/dri/renderD128 --native-output /dev/dri/card0 DP-1 \
  --input-device /dev/input/event3 --input-device /dev/input/event5
```
장치 경로와 connector 이름은 예시이며 실제 장치에 맞게 확인하십시오. 명시적으로 지정된 evdev 장치만 libseat를 통해 libinput에 등록합니다. 키보드, 상대/절대 마우스, 스크롤, 터치가 기존 Wayland 입력 경로에 연결됩니다. 명명된 커서는 현재 단순한 소프트웨어 화살표로 표시됩니다. 자동 장치 탐색/핫플러그, 제스처 및 하드웨어 커서는 미지원입니다.

libseat PauseSession/권한 회수 시 신규 commit 및 입력 전달을 중단하고 종료합니다. 기존 scanout을 재개하지 않으며 자동 VT 복귀는 지원하지 않습니다. 정상 종료에서는 output disable과 장치 반환을 시도합니다. 초기 및 정상 종료를 포함해 실제 물리 장치 검증이 필요합니다.

```sh
MARSHMALLOW_TEST_NATIVE_DEVICE=/dev/dri/card0 \
MARSHMALLOW_TEST_NATIVE_CONNECTOR=DP-1 \
MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/renderD128 \
cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test multi_output \
  native_output_presents_wayland_commits -- --ignored --exact
```

기본 CI는 두 빌드 구성과 CLI 검증을 수행하고 실제 장치 시험은 skip합니다. 이 단계에서 GBM allocator, multi-output, session resume, automatic hotplug 및 물리 입력/VT 회귀 시험은 미완료입니다.

## GBM 직접 렌더링 (실험적)

`native-session` 기능의 시스템 의존성에 `libgbm-dev`가 추가됩니다. 기존 native-output의 dumb-buffer 경로는 기본값으로 유지하며 `--native-gbm`으로 명시적으로 선택합니다.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --render-node /dev/dri/renderD128 --native-output /dev/dri/card0 DP-1 --native-gbm
```

libseat에서 받은 KMS fd의 duplicate로 GBM allocator를 생성합니다. XRGB8888에 대해 DRM primary plane IN_FORMATS 및 EGL render format의 modifier 교집합을 구합니다. vendor modifier, linear, implicit 순서로 시도하고, 요청과 다른 modifier는 거부합니다. IN_FORMATS가 없으면 implicit 후보만 고려합니다. GBM BO 2개를 동일 modifier로 할당하고 각 BO를 AddFB2 framebuffer로 등록, DMA-BUF export, EGL bind 및 검은색으로 GPU 초기화, fence 완료, Atomic TEST_ONLY까지 검증한 뒤 실제 modeset을 진행합니다. 실패한 후보의 framebuffer/BO는 정리하고 다음 후보를 시도합니다. 실제 modeset 실패 후 재시도하지 않습니다. 기존 비동기 page flip 및 input fence 경로에 직접 연결되며 CPU pixel copy는 없습니다. 미지원 시 기존 경로로 자동 fallback하지 않습니다.

```sh
MARSHMALLOW_TEST_NATIVE_DEVICE=/dev/dri/card0 \
MARSHMALLOW_TEST_NATIVE_CONNECTOR=DP-1 \
MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/renderD128 \
cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test multi_output \
  native_gbm_presents_wayland_commits -- --ignored --exact
```
전용 활성 VT/미사용 DRM 장치에서만 시험하십시오. 기본 CI는 형식 blob 파서 및 CLI 단위 테스트와 MSRV 빌드를 수행합니다. 실제 modifier 호환성, scanout 색상/방향, 성능, 여러 GPU 및 하드웨어 cursor는 실기기 검증 또는 후속 작업이 필요합니다.

## Udev 자동 장치 탐색 및 입력 핫플러그

`native-session` 빌드에는 `libudev-dev`도 필요합니다. 기존 명시적 장치 경로는 계속 사용 가능합니다. 아래 명령은 전용 활성 VT의 미사용 GPU에서만 시험하십시오.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --native-output auto DP-1 --render-node auto --native-gbm --input-auto
```

- `--native-output auto`: libseat가 제공한 현재 seat의 primary GPU를 Udev에서 선택합니다. 커넥터는 여전히 명시적으로 지정해야 합니다.
- `--render-node auto`: 선택된 primary GPU의 sibling render node를 선택합니다.
- `--input-auto`: libinput의 Udev 모드로 현재 seat의 입력 장치를 자동 탐색하고 연결/분리를 처리합니다. `--input-device`와 함께 사용할 수 없습니다.
- 물리 장치별 키/버튼 소유권을 추적하여 같은 키를 여러 키보드가 누르는 경우 최초 press 및 최종 release만 Wayland에 전달합니다. 분리 시 해당 장치의 남은 키/버튼을 release하고 터치 장치 분리 시 현재 터치 시퀀스를 취소합니다.
- 선택된 DRM 장치의 제거는 안전 종료로 처리합니다. 커넥터 분리나 모드 상실은 세션을 끝내지 않고 그 출력만 멈춥니다(아래 "KMS 오류 복구"). 다른 GPU의 Udev 이벤트는 무시합니다. 실행 중 연결된 모니터는 같은 GPU에 남는 CRTC가 있으면 새 출력으로 추가합니다(아래 "실행 중 모니터 연결·분리").

실제 테스트에서는 두 키보드에서 동일한 modifier 키를 누른 후 하나를 제거하고 나머지 키를 놓는 경우, 마우스 버튼 누름 중 분리, 터치 중 분리, 다른 GPU 변경, 선택된 모니터 분리를 확인하십시오. CI의 입력 소유권 단위 테스트는 실제 evdev/Udev 하드웨어 시험을 대체하지 않습니다.

### KMS 오류 복구

네이티브 세션(`--native-output`)에서는 한 번의 KMS 오류로 세션 전체를 끝내지 않습니다. 오류가 난 출력만 멈추고 다시 시도합니다.

- **렌더링·page flip 오류:** 해당 출력의 대기 중 flip을 버리고 damage를 초기화한 뒤 50ms부터 두 배씩, 최대 2초 간격으로 다시 시도합니다. 같은 출력에서 8번 다시 시도해도 계속 실패하면(9번째 실패) primary 출력은 세션을 안전 종료하고, 추가 출력은 그 출력만 제거합니다. 성공한 프레임이 하나라도 나오면 실패 횟수를 0으로 되돌립니다.
- **EBUSY·EAGAIN·EINTR:** 커널이 잠시 거절한 것으로 보고 출력을 오류 상태로 표시하지 않은 채 같은 버퍼로 다시 시도합니다. 다른 errno는 출력을 오류 상태로 표시하고, 다음 시도에서 현재 front buffer로 nonblocking modeset(`ALLOW_MODESET`)을 다시 제출합니다.
- **3초 flip watchdog:** 완료 이벤트가 오지 않은 flip은 버리고 위와 같은 재시도로 넘깁니다. 늦게 도착한 이전 완료 이벤트는 무시하며, presentation sequence는 재설정 뒤에도 뒤로 가지 않습니다.
- **primary 커넥터 분리:** 출력을 disable하고 렌더링을 멈춘 채 세션을 유지합니다. 잠금 확정에는 계속 켜져 있는 출력의 잠금 프레임만 필요합니다. 같은 커넥터가 원래 모드로 다시 연결되면 modeset 후 감마를 다시 적용하고 화면을 다시 그립니다.
- **원래 모드가 사라진 채 다시 연결:** 화면이 다른 timing으로 다시 연결되었거나, 연결된 채로 mode 목록이 바뀌어 출력을 켰던 mode가 더 이상 없으면, 아래 "원래 모드를 잃은 화면"의 순서로 지금 제공하는 mode를 골라 그 출력만 다시 켭니다. 쓸 수 있는 mode가 하나도 없을 때만 멈춘 채로 둡니다.
- **추가 출력의 커넥터 분리 또는 반복 실패:** 해당 `wl_output`만 제거하고 나머지 출력은 계속 동작합니다.

아직 종료되는 경우: DRM 장치(GPU) 제거, DRM lease 취소, DRM 이벤트 읽기 실패, 8번 연속 복구 실패(대략 7초), primary 화면이 빠진 상태에서의 VT 복귀, VT를 떠나 있는 동안 primary 화면의 mode가 바뀐 경우입니다. 주 화면이 빠졌을 때 다른 출력이 켜져 있으면 그 출력이 창과 주 화면 역할을 넘겨받습니다. 분리한 출력에 고정된 런처는 키보드 포커스를 놓고, 출력이 돌아오면 다시 포커스 후보가 됩니다.

실기기 체크리스트: 실행 중 모니터 케이블 분리 후 재연결, 분리된 동안 Wayland client 유지와 잠금 요청, 다중 출력에서 한 화면 분리, 드라이버 리셋이나 GPU 부하로 flip 지연을 일으킨 뒤 화면 복구를 확인하십시오. CI의 단위 테스트는 재시도 간격·errno 분류·커넥터 판단·원래 mode를 잃었을 때의 mode 선택·presentation sequence 계산을 검사하고, 아래 "CI: QEMU 게스트 네이티브 세션 시험"이 primary 커넥터 분리·재연결을 실제 KMS 장치에서 확인합니다. flip 실패·watchdog 복구와 실제 모니터 케이블은 여전히 실기기 시험이 필요합니다.

### 실행 중 모니터 연결·분리

`--native-output PATH auto`로 시작하면 첫 번째로 연결된 화면을 primary 출력으로 쓰고, 시작 직후 같은 GPU에 연결된 나머지 화면도 모두 켭니다. 실행 중에 꽂은 화면도 같은 방식으로 추가합니다. `--native-multi-output`으로 시작한 세션도 나중에 꽂은 화면을 추가합니다. connector 이름을 하나만 지정했거나 `--native-single-output`을 주면 예전처럼 그 화면 하나만 쓰고, 새 화면은 로그만 남깁니다.

- **추가:** udev `Changed` 이벤트마다 connector를 다시 읽습니다. 아직 쓰지 않는 연결된 connector마다 비어 있는 CRTC와 primary plane을 고르고, primary 출력과 같은 DRM file description을 복제해 modeset합니다. 그래서 page flip 완료는 기존 하나의 reader가 CRTC별로 나눠 처리하고, 이미 켜진 화면의 CRTC·plane은 건드리지 않습니다. 새 출력은 primary와 같은 EGL display 위의 별도 EGL context를 쓰며, primary가 GBM이면 GBM, 아니면 dumb buffer로 scanout buffer를 만듭니다. `wl_output` 이름은 커넥터 이름(`HDMI-A-1` 등)이고, 가장 오른쪽 출력 바로 오른쪽에 위쪽을 맞춰 배치한 뒤 출력 설정의 위치·배율을 적용합니다. primary 출력 이름은 계속 `NATIVE-1`입니다.
- **실패한 화면:** 남는 CRTC가 없거나 modeset이 거부된 화면은 경고만 남기고 켜지 않습니다. 같은 화면을 뽑았다가 다시 꽂을 때까지는 다시 시도하지 않습니다.
- **분리·모드 변경:** 추가 출력의 화면이 빠지면 그 `wl_output`만 제거하고 창은 남은 출력으로 옮깁니다. 연결은 되어 있지만 원래 모드를 더 이상 제공하지 않으면 아래 "원래 모드를 잃은 화면"처럼 `wl_output`·위치·창을 그대로 둔 채 다른 mode로 다시 켭니다. 그 modeset이 실패해 출력이 scanout을 잃은 경우에만 출력을 제거한 뒤 지금 제공하는 모드로 다시 추가합니다. 주 출력도 연결이 돌아오면 사용 가능한 mode로 복귀합니다.
- **원래 모드를 잃은 화면:** udev 이벤트마다 커넥터를 다시 probe해 제공 mode 목록을 새로 읽습니다. 화면 설정 앱은 `wlr-output-management`를 통해 갱신된 목록과 선호 mode를 받습니다. 출력을 켰던 mode가 목록에 없으면 다음 순서로 고릅니다. ① 그 출력의 `[[output]]` 항목에 `mode`가 있고 화면이 그 크기를 제공하면 그 크기에서 설정한 주사율(없으면 이전 주사율)에 가장 가까운 mode, ② 이전과 같은 크기에서 가장 가까운 주사율(같은 거리면 빠른 쪽), ③ 화면의 preferred mode, ④ 가장 큰 mode 중 가장 빠른 것. 크기와 주사율이 이전과 같고 timing만 바뀐 경우도 다시 modeset합니다. 고른 mode와 이유(`Configured`, `SameMode`, `SameResolution`, `Preferred`, `Largest`)를 info 로그에 남깁니다. 출력 관리나 덮개 정책으로 꺼 둔 화면은 재탐색 중에도 꺼 둡니다. 다시 켜는 요청이 오면 그 시점의 mode 목록을 확인하고 필요할 때 대체 mode를 적용합니다. KMS 출력은 시작할 때 `[[output]]`의 `mode`를 적용하지 않으므로, 이 설정은 지금은 원래 mode를 잃었을 때의 선택에만 쓰입니다.
- **잠금 중 연결:** 잠금 상태에서 추가된 출력은 잠금 클라이언트가 그 출력의 잠금 화면을 만들기 전까지 잠금 색으로만 그립니다. 대기 중인 잠금 요청은 새 출력의 첫 프레임까지 확정되지 않습니다.

실기기 체크리스트: `auto`로 두 화면이 모두 켜지는지, 실행 중 HDMI/DP를 꽂고 뽑을 때 클라이언트의 `wl_output` 추가·제거와 창 이동, 같은 화면을 다른 해상도로 다시 연결, CRTC보다 많은 화면 연결, 잠금 중 연결을 확인하십시오. CI 단위 테스트는 추가·제거할 connector 결정, 재시도 억제, 새 출력 위치 계산과 CLI 정책만 검사합니다. 실제 modeset, 다른 화면이 켜져 있는 동안의 blocking modeset 지연, 드라이버별 공유 자원(대역폭·클럭) 제약은 실기기에서만 확인할 수 있습니다.

### 출력 관리로 모드 바꾸기·화면 끄기

native 출력(`--native-output`, `--native-multi-output`, 실행 중 추가된 화면)은 커넥터가 제공하는 progressive mode를 모두 `wl_output`과 `wlr-output-management` head에 알립니다. 크기·주사율이 같은 mode는 하나만 알립니다. `wlr-randr`, kanshi 같은 출력 관리 클라이언트로 다음을 바꿀 수 있습니다.

- **모드·주사율:** 알린 mode 가운데 하나, 또는 크기가 같은 custom mode(주사율 0이면 그 크기에서 가장 빠른 것)를 고르면 그 화면만 끈 뒤 같은 DRM file에서 새 mode로 다시 켭니다. EGL context와 `wl_output`은 그대로이고 scanout buffer만 새로 만듭니다. 새 mode가 실패하면 이전 mode로 되돌리고 설정 요청은 `failed`로 끝납니다. 화면이 이전 mode를 더 이상 제공하지 않아 되돌릴 수 없으면 화면의 preferred mode로 켜고 레이아웃을 다시 계산합니다. 그마저 실패하면 추가 출력은 제거하고, primary 출력은 위 "KMS 오류 복구"로 넘깁니다. 알리지 않은 mode는 Test 단계에서 거부합니다.
- **끄기·켜기:** 다른 출력이 켜져 있으면 주 출력과 추가 출력 모두 끌 수 있습니다. CRTC를 끄고 레이아웃에서 빼서 창을 남은 출력으로 옮기지만 `wl_output`과 head는 남겨 다시 켤 수 있게 합니다. 꺼진 화면은 잠금 확정을 기다리게 하지 않고, VT 복귀 뒤에도 꺼진 채로 둡니다. 출력 관리 요청은 화면을 하나 이상 켜 둬야 합니다.
- 여러 head를 한 번에 바꾸다 하나가 실패하면 앞서 바꾼 것을 역순으로 되돌립니다.
- VT 복귀는 pause 직전에 쓰던 mode를 그 화면이 아직 제공하면 그 mode로 엽니다. 사용자가 바꾼 mode도 유지됩니다.

실기기 체크리스트: `wlr-randr --output HDMI-A-1 --mode 1280x720@60`과 원래 mode로 되돌리기, 주사율만 바꾸기, 추가 출력 `--off`/`--on`, 꺼진 동안 잠금, mode를 바꾼 뒤 VT 전환과 복귀, GBM과 dumb buffer 양쪽을 확인하십시오. CI 단위 테스트는 요청한 mode를 고르는 규칙만 검사하며 실제 modeset은 검증하지 않습니다.

## 실험적 VT suspend/resume

기존 기본 정책(세션 pause 시 종료)은 유지됩니다. 전용 활성 VT에서만 `--native-resume`을 명시적으로 추가하여 시험하십시오.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --native-output auto DP-1 --render-node auto --native-gbm --input-auto --native-resume
```

Pause 시 입력 event source 제거, 장치별 키/버튼 해제, pointer/keyboard/touch grab 취소, pending presentation discard, 기존 DRM event source 및 scanout buffer 폐기를 수행합니다. libseat가 이미 권한을 회수했으므로 이전 KMS fd에 disable이나 commit을 제출하지 않습니다. Wayland socket, surface/창/lock 상태 및 EGL context는 유지합니다. 일시 정지 중 렌더링/스크린샷 및 물리 입력 전달을 중지합니다.

Activate 시 동일한 seat 및 장치 경로/ID와 기존 DRM mode를 다시 검증하고 fresh libseat fd, 새 scanout buffer 및 DRM event source를 생성합니다. VT를 떠난 동안 fbcon이나 다른 세션·compositor가 같은 CRTC를 썼더라도 `--require-idle-output` 여부와 상관없이 항상 넘겨받아 전체 modeset을 다시 합니다. 원래 쓰던 출력이므로 복귀에서는 유휴 검사를 하지 않습니다. 같은 connector가 pause 직전 mode를 더 이상 제공하지 않으면 복구를 거부합니다. GBM은 검은색 초기화 및 Atomic TEST_ONLY, dumb buffer는 초기 black fill을 수행합니다. 이전 event source 세대의 completion을 무시하며 새 프레임이 표시될 때만 pending session lock을 확정합니다. 새 입력 context와 damage tracker를 생성하고 현재 Wayland scene을 다시 합성합니다. 복구 실패/장치 제거 시 안전 종료하며 primary 화면의 GPU/mode 변경은 지원하지 않습니다. primary는 `auto`로 시작했더라도 pause 직전에 쓰던 connector로 돌아갑니다. 추가 출력은 primary가 복귀한 뒤 새 DRM file에서 같은 connector·같은 mode로 다시 열고(역시 넘겨받기), 그 사이 빠졌거나 모드가 바뀐 화면은 제거한 다음 아래 "실행 중 모니터 연결·분리" 규칙으로 다시 추가합니다.

실기기 체크리스트: 전용 VT에서 Wayland client를 실행하고 VT 전환 후 복귀, 동일 socket/client 지속, pause 중 frame callback/presentation 중단, 키/버튼을 누른 상태로 전환 후 고착 여부, lock 상태 유지, 여러 번 전환, pause 중 GPU 제거 및 모드 변경 시 실패 종료를 확인하십시오. 단위 테스트는 입력 초기화와 CLI 경계를 검사하고, 실제 VT 전환은 아래 QEMU 게스트 시험이 확인합니다. 입력 장치 고착과 실제 GPU 드라이버별 동작은 실기기 시험이 필요합니다.

### 복귀 시 DRM 이벤트 경계 보강

libseat가 이전 kernel open file description을 재사용할 수 있으므로 새로운 fd 번호만으로 event queue가 비어 있다고 가정하지 않습니다. blocking 초기 modeset 뒤, DRM source 등록 및 첫 새 flip 이전에 남은 event bytes를 nonblocking drain합니다. EOF/권한 오류 또는 64회 내 idle 도달 실패는 안전 종료합니다. 일반 page flip event stream의 EOF도 오류로 처리합니다. EGL cache cleanup은 비활성 pause가 아닌 활성 resume 시점으로 이동합니다. 이 보강은 stale event queue를 제거하지만 실제 libseat/DRM 드라이버별 이벤트 순서는 여전히 실기기 시험이 필요합니다.

## CI: QEMU 게스트 네이티브 세션 시험

`.github/workflows/compositor.yml`의 `native-session-vm` 작업은 러너 커널을 virtme-ng(QEMU/KVM)로 띄운 게스트에서 `tests/multi_output.rs`의 `native_session_survives_vt_switches_lock_hotplug_and_sleep`를 실행합니다. 게스트에는 `virtio-vga-gl`(virgl, 호스트는 `egl-headless`)이 붙어 KMS 노드와 짝이 맞는 render node가 생기고, fbcon이 CRTC를 켜 둔 상태에서 seatd와 실제 VT 전환을 씁니다.

시험 순서는 다음과 같습니다. fbcon이 켜 둔 CRTC를 넘겨받아 프레임을 표시하고 VT를 두 번 왕복합니다(떠나 있는 동안 표시 없음, 복귀 뒤 다시 표시). VT가 떠나 있을 때 요청한 잠금이 복귀 뒤에만 확정되는지, 그 잠금이 VT 왕복과 모의 절전·복귀를 지나 유지되는지 확인합니다. 그 뒤 primary 커넥터 분리(세션 유지·표시 없음·화면 없이 잠금 확정)와 재연결, 마지막 VT 왕복, 잠금 해제 상태의 모의 절전·복귀 두 번을 검사합니다. VT를 떠날 때마다 fbcon이 자기 framebuffer로 CRTC를 되찾았는지 debugfs로 확인하므로, 복귀할 때마다 CRTC 넘겨받기 경로를 지납니다.

모의 절전은 사설 D-Bus에 가짜 logind를 띄우고(`MARSHMALLOW_LOGIND_BUS_ADDRESS`) `PrepareForSleep(true)`와 `PrepareForSleep(false)`를 보내는 방식입니다. 잠금 상태에서는 이미 Wayland 프로토콜로 확정된 같은 잠금 표면이 복귀 뒤 새 frame callback과 presentation 응답을 받고 키보드 포커스를 유지하는지 확인합니다. 일반 복귀에서는 출력 하나의 전체 modeset 로그, 새 프레임 표시, debugfs의 CRTC framebuffer 소유자를 확인합니다. presentation sequence가 뒤로 가지 않는지도 검사합니다. 이 시험은 게스트를 실제로 재우거나 화면을 캡처하지 않으며, 복귀 첫 물리 프레임이나 펌웨어·GPU 드라이버의 실제 절전 복귀 동작은 검증하지 않습니다.

같은 단계가 이어서 게스트를 하나 더 새로 띄워 `tests/multi_output/sleep_extras.rs`의 `sleep_extras::native_session_wake_handles_quiet_hotplug_vt_switch_and_freeze`를 실행합니다. 스크립트를 시험 이름 없이 부르면 두 시험을 게스트 하나씩에서 차례로 돌리고 하나라도 실패하면 실패로 끝나며, 넷째 인자로 시험 이름을 주면 그 시험만 돌립니다. 이 시험은 `MM_VM_STATE`(debugfs 상태 파일)가 없으면 실패하며, 같은 가짜 logind로 다음을 확인합니다.

- 잠든 동안의 조용한 분리·재연결: `PrepareForSleep(true)`와 `(false)` 사이에 커넥터를 uevent 없이 `off`로 강제합니다. 깨기 전에는 분리를 알아채지 않고, 깬 뒤 재탐색만으로 primary 출력을 끄며(debugfs에서 CRTC `active=0`, 표시 없음) 세션을 유지하는지 봅니다. 다음 절전 중에는 uevent 없이 `detect`로 되돌리고, 깰 때 꺼둔 출력에는 modeset을 하지 않고(`outputs=0`) 재탐색이 다시 켜는지, 꺼져 있던 CRTC가 컴포지터의 framebuffer로 다시 켜지고 프레임과 frame callback이 오는지 확인합니다.
- VT가 떠나 있을 때의 절전: 다른 VT가 활성인 동안 두 신호를 보내면 장치를 건드리지 않고(debugfs에서 fbcon framebuffer 유지) 로그에도 세지 않으며, VT 복귀와 그다음 절전은 정상 처리되는지 봅니다. 신호는 순서대로 처리되므로 다음 절전의 로그가 정확히 한 번씩 늘었는지로 떠나 있던 동안의 신호가 무시됐음을 확인합니다.
- 실제 프로세스 동결: 커널이 `/sys/power/state`에 `freeze`와 `/sys/power/pm_test`를 제공하면 두 신호 사이에 `pm_test=freezer`로 사용자 공간을 약 5초 동안 실제로 얼렸다가 풉니다. 풀린 뒤 프레임 표시와 frame callback이 이어지고 절전·복귀가 정확히 한 번씩만 처리됐는지 봅니다. 장치 suspend는 하지 않습니다(`rtcwake -m freeze`나 `pm_test=devices`는 이 게스트를 멈추게 합니다). 이 단계를 제공하지 않는 러너 커널에서는 시험 출력에 `NOT VERIFIED on this kernel`을 남기고 이 부분만 빼고 통과합니다.

이 시험도 실기기를 대신하지 않습니다. logind는 가짜이고, 동결은 프로세스만 멈추며 GPU·디스플레이·입력 장치는 절전 상태에 들어가지 않습니다. 실제 s2idle/S3 복귀, 드라이버가 잃는 KMS 상태, 도크와 외부 모니터, 다시 열거되는 입력 장치, 절전 중 눌린 키가 앱에 떼어지는지(단위 시험만 있음), 출력 관리로 끈 출력의 절전 뒤 상태는 실기기 시험이 필요합니다.

호스티드 러너에서도 VKMS와 vgem 모듈은 올라가지만, vgem render node는 Mesa EGL 장치로 잡히지 않아 `--native-output`이 요구하는 EGL render node를 만들 수 없습니다. 그래서 VKMS 대신 QEMU 게스트의 virtio-gpu를 씁니다. 커넥터 분리·재연결은 sysfs `status`를 `off`/`detect`로 강제한 뒤 change uevent를 보내는 방식이라 실제 케이블의 HPD와는 다릅니다. virtio-gpu는 처음 만든 모드 목록(1280x800 75Hz 대체 모드)을 한 번 분리된 뒤에야 EDID 모드(1280x800 60Hz)로 바꾸므로, 스크립트가 컴포지터 시작 전에 한 번 분리·재연결해 목록을 맞춥니다.

로컬에서는 KVM과 virtme-ng, QEMU OpenGL 표시 모듈, 호스트 render node가 있으면 같은 스크립트를 쓸 수 있습니다.

```sh
bin=$(cargo test --features native-session --manifest-path compositor/Cargo.toml --test multi_output \
  --no-run --message-format=json | jq -r 'select(.target.name == "multi_output" and .executable != null) | .executable')
bash compositor/tests/native-session-vm.sh host "$bin" /tmp/native-session-vm
```

실제 장치에서 직접 돌릴 때는 전용 VT에서 `MARSHMALLOW_TEST_NATIVE_DEVICE`, `MARSHMALLOW_TEST_NATIVE_CONNECTOR`, `MARSHMALLOW_TEST_RENDER_NODE`와 `vt-away`/`vt-back`/`unplug`/`replug`(절전 추가 시험은 `unplug-quiet`/`replug-quiet`/`freeze`도) 인자를 받는 `MARSHMALLOW_TEST_NATIVE_CONTROL` 도구를 지정하고 `--ignored`로 실행합니다.

## CI: VKMS에서 직접 스캔아웃 넘기기 시험

`.github/workflows/compositor.yml`의 `build-test` 작업은 러너에 VKMS를 올린 뒤 `src/drm_probe/client_scanout/vkms.rs`의 `client_buffer_reaches_the_plane_and_is_held_until_replaced`를 root로 실행합니다. 직접 스캔아웃에서 KMS에 클라이언트 버퍼를 넘기는 코드(`VkmsOutput::present_client`)를 실제 KMS 드라이버에 대고 부르는 시험입니다.

이 시험을 따로 둔 이유는 두 가지입니다. 판정 단위 테스트는 지어낸 장면 사실만 봅니다. 그리고 QEMU 게스트의 virtio-gpu primary plane은 형식 modifier 목록(`IN_FORMATS`)을 내지 않아, 컴포지터가 그 게스트에서는 클라이언트 버퍼를 plane에 올리겠다고 제안하지 않습니다(plane 형식 목록이 비어 판정이 늘 `IncompatibleFormat`입니다). VKMS는 plane 형식을 내고, 같은 장치의 다른 파일이 만든 버퍼를 받으며, 내보내는 프레임마다 CRC를 debugfs(`crtc-N/crc/data`)에 남깁니다.

시험은 VKMS 카드를 네이티브 세션처럼 넘겨받아 엽니다. VKMS를 올리면 커널 콘솔(fbcon)이 그 화면을 켜 두기 때문입니다. VKMS가 아닌 드라이버의 카드는 건드리기 전에 건너뜁니다. 그다음 카드를 한 번 더 열어 클라이언트 역할을 맡기고(DRM master가 아니며 dumb buffer를 만들어 DMA-BUF로 내보내기만 합니다) 다음을 확인합니다.

- 픽셀: 합성 프레임 두 장의 CRC를 기준으로 삼습니다. 같은 그림을 담은 클라이언트 버퍼를 넘기면 flip 완료 뒤 CRC가 그 기준과 같고, plane의 framebuffer가 클라이언트 것인지 봅니다.
- 순서: flip이 걸려 있는 동안의 다음 요청은 `WouldBlock`이고 그 버퍼를 붙잡지 않는지, 같은 버퍼를 다시 넘기면 flip 없이 `Unchanged`인지 봅니다.
- 버퍼를 놓는 시점: 화면에 나가 있는 클라이언트 버퍼의 참조는 그것을 바꾸는 flip이 완료된 뒤에만 놓이는지 봅니다. 다음 클라이언트 버퍼로 바뀔 때와 합성 프레임으로 돌아갈 때 모두 확인하고, 클라이언트 framebuffer가 쌓이지 않는지도 셉니다.
- 거절: 어떤 plane도 받지 않는 형식(C8)은 framebuffer가 되지 못해 조용히 거절됩니다. mode보다 작은 버퍼는 TEST_ONLY 커밋에서 거절되고 그 형식은 다시 제안하지 않습니다. 두 경우 모두 화면(CRC)이 그대로이고 출력이 계속 동작하는지 봅니다.

로컬에서는 VKMS 모듈과 root가 필요합니다. 다른 DRM master가 쓰지 않는 VKMS여야 합니다.

```sh
sudo modprobe vkms
bin=$(cargo test --features native-session --manifest-path compositor/Cargo.toml --bin marshmallow-compositor \
  --no-run --message-format=json | jq -r 'select(.reason == "compiler-artifact" and .executable != null) | .executable' | tail -n 1)
sudo "$bin" --ignored --exact drm_probe::client_scanout::vkms::client_buffer_reaches_the_plane_and_is_held_until_replaced
```

이 시험도 실기기를 대신하지 않습니다. 컴포지터 전체가 VKMS에서 직접 스캔아웃을 하는 것이 아닙니다. 직접 스캔아웃은 libseat와 EGL render node가 있는 네이티브 출력에서만 켜지는데, 러너의 VKMS에는 짝이 되는 render node가 없습니다. 그래서 실제 Wayland 클라이언트의 버퍼가 판정을 거쳐 plane까지 가는 전체 경로, scanout 형식 피드백을 받은 클라이언트가 버퍼를 다시 할당하는 것, 전환 순간의 화면 깨짐은 보지 않습니다. 버퍼도 CPU가 그린 linear XRGB8888 dumb buffer뿐입니다. GPU가 할당한 타일·압축 modifier, 다른 GPU에서 온 버퍼 가져오기, 실제 드라이버의 TEST_ONLY 판정(대역폭·스케일링 제약)은 실기기에서 확인해야 합니다.

## CI: VKMS에서 감마 램프 시험

같은 단계가 `gamma_ramp_changes_the_pixels_on_screen_and_identity_restores_them`도 이어서 실행합니다. 두 시험이 VKMS 화면 하나를 쓰므로 `--test-threads=1`로 차례로 돕니다. Night Light의 감마 램프를 컴포지터가 KMS에 넘기는 코드(`VkmsOutput::set_gamma`)를 실제 KMS 드라이버에 대고 부르고, 화면에 나가는 픽셀이 램프대로 바뀌는지 CRC로 봅니다. 프로토콜 처리(`zwlr_gamma_control_manager_v1`)의 단위 테스트는 램프를 받아들이는지만 보고, 가상 감마(`MARSHMALLOW_VIRTUAL_GAMMA`)는 받은 램프를 화면에 내보내지 않기 때문에 따로 둔 시험입니다.

- 기준: 따뜻한 램프(빨강 그대로, 초록 3/4, 파랑 1/2)와 같은 변환을 픽셀에 직접 넣은 그림을 identity 램프로 내고, 그 CRC를 기준으로 삼습니다.
- 적용: 원래 그림을 낸 채 따뜻한 램프만 넘기면 새 프레임 없이도 CRC가 기준과 같아야 합니다. 그 뒤에 낸 새 프레임도 같은 램프를 거칩니다.
- 거절: 길이가 맞지 않는 램프는 거절되고 화면은 그대로입니다.
- 복원: Night Light가 끝날 때 컴포지터가 보내는 identity 램프(`GammaRamp::identity`)를 넘기면 원래 그림의 CRC로 돌아옵니다.

시험 그림의 초록·파랑은 4의 배수로 둡니다. VKMS는 픽셀 값을 이웃한 두 램프 항목 사이에서 찾는데, 그 값들에서는 따뜻한 램프와 identity 램프가 모두 앞 항목보다 커서, 커널이 그 사이를 내림하든 반올림하든 두 CRC가 같습니다. CI 러너의 커널(7.0)에서는 이렇게 제한하지 않은 그림도 같았습니다.

CRC를 읽는 방법도 이 시험 때문에 바뀌었습니다. 감마 램프가 걸려 있으면 VKMS가 프레임 하나를 합성하는 데 vblank 여러 번이 걸리고(러너에서 6~22번), 그 사이의 vblank마다 같은 CRC를 남깁니다. 그래서 flip이 끝난 직후에 CRC 파일을 열면 이전 그림을 합성하던 결과가 먼저 읽힙니다. `Crc::read`는 읽기 시작할 때의 vblank 번호를 묻고, 그보다 뒤 번호의 프레임 둘이 같을 때만 그 값을 씁니다. 감마 시험이 끝나면 identity 램프가 CRTC에 남아 합성이 계속 느리므로, 같은 부팅에서 직접 스캔아웃 시험을 다시 돌릴 때도 이 방법이 필요합니다.

```sh
sudo "$bin" --ignored --exact --test-threads=1 \
  drm_probe::client_scanout::vkms::client_buffer_reaches_the_plane_and_is_held_until_replaced \
  drm_probe::client_scanout::vkms::gamma_ramp_changes_the_pixels_on_screen_and_identity_restores_them
```

이 시험이 보지 않는 것: Wayland 클라이언트가 보낸 램프가 컴포지터 전체를 거쳐 CRTC까지 가는 경로(시험은 KMS에 넘기는 함수만 부릅니다), VT 전환·절전 복귀 뒤 램프를 다시 적용하는 것, 256칸이 아닌 램프 크기, 실제 패널에서 보이는 색.

## 멀티 출력 KMS 토폴로지 및 동시 출력 검증

아직 Wayland compositor는 하나의 wl_output만 관리합니다. 이 진단은 멀티 모니터 실행 엔진을 구현하기 전 공유 DRM 리소스를 검증하는 단계입니다.

```sh
marshmallow-compositor --test-drm-multi /dev/dri/card1 DP-1,HDMI-A-1
```

최대 8개 연결된 connector에 대해 encoder의 possible CRTC와 XRGB8888 primary plane의 possible CRTC를 한 그래프로 구성합니다. CRTC를 분할한 단위 용량 max-flow로 CRTC/plane 중복 없는 할당을 구하고, 각 connector의 추천 모드 및 dumb framebuffer를 하나의 Atomic TEST_ONLY 요청으로 제출합니다. 개별 TEST_ONLY 성공만으로는 공유 encoder, 대역폭, PLL 등의 동시 제약을 확인할 수 없으므로 반드시 커널의 전체 구성 검증을 거칩니다. 최적 모드 조합 또는 모든 가능한 물리 할당을 탐색하지 않으며, 첫 번째 계획이 거부될 경우 다른 계획이 성공할 가능성은 남습니다.

전용 미사용 VKMS 장치에 실제 연결된 virtual connector가 두 개 이상 존재할 때만 다음 시험을 실행하십시오. 장치 및 connector 이름은 예시입니다.

```sh
marshmallow-compositor --verify-vkms-multi /dev/dri/card1 Virtual-1,Virtual-2
```

전체 Atomic TEST_ONLY 성공 후에만 초기 blocking modeset을 적용합니다. 각 CRTC에 두 framebuffer를 교대해 독립 nonblocking page flip을 제출하고, 한 DRM event stream에서 각 CRTC의 완료, sequence/timestamp 진행, plane framebuffer 일치를 확인합니다. 세 차례 반복 뒤 전체 출력을 disable합니다. 오류 시에도 disable을 시도하고 disable 실패 시 명시적으로 활성 framebuffer를 파괴하지 않고 fd를 닫습니다. 물리 GPU에서 실제 modeset하는 기능은 허용하지 않습니다. 기존 활성 CRTC, plane 또는 connector가 있으면 두 진단 모두 거부합니다. 합계 32 megapixel 및 최대 8 출력 제한이 있습니다.

기본 CI는 topology matching과 CLI 검사만 수행합니다. 멀티 connector VKMS 환경에서 실제 동시 modeset 및 독립 flip을 검증해야 합니다. 이 진단은 Wayland output layout, 독립적인 화면별 frame scheduling, 서로 다른 주사율의 장기 pacing, GPU buffer per output, multi-output lock 및 hotplug를 구현하지 않습니다.

## 다중 가상 Wayland 출력 (CPU headless 실험)

```sh
marshmallow-compositor --backend headless --no-autostart --size 1280x800 \
  --headless-output 800x600@144000 --headless-output 1920x1080@59940 \
  --screenshot-output 2 --screenshot /tmp/mm-secondary.png
```

기본 출력은 60 Hz이며 추가 출력은 WxH@millihertz를 지정합니다. 최대 8개, 총 32 megapixel 제한. 출력은 좌→우, 위쪽 정렬로 배치하고 각 wl_output global, Pixman framebuffer, damage tracker 및 독립 timer를 사용합니다. 일반 창/커서의 전역 좌표를 출력 로컬 좌표로 변환하고, 화면별 layer map 및 commit/configure, layer-shell hit test, workspace group의 출력 목록을 갱신합니다. floating drag는 현재 포인터 출력의 usable area를 사용합니다. 상대 포인터는 실제 출력 영역의 합집합에 머물도록 clamp합니다. 기존 기본 단일 출력 경로는 그대로 유지합니다.

잠금은 모든 출력에 해당 lock epoch의 보호된 프레임이 성공적으로 합성되기 전 완료되지 않습니다. lock surface가 없는 출력은 검은색입니다. 출력별 lock surface configure 및 screenshot index를 지원합니다. 가상 출력의 presentation feedback은 소프트웨어 렌더링 시각이며 물리 vblank를 뜻하지 않습니다.

이 기능은 CPU headless만 지원하며 GPU/native KMS/VKMS 멀티 출력과의 조합은 거부합니다. 창의 초기 배치, maximize/snap/fullscreen, 절대 포인터 및 터치의 출력 선택 정책은 여전히 primary 중심입니다. 주사율 타이머는 독립이지만 실제 정밀 pacing이나 VRR은 아닙니다. 전체 데스크톱의 per-output workspace/scale/rotation 및 hotplug 재배치도 후속 작업입니다. 기본 CI에 두 wl_output 모드, 보조 layer configure/frame/presentation 및 PNG 색상, 보조 출력 잠금 black screenshot, 포인터 gap clamp 테스트를 추가합니다.

## 요청 기반 가상 출력 프레임 타이머

CPU 가상 다중 출력과 단일 headless EGL/Pixman 출력은 더 이상 각 refresh마다 반복 timer를 실행하지 않습니다. 전역 scene dirty request를 한 번만 primary/secondary 각각의 dirty bit로 전달하고, dirty output별 one-shot timer를 최대 하나 등록합니다. 각 출력의 실제 마지막 렌더 시작과 millihertz 주사율에서 계산한 최소 간격을 사용합니다. 지연된 프레임을 연속 재생하지 않으며 idle 상태에서는 frame timer 자체가 등록되지 않습니다. 보조 출력의 lock retry와 primary render retry도 해당 출력에만 다시 요청합니다.

예시(기본 primary 60 Hz, 보조 144 Hz 및 59.94 Hz):
```sh
marshmallow-compositor --backend headless --no-autostart \
  --size 1280x720 --headless-output 1920x1080@144000 --headless-output 1280x720@59940
```

기존 KMS completion/timeout watchdog 및 winit host redraw는 유지합니다. event loop 자체의 기존 16 ms dispatch timeout은 남아 있으므로 모든 idle wakeup이 제거되는 것은 아닙니다. 타이머의 시간 해상도, 렌더 비용 및 OS 스케줄링에 따라 실제 프레임 간격은 달라질 수 있습니다. 하드웨어 vblank 동기화, VRR, 물리 다중 출력 스케줄링 또는 정확한 GPU 성능 측정은 별도 작업입니다. 단위 테스트는 dirty coalescing, idle timer 미등록, 59.94/144/240 Hz 간격 및 stall 후 catch-up 방지를 검사합니다.

## 실제 Wayland 다중 VKMS 출력 (실험적)

```sh
marshmallow-compositor --backend headless --no-autostart \
  --vkms-multi-output /dev/dri/card1 Virtual-1,Virtual-2
```

`--vkms-multi-output`은 미사용 멀티 connector VKMS 장치에서만 동작합니다. 실제 물리 GPU는 거부합니다. 2~8개 연결된 connector에 대해 앞선 topology planner로 CRTC/plane을 선택하고, 각 출력의 두 dumb framebuffer 조합을 각각 하나의 Atomic TEST_ONLY로 검증한 뒤 하나의 blocking modeset으로 전체를 초기화합니다. 각 출력은 별도 wl_output, Pixman target, damage tracker, double buffer 및 refresh pacer를 사용합니다. 출력은 좌우로 배치합니다.

모든 출력의 DRM fd는 동일 open file description을 공유하며 primary에서 등록한 하나의 event source만 읽습니다. 각 Page Flip의 CRTC를 기준으로 해당 출력의 pending framebuffer 및 presentation snapshot에 전달합니다. 완료 이전에는 해당 출력의 버퍼를 재사용하지 않습니다. 다른 출력이 pending 상태여도 독립적으로 렌더링할 수 있습니다. 잠금 요청은 모든 출력의 해당 lock epoch 보호 프레임의 실제 완료가 관측된 뒤에만 확정합니다. 각 출력의 timeout/렌더 오류는 전체 실행을 종료하며 정상 종료 시 출력별 disable을 수행합니다.

```sh
MARSHMALLOW_TEST_VKMS_DEVICE=/dev/dri/card1 \
MARSHMALLOW_TEST_VKMS_CONNECTORS=Virtual-1,Virtual-2 \
cargo test --locked --manifest-path compositor/Cargo.toml --test multi_output \
  multi_vkms_live_outputs_present_independently_and_lock -- --ignored --exact
```

실제 장치 시험은 두 wl_output의 layer surface, 양쪽 CRTC frame/presentation 완료 및 lock 확정을 확인합니다. 물리 GPU/GBM 다중 출력, 다중 GPU, runtime hotplug, output-specific window placement 및 direct client scanout은 아직 구현되지 않습니다. CPU readback/copy 경로이고 초기 32 MP/8 출력 제한을 유지합니다. 기본 CI는 이 실기기 시험을 실행하지 않습니다.

## 물리 GPU GBM 다중 출력 (실험적)

전용 활성 VT 및 완전히 미사용인 단일 DRM 장치에서만 실행하십시오. `native-session` 빌드의 libseat, libinput, libudev, GBM 의존성이 필요합니다.

```sh
marshmallow-compositor --backend headless --no-autostart --headless-gles \
  --native-multi-output auto DP-1,HDMI-A-1 --render-node auto --native-gbm --input-auto
```

2~8개 connector의 CRTC/primary plane을 중복 없이 할당하고, 각 출력의 XRGB8888 GBM modifier를 협상합니다. 두 framebuffer를 GPU로 검은색 초기화하고 출력별 TEST_ONLY 후 전체 front/back 조합의 Atomic TEST_ONLY를 수행합니다. 모두 성공할 때만 하나의 blocking modeset을 제출합니다. 다른 modifier 조합을 전체적으로 탐색하지는 않습니다. 각 출력은 같은 EGL display의 별도 EGL context, GBM scanout target, damage tracker, frame pacer를 사용합니다. 각 화면의 DMA-BUF 합성 및 GPU input fence 경로는 기존 single-output 구현을 재사용합니다. CPU framebuffer upload는 수행하지 않습니다. 클라이언트 DMA-BUF import는 모든 GLES 출력에서 검증합니다.

모든 출력은 하나의 libseat 장치 guard를 공유하며 같은 DRM event stream에서 CRTC별 완료를 처리합니다. render node는 반드시 KMS primary의 sibling이어야 합니다. 기존 활성 CRTC/plane/connector는 건드리지 않으며, 권한 회수 또는 GPU 제거 시 모든 출력에서 KMS disable/commit을 막고 종료합니다. connector/mode 상실이나 반복된 flip 실패가 생긴 출력은 그 출력만 제거하고 세션은 유지합니다("KMS 오류 복구" 참고). `--native-resume`과 함께 쓸 수 있으며, 복귀 순서는 위 "실험적 VT suspend/resume"을 따릅니다.

```sh
MARSHMALLOW_TEST_NATIVE_DEVICE=/dev/dri/card0 \
MARSHMALLOW_TEST_NATIVE_CONNECTORS=DP-1,HDMI-A-1 \
MARSHMALLOW_TEST_RENDER_NODE=/dev/dri/renderD128 \
cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test multi_output \
  multi_native_gbm_outputs_present_independently_and_lock -- --ignored --exact
```

테스트는 두 Wayland output의 layer surface, 개별 frame/presentation 완료 및 lock 확정을 검증합니다. 실제 GPU와 VT, 물리 색상 및 방향, modifier 호환성, 독립 주사율의 장기 성능 및 DMA-BUF 클라이언트의 복수 context 동작은 별도 실기기 시험이 필요합니다. 다중 GPU, direct client scanout 및 VRR/HDR은 미지원입니다. 다중 출력 VT 복귀, 실행 중 모니터 추가, 출력 관리 프로토콜을 통한 모드 변경과 화면 끄기는 구현되었지만 실기기에서 검증하지 않았습니다.
