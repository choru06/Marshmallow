# Chrome·Electron 한글 입력 (text-input v1)

마시멜로 컴포지터는 `zwp_text_input_manager_v1`을 제공하고, 그 요청을 실행 중인
`zwp_input_method_v2` 입력기(fcitx5 등)에 연결합니다. GTK·Qt처럼 `text-input-v3`를
쓰는 앱은 이전과 같이 Smithay의 v3 경로를 그대로 사용합니다.

## 왜 필요한가

- Chromium은 Wayland에서 `--enable-wayland-ime`를 켜야 입력기를 씁니다. 오래된
  Chromium과 Electron 앱은 이때 `text-input-v1`만 사용합니다.
- 2025년 4월 이후 Chromium은 기본으로 `text-input-v3`를 쓰고,
  `--wayland-text-input-version=1`로 v1을 고를 수 있습니다
  ([Chromium 커밋 e48954bd](https://chromium.googlesource.com/chromium/src/+/e48954bdc391fcba2fd20a5a40a8a16332cf1638),
  [Fcitx 5 Wayland 안내](https://fcitx-im.org/wiki/Using_Fcitx_5_on_Wayland)).
- 그전까지 마시멜로에는 v1 전역이 없어서, v1을 쓰는 앱은 입력기에 연결될 수 없었습니다.

`--enable-wayland-ime` 자체는 앱 쪽 설정이라 컴포지터가 대신 켤 수 없습니다.

## 동작 계약

- 키보드 포커스를 가진 클라이언트가 그 클라이언트의 표면에 대해 `activate`할 때만
  입력기를 켭니다. 포커스가 없는 클라이언트의 `activate`는 무시합니다.
- `text-input-v3`가 활성인 동안에는 v1 활성화를 무시하고, 입력기 결과도 v1로 보내지
  않습니다.
- 키보드 포커스가 다른 표면으로 가면 v1 세션을 끝냅니다(`leave`, 남은 조합 문자열은
  빈 문자열로 지움). 입력기 `deactivate`는 Smithay가 이미 보냅니다.
- 입력기의 `commit` 한 번이 v1 이벤트 한 묶음이 됩니다. 순서는
  `delete_surrounding_text` → `commit_string` → `preedit_styling`·`preedit_cursor` →
  `preedit_string`입니다. 조합 문자열은 밑줄로, 입력기가 준 선택 구간은 선택 스타일로
  표시합니다. 이벤트의 serial은 앱의 마지막 `commit_state` 값입니다.
- `set_surrounding_text`, `set_content_type`은 입력기에 그대로 전합니다. 내용 힌트 비트는
  v1과 v3가 같고, 용도 값은 v3에 `pin`(9)이 끼어 있어 v1의 `date`(9) 이후를 하나씩
  밀어서 보냅니다.
- `set_cursor_rectangle`은 입력기 후보 창 위치에 반영합니다.
- 입력기가 나중에 실행되어도, 이미 활성인 v1 세션이 있으면 그 입력기를 바로 켭니다.

### 구현 방식과 한계

- Smithay 0.7은 입력기를 v3에만 연결하고, 입력기를 켜는 함수가 크레이트 내부용입니다.
  그래서 `zwp_input_method_manager_v2`와 `zwp_input_method_v2` 요청을 마시멜로의
  `Dispatch`가 먼저 보고 Smithay 처리기를 그대로 호출합니다. v3 경로는 바뀌지 않습니다.
- 새 입력기 객체는 생성 요청이 끝난 뒤 클라이언트의 프로토콜 id로 찾습니다
  (`New<I>`가 핸들을 내주지 않기 때문입니다).
- 이 모듈이 입력기에 보낸 `done`만큼 입력기 `commit`의 serial을 줄여서 Smithay에 넘깁니다.
  그래야 v1 세션 뒤에도 v3의 serial 비교가 맞습니다.
- v1의 `reset`은 입력기 v2에 대응 요청이 없어 전하지 않습니다. 앱이 조합을 강제로
  끝낸 직후 입력기가 이전 조합을 이어갈 수 있습니다.
- `show_input_panel`·`hide_input_panel`·`set_preferred_language`·`invoke_action`은
  대응 기능이 없어 무시합니다.

## 자동 검사

`compositor/src/handlers/text_input_v1_tests.rs`는 실제 Wayland 클라이언트 두 개(앱과
입력기 역할)로 다음을 확인합니다.

- 활성화 시 `enter`, 입력기 `activate`·`content_type`·`surrounding_text`.
- ㅎ → 하 → 한 조합, `한` 확정과 다음 음절 ㄱ 시작, 조합 취소와 주변 글자 삭제.
- `deactivate` 뒤 `leave`와 입력기 `deactivate`, 그 뒤 입력이 앱에 가지 않음.
- v1 세션 뒤 v3 앱의 확정 문자열이 버려지지 않음(serial 보정).
- 다른 앱이 포커스를 가져가면 세션이 끝나고, 뒤에 있는 앱은 다시 켤 수 없음.
- 입력기를 나중에 실행해도 기다리던 앱에 연결됨.

```sh
cargo test --locked --manifest-path compositor/Cargo.toml text_input_v1
```

## 실제 앱에서 확인하는 방법

자동 검사는 fcitx5와 Chromium을 실행하지 않습니다. 실제 확인은 아래 순서로 합니다.

1. 마시멜로 세션(또는 중첩 실행)에서 fcitx5를 실행하고 한글(Hangul) 입력기를 켭니다.
   `GTK_IM_MODULE`·`QT_IM_MODULE`은 비워 두는 편이 Wayland 경로 확인에 맞습니다.
2. Chrome/Chromium을 v1으로 실행합니다.

   ```sh
   chromium --ozone-platform=wayland --enable-wayland-ime --wayland-text-input-version=1
   ```

   비교를 위해 `--wayland-text-input-version=3`으로도 한 번 실행합니다.
3. Electron 앱(예: VS Code)은 다음처럼 실행합니다.

   ```sh
   code --ozone-platform=wayland --enable-wayland-ime
   ```

4. 각 앱의 입력란에서 확인합니다.
   - `한글`을 칠 때 조합 중인 글자에 밑줄이 보이고, 음절이 바뀔 때 앞 글자가 확정되는지.
   - 조합 중 Backspace가 자모 단위로 지워지는지, Enter·Space·클릭으로 조합이 끝나는지.
   - 한자 후보 창이 커서 근처에 뜨는지.
   - 다른 창으로 포커스를 옮겼다 돌아와도 입력이 이어지는지, 다른 창에 글자가 새지 않는지.
   - 같은 세션의 GTK·Qt 앱(text-input-v3)에서도 한글 입력이 그대로 되는지.

`WAYLAND_DEBUG=1`로 앱을 실행하면 `zwp_text_input_v1` 요청과 이벤트를 볼 수 있습니다.
