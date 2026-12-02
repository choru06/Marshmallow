# 기여 안내 / Contributing

## 로컬 검사 / Local checks

Linux에서 저장소 루트의 명령을 실행하세요. 검사는 임시 프로필에 설치하고 제거하며, Python 표준 라이브러리만 사용합니다.

From the repository root on Linux, run the checks below. They install and remove the theme in a temporary profile using the Python standard library.

```sh
python3 -B tests/verify.py
python3 -B tests/test_security.py
python3 -B tests/test_system_surfaces.py
node --test tests/test_*.js
```

셸 UI를 바꿀 때에는 Qt 6 Quick Test 또는 PySide6가 필요합니다. CI는 PySide6-Essentials 6.12.1을 별도 환경에 설치하고 다음 검사를 필수로 실행합니다. 오프스크린 소프트웨어 렌더링도 Qt가 연결하는 시스템 GL/EGL 라이브러리가 필요하며, Ubuntu에서는 `libgl1 libegl1`을 설치합니다. `--require-runtime`은 런타임이 없을 때 검사를 통과시키지 않고 실행 진단을 출력합니다.

```sh
python3 -B tests/shell_components.py --require-runtime
python3 -B tests/test_memo_input.py --require-runtime
```

설치 목록을 직접 확인하려면 임시 데이터 경로를 지정하세요. / To inspect the planned files and try the installer yourself, use a temporary data directory.

```sh
(
  set -eu
  profile=$(mktemp -d)
  trap 'rm -rf -- "$profile"' EXIT
  python3 manage.py install --data-home "$profile/share"
  python3 manage.py install --apply --data-home "$profile/share"
  python3 manage.py remove --apply --data-home "$profile/share"
)
```

## 변경 제안 / Reporting a change

- 변경 이유와 재현 절차, 검사 결과를 적어 주세요. / Describe the reason for the change, steps to reproduce and check results.
- 화면·입력 변경은 한글 표시, 가로·세로 배치, 주요 터치 영역(최소 48×48 논리 px), 움직임 줄이기 중 확인한 항목을 적어 주세요. 실기기와 가상 화면을 구분해 주세요. / For UI changes, report which checks you ran for Korean text, both orientations, primary touch targets (at least 48×48 logical px) and reduced motion. Identify the physical device or virtual display used.
- 공유할 캡처와 로그에서 사용자 이름, 개인 경로, 창 제목을 가려 주세요. / Redact usernames, personal paths and window titles from screenshots and logs.
