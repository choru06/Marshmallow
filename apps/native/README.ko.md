# MallowKit Phase 0
일반 Qt Quick 앱을 Quickshell 없이 실행하는 독립 참조 구현. 설치/자동 시작/셸 설정을 변경하지 않는다.

## 실행 (리포지토리 루트)
Python 3.10+, PySide6-Essentials 6.12.1 권장 (기존 CI와 동일).
```sh
python3 -m venv .venv-native
. .venv-native/bin/activate
python -m pip install PySide6-Essentials==6.12.1
python -m apps.native calculator
python -m apps.native gallery --flavour Mint --dark --reduced-motion
```
Qt 플랫폼 플러그인 및 디스플레이 환경은 배포판에 맞게 준비한다.
`--radius 8..40`, `--light/--dark`, `--flavour`, `--reduced-motion`은 실행별 옵션이다. 기본은 딸기우유 밝은 테마. 시스템/셸 테마 live sync는 아직 없다. 글꼴은 번들 나눔스퀘어라운드 등록 실패 시 Qt 기본 글꼴.
갤러리 변경은 현재 프로세스에서만 유지된다. 계산기 입력은 최대 128자, 사칙연산·괄호·단항 부호·소수/과학 표기. 결과를 직접 복사하거나 다음 식에 사용한다. Decimal 34자리 문맥(반올림 가능), 유한한 중간 결과·지수 범위 제한. 백분율/공학용/기록은 후속.

## 검증
```sh
python -m unittest discover -s apps/native/tests -p 'test_core.py' -v
QT_QPA_PLATFORM=offscreen QT_QUICK_BACKEND=software python -m unittest discover -s apps/native/tests -p 'test_qml.py' -v
```
실제 Wayland/물리 터치/IME/스크린리더/분수 배율/전체 기존 CI는 별도 검증. QML 모듈 `Marshmallow.Kit 1.0`은 일반 Qt Quick Controls 기반; 외부 앱은 import path에 `apps/native/qml`을 추가하고 theme 계약을 주입한다. Python host는 참조 구현이며 C++ 배포/설치, 테마 IPC, 네이티브 재질은 후속이다.
