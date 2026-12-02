# 기여 안내 / Contributing

## 로컬 검사 / Local checks

Linux에서 저장소 루트의 명령을 실행하세요. 검사는 임시 프로필에 설치하고 제거하며, Python 표준 라이브러리만 사용합니다.

From the repository root on Linux, run the checks below. They install and remove the theme in a temporary profile using the Python standard library.

```sh
python3 -B tests/verify.py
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

## 셸 개인화 검사 / Shell personalization checks

커스터마이징·위젯·아일랜드를 바꿨다면 아래 검사도 실행하세요. Node는 순수 설정 스키마를, Qt Quick Test는 실제 QML과 포인터·키보드·합성 터치를 검사합니다. 서비스와 저장 경합은 테스트 대역을 사용합니다.

```sh
node tests/test_settings_schema.js
python3 -B tests/shell_components.py --require-runtime
```

Qt 6 qmltestrunner가 없으면 별도 Python 가상 환경에 `PySide6-Essentials==6.12.1`을 설치할 수 있습니다. `--require-runtime`은 실행 환경이 없을 때 실패하게 하며 CI에서도 사용합니다. 기본 설치·제거 검사는 계속 Python 표준 라이브러리만 필요합니다.

새 화면의 사용법과 실제로 확인한 범위는 [개인화 안내](docs/PERSONALIZATION.ko.md)에 기록합니다. Quickshell·KWin이 있는 환경에서는 `python3 -B tests/shell_smoke.py`도 실행하고, 네이티브 세션 검사를 하지 못했다면 PR에 명시하세요.
