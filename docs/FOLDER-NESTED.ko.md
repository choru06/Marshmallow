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
