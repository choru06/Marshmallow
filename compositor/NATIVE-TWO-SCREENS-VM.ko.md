# CI: QEMU 게스트 두 화면 네이티브 세션 시험

[VKMS-TEST.ko.md](VKMS-TEST.ko.md)의 "CI: QEMU 게스트 네이티브 세션 시험"을 화면 두 개로 넓힌 시험입니다. 그 문서를 고치는 다른 작업이 열려 있는 동안 따로 둡니다. 그 작업들이 합쳐지면 이 내용을 그 절로 옮기고, 시험 하네스(`tests/native_two_screens.rs` 앞부분)도 `tests/multi_output.rs`의 것과 합칠 수 있습니다.

## 무엇을 띄우나

`.github/workflows/compositor.yml`의 `native-session-vm` 작업은 한 번의 `cargo test --no-run`으로 기존 시험과 이 시험의 바이너리를 함께 빌드하고, 기존 게스트에 이어 두 번째 게스트를 띄웁니다. 두 번째 게스트에는 head가 둘인 `virtio-vga-gl,max_outputs=2` 장치 하나가 붙습니다(호스트는 `egl-headless`). 게스트 안에서 `tests/native-two-screens-vm.sh`가 seatd를 띄우고 장치와 커넥터를 찾은 뒤 `tests/native_two_screens.rs`의 `native_two_screens_share_one_session`을 실행합니다. 컴포지터는 로그인 세션과 같은 `--native-output /dev/dri/cardN auto --native-resume`로 시작하므로 두 번째 화면은 실행 중 모니터 추가 경로(`adopt_native_output`)로 켜집니다. 주 출력의 `wl_output` 이름은 `NATIVE-1`, 추가된 출력은 커넥터 이름(`Virtual-2`)입니다. 시험은 IPC `outputs`의 `primary`로 주 출력을 찾고, 남은 커넥터를 주 출력의 커넥터로 봅니다.

게스트에서 확인한 사실(러너 커널 기준):

- 커넥터는 `Virtual-1`, `Virtual-2`입니다. QEMU는 첫 head만 연결된 것으로 알리고 fbcon이 그 CRTC를 켜 둡니다. 둘째 head는 `disconnected`이고 sysfs `status`에 `detect`를 써도 그대로입니다.
- 둘째 head는 `status`에 `on`을 써야 연결됩니다. 이때 EDID는 없고 커널의 EDID 없는 모드 목록(34개, 1024x768 우선)이 붙습니다. 스크립트는 시작 전에 이렇게 켜 두고, 다시 꽂을 때도 `on`을 씁니다.
- 첫 head는 처음에 EDID 모드(26개, 1280x800 우선)를 내다가 한 번 `off`/`detect`를 거치면 EDID 없이 35개 모드를 냅니다. 기존 시험과 같이 컴포지터 시작 전에 한 번 거쳐 목록을 맞춥니다.
- 누가 화면을 내보내는지는 DRM debugfs `state`로 봅니다. 커넥터의 CRTC가 `active=1`이고 그 CRTC의 plane에 올라간 framebuffer를 모두 컴포지터 프로세스가 만들었으면(`allocated by = marshmallow-com…`) 컴포지터가 그 화면을 내보내는 것으로 봅니다. 분리한 커넥터는 CRTC가 없거나 꺼져 있어야 합니다.

## 시험 순서

1. **두 화면이 켜짐:** `wl_output` 둘이 이름과 현재 mode를 알리고, 두 커넥터 모두 컴포지터의 framebuffer로 CRTC가 켜집니다. 각 출력을 지정한 layer surface 프레임이 그 출력을 `sync_output`으로 한 presentation feedback으로 표시됩니다.
2. **창을 다른 화면으로:** 창이 처음 들어간 화면(`wl_surface.enter`)에서 IPC `action move-to-output-next`로 다른 화면으로 옮기면 그 화면에만 들어가고, 그 화면에서 presentation이 끝납니다. `move-to-output-previous`로 돌아오는 것도 같이 봅니다. 이 시험은 단축키(Super+Alt+Shift+]/[) 대신 같은 동작을 IPC로 부릅니다. 실제 키로 누르는 단축키는 아래 [키보드·마우스 시험](#키보드마우스-시험-가짜-uinput-장치)이 확인합니다.
3. **주 화면 넘기기:** 주 화면 커넥터를 분리하면 로그에 `primary display disconnected`가 남고 그 커넥터에는 아무것도 내보내지 않습니다. 창과 출력을 지정하지 않은 셸 막대(layer surface)는 남은 화면으로 옮겨져 다시 configure되고 그 화면에서 표시됩니다. 이때 잠금을 요청하면 확정되고, 남은 화면의 잠금 surface가 표시됩니다. 다시 연결하면 `primary display reconnected` 뒤 창이 원래 화면으로 돌아와 그곳에서 표시되고, 두 커넥터 모두 다시 컴포지터가 내보냅니다.
4. **재연결 뒤 mode 유지:** 출력 관리 프로토콜(`zwlr_output_manager_v1`)로 주 화면을 우선 mode가 아닌 mode(있으면 1024x768)로 바꿉니다. 설정이 `succeeded`로 끝나면 `wl_output` 현재 mode, 출력 관리 head의 현재 mode, debugfs의 CRTC mode가 모두 그 mode여야 합니다. 주 화면을 다시 분리·재연결한 뒤에도 셋 다 그 mode이고 창이 그 화면에서 표시됩니다.
5. **두 화면에서 VT 왕복:** VT를 떠났다 돌아온 뒤 두 커넥터 모두 컴포지터가 다시 내보내고, 창이 각 화면에서 표시되며, 주 화면은 4단계에서 고른 mode를 유지합니다.
6. **자동 시작은 한 번만:** 시험 설정의 `autostart`가 표시 파일에 한 줄을 쓰고 `--spawn`도 다른 파일에 한 줄을 씁니다. VT 왕복, 주 화면 분리·재연결, IPC `reload`(로그 `config reloaded; autostart remains startup-only`) 뒤에도 두 파일은 한 줄씩이고, 로그의 `spawned pid=…` 순서로 자동 시작이 `--spawn`보다 먼저 실행됐는지 봅니다. 헤드리스 쪽은 `spawn.rs`의 단위 테스트가 실행 순서와 건너뛰기 조건을 이미 검사하므로, 이 시험은 네이티브 세션에서 한 번만 실행되는지만 봅니다.

7. **둘째 화면을 빼도 같은 창에서 입력:** 마지막에 둘째 화면에 둔 원래 앱 창으로 Wayland 가상 키를 한 번씩 보내고 분리 전·분리 후·다시 연결한 뒤의 수신 기록을 이어서 검사합니다. 분리 때 전역이 하나만 남고 해당 커넥터의 출력이 꺼져야 하며, 다시 연결하면 같은 이름이라도 이전과 다른 `wl_output` 객체에 유효한 모드가 있어야 합니다. 세 단계 모두 키보드 포커스와 창이 속한 출력, 키 누름·뗌 원본 기록과 대상 surface, 새 프레임의 `sync_output`을 검사합니다. 포커스를 강제로 돌리거나 실패한 키를 재전송하지 않습니다. 이 시험 앱은 키 기록을 메모리에 두는 작은 Wayland 클라이언트입니다. 실제 Quickshell 패널과 Qt 편집기를 쓰는 [단일 화면 검사](../docs/FOLDER-NESTED.ko.md)와 구별합니다.

8. **전체 화면 창의 첫 커밋과 입력:** 7번에서 돌아온 바로 그 창을 둘째 화면에 전체 화면으로 지정한 뒤 분리·재연결을 한 번 더 합니다. 각 단계에서 현재 출력 크기와 일치하는 `fullscreen` 상태를 확인하고 새 `xdg_surface.configure`가 있으면 응답합니다. 크기가 같아 새 이벤트가 없으면 이미 응답한 상태를 유지합니다. 키를 보내기 전에 앱이 **처음 한 번 제출한** 공유 메모리 버퍼에 대해 프레임 콜백과 대상 `sync_output`의 presentation을 모두 기다립니다. 이전 단계의 응답은 미리 모두 소진하며 실패한 커밋은 다시 제출하지 않습니다. 같은 창에 새 키를 한 번 보내고 7번부터 누적한 키 기록과 입력 뒤의 새 presentation도 검사합니다. 이는 분리 순간 하드웨어의 첫 화면이나 실제 픽셀 검사가 아닙니다.

로컬에서는 KVM, virtme-ng, QEMU OpenGL 표시 모듈, 호스트 render node가 있으면 같은 스크립트를 씁니다.

```sh
cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test native_two_screens --no-run
bash compositor/tests/native-two-screens-vm.sh host compositor/target/debug/deps/native_two_screens-<hash> /tmp/two-screens
```

## 두 화면 GBM: 전체 화면 앱의 버퍼와 입력

별도 게스트 `native_gbm_secondary_transfer`는 기본 두 화면 시험과 같은 자동 출력 추가 경로에 `--native-gbm`을 켭니다. 창과 뷰포트 애니메이션은 끄고, 포인터가 주 화면에 남아도 클라이언트가 `wl_pointer.enter`를 받으면 커서를 숨길 수 있도록 앱 뒤에 배경 레이어를 둡니다. 기존 두 화면 시험의 VT·자동 시작 검사를 대체하지 않습니다.

- 위 7번과 같은 창·포커스·입력 검사를 거쳐, 8번의 **둘째 화면 → 남은 주 화면 → 새로 연결한 둘째 화면**마다 전체 화면 크기에 맞는 XRGB8888 DMA-BUF를 제출합니다. 각 제출마다 별도의 프레임 콜백과 그 커밋의 presentation을 기다립니다. 정확히 한 번, 현재 출력 객체에 대한 `sync_output`과 `vsync`가 와야 합니다.
- `Direct`는 해당 presentation에 `zero_copy`까지 있는 경우입니다. 같은 버퍼를 붙인 상태에서 새 attach·damage 없이 한 번 더 커밋하면 **다음 키를 보내기 전에** 콜백과 `discarded`만 와야 합니다. 새 flip을 꾸며서도, 이후 프레임까지 응답을 미뤄서도 안 됩니다. `Composed`면 같은 버퍼에 대해서는 콜백만 요청하며 직접 경로 통과로 세지 않습니다.
- 그다음 키를 한 번 보내고 **다른 DMA-BUF**로 교체해 콜백과 새 presentation, 입력 기록을 확인합니다. 다음 분리·재연결 동안에도 마지막 DMA-BUF를 붙여 둡니다. 이 시험은 이미 표시된 프레임 사이에 출력을 바꾸며, 완료 대기 중인 flip과 분리가 경합하는 순간이나 화면 픽셀은 검사하지 않습니다.

CI의 성공 여부만으로는 직접 스캔아웃을 확인할 수 없습니다. 게스트 로그에서 단계별 `PASS DMA-BUF`의 `First`와 `Replacement`, 같은 버퍼의 결과를 구분합니다. 모든 단계에서 직접 경로를 요구하려면 지원되는 **격리 시험 환경**에서 다음처럼 실행합니다. 같은 명령의 마지막 인자를 `native_gbm_secondary_transfer`로 바꾸면 CI와 같은 조건입니다.

```sh
bash compositor/tests/native-two-screens-vm.sh host compositor/target/debug/deps/native_two_screens-<hash> /tmp/gbm-two-screens native_gbm_secondary_require_direct
```

## 터치·펜 시험 (가짜 uinput 장치)

같은 작업의 다음 단계는 같은 바이너리와 같은 게스트로 `touch_pen::native_touch_and_pen_map_to_the_right_screen`을 실행합니다(스크립트의 네 번째 인자가 시험 경로이고, 그 이름의 시험이 정확히 하나가 아니면 실패로 끝납니다). 시험은 `tests/native_two_screens/touch_pen.rs`에 있습니다. 컴포지터는 로그인 세션과 같은 `--input-auto`로 시작해 libinput이 seat의 장치를 udev로 찾습니다. 장치는 `tests/uinput-devices.py`(Python 표준 라이브러리만 씀)가 `/dev/uinput`으로 만드는 가짜입니다.

- `Marshmallow Test Touchscreen`: 직접 터치 화면(`INPUT_PROP_DIRECT`, 슬롯 10개)
- `Marshmallow Test Pen Display`: 화면 위 펜(직접 태블릿)
- `Marshmallow Test Pen Tablet`: 화면 없는 펜 태블릿(`INPUT_PROP_POINTER`)

시험 클라이언트는 화면마다 네 변에 붙인 overlay layer surface 하나로 화면 전체를 덮습니다. 그래서 surface 좌표가 곧 그 화면의 논리 좌표이고, 기대 좌표는 장치 위치(0..1)에 논리 크기를 곱한 값입니다. 허용 오차는 1 논리 px입니다(장치 축의 정수화와 `wl_fixed`). 장치가 준비됐는지는 udev가 아니라 컴포지터 로그의 `direct input device mapped … name=<장치 이름> … output=<출력>`으로 기다립니다(장치를 만든 뒤 libinput이 받기까지 1초쯤 걸립니다).

1. **기본 대응:** 세 장치 모두 로그에 주 출력(`NATIVE-1`)으로 대응됩니다. 터치 하나의 `wl_touch.down`·`motion`·`up`이 주 화면 surface의 기대 좌표에 오고, 첫 손가락을 누른 채 둘째 슬롯을 누르면 다른 id로 같은 surface에 옵니다.
2. **누른 채 장치 제거:** 두 번째 helper가 같은 이름의 터치 화면을 만들고 한 손가락을 누른 채 끝나면(uinput 장치 파괴), 그 접촉은 `wl_touch.cancel` 또는 그 id의 `up`으로 끝나고 다음 터치는 정상으로 옵니다.
3. **`map_to_output`:** 설정에 `[[input_device]] name = "Marshmallow Test Touchscreen"`, `map_to_output = "Virtual-2"`를 쓰고 IPC `reload`하면 같은 위치의 터치가 둘째 화면 surface에 옵니다.
4. **회전·배율:** 같은 설정에 `[[output]] name = "Virtual-2"`, `transform = "90"`, `scale = 2.0`을 더해 다시 불러오면 덮은 surface가 (mode 높이/2, mode 너비/2)로 다시 configure됩니다. 터치 (u, v)는 ((1 − v)·너비, u·높이)에 와야 합니다. `wl_output` 변환 90은 내용을 패널 위에서 반시계로 돌리므로 패널의 왼쪽 위에는 논리 좌표의 오른쪽 위가 보이고, 패널에 붙은 터치도 같은 곳을 가리켜야 하기 때문입니다(`input_mapping`의 역변환과 같은 식입니다).
5. **분리·재연결:** 터치가 대응된 둘째 화면을 분리하면(`connector disconnected; removing output`, `wl_output` 제거) 터치는 주 화면으로 갑니다. 다시 꽂으면 새 `wl_output`에 회전·배율이 다시 적용되고 터치가 회전된 좌표로 돌아옵니다.
6. **펜:** libinput은 가짜 펜과 터치 화면을 한 쌍으로 묶어 펜이 가까이 있는 동안과 떠난 직후 터치를 버리므로, 펜은 모든 터치 확인이 끝난 뒤에 씁니다. 펜마다 근접 들어옴·나감을 한 번 거친 뒤(`prime`), 근접 들어옴(태블릿 이름과 surface), 위치, 펜 끝 누름과 압력(0.8, 허용 오차 0.03), 압력을 바꾼 이동(0.4), 첫 버튼(`BTN_STYLUS`) 누름·뗌, 펜 끝 뗌, 근접 나감을 차례로 봅니다. 펜 디스플레이는 `map_to_output`으로 회전된 둘째 화면에, 화면 없는 펜 태블릿은 기본값대로 주 화면 전체에 비례해 대응됩니다. libinput은 태블릿 위치를 최근 보고 몇 개로 평활화하므로 한 번 크게 옮긴 위치는 일부만 반영됩니다(이 장치에서는 4분의 1). 시험은 멈춰 있는 펜처럼 같은 위치를 몇 번 더 보고하고(커널이 같은 값을 버리므로 장치 1단위만 흔듦) 위치가 기대 좌표에 자리 잡는지 봅니다.

이 시험이 다루지 않는 것과 이유:

- **내장·외장 판별에 따른 자동 대응:** uinput 장치는 USB·I2C 같은 버스 부모가 없어 `Unknown`으로 분류되고, 게스트 커넥터 이름(`Virtual-N`)은 내장 패널(eDP·LVDS·DSI)이 아니므로 내장 터치는 내장 패널로, 외장 터치는 내장이 아닌 화면으로 가는 규칙을 구별할 수 없습니다. 이 결정은 `input_mapping`의 단위 테스트에만 있습니다.
- **손을 떼지 않은 채 대응이 바뀌는 경우**(누른 채 출력 분리 등)는 단위 테스트에 맡겼습니다. 이 시험의 분리는 손을 뗀 상태에서만 합니다.
- **화면 없는 펜 태블릿을 회전된 화면에 대응하는 경우:** 지금 구현은 태블릿에도 출력 변환을 그대로 적용합니다. 책상 위 태블릿에 그것이 맞는지는 정해지지 않았으므로 시험으로 굳히지 않았습니다.

## 키보드·마우스 시험 (가짜 uinput 장치)

그다음 단계는 같은 바이너리와 같은 게스트로 `keyboard_pointer::native_keyboard_and_mouse_reach_the_session`을 실행합니다. 시험은 `tests/native_two_screens/keyboard_pointer.rs`에 있습니다. 게스트 커널의 입력 장치에서 udev와 libinput을 거쳐 컴포지터에 닿는 키보드·마우스 입력을 CI에서 보는 시험은 이것뿐입니다(다른 시험은 Wayland 가상 키보드나 IPC를 씁니다). 컴포지터는 `--native-output /dev/dri/cardN auto --headless-gles --render-node … --input-auto --native-resume`로 시작합니다. 장치는 터치·펜 시험과 같은 `tests/uinput-devices.py`가 만들며, 이 시험을 위해 두 종류를 더했습니다.

- `Marshmallow Test Keyboard`(`keyboard`): 키 코드 1~127을 가진 키보드. 명령은 `KEY key 이름 0|1`이고, 이름은 커널 `KEY_` 이름에서 접두사를 뺀 것(`a`, `leftshift`, `rightbrace`)이나 16진 evdev 코드입니다.
- `Marshmallow Test Mouse`(`mouse`): 버튼 셋과 휠이 있는 상대 좌표 마우스. 명령은 `KEY rel DX DY`, `KEY button left|right|middle 0|1`, `KEY wheel 칸수`입니다.

helper는 명령대로만 이벤트를 냅니다. 키 반복(`EV_REP`)도 가속도 없습니다. 시험 클라이언트는 창 하나(`xdg_toplevel`)로 키보드 포커스를 받고, 포인터를 볼 때는 터치·펜 시험처럼 화면마다 overlay layer surface로 덮어 surface 좌표를 그 화면의 논리 좌표로 씁니다. 시험 설정은 `[input] accel_profile = "flat"` 한 줄입니다. libinput의 flat 프로필(속도 0)은 장치 단위를 그대로 넘기므로 기대 좌표를 계산할 수 있습니다. 기본값인 adaptive 가속은 이 시험이 보지 않습니다. 장치가 준비됐는지는 컴포지터 로그의 `native input device connected device=<event 노드>`로 기다립니다. 같은 노드 이름이 다시 쓰이므로, 장치를 만들기 전까지의 줄 수를 세어 두고 그 뒤에 나온 줄만 봅니다. 게스트에는 QEMU가 넣은 입력 장치(event0~3)가 원래 있지만 아무도 누르지 않습니다. 시험은 가짜 장치를 만들기 전에, 컴포지터가 시작하면서 이 장치들을 입력 없이도 받아들여 알리는지부터 기다립니다.

1. **키가 포커스 창에 도착:** A를 누르고 떼면 창이 `wl_keyboard.key`를 evdev 코드(30)로 받습니다. 왼쪽 Shift는 키 이벤트(42)와 함께 `wl_keyboard.modifiers`의 depressed에 Shift 비트를 세우고, Shift를 누른 채의 A도 같은 코드로 오며, Shift를 떼면 depressed가 0이 됩니다.
2. **실제 키로 누르는 단축키:** Super, Alt, Shift, ]를 차례로 누르면 포커스 창이 다른 화면으로 옮겨집니다(창 surface가 그 `wl_output`에만 들어가 있음). Super+Alt+Shift+[는 창을 되돌립니다. 클라이언트는 조합 키 셋(125, 56, 42)의 누름·뗌과 modifiers 이벤트만 받고(셋이 눌린 동안 depressed는 Shift와 다른 두 비트), 단축키를 완성한 대괄호 키는 누름도 뗌도 받지 않습니다. 컴포지터가 조합 키는 그대로 넘기고, 바인딩에 걸린 키는 누름과 그 뗌을 함께 삼키기 때문입니다(`input.rs`의 `suppressed_keys`). 창은 옮겨진 뒤에도 키보드 포커스를 유지합니다.
3. **상대 이동과 화면 경계:** 추가된 화면은 주 화면 오른쪽에 위쪽을 맞춰 놓입니다(IPC `outputs`의 위치로 확인). 마우스를 오른쪽과 아래로 밀면 포인터는 둘째 화면 바깥 모서리의 마지막 픽셀 안에서 멈추고 더 밀어도 그대로입니다. 거기서 왼쪽으로 100 px, 위로 384 px 옮기면 좌표가 정확히 그만큼 바뀝니다(허용 오차 0.01 px. 가장자리에서 멈춘 위치는 끝에서 1/1024 px 안쪽이고 `wl_fixed`는 1/256 px 단위입니다). 둘째 화면 너비만큼 왼쪽으로 가면 공유 경계를 넘어 둘째 화면 surface에 `wl_pointer.leave`, 주 화면 surface에 기대 좌표의 `enter`가 옵니다. 주 화면 왼쪽 끝에서도 x = 0에서 멈추고, 150 px 들어온 뒤 주 화면 너비만큼 오른쪽으로 가면 둘째 화면의 x = 150으로 들어갑니다. 시험의 한 번 이동은 화면 크기를 넘지 않습니다. 컴포지터는 어느 화면에도 없는 위치를 모든 화면 가운데 가장 가까운 점으로 보내므로(`route_pointer`), 한 번에 30000 px을 아래로 보내면 높이가 낮은 둘째 화면의 아래 끝이 아니라 더 긴 주 화면의 아래 모서리로 갑니다(이 시험을 만들 때 그렇게 관찰했습니다). 실제 마우스가 한 번에 보고하는 크기는 아닙니다.
4. **버튼과 휠:** 왼쪽·오른쪽·가운데 버튼의 누름·뗌이 `wl_pointer.button`(0x110~0x112)으로 포인터 아래 surface에 오고, 휠 한 칸은 세로 `wl_pointer.axis`로 옵니다(사용자 쪽으로 돌리면 양수, 반대는 음수). 키보드 포커스를 받지 않는 layer surface를 눌러도 창의 키보드 포커스는 그대로입니다.
5. **키를 누른 채 VT 전환:** Shift와 A를 누른 채 VT를 떠나면(`native session suspended`) 클라이언트는 두 키의 뗌과 depressed가 0인 modifiers를 받습니다. `wl_keyboard.leave`는 오지 않고 창이 포커스를 유지합니다. 돌아온 뒤(`native session resumed with fresh KMS buffers`) 실제로 두 키에서 손을 떼어도 클라이언트에는 아무것도 오지 않습니다. 복귀 때 새로 만든 libinput 컨텍스트는 그 키가 눌리는 것을 본 적이 없기 때문입니다. 돌아온 뒤 아무것도 누르거나 움직이지 않아도 컴포지터가 가짜 장치들을 다시 알리고(`native input device connected`), 그 뒤 첫 이벤트인 마우스의 (−10, +5) 이동이 떠나기 전 위치에서 정확히 그만큼 옵니다. `[input]` 설정이 첫 입력보다 먼저 적용됐다는 뜻입니다(libinput 기본 가속이었다면 이 작은 이동은 줄어서 옵니다). 그다음 B와 A의 누름·뗌은 한 번씩 옵니다.
6. **키를 누른 채 키보드 제거:** 둘째 가짜 키보드에서 오른쪽 Shift와 B를 누른 채 helper를 끝내면(uinput 장치 파괴) 클라이언트는 두 키의 뗌을 한 번씩 받고 depressed가 0이 되며, 포커스는 그대로입니다. 그 뒤 새로 만든 키보드와 처음 키보드의 키가 정상으로 옵니다.

CI에서 이 단계는 10~30초쯤 걸립니다(게스트 안의 시험 자체는 4~11초).

이 시험에 넣지 못한 확인:

- **커서 plane:** 이 게스트의 세션은 KMS 커서 plane을 쓰지 않고 소프트웨어 커서로 그립니다. 컴포지터가 두 CRTC 어느 쪽에서도 커서 plane을 찾지 못하기 때문입니다(`probe_features`). debugfs `state`에는 CRTC마다 커서 plane(`plane-1`, `plane-3`)이 있지만, 포인터를 옮긴 뒤 들여다본 때마다 `crtc=(null)`이었습니다. 러너 커널(7.0)은 virtio-gpu 같은 가상화 드라이버의 커서 plane을, 커서 hotspot 지원을 선언하지(`DRM_CLIENT_CAP_CURSOR_PLANE_HOTSPOT`) 않은 atomic 클라이언트의 plane 목록에서 뺍니다. 컴포지터가 받은 plane 목록에는 primary plane 둘뿐이었습니다. 그래서 "포인터가 있는 화면의 CRTC에 커서 plane이 올라가고 다른 화면으로 따라간다"는 확인은 이 게스트로는 할 수 없어 넣지 않았고, 억지로 켜지도 않았습니다.

## 터치패드 시험 (가짜 uinput 장치)

그다음 단계는 `keyboard_pointer::touchpad::native_touchpad_moves_scrolls_and_swipes`를 실행합니다. 시험은 `tests/native_two_screens/touchpad.rs`에 있고, 키보드·마우스 시험의 클라이언트와 helper 프로세스를 그대로 쓰려고 그 모듈의 자식으로 두었습니다. 다른 제스처 시험은 컴포지터에 완성된 스와이프 이벤트를 넣어 줍니다. 이 시험은 가짜 터치패드에 손가락을 올리고 움직이기만 합니다. 그것을 포인터 이동·스크롤·스와이프로 바꾸는 일은 libinput이, 그에 따라 움직이는 일은 컴포지터가 합니다.

- `Marshmallow Test Touchpad`(`touchpad`): 100x60mm, 슬롯 5개, 버튼 둘인 터치패드. 명령은 `KEY stroke N DX DY`입니다. 손가락 N개(1~4)가 한 프레임에 내려오고, 10ms 간격의 24프레임 동안 패드 너비·높이의 DX·DY만큼 움직인 뒤, 한 프레임에 떨어집니다. 손가락은 12mm 간격으로 나란히 놓이고, 획은 패드 가장자리를 피해 가운데에 놓입니다. udev가 이 장치를 터치패드(`ID_INPUT_TOUCHPAD`)로 표시하지 않으면 helper가 오류로 끝납니다.

설정 파일은 비워 둡니다. 가속, 자연 스크롤, 제스처 설정이 모두 기본값이므로 거리를 계산하지 않고 방향과 순서만 봅니다. 시험 클라이언트는 창 하나를 열고(오버뷰는 창이 있어야 열립니다) 두 화면을 overlay layer surface로 덮습니다. 순서대로 확인하는 것:

1. **한 손가락은 포인터:** 한 손가락을 움직이면 포인터가 덮개 surface 위에 나타나고, 왼쪽으로 움직이면 포인터의 x가 줄어듭니다.
2. **두 손가락은 스크롤:** 두 손가락을 아래로 움직이면 세로 `wl_pointer.axis`가 양수로 오고(자연 스크롤은 기본으로 꺼져 있습니다), 위로 움직이면 음수로 옵니다.
3. **3·4손가락 가로 스와이프:** 네 손가락을 왼쪽으로 두 번 쓸면 작업 공간이 1→2→3으로, 오른쪽으로 두 번 쓸면 3→2→1로 바뀝니다. 첫 작업 공간에서 오른쪽으로 쓸면 아무 일도 없습니다. 세 손가락도 같습니다. 작업 공간 변화는 IPC `subscribe`의 `workspace` 이벤트 순서로 봅니다.
4. **오버뷰:** 네 손가락을 위로 쓸면 오버뷰가 열리고 아래로 쓸면 닫힙니다. IPC가 오버뷰 상태를 알려 주지 않아 간접으로 확인합니다. 오버뷰가 열린 동안의 가로 스와이프는 작업 공간을 바꾸지 않아야 하고, 닫은 뒤의 가로 스와이프는 바꿔야 합니다. 오버뷰가 열리지 않으면 그 사이에 작업 공간이 한 번 더 바뀌고, 닫히지 않으면 마지막 변화가 오지 않습니다.

끝으로 작업 공간 변화의 전체 순서가 2, 3, 2, 1, 2, 1, 2, 1, 2인지 봅니다. 기대하지 않은 변화가 하나라도 끼면 실패합니다.

CI에서 이 단계는 12~30초쯤 걸립니다.

이 시험에 넣지 못한 확인: 탭으로 누르기, 타이핑 중 끄기, 손바닥 무시, 핀치와 홀드, 클라이언트에 전달되는 `pointer-gestures` 스와이프(이 시험의 3·4손가락 스와이프는 모두 컴포지터가 가져갑니다), 보기 전환 레이아웃의 3손가락 뷰포트 이동, 스와이프 거리 문턱의 경계값, 오버뷰 화면 자체.

## explicit sync 시험

같은 게스트에서 `tests/native_two_screens/explicit_sync.rs`의 `native_explicit_sync_acquire_and_release`를 따로 실행합니다(스크립트의 네 번째 인자가 시험 이름입니다). 컴포지터는 `--native-output /dev/dri/cardN auto --headless-gles --render-node … --native-gbm --native-single-output`으로 시작하므로 GBM 스캔아웃 버퍼와 render node의 GL 렌더러로 도는 세션입니다. 게스트의 virtio-gpu render node(virgl)는 timeline syncobj와 `DRM_IOCTL_SYNCOBJ_EVENTFD`를 지원하므로 로그에 `explicit sync (linux-drm-syncobj-v1) advertised`가 남습니다. 시험 클라이언트는 같은 render node에서 GBM으로 XRGB8888 버퍼를 만들어 `zwp_linux_dmabuf_v1.create_immed`로 넘기고, 같은 node에 timeline syncobj 둘(acquire, release)을 만들어 `wp_linux_drm_syncobj_manager_v1.import_timeline`으로 넘깁니다. 점의 신호와 대기는 시험이 CPU에서 ioctl로 합니다.

확인하는 것:

1. 전역이 광고되고 로그가 그렇게 말합니다.
2. 아직 신호되지 않은 acquire 점을 단 커밋은 적용되지 않습니다. 그동안 다른 연결의 대조 surface는 같은 화면에서 세 번 presentation이 끝나지만, 막힌 커밋의 presentation feedback과 frame callback은 오지 않습니다.
3. 시험이 acquire 점을 `DRM_IOCTL_SYNCOBJ_TIMELINE_SIGNAL`로 신호하면 그 커밋이 적용되어 그 화면에서 표시되고 frame callback이 끝납니다.
4. 버퍼 0이 화면에 있는 동안(대조 프레임 세 번) 버퍼 0의 release 점은 신호되지 않습니다. 버퍼 1이 그 자리를 대신해 표시되면 버퍼 0의 release 점이 신호되고(`DRM_IOCTL_SYNCOBJ_TIMELINE_WAIT`, 20초 기한), 버퍼 1의 release 점은 신호되지 않은 채입니다.
5. release 점 없이 acquire 점만 단 커밋은 `no_release_point`, shm 버퍼에 점을 단 커밋은 `unsupported_buffer` 프로토콜 오류로 끊기고, 세션은 계속 표시합니다.

변이로 확인한 것: acquire 대기(`handlers/compositor.rs`의 acquire 점 blocker)를 끄면 2가, 커밋 때 release 점을 바로 신호하게 하면 4가 실패합니다.

이 시험이 확인하지 못하는 것(실제 GPU 필요):

- **GPU가 신호하는 점:** 여기서는 acquire 점을 CPU가 신호합니다. virgl의 fence는 호스트의 소프트웨어 렌더러(llvmpipe)에서 끝나므로, 실제 GPU 큐의 timeline이 늦게 끝나는 경우나 클라이언트가 GPU 작업을 제출하기 전에 커밋하는 경우(wait-for-submit)의 타이밍은 보지 않습니다.
- **implicit sync가 없는 드라이버:** NVIDIA 독점 드라이버처럼 dmabuf에 implicit fence를 달지 않는 드라이버에서 acquire 점만으로 찢어짐 없이 표시되는지는 확인하지 않습니다.
- **release 점과 GPU 읽기의 경합:** 컴포지터(Smithay)는 렌더러가 버퍼의 마지막 참조를 놓을 때 release 점을 신호합니다. 실제 GPU에서 렌더러가 아직 그 버퍼를 읽는 중일 때 신호되어 클라이언트가 덮어쓰는 경합이 없는지는 이 게스트에서 드러나지 않습니다.
- **Vulkan·Mesa 실제 클라이언트:** 시험 클라이언트는 직접 만든 것입니다. Mesa(AMD·Intel)의 Vulkan WSI, NVIDIA의 EGL/Vulkan 같은 실제 클라이언트와의 동작은 실기기 체크리스트에 남습니다.
- **직접 스캔아웃:** 클라이언트 버퍼는 합성되어 표시됩니다. 이 게스트의 virtio-gpu primary plane은 형식 modifier 목록(`IN_FORMATS`)을 내지 않아 컴포지터가 직접 스캔아웃을 제안하지 않으므로, 클라이언트 dmabuf가 plane에 직접 올라가는 경로의 acquire·release는 다루지 않습니다. KMS에 버퍼를 넘기는 코드 자체는 러너의 VKMS에서 따로 시험합니다([VKMS-TEST.ko.md](VKMS-TEST.ko.md)).

## 이 시험이 확인하지 못하는 것

이것은 QEMU virtio-gpu 게스트이지 실제 GPU나 모니터가 아닙니다. 다음은 여전히 실기기에서 확인해야 합니다.

- **실제 연결 감지:** 분리·재연결은 sysfs `status`를 강제하고 change uevent를 보내는 방식입니다. 케이블의 HPD 펄스, EDID 다시 읽기 지연, DP MST, 깨어나는 모니터가 잠시 끊겼다 붙는 경우는 재현하지 않습니다.
- **추가 출력의 mode 유지:** main에서 추가 출력은 분리되면 `wl_output`째 제거되고, 다시 꽂으면 새 출력으로 추가되어 우선 mode로 켜집니다. 출력 관리로 고른 mode를 기억하지 않는 것이 현재 정의이므로 이 시험은 주 출력의 mode 유지만 봅니다.
- **실제 모니터의 mode 목록:** 게스트의 첫 head는 재연결 때마다 같은 EDID 없는 목록을 냅니다. 모니터가 다시 연결되면서 목록이 바뀌어 원래 mode를 잃는 경우("원래 모드를 잃은 화면")는 단위 테스트에만 있습니다.
- **표시 내용:** debugfs로 컴포지터의 framebuffer가 CRTC에 올라갔는지와 presentation 완료만 봅니다. 화면에 실제로 보이는 색, 방향, 찢어짐은 보지 않습니다. virgl은 호스트 Mesa가 그리므로 GPU 드라이버별 modifier, 대역폭·클럭 같은 공유 자원 제약, 두 화면의 서로 다른 주사율도 확인하지 않습니다.
- **GBM 경로:** 기본 두 화면 시험은 dumb buffer와 앱의 `wl_shm`을, explicit sync 시험은 GBM 화면 하나를 씁니다. 별도 두 화면 GBM 시험에서의 `Direct`도 해당 게스트의 presentation 증거입니다. 실제 GPU의 plane·modifier 호환성이나 물리 모니터의 표시 결과와는 다릅니다.
- **VT 복귀 때 콘솔이 둘째 화면을 어떻게 두는지:** fbcon이 둘째 CRTC를 끄는지 복제하는지는 드라이버마다 다릅니다. 이 시험은 복귀 뒤 컴포지터가 두 화면을 다시 내보내는지만 봅니다.
- **입력:** 기본 두 화면 시험은 창 이동을 IPC로 부르고, 가상 키 입력을 게스트 내부 시험 컴포지터에만 보냅니다. 실제 키로 누르는 창 이동 단축키와 상대 포인터 이동은 키보드·마우스 시험이 가짜 uinput 장치로 확인합니다. 포인터로 창을 끌어 화면 경계를 넘기는 이동은 확인하지 않습니다.
- **실제 키보드·마우스:** 키보드·마우스 시험의 장치도 게스트 안의 uinput 가짜이고 이벤트는 helper가 한 번에 하나씩 냅니다. 실제 키보드의 quirk(롤오버·고스팅, Fn·미디어 키, 스캔코드 대응), 키 반복의 체감(반복은 클라이언트가 하며 이 시험은 보지 않음), 배열 전환과 입력기, 실제 마우스의 DPI와 adaptive 가속·속도 설정, 고해상도 휠, 버튼 채터링 처리, 터치패드(탭, 타이핑 중 끄기, 손바닥 무시, 핀치. 두 손가락 스크롤과 3·4손가락 스와이프는 위 터치패드 시험 절의 가짜 패드로만 봤고, 가짜 패드는 압력과 접촉 면적이 없고 손가락이 고르게 움직이므로 실제 손가락의 떨림과 제스처 인식 감도는 보지 못합니다), 무선·USB 장치가 끊겼다 붙는 경우, 입력 지연은 실기기에서 확인해야 합니다. 하드웨어 커서 plane도 이 게스트에서는 확인하지 못합니다(위 키보드·마우스 시험 절). 화면 경계는 배율 1, 회전 없음, 위쪽을 맞춘 1280x800과 1024x768 한 가지 배치에서만 봤습니다.
- **실제 터치·펜:** 터치·펜 시험의 장치는 QEMU 게스트 안의 uinput 가짜입니다. 실제 패널의 보정(calibration) 오차와 장치별 quirk, 손바닥 무시(palm rejection), 실제 압력 곡선과 도구 id·일련번호·지우개 같은 도구 종류, 펌웨어·버스가 알려 주는 내장·외장 정보(`ID_INTEGRATION`), 입력 지연, 무선·USB 장치의 끊김과 재연결, 실제 펜과 손가락 사이의 arbitration 시간은 실기기에서 확인해야 합니다.
- **노트북 덮개:** 내장 패널(`eDP`) 이름을 쓰지 않으므로 덮개 정책은 다루지 않습니다.

## 다음 단계

- 두 화면을 쓰는 같은 게스트에서 실제 Quickshell 패널을 눌러 분리 전의 편집기를 다시 활성화하고 입력하는지 확인.
- 자동 추가 대신 커넥터를 명시하는 `--native-multi-output … --native-gbm` 경로도 같은 게스트에서 확인.
