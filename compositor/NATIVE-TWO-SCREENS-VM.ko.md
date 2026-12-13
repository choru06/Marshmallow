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
2. **창을 다른 화면으로:** 창이 처음 들어간 화면(`wl_surface.enter`)에서 IPC `action move-to-output-next`로 다른 화면으로 옮기면 그 화면에만 들어가고, 그 화면에서 presentation이 끝납니다. `move-to-output-previous`로 돌아오는 것도 같이 봅니다. 단축키(Super+Alt+Shift+]/[) 대신 같은 동작을 IPC로 부릅니다. 게스트에 입력 장치가 없기 때문입니다.
3. **주 화면 넘기기:** 주 화면 커넥터를 분리하면 로그에 `primary display disconnected`가 남고 그 커넥터에는 아무것도 내보내지 않습니다. 창과 출력을 지정하지 않은 셸 막대(layer surface)는 남은 화면으로 옮겨져 다시 configure되고 그 화면에서 표시됩니다. 이때 잠금을 요청하면 확정되고, 남은 화면의 잠금 surface가 표시됩니다. 다시 연결하면 `primary display reconnected` 뒤 창이 원래 화면으로 돌아와 그곳에서 표시되고, 두 커넥터 모두 다시 컴포지터가 내보냅니다.
4. **재연결 뒤 mode 유지:** 출력 관리 프로토콜(`zwlr_output_manager_v1`)로 주 화면을 우선 mode가 아닌 mode(있으면 1024x768)로 바꿉니다. 설정이 `succeeded`로 끝나면 `wl_output` 현재 mode, 출력 관리 head의 현재 mode, debugfs의 CRTC mode가 모두 그 mode여야 합니다. 주 화면을 다시 분리·재연결한 뒤에도 셋 다 그 mode이고 창이 그 화면에서 표시됩니다.
5. **두 화면에서 VT 왕복:** VT를 떠났다 돌아온 뒤 두 커넥터 모두 컴포지터가 다시 내보내고, 창이 각 화면에서 표시되며, 주 화면은 4단계에서 고른 mode를 유지합니다.
6. **자동 시작은 한 번만:** 시험 설정의 `autostart`가 표시 파일에 한 줄을 쓰고 `--spawn`도 다른 파일에 한 줄을 씁니다. VT 왕복, 주 화면 분리·재연결, IPC `reload`(로그 `config reloaded; autostart remains startup-only`) 뒤에도 두 파일은 한 줄씩이고, 로그의 `spawned pid=…` 순서로 자동 시작이 `--spawn`보다 먼저 실행됐는지 봅니다. 헤드리스 쪽은 `spawn.rs`의 단위 테스트가 실행 순서와 건너뛰기 조건을 이미 검사하므로, 이 시험은 네이티브 세션에서 한 번만 실행되는지만 봅니다.

로컬에서는 KVM, virtme-ng, QEMU OpenGL 표시 모듈, 호스트 render node가 있으면 같은 스크립트를 씁니다.

```sh
cargo test --locked --features native-session --manifest-path compositor/Cargo.toml --test native_two_screens --no-run
bash compositor/tests/native-two-screens-vm.sh host compositor/target/debug/deps/native_two_screens-<hash> /tmp/two-screens
```

## 이 시험이 확인하지 못하는 것

이것은 QEMU virtio-gpu 게스트이지 실제 GPU나 모니터가 아닙니다. 다음은 여전히 실기기에서 확인해야 합니다.

- **실제 연결 감지:** 분리·재연결은 sysfs `status`를 강제하고 change uevent를 보내는 방식입니다. 케이블의 HPD 펄스, EDID 다시 읽기 지연, DP MST, 깨어나는 모니터가 잠시 끊겼다 붙는 경우는 재현하지 않습니다.
- **추가 출력의 mode 유지:** main에서 추가 출력은 분리되면 `wl_output`째 제거되고, 다시 꽂으면 새 출력으로 추가되어 우선 mode로 켜집니다. 출력 관리로 고른 mode를 기억하지 않는 것이 현재 정의이므로 이 시험은 주 출력의 mode 유지만 봅니다.
- **실제 모니터의 mode 목록:** 게스트의 첫 head는 재연결 때마다 같은 EDID 없는 목록을 냅니다. 모니터가 다시 연결되면서 목록이 바뀌어 원래 mode를 잃는 경우("원래 모드를 잃은 화면")는 단위 테스트에만 있습니다.
- **표시 내용:** debugfs로 컴포지터의 framebuffer가 CRTC에 올라갔는지와 presentation 완료만 봅니다. 화면에 실제로 보이는 색, 방향, 찢어짐은 보지 않습니다. virgl은 호스트 Mesa가 그리므로 GPU 드라이버별 modifier, 대역폭·클럭 같은 공유 자원 제약, 두 화면의 서로 다른 주사율도 확인하지 않습니다.
- **GBM 경로:** 이 시험은 기본 dumb buffer 직접 합성(`--native-output … auto`)만 씁니다. `--native-multi-output … --native-gbm`은 실기기 체크리스트에 남습니다.
- **VT 복귀 때 콘솔이 둘째 화면을 어떻게 두는지:** fbcon이 둘째 CRTC를 끄는지 복제하는지는 드라이버마다 다릅니다. 이 시험은 복귀 뒤 컴포지터가 두 화면을 다시 내보내는지만 봅니다.
- **입력:** 게스트에 키보드·포인터가 없어 창 이동을 IPC로 부릅니다. 포인터로 창을 끌어 화면 경계를 넘기는 이동과 단축키 자체는 확인하지 않습니다.
- **노트북 덮개:** 내장 패널(`eDP`) 이름을 쓰지 않으므로 덮개 정책은 다루지 않습니다.

## 다음 단계

- 둘째 화면 분리·재연결(`connector disconnected; removing output`, `display connected; output added`)과 `wl_output` 전역 제거·추가.
- GBM 경로(`--native-multi-output … --native-gbm`)를 같은 게스트에서 돌릴 수 있는지 확인.
