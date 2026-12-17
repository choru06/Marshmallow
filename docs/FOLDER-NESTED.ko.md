# 중첩 세션에서 Super+E 확인하기

로그인한 데스크톱에 키를 보내지 않고, 별도 Xvfb 안에서 Marshmallow 컴포지터의
Winit 백엔드와 실제 Quickshell을 구동한다. 두 경우 모두 새 프로필과 세션 버스를 쓴다.

- 기본 폴더 앱이 없을 때: 번들 **파일** 창이 하나 열려 포커스를 유지해야 한다.
- 기본 앱을 지정했을 때: GIO가 테스트용 기본 앱에 홈 경로를 정확히 한 번 전달하고,
  이 앱이 실행한 번들 **파일** 창도 같은 검사를 통과해야 한다.

두 경로 모두 임시 `python3` 래퍼가 실제 **파일** 앱에 전달하는 인자를 기록해
홈 경로가 정확히 한 번 전달됐는지 확인한다. 창 안에 폴더 내용까지 제대로
그려졌는지는 이 검사로 알 수 없다.

## 재현

[CI의 패키지 목록과 버전](../.github/workflows/folder-nested.yml)을 기준으로 준비한
일회용 Debian 13 amd64 환경에서 저장소 루트로 이동한다. 일반 사용자로 실행한다.
[Quickshell](https://packages.debian.org/trixie-backports/quickshell)은 Qt 비공개 ABI가
일치하는 trixie-backports 빌드를 쓴다. 배포판의 Qt와 다른 버전의 PySide6을 섞지 않는다.

```sh
python3 -B tests/test_folder_nested.py -v
cargo build --locked --manifest-path compositor/Cargo.toml --bin marshmallow-compositor
cargo build --locked --manifest-path companion-shell/standalone/rust/Cargo.toml --bin marshmallow-daemon
python3 -B tests/folder_nested.py
```

첫 명령은 잘못된 성공 판정을 걸러내는 단위 테스트다. 마지막 명령에서
`PASS fallback`과 `PASS configured`가 모두 나오고 종료 코드가 0이어야 한다.
필수 도구가 없거나 창을 확인하지 못하면 실패다. 이 검사는 물리 키보드 입력,
실제 TTY 로그인, DRM/KMS 출력이나 외부 파일 관리자 자체의 작동을 증명하지 않는다.

## 독립 세션 복구와 화면 배율 확인

위와 같은 **일회용 환경**에서 두 바이너리를 빌드한 뒤 일반 사용자로 실행한다.
셸 재시작을 생략하는 생성 프로필 대신 설치 사본의 네이티브 실행 계획을
`--dry-run`으로 확인한다. 실제 실행은 세션 감독기와 셸 시작 가드를 거치며
각 검사에 전용 Wayland 소켓과 D-Bus를 쓴다. Linux의 pidfd와 `/proc` 자식
프로세스 정보가 필요하며 배율 검사에는 `wlr-randr`도 필요하다.

```sh
set -e
/usr/bin/python3 -B tests/test_recovery_login.py -v
/usr/bin/python3 -B tests/test_recovery_loss.py -v
/usr/bin/python3 -B tests/test_recovery_editor.py -v
(cd tests && /usr/bin/python3 -B -m unittest -v test_recovery_preview.PreviewUnitTests)
/usr/bin/python3 -B tests/test_recovery_nested.py -v
/usr/bin/python3 -B tests/test_recovery_preview.py -v
```

앞 네 명령은 잘못된 대상이나 오래된 응답을 성공으로 오인하지 않는지 검사한다.
이것만 통과해서는 복구를 확인한 것이 아니다. 마지막 두 명령은 다음을 검사한다.

- **03 · 저장하지 않은 문서**: Xvfb 안의 Winit에서 창 데몬과 셸을 차례로
  비정상 종료한다. 재시작할 때마다 같은 Qt 편집기에서 기존 내용이 남고
  새 입력이 들어가며 창 전환 목록이 다시 채워져야 한다. 셸 재시작 한도를
  소진하면 별도 복구 창이 나타나고 원래 문서로 돌아가 계속 입력할 수 있어야 한다.
- **13 · 배율 미리보기**: 설치 사본에만 테스트용 진입점을 붙여
  가상 출력 `HEADLESS-1`의 배율을 바꾼다. 컴포지터가 실제로 보고하는 값을
  읽어 다음 세 경우를 구분한다. **확인 전 셸 종료** 시 15초 만료 전에
  원래 배율로 돌아와야 하고, **변경 유지**를 선택하면 셸을 재시작해도
  적용한 배율이 남아야 한다. **응답하지 않은 경우**에는 셸을 종료하지 않고
  15초 확인 기한이 지나 원래 배율로 돌아오는지 따로 확인한다.
  **설정을 열지 않는 경우**, **배율을 100%로 둔 채 설정만 여닫는 경우**도
  별도 로그인에서 확인한다. 이렇게 하면 첫 입력, 설정을 닫을 때의 포커스
  복귀, 배율 원복 뒤 입력을 구분할 수 있다.
  다섯 경우 모두 같은 편집기에 미저장 내용이 남고, 해당 세션의 Rust 가상
  키보드로 보낸 새 숫자가 입력되어야 한다. 물리 키보드는 쓰지 않는다.

마지막 명령은 건너뛴 검사 없이 성공해야 하며, CI에서 각 경우의
`PASS headless:` 완료 표시도 정확히 한 번씩 확인한다. 전용 세션의 로그에서는
키보드 포커스 대상 종류만 추려 마지막 16건까지 표시한다. `layer`에서
`window`로 바뀌는 것은 컴포지터가 새 대상을 선택했다는 뜻일 뿐이다.
설정 닫기 요청의 응답이나 전환 효과의 종료, 포커스 로그 하나만으로는
편집기 입력이 돌아왔다고 판정하지 않는다.

이는 개인 세션이나 물리 모니터, 실제 로그인 관리자, 임의의 편집기 앱을
검사하는 절차가 아니다. 별도 장비에서의 확인 결과와 구분한다.
