# Mallow Compat — 통합 앱 호환성 실행 계층

2026-12-06 갱신 (`df8ca143`) · Phase 0.3 (`apps/compat/`)이 `main`에 통합되어 있습니다(`.github/workflows/mallow-compat.yml`). 아래 1절의 열린 PR #9–#17 표기는 초기 기획 시점(`4c5c224`) 기준이며, 이후 `standalone`·`apps/native`·`mallow_agent` 기초가 함께 `main`에 반영되었습니다.

목표: 사용자가 운영체제나 실행 엔진 이름을 몰라도 앱을 찾고 열 수 있는 마시멜로.
호환 엔진은 독립적으로 설치/교체하고, 앱 실행과 설치/권한/테마/창/IME/AI 지원을 구분한다.
모든 프로그램이 작동한다는 보장은 하지 않는다.

## 기존 개발과 연결

검토 기준 main 4c5c224, 20개 브랜치, PR #1–#17. #9–#17은 열려 있다.
#1/#5/#7/#8은 merged, #2/#3/#4/#6은 별도 통합 후 closed (각 최신 변경이 모두 들어갔다고 가정하지 않는다).
backup/pre-author-rewrite는 복구용이며 기능의 base로 사용하지 않는다.

- [#17 기술 전략](https://github.com/choru06/Marshmallow/pull/17)의 APP-C01~03 및 IME-C01~03을 구현 백로그의 근거로 삼는다. 특히 docs/research/APP-COMPATIBILITY-AND-INPUT.ko.md의 실행/테마/AI capability 분리를 유지한다. #17 전체를 merge하거나 해당 연구 문서를 복제하지 않는다.
- [#9 RDP](https://github.com/choru06/Marshmallow/pull/9)는 실제 Windows 호스트 연결에 사용한다. 새로운 FreeRDP 클라이언트를 만들지 않는다. Wine 실패 시 사용자에게 원격 실행을 선택하도록 한다.
- [#10](https://github.com/choru06/Marshmallow/pull/10), [#11](https://github.com/choru06/Marshmallow/pull/11), [#12](https://github.com/choru06/Marshmallow/pull/12), [#13](https://github.com/choru06/Marshmallow/pull/13)에서 Launcher/doctor/설정/IME 등 공유 파일을 변경 중이다. Phase 0에서는 기존 셸, 앱 실험실, 설치 파일을 변경하지 않는다.
- [#14](https://github.com/choru06/Marshmallow/pull/14)는 refactor/standalone 대상. 실행 계획은 compositor와 독립적으로 유지하고 창 활성화/닫기/작업공간은 기존 backend capability에 의존한다.
- [#15 AI](https://github.com/choru06/Marshmallow/pull/15)와 [#16 MallowKit](https://github.com/choru06/Marshmallow/pull/16)의 승인형 intent 및 UI 계약을 사용한다. AI에 임의 명령, 파일 실행, 패키지 설치 권한을 주지 않는다. UI 연결 전에는 native intent 제공 없음.
- 기존 [AppLauncher](../companion-shell/app-launch/integration.md)의 native DesktopEntry 실행 및 Qt/GTK3 외형 경로를 보존한다. 외형 프로필과 실행 환경 프로필을 별개 데이터로 유지한다.

## Phase 1 통합 후보

이 브랜치는 #480, #487, #503, #513, #522, #525, #533, #541의 정확한 head 이력을 포함하는 통합 검증 후보이다. main에 병합되었다는 뜻은 아니다. 개별 기능의 실행 조건과 한계는 아래 [통합 사용 계약](compat/MALLOW-COMPAT-INTEGRATION.ko.md)을 따른다.

## 현재 구현: 명시적으로 선택한 로컬 런타임 호출

Linux + Python 3.9 이상. 필요한 엔진을 배포판 또는 신뢰하는 upstream 경로에서 별도로 설치한다.
진단은 명령 존재 여부만 확인한다. 버전·GPU·Android 초기화·실제 설치·창 표시·로그인 상태는 검증하지 않는다.
plan은 읽기 전용이며 run만 명시적으로 선택한 대상을 실행한다. 예시 파일/앱 ID는 실제 소유한 앱으로 바꾼다.

    python3 -B -m apps.compat doctor
    mkdir -m 700 "$HOME/mallow-example-prefix"
    python3 -B -m apps.compat plan auto "/path/to/app.exe" --prefix "$HOME/mallow-example-prefix"
    python3 -B -m apps.compat run wine "/path/to/app.exe" --prefix "$HOME/mallow-example-prefix"
    python3 -B -m apps.compat plan wine "/path/to/setup.msi" --prefix "$HOME/mallow-example-prefix"
    python3 -B -m apps.compat plan auto "/path/to/app.apk"
    python3 -B -m apps.compat run android com.example.app
    python3 -B -m apps.compat run flatpak org.kde.krita
    python3 -B -m apps.compat run snap example
    python3 -B -m apps.compat plan steam 12345
    python3 -B -m apps.compat plan appimage "/path/to/app.AppImage"

| 대상 | 현재 경로 | 필요 조건 및 제한 |
| --- | --- | --- |
| Windows EXE/MSI | Wine, 명시적 prefix | 해당 앱의 API·아키텍처·런타임 지원 필요. MSI는 설치 작업. Wine 자체가 prefix 초기화 가능 |
| Android APK/앱 ID | Waydroid app install/launch | 이미 사용자가 구성한 Android 환경. binder/kernel/ABI/GPU/session, 앱별 GMS·DRM 제한 |
| Flatpak | flatpak run | 설치된 앱 및 적합한 runtime |
| Snap | snap run | 배포판 지원과 설치된 앱 |
| Steam | steam -applaunch | Steam이 native/Proton을 선택; 임의 EXE를 Proton으로 보내지 않음 |
| AppImage | 실행 파일 직접 호출 | ELF/AI marker, 실행 권한, 아키텍처/FUSE 등 조건; 헤더는 신뢰 검증이 아님 |
| Linux native | 기존 AppLauncher | 기존 XDG precedence, DesktopEntry 및 DBusActivatable 흐름 |

파일 확장자는 자동 분류의 힌트일 뿐이다. apk/msi의 plan은 설치임을 표시한다. run은 파일을 실제 실행하거나 설치하며 신뢰하는 파일만 사용한다. EXE도 설치 프로그램일 수 있다. 비공유 prefix는 설정 분리를 돕지만 샌드박스가 아니다. 이 후보는 prefix 파일 시스템 내부 접근이나 Wine의 Z: 매핑을 제한하지 않는다. APK 설치도 별도의 Android 앱 권한을 요구할 수 있다. 명령 인수 배열을 사용하며 shell eval, 자동 다운로드, sudo, chmod, 레지스트리 수정을 하지 않는다. 단, 호출된 엔진 자체의 정상 동작(예: Steam 업데이트, Wine prefix 초기화)을 차단하는 것은 아니다. 파일은 검사 후 실행 사이에 변할 수 있으므로 공격자 제어 디렉터리의 파일을 신뢰하지 않는다. 실행 프로세스의 종료 코드는 앱 창이 나타나거나 기능이 정상이라는 증거가 아니다.

## RAM 및 전력 사용

[런타임 수명·메모리·전력 관리 계약](compat/MALLOW-COMPAT-RESOURCES.ko.md)을 따른다. 엔진은 설치와 실행을 분리하며 기본 자동 시작하지 않는다. 읽기 전용 `budget`은 호스트 가용 메모리와 사용자가 지정한 예상 추가 피크/여유량을 비교한다. 자동 종료나 시스템 정책 적용은 아직 구현하지 않았다.

## 파일 검사 및 등록 앱 보관함 (Phase 0.2)

- `python3 -B -m apps.compat inspect "/path/to/app.exe"` — PE/ELF/CFB/APK 후보 헤더 및 CPU 아키텍처 힌트. 실행하거나 압축을 풀지 않는다. 확장자가 맞아도 서명·안전·호환성은 미검증.
- `python3 -B -m apps.compat catalog add "내 앱" wine "/path/to/app.exe" --prefix "$HOME/mallow-example-prefix"` — 현재 명령이 설치된 실행 엔진으로 명시적 등록. 설치 작업은 제외한다.
- `python3 -B -m apps.compat catalog list` — 등록 ID, 이름, 엔진만 확인.
- `python3 -B -m apps.compat catalog plan APP_ID`, `python3 -B -m apps.compat catalog run APP_ID` — 실행 전 재검증 및 명시적 실행.
- `python3 -B -m apps.compat catalog remove APP_ID` — 등록 메타데이터만 삭제. 프로그램·Wine prefix·사용자 데이터는 보존한다.

자세한 보안 범위와 제한은 [파일 검사·앱 등록 계약](compat/MALLOW-COMPAT-CATALOG.ko.md) 참조.

## 설치 출처 및 실행 환경 조회 (Phase 0.3)

`python3 -B -m apps.compat inventory flatpak`은 사용자 설치와 기본 시스템 설치의 앱 ref를 별도 스냅샷으로 조회한다. 같은 앱 ID가 여러 곳에 있어도 합치지 않는다. 출력의 engine/target을 그대로 등록·계획할 수 있다.

    python3 -B -m apps.compat plan flatpak-user app/org.kde.krita/x86_64/stable
    python3 -B -m apps.compat catalog add "Krita" flatpak-system app/org.kde.krita/x86_64/stable
    python3 -B -m apps.compat inventory waydroid

Waydroid status는 session/container의 보고 상태만 보여 주며 앱이 준비되었다고 단정하지 않는다. 명시적으로 조회할 때만 외부 명령을 실행하며 자동 시작·설치·권한 변경·정기 조회는 하지 않는다. [설치 조회 계약](compat/MALLOW-COMPAT-INVENTORY.ko.md) 참조.

## Wine 관리 환경 (Phase 0.4)

`python3 -B -m apps.compat prefix create graphics`로 전용 빈 폴더를 만들고, `prefix plan-init graphics`로 계획을 확인한 뒤 `prefix init graphics`로 명시적 초기화를 요청할 수 있다. `prefix list`와 `prefix detail graphics`는 읽기 전용이며 실제 실행 준비/유휴 여부를 판단하지 않는다. 기존 환경 및 앱 데이터는 그대로 유지한다. [Wine 환경 관리 계약](compat/MALLOW-COMPAT-PREFIXES.ko.md) 참조.

## 앱 목록과 자연 종료 대기 (Phase 0.5)

`inventory android-apps`로 실행 중이라고 보고된 Waydroid의 앱 이름과 exact package ID를 조회한다. 정지·동결 상태에서는 조회하지 않는다. `prefix wait graphics --seconds 4`는 선택한 관리 환경의 시스템 wineserver 자연 종료 대기 명령을 호출한다. 둘 다 명시적 1회 요청이며 자동 종료·자동 세션 시작·유휴 polling은 없다. 백업 가능 여부나 완전한 실행 준비를 보장하지 않는다. 관련 문서의 upstream 제한 및 경합 조건을 참조한다.

## 앱별 Wine 호환성 레시피 (Phase 0.6)

`catalog recipe APP_ID`로 설정과 리비전을 조회하고 `catalog configure APP_ID --revision REVISION --graphics native-first --hud fps --dxvk-fps 40`으로 명시적으로 설정한다. DLL load order, Wine debug, DXVK HUD 및 최신 DXVK FPS 제한 설정을 자식 프로세스에 전달한다. 기존 v1 등록을 읽고 변경할 때만 v2로 저장하며, 실제 DXVK 사용/호환성/전력 개선은 미검증이다. [레시피 계약](compat/MALLOW-COMPAT-RECIPES.ko.md) 참조.

## 명시적 Wine 엔진 연결 (Phase 0.7)

새 빈 관리 환경에 `prefix bind NAME /absolute/wine/bin`으로 설치된 Wine 번들을 연결한다. `prefix engine NAME`으로 확인하고 초기화·앱 실행·자연 종료 대기에 동일한 entrypoint를 사용한다. 실제 버전/ABI 확인이나 자동 설치·업그레이드는 아니다. [엔진 연결 계약](compat/MALLOW-COMPAT-ENGINES.ko.md) 참조.

## 실행 엔진 확장과 파일별 경로 조회 (확장 Phase 0.7)

기존 Wine·Waydroid·Flatpak·Snap·Steam·AppImage 경로와 명시적 실행 계약을 유지하며 설치된 엔진에 다음 경로를 추가한다. 추가 런타임은 기본 번들에 포함하지 않고 필요한 경우에만 사용한다.

| 엔진 | 대상 | 실행 계약 및 제한 |
| --- | --- | --- |
| java | 실행 가능한 JAR | `java -jar`; Main-Class 및 JRE 버전·의존성 필요 |
| dotnet | framework-dependent 앱 DLL | `dotnet exec`; 호환 Linux .NET runtime과 runtimeconfig/dependencies 필요. 일반 DLL이나 Windows 전용 UI 지원 보장 없음 |
| mono | 관리형 EXE | `mono`; Mono API 호환 앱만 가능, 일반 Win32 EXE는 Wine 선택 |
| python | .py/.pyw | `python3`; 설치된 의존성 사용, pip/venv 자동 생성 없음 |
| node | .js/.mjs/.cjs | `node`; 브라우저 전용 JS 및 npm 의존성 자동 설치 없음 |
| dosbox | .exe/.com | `dosbox FILE`; DOS 전용, 엔진이 파일의 상위 디렉터리를 게스트에 마운트할 수 있음. 신뢰하는 별도 게임 폴더에서 사용 |
| scummvm | 사용자가 설정한 게임 target | `scummvm TARGET`; 게임 데이터·설정 및 지원 엔진 필요, 일반 EXE 에뮬레이션 아님 |
| box64 | x86_64 Linux ELF (확장자 무관) | `box64 FILE`; 호스트/CPU·라이브러리 조건 필요, PE/APK/AppImage를 Box64에 직접 넘기지 않음 |

    python3 -B -m apps.compat routes "/path/to/app.exe"
    python3 -B -m apps.compat plan auto "/path/to/app.jar"
    python3 -B -m apps.compat plan dotnet "/path/to/app.dll"
    python3 -B -m apps.compat plan mono "/path/to/managed.exe"
    python3 -B -m apps.compat plan dosbox "/path/to/game.com"
    python3 -B -m apps.compat plan scummvm configured-target
    python3 -B -m apps.compat plan box64 "/path/to/linux-x86_64-app"
    python3 -B -m apps.compat catalog add "Java 앱" java "/path/to/app.jar"

`routes`는 기존 bounded inspector의 파일 헤더 힌트, 확장자 기반 후보, PATH 명령 탐지, 설치/실행 구분과 Wine prefix 필요 여부를 JSON으로 보여 준다. 후보는 성공 가능성 순위나 실제 파일 유효성 판단이 아니다. `.exe`에 Wine·Mono·DOSBox가 표시되어도 기본 auto는 Wine 그대로이며, Mono·DOSBox는 사용자가 명시적으로 고른다. JAR만 auto 대상에 추가한다. DLL, 스크립트, DOS 파일, Box64는 명시적 선택만 허용한다. 명령이 없거나 실행에 실패해도 다른 엔진으로 자동 실행하지 않는다. 새 파일 기반 앱도 기존 canonical path/identity 재검증과 등록 계약을 따른다. 등록된 앱은 의존 DLL/JAR/게임 데이터 전체의 해시 또는 런타임 버전까지 고정하지 않는다.

실제 엔진 바이너리를 번들하거나 설치/업데이트하지 않으며, 외부 엔진의 자체 설정·다운로드·파일 접근을 격리하지 않는다. DOSBox의 경로는 따옴표 및 제어 문자를 거절하고 임의 guest command 옵션을 받지 않는다. ScummVM은 보수적인 target 이름만 받으며 설치 상태를 조회하지 않는다. Box64는 ELF/CPU 헤더 힌트만 확인하고 실제 ABI·동적 링커·호스트 지원·GPU는 검증하지 않는다. FEX/QEMU user-mode/Distrobox/Bottles는 다음 단계에서 추가한다. QEMU system-mode는 별도 후보이다. CLI와 catalog 범위이며 런처 GUI와 MIME 통합, 엔진별 실제 앱 시험은 별도 단계다.

upstream 실행 계약: [Java](https://docs.oracle.com/en/java/javase/17/docs/specs/man/java.html) · [.NET](https://learn.microsoft.com/en-us/dotnet/core/tools/dotnet) · [Mono](https://www.mono-project.com/docs/advanced/runtime/) · [DOSBox](https://manpages.debian.org/bookworm/dosbox/dosbox.1.en.html) · [ScummVM](https://docs.scummvm.org/en/v2026.3.0/advanced_topics/command_line.html) · [Box64](https://github.com/ptitSeb/box64).

## CPU 변환 및 기존 실행 환경 연동 (Phase 0.8)

추가 어댑터는 기존 `plan`, `run`, `catalog`, `doctor`를 그대로 사용한다.

| 엔진 | 대상 및 전제 |
| --- | --- |
| fex | x86/x86-64 little-endian ELF, 설치된 FEXInterpreter 및 호환 호스트/RootFS |
| qemu-i386 / qemu-x86_64 | x86 32/64비트 ELF |
| qemu-arm / qemu-aarch64 | ARM 32/64비트 ELF |
| qemu-riscv32 / qemu-riscv64 | RISC-V 32/64비트 ELF |
| bottles | 이미 구성한 Bottle/Program, 설치된 bottles-cli |
| bottles-flatpak | 이미 구성한 Flatpak Bottles의 Bottle/Program |
| distrobox | 이미 구성한 rootless Distrobox의 Container/Command |

    python3 -B -m apps.compat routes "/path/to/arm64-app"
    python3 -B -m apps.compat plan qemu-aarch64 "/path/to/arm64-app"
    python3 -B -m apps.compat plan fex "/path/to/x86-app"
    python3 -B -m apps.compat plan bottles-flatpak "Creative Bottle/Program"
    python3 -B -m apps.compat plan distrobox "fedora-work/krita"
    python3 -B -m apps.compat catalog add "Fedora Krita" distrobox "fedora-work/krita"

CPU 후보는 ELF machine, 32/64비트 class, little-endian byte order를 함께 확인한다. Box64도 같은 기준으로 보강했다. RISC-V 비트 수를 구분하고 PE/APK/AppImage는 CPU user-mode 엔진에 직접 넘기지 않는다. 헤더가 맞아도 Linux ABI, 실행 가능한 ELF인지, 동적 링커 및 라이브러리, 호스트 ISA/GPU/커널 지원은 확인하지 않는다. QEMU user-mode는 다른 OS의 커널·드라이버·VM 전체를 실행하는 시스템 에뮬레이터가 아니다. 추가 CPU 후보도 auto 실행 대상이 아니다.

Bottles·Distrobox는 정확한 환경과 프로그램을 명시하는 두 부분의 selector를 등록한다. 이름에 제한된 ASCII 문자만 허용하며 임의 명령 인수·셸 문법·root 옵션을 전달하지 않는다. 지원되는 selector의 범위와 엔진 자체의 설정/동작은 별개다. Flatpak 명령 존재 여부는 Bottles 설치 여부가 아니다. Distrobox의 `enter`는 기존 환경의 초기화·시작 등 upstream 동작을 수행할 수 있다. 구성된 신뢰할 수 있는 rootless 환경을 사용해야 하며 공유 홈/장치/Wayland 연결은 샌드박스가 아니다. 컨테이너나 Bottle의 생성·설치·삭제는 구현하지 않는다. 앱 등록을 삭제해도 실행 환경과 앱 데이터는 남는다.

upstream: [QEMU user-mode](https://www.qemu.org/docs/master/user/main.html) · [FEX](https://github.com/FEX-Emu/FEX) · [Bottles CLI](https://docs.usebottles.com/advanced/cli) · [Distrobox enter](https://distrobox.it/usage/distrobox-enter/).

## 파일 관리자에서 호환 경로 확인 (Phase 0.9)

`python3 -B -m apps.native files`에서 프로그램 파일을 선택한 뒤 **호환 엔진 확인** 또는 Ctrl+Shift+O로 `routes`의 후보를 조회한다. 기존 문서 열기/미리보기와 별도 경로이며, 설치 여부 대신 명령 발견 여부를 정확히 표시한다. 알려진 프로그램 확장자, 확장자 없는 파일 및 실행 권한이 있는 일반 파일을 metadata 기준으로 표시한다. 선택 요청에서만 bounded inspector를 호출한다. 파일 identity 재검사, 닫기/검색 변경 시 늦은 결과 폐기, 기본 문서 열기 정책을 유지한다. 이 모달은 실행·설치 또는 명령 복사/실행을 하지 않는다. 실제 실행은 기존 명시적 CLI로 한다. standalone native bundle에는 필요한 compat Python runtime만 포함하고 테스트·캐시는 제외한다.

## 파일 관리자 명시적 실행 및 설치 요청 (Phase 0.10)

호환 엔진 조회 → 엔진 선택 → 계획 확인 → 실행/설치 요청의 두 단계 승인으로 연결한다. Wine은 기존 사용자 소유 prefix 경로가 필수이며 관리 환경 초기화 계약을 유지한다. plan은 순수 Python planner를 재사용하고 파일의 scan identity 및 엔진/prefix fingerprint를 포함한다. 확인 직전 검사한 snapshot을 별도 Python supervisor에 제한된 JSON 인수로 전달한다. supervisor는 같은 허용된 파일 route로 계획을 다시 생성하고 전체 snapshot을 비교한 후 기존 `execute`를 호출하므로 임의 argv, shell, root, 자동 fallback을 허용하지 않는다. 확인은 1회 소비되며 취소·검색 변경·탭 이동·파일 교체 시 계획을 폐기한다.

MSI/APK는 일반 실행과 별도 설치 요청으로 표시한다. EXE도 설치 프로그램일 수 있다. 설치/실행은 사용자 권한으로 파일을 수정할 수 있으며 sandbox가 아니다. supervisor는 설치 번들 협력 잠금을 유지하고 관리 Wine prefix guard를 기존과 동일하게 적용한다. 파일 관리자는 supervisor 종료를 비차단 조회하고 호출 결과만 표시하며 한 창에서 동시에 하나의 supervisor만 시작한다. 파일 관리자 종료는 승인한 앱을 종료하지 않는다. 표준 입출력은 폐기하며 터미널·interactive CLI 지원, 실제 앱 readiness, 자식 전체 수명 추적, 런타임 설치 마법사는 별도 단계이다.

## 통합 호환 앱 센터 (Phase 0.11)

`python3 -B -m apps.native compat`에서 기존 카탈로그 앱 목록을 확인하고 등록·검색·실행 계획 확인·등록 해제를 수행한다. CLI와 동일한 저장소 및 schema, 파일/prefix identity, Wine 레시피를 재사용한다. 파일 경로는 절대 경로, 환경 selector와 앱 ID는 기존 검증을 따르며 설치 작업을 등록하지 않는다. 승인 시 별도 supervisor가 카탈로그를 다시 조회하고 전체 계획 snapshot을 비교하며, 변경/삭제된 등록이나 엔진/파일은 거절한다. no-shell/root 금지, Wine guard, 설치 번들 잠금을 유지한다. 실행 중 UI는 비차단이며 창 종료가 앱 종료를 의미하지 않는다. 한 창에서 하나의 실행 호출을 추적한다. 카탈로그 조회/변경은 worker에서 수행한다. 자동 설치·앱 스캔·MIME 연결·실제 준비 상태 확인 및 셸 런처 등록은 아직 미구현이다.

## 설치 앱 탐색 및 런처 연결 (Phase 0.12)

앱 센터에서 Flatpak/Android 원본을 명시적으로 조회하고 목록에서 선택해 등록한다. 기존 inventory의 시간/출력 제한, scope 및 Waydroid running-state gate를 재사용한다. 조회 결과는 설치 보고이며 호환성 결과가 아니다. Android 상태가 바뀌면 후보를 폐기하며 세션 시작 요청은 하지 않는다. 재등록 시 동일한 엔진/target/prefix/identity의 레코드를 협력 쓰기 잠금 아래 재사용한다. 일반 수동 등록은 기존 중복 허용 동작을 유지한다.

사용자 메뉴의 앱 센터 항목은 `python3 -B -m apps.native.compat_launcher register`로 명시적으로 등록한다. `status`/`remove`도 제공하고 기존 task manager entry와 충돌하지 않는다. 표준 desktop entry를 읽는 기존 셸 런처에서도 발견될 수 있다. 사용자 수정 파일은 변경하지 않으며, 앱별 desktop entry/독 자동 고정 및 설치 번들 자동 등록은 별도 단계이다.

## Wine 후보 탐색 및 앱별 메뉴 런처 (Phase 0.13)

사용자가 지정한 기존 Wine prefix의 Program Files/Program Files (x86)에서 bounded PE 헤더 후보를 찾는다. 심볼릭 링크/특수 파일은 열지 않으며 descriptor-relative 디렉터리 탐색, 6,000개 항목 및 6단계 깊이 제한을 적용한다. 등록 전 동일 후보와 file/prefix identity를 재검사하고 catalog planner에서 해당 identity를 다시 비교한다. 설치된 앱임을 보장하지 않으며 .lnk/레지스트리 실행, Wine 시작 또는 자동 설치는 수행하지 않는다.

앱별 표준 desktop entry는 고정된 카탈로그 ID만 인수로 전달하여 앱 센터에서 계획을 열고 별도 승인한다. 앱 경로나 실행 명령을 desktop entry에 넣지 않는다. 메뉴 런처 관리 또는 compat_launcher CLI에서 명시적으로 등록/제거하며 사용자 수정 파일을 보존한다. 앱 등록 해제 전에 런처를 제거해야 한다. 독 고정/실제 창 그룹핑 및 Bottles/Distrobox 탐색은 별도 단계이다.

## 런타임 준비 마법사 (Phase 0.14)

`python3 -B -m apps.compat setup` 또는 앱 센터 런타임 준비에서 모든 실행 엔진의 PATH 상태, os-release의 제한된 ID/version/variant, CPU, 공식 문서 및 준비 조건을 확인한다. OS release는 제한된 일반 파일의 데이터만 읽으며 쉘 평가하지 않는다. Debian/Ubuntu/Fedora/Arch x86-64의 일부 고정 패키지에 대해서만 package manager와 sudo 존재를 확인하고 설치 후보 argv를 제공한다. ID_LIKE로 추측하지 않고 불변 호스트/기타 배포판/CPU에서는 문서 안내만 제공한다. 패키지 버전, 저장소 설정 및 실제 설치 가능 여부는 미검증이다. 앱 센터는 명령 복사만 지원하고 권한 상승/다운로드/저장소 수정/자동 설치를 수행하지 않는다. Wine 환경 탭에서 기존 PrefixManager의 목록 및 빈 디렉터리 생성, 초기화 계획/실행 CLI 복사를 지원한다. 초기화 자체는 기존 CLI에서 명시적으로 수행한다.

공식 참고: [Debian Wine](https://wiki.debian.org/Wine), [Fedora Wine](https://packages.fedoraproject.org/pkgs/wine/wine/), [Arch QEMU](https://archlinux.org/packages/extra/x86_64/qemu-user/), [Waydroid](https://docs.waydro.id/usage/install-on-desktops).

## QEMU/KVM 전체 시스템 가상화 (Phase 0.15)

`python3 -B -m apps.compat vm status`는 QEMU 명령 및 x86-64 호스트의 /dev/kvm API를 확인한다. KVM과 TCG는 명시적 선택이며 실패 시 자동 전환하지 않는다. 첫 단계는 BIOS 기반 x86-64 PC와 GTK 화면, 기존 사용자 소유 .raw/.iso 미디어로 제한한다. `vm create-disk /절대/경로.raw --size-gib 32`는 새 희소 RAW 파일을 0600으로 생성하며 덮어쓰지 않는다.

`vm plan --disk /절대/경로.raw --write-disk --iso /절대/설치.iso --accelerator tcg` 또는 `vm run`에 동일 인수를 사용한다. ISO 단독 부팅도 가능하다. RAW 디스크는 쓰기 승인 필수, ISO는 읽기 전용이다. 임의 QEMU 옵션, QCOW2 backing chain, 호스트 블록 장치, 네트워크, 공유 폴더, USB 패스스루 및 모니터/시리얼 연결은 제공하지 않는다. Linux O_PATH와 FD 검증 후 QEMU fdset으로 전달하며 raw/file 드라이버를 명시해 자동 포맷 감지를 피한다. 파일/엔진 identity를 재검사하며 root를 거절한다. 쓰기 디스크에는 supervisor가 협력 flock을 유지하며 QEMU 자체 이미지 잠금도 해제하지 않는다. 다른 도구의 쓰기나 같은 사용자에 의한 파일 변경을 모두 배제하는 보안 경계는 아니다. 앱 센터에서 실행 계획을 승인하면 별도 supervisor가 같은 계획을 다시 생성해 비교 후 실행한다. RAM 512~16384 MiB/CPU 1~16 범위를 제한하고 호스트 RAM 여유는 추정치로 안내한다. QEMU 자체는 샌드박스가 아니고 게스트 준비 상태/실제 호환성은 미검증이다. UEFI/TPM, 네트워크, QCOW2, VM 영구 카탈로그, 게스트 앱 전달, 종료/일시정지 관리는 후속 단계이다.

공식 참고: [QEMU system invocation](https://www.qemu.org/docs/master/system/invocation.html).

## 영구 가상 머신 프로필 (Phase 0.16)

`vm save NAME --disk /절대/경로.raw --write-disk --accelerator tcg`로 검증된 설정을 사용자 전용 별도 저장소에 등록한다. `vm list`, `vm plan-saved ID`, `vm run-saved ID`, `vm remove ID` 및 앱 센터의 가상 머신 화면에서 동일한 설정을 관리한다. 저장소는 catalog의 private directory/ID/lock을 재사용하되 앱 레코드와 별도 schema를 사용한다. 임의 argv를 저장하지 않으며 원자적 신규 등록과 보존형 등록 해제를 제공한다. 읽기 실패 레코드는 자동 삭제하지 않는다.

정상 게스트 쓰기로 변경되는 RAW mtime/ctime은 영구 프로필의 비교에서 제외하고 경로/장치/inode/소유권/모드/크기를 유지한다. ISO는 전체 fingerprint를 비교한다. 모든 실행은 새 전체 fingerprint의 기존 VMPlan을 작성하며 GUI 1회 승인 및 supervisor 재검사를 유지한다. 프로필은 설정의 편의 저장소이지 실행 권한이 아니다. 승인한 계획 이후 프로필 삭제는 별도 실행 취소가 아니며 미디어 변경 검증은 유지한다. ISO 분리 및 리소스 변경은 새 프로필 저장으로 가능하며 원본 프로필/미디어는 보존한다. 기존 부팅한 디스크는 수정 없이 저장 프로필에서 재실행할 수 있다. UEFI/TPM, QCOW2, VM lifecycle 관리 및 게스트 앱 통합은 별도 단계이다.

## UEFI/OVMF 부팅 (Phase 0.17)

BIOS 기본값과 기존 v1 프로필을 유지한다. 선택적 `--firmware uefi --firmware-code /절대/CODE.fd --firmware-vars /절대/VM_VARS.fd`는 Q35와 두 개의 명시적 raw pflash 노드를 사용한다. CODE는 읽기 전용, VARS는 사용자 전용 0600 단일 링크 파일로 쓰기 가능하다. 2/4MiB 합계 및 플래시 정렬은 형식 힌트이며 진짜 OVMF 쌍 또는 Secure Boot를 검증하지 않는다. `vm create-vars TEMPLATE.fd DEST.fd`는 신뢰하는 배포판 템플릿을 배타적으로 복사하며 덮어쓰지 않는다. 파일 FD pin, 실행 전 전체 fingerprint 및 협력 NVRAM 잠금을 적용한다. v2 프로필은 CODE 전체 identity 및 NVRAM 안정 identity를 보존하고 정상 게스트 변수 쓰기를 허용한다. v1 BIOS 프로필을 읽기 전용 호환 방식으로 지원한다. GUI에서도 펌웨어 선택 및 NVRAM 복사를 제공한다. swtpm 명령 존재는 진단하되 TPM 장치 연결은 미구현이며 Secure Boot 및 Windows 11 호환성을 보장하지 않는다. 펌웨어 패키지와 일치하는 CODE/VARS 조합은 사용자가 신뢰하는 배포판에서 준비한다. UEFI는 장치별 bootindex를 사용해 ISO를 우선하고 BIOS의 -boot order/once와 혼합하지 않는다. 설치 후에는 ISO를 분리한 프로필로 부팅한다. [QEMU bootindex 참고](https://www.qemu.org/docs/master/system/bootindex.html).

## 목표 구조

    기존 앱 보관함 / MallowKit 앱 센터
       -> 사용자 명시 선택 / 파일 종류 / 설치된 앱 ID
       -> AppRecord + CapabilityMatrix + RuntimeProfile
       -> Mallow Compat planner (읽기 전용)
       -> 사용자 확인 (설치/권한/환경 변경)
       -> runtime adapter + supervisor
       -> KDE / standalone 창 backend

공통 AppRecord는 내부 UUID, exact desktop ID 또는 Android package ID, 출처, 엔진/버전, runtime profile ID를 갖는다. ID namespace로 동일 앱 이름/동일 desktop ID의 충돌을 방지한다. runtime profile에는 engine-specific allowlist 설정만 둔다. 임의 명령, 임의 환경 변수, 자동 fallback 실행은 허용하지 않는다. 실제 런타임/창/파일/IME/테마/펜/GPU/AI/DRM의 지원 여부를 독립적으로 기록하고 테스트 환경과 증거를 남긴다. 앱 목록을 검색한 것만으로 앱을 실행하지 않는다.

상태 계약: unknown → command-found → prerequisites-checked → user-confirmed → starting → invocation-returned / failed / cancelled → (실제 신호가 있을 때만) ready. 공유 서비스와 외부 앱을 임의로 종료하거나 재시도하지 않는다. 실패한 호출의 결과가 불명확할 때 재실행을 자동으로 제안하지 않고 상태를 재조회한다. Phase 0은 command-found와 계획 및 호출 종료 코드까지만 제공한다.

## 구현 순서와 수용 기준

| 단계 | 기능 | 출시 gate |
| --- | --- | --- |
| 0 | 독립 Python planner/CLI, 진단, 단위 회귀 검사 | 파일/ID/prefix 검증, dry-run 부작용 없음, no shell, root 차단 |
| 1 | MallowKit 앱 센터, Wine prefix 생성·관리·복구, Waydroid 상태/설치·앱 카탈로그 | 사용자 확인, 설치 진행률, session 준비 신호, XDG 사용자 폴더 보호, 앱별 제거/백업, 엔진 미설치 안내 |
| 2 | AppLauncher/독/검색/MIME 연결, 앱별 recipe 및 실제 테스트 DB | 기존 앱 스타일/고정 목록 유지, exact ID, 한글 IME, 파일 권한, 48px 터치/좁은 창, #9~#16 통합 CI |
| 3 | Wine/DXVK/VKD3D, Gamescope, Bottles/Lutris·Steam 연동, 버전별 엔진 공급 | GPU/드라이버별 실측, 32/64비트, 앱별 Wine 버전, 아티팩트 서명/해시 및 라이선스 검토, 이전 버전으로 rollback |
| 4 | Distrobox/Podman 등 다른 Linux userspace, Box64/FEX(ARM), QEMU/KVM/libvirt | 호스트/게스트 ABI 및 권한 검증, rootless 기본·파일 공유 명시 승인, 실제 VM/원격 Windows는 별도 계층 |
| 5 | 기존 #9 기반 원격 Windows, 선택적 다른 원격/웹앱, 레거시 DOSBox/ScummVM | 원격 인증/권한/포커스/복구; 라이선스 있는 게스트와 앱만 사용; 로컬/원격을 명확히 표시 |

Darling(macOS CLI 등 일부) 및 기타 연구용 시스템은 실험 후보로만 검토한다. iOS/macOS 상용 GUI 앱 전체 실행, 커널 드라이버·보안 모듈·DRM·anti-cheat 우회는 약속하지 않는다. 격리된 VM이나 실제 원격 OS가 더 적합하면 사용자에게 별도 선택지를 제공한다. 자체 Wine/Waydroid 포크나 모든 upstream 바이너리를 기본 배포물에 포함하는 방식은 피한다. 재배포가 필요한 구성 요소마다 라이선스·상표·소스 제공·공급망 검증을 별도로 처리한다.

## 대표 실기기 테스트 후보

| 영역 | 후보 | 실제 검증 |
| --- | --- | --- |
| 창/입력 | Wine Notepad, 사용자 제공 Windows 앱 | 실행·종료·한글·파일 열기·HiDPI |
| 창작 | Blender/Krita native, 사용자 보유 Windows 3D 앱 | GPU·펜 압력·파일 입출력·플러그인·안정성, native 우선 |
| 게임 | 사용자 소유 Steam 게임 | Proton 버전·GPU·전체화면·컨트롤러, anti-cheat 조건 |
| Android | 테스트용 공개 APK 및 설치 패키지 | 설치·실행·멀티윈도·회전·IME·권한 |
| 장애 | runtime 없음/잘못된 ID/손상 파일/세션 미초기화 | 오류·취소·재시도·데이터 보존 |

모든 위 항목은 미실측이다. 자동 검사는 실제 런타임이나 그래픽 세션을 설치/실행하지 않으며, 앱 호환성 결과를 주장하지 않는다.

    python3 -B -m unittest discover -s apps/compat/tests -v

## upstream 계약

- https://www.winehq.org/ 및 배포판 Wine man page
- https://docs.waydro.id/usage/waydroid-command-line-options
- https://docs.waydro.id/usage/install-and-run-android-applications
- https://docs.flatpak.org/en/latest/flatpak-command-reference.html
- https://snapcraft.io/docs
- https://github.com/ValveSoftware/Proton (Steam Play용; upstream 기여 정책 존중)
- https://github.com/AppImage/AppImageSpec
- https://specifications.freedesktop.org/desktop-entry-spec/latest/

## Phase 0.18 — 소프트웨어 TPM 2.0

명시적 UEFI 요청에서만 swtpm foreground sidecar를 연결한다. `vm create-tpm PATH`로 기존 폴더를 덮어쓰지 않는 사용자 전용 0700 디렉터리를 만들고 `--tpm-state PATH`로 사용한다. 상태 파일은 허용된 swtpm 이름의 일반 파일로 제한하고, 공유/배타 flock 및 전체 실행 승인 스냅샷을 사용한다. VM 프로필 v3은 상태 디렉터리의 안정적인 identity를 저장하므로 정상 TPM 쓰기를 허용하되 폴더 교체는 거절한다. v1/v2 읽기 호환 유지. 시작 시에만 임시 private Unix socket을 생성하고 QEMU의 emulator/tpm-tis에 연결하며 소유한 sidecar만 종료한다. 물리 TPM, 네트워크, 자동 패키지 설치, Secure Boot 보장, EK 인증서 발급, 실제 OS 호환성 보장은 제공하지 않는다. TPM 상태를 NVRAM 및 디스크와 함께 백업한다. [QEMU TPM 문서](https://www.qemu.org/docs/master/specs/tpm.html), [swtpm 매뉴얼](https://manpages.debian.org/unstable/swtpm/swtpm.8.en.html).

## Phase 0.19 — QMP VM 라이프사이클

네이티브 앱 센터가 승인한 VM 실행에만 제어 채널을 추가한다. 0700 임시 디렉터리 안의 Unix listener에 미리 클라이언트를 연결하고 경로를 즉시 제거한 뒤 listener FD를 supervisor 및 QEMU에 상속한다. 고정된 -chardev socket,fd 및 -mon mode=control 옵션만 추가하고 기존 미디어/TPM 승인과 잠금을 유지한다. QMP capability handshake, ID 일치, 64 KiB 프레임, 이벤트 수 및 전체 시간 제한을 적용한다. 허용 동작은 query-status/stop/cont/system_powerdown/system_reset뿐이다. ACPI 종료 요청은 완료가 아니며 자동 kill/quit으로 전환하지 않는다. 하드웨어 재설정은 데이터 손실 위험 확인을 요구한다. 오류/시간 초과는 요청 적용 여부 불명으로 표시하고 연결을 닫으며 재전송하지 않는다. 제어는 동일 앱 센터 창에서 시작한 단일 VM에 국한되고 창 종료 시 게스트는 유지되지만 재접속은 지원하지 않는다. 기존 CLI는 QMP 없이 동작한다. [QEMU QMP reference](https://www.qemu.org/docs/master/interop/qemu-qmp-ref.html), [QEMU invocation](https://www.qemu.org/docs/master/system/invocation.html).

QMP 제어 요청 직전에는 GUI의 이전 상태와 별도로 query-status를 다시 요청한다. 현재 상태가 작업 조건과 맞지 않으면 변경 명령을 전송하지 않고 최신 상태를 반환하며 채널은 유지한다. 조회와 실제 명령은 원자적이지 않다. 중복 JSON 키 및 비표준 JSON 숫자는 연결 오류로 처리한다. 자동 재시도나 강제 종료 전환은 없다.

## Phase 0.20 — 독립 QCOW2 및 디스크 복제

명시적인 .raw/.qcow2 파일 형식과 FD pin을 유지하고 QCOW2는 clean v3 단독 파일의 제한된 header만 지원한다. backing/data 파일, 암호화, 내부 snapshot, dirty/corrupt 또는 추가 feature/extension을 거절하고 QEMU blockdev에는 backing=null을 지정한다. header gate는 전체 무결성 검사가 아니다. QCOW2 프로필은 정상 컨테이너 파일 성장 때문에 물리 크기를 영구 identity에서 제외하되 경로/장치/inode/소유권/mode를 비교한다. 모든 실행 계획의 전체 fingerprint 비교는 유지한다. `vm create-disk PATH.qcow2 --size-gib N` 및 `vm copy-disk SOURCE DEST --offline`은 qemu-img의 명시적 포맷과 제한된 옵션, 기본 이미지 잠금, 300초 timeout, pinned private staging 및 no-replace publication으로 새 파일만 만든다. 원본 복제 전 모든 게스트 종료를 명시적으로 확인하고 flock 및 전후 identity를 검사한다. 외부 비협력 작성자나 원본의 스토리지 일관성을 보장하지 않는다. 복제본은 새 프로필로 등록해 복구한다. 메모리/NVRAM/TPM은 포함하지 않으며 live/internal snapshot 및 자동 in-place restore는 미구현이다. 복제 작업은 worker에서 수행하며 개별 진행률/취소는 아직 제공하지 않는다. 종료 시 실행 중인 작업의 제한 시간까지 대기할 수 있다. CI에는 Ubuntu qemu-utils를 설치한 별도 작업을 추가해 실제 QCOW2 생성, 데이터 쓰기, 복제, qemu-img check/compare를 검증하도록 한다. [QCOW2 format](https://www.qemu.org/docs/master/interop/qcow2.html), [qemu-img](https://www.qemu.org/docs/master/tools/qemu-img.html).

## Phase 0.21 — 종료된 VM 구성 전체 백업 / 복구

`vm backup PROFILE_ID NEW_DIRECTORY --offline`은 등록된 종료 VM의 디스크, 선택 ISO, UEFI CODE/VARS, TPM 영구 상태 및 설정을 0700 새 폴더에 복제한다. 협력 disk/NVRAM/TPM 잠금을 모두 확보한 후 복사를 시작하고 끝에서 원본 identity를 다시 확인한다. qemu-img의 기존 300초 디스크 복제 계약을 재사용하며 다른 미디어 복사에는 추가 300초 제한을 적용한다. TPM의 임시 .lock 파일은 제외한다. 상대 경로가 고정된 manifest를 마지막에 배타적으로 기록하며 실패한 부분 폴더에는 정상 manifest가 없다. `vm inspect-backup DIRECTORY`는 경로/schema/폴더 구조를 확인하고 `vm restore BACKUP NEW_DIRECTORY NAME --offline`은 원본 백업을 보존하며 새 미디어와 새 프로필을 생성한다. 등록 실패 시 새 파일을 보존한다. 원본 및 기존 경로 덮어쓰기, 자동 실행, live RAM, 외부 비협력 작성자 차단, 백업 서명/암호화 및 게스트 애플리케이션 일관성 보장은 제공하지 않는다. 복구 호스트에 동일하게 필요한 QEMU/펌웨어/TPM 실행 환경이 있어야 한다. TPM 상태에는 게스트의 비밀 데이터가 포함될 수 있으므로 사용자가 전용 백업 폴더를 보호해야 한다. 앱 센터 가상 머신 화면에서도 저장 VM 선택 후 전체 백업 및 복구를 명시적으로 확인하며, worker 완료 시 등록 목록을 갱신한다.

전체 백업 round-trip의 실제 RAW 이미지 복제·비교와 NVRAM/TPM/ISO 내용 비교는 qemu-utils CI 작업에 포함한다. 백업 manifest는 링크가 아닌 일반 파일로 pin하여 읽으며, 허용된 상대 미디어 이름 외의 파일을 거절한다.

## main 동기화

독립 세션 파일 관리자의 최신 자동 새로고침, 파일 변경/복사/이동, 썸네일 기능 및 명시적 Wine 엔진 연결·진단을 유지하면서 호환 실행과 VM 관리 기능을 통합한다. 호환 실행 확인 중 자동 새로고침 및 다른 파일 작업을 제한하고 파일 식별 정보가 변경되면 새 승인 계획을 요구한다.

파일 관리자의 Wine 실행 승인은 main의 명시적 Wine 엔진 연결을 포함하여 재검증한다. PATH에서 Wine을 찾지 못하더라도 사용자가 연결된 관리 prefix를 선택했다면 해당 엔진을 계획할 수 있다. 연결 파일 및 실행 엔진이 변경되면 재승인을 요구하며 임의 argv는 실행하지 않는다.

## 추가 런타임 및 레거시 CPU 실행 경로 (통합 후보 후속)

기존 명시적 실행 계획에 다음 16개 어댑터를 추가한다. 모두 시스템에 이미 설치된 엔진만 호출한다. 기존 `doctor`, `setup`, `routes`, `plan`, `run`, `catalog` 및 앱 센터의 공통 엔진 목록을 사용한다. 새 엔진은 자동 실행 대상이 아니며 파일 관리자에서 후보 확인 → 계획 미리보기 → 명시적 승인 흐름을 따른다.

| 엔진 ID | 선택 대상 | 추가 준비 |
| --- | --- | --- |
| ruby / perl / lua | .rb / .pl / .lua | 해당 언어 버전 및 의존성 |
| php / tcl / r | .php / .tcl / .r | PHP CLI / tclsh / Rscript 및 모듈 |
| ruffle | .swf | Ruffle 데스크톱, ActionScript 호환 범위 확인 |
| love | .love | 게임에 맞는 LÖVE 버전 |
| wasmtime | .wasm | 독립 실행 가능한 WebAssembly/WASI 모듈; 브라우저 전용 모듈 제외 |
| qemu-ppc / qemu-ppc64 / qemu-ppc64le | PowerPC 32비트 BE / 64비트 BE / 64비트 LE ELF | 게스트 Linux ABI 및 라이브러리 |
| qemu-s390x / qemu-m68k / qemu-sparc64 | IBM Z 64비트 / Motorola 68k 32비트 / SPARC 64비트 BE ELF | 게스트 Linux ABI 및 라이브러리 |
| qemu-loongarch64 | LoongArch 64비트 LE ELF | 해당 버전 QEMU 및 게스트 라이브러리 |

    python3 -B -m apps.compat routes "/path/to/game.swf"
    python3 -B -m apps.compat plan ruffle "/path/to/game.swf"
    python3 -B -m apps.compat plan wasmtime "/path/to/tool.wasm"
    python3 -B -m apps.compat plan qemu-ppc64le "/path/to/guest-binary"
    python3 -B -m apps.compat catalog add "Flash 게임" ruffle "/path/to/game.swf"

CPU 경로는 ELF machine/class/byte order의 일치를 요구하고 AppImage/PE/APK를 거절한다. 호스트와 게스트의 ABI, 동적 링커, sysroot, GPU, 실제 실행 가능성은 검사하지 않는다. QEMU user-mode는 전체 게스트 OS가 아니다. 언어 및 콘텐츠 파일 경로는 확장자 힌트이며 파일의 유효성이나 서명을 증명하지 않는다. 자동 fallback, 패키지 다운로드·설치, 임의 옵션, 호스트 디렉터리 매핑을 추가하지 않는다. 각 런타임 자체의 정상 동작 및 파일/네트워크 접근은 해당 엔진에 의존한다. GUI supervisor는 기존처럼 표준 입출력을 폐기하므로 상호작용형 CLI 앱은 터미널의 명시적 `run`을 사용한다.

참고: [QEMU user-mode](https://www.qemu.org/docs/master/user/main.html), [Linux ELF machine](https://github.com/torvalds/linux/blob/master/include/uapi/linux/elf-em.h), [Ruffle](https://ruffle.rs/), [LÖVE](https://love2d.org/wiki/Getting_Started), [Wasmtime CLI](https://docs.wasmtime.dev/cli.html).

## 실행 경로 추천 (통합 후보 후속)

`routes FILE`의 기존 후보 목록 및 `auto_engine`은 그대로 유지하고, 별도 `recommendation`을 추가한다. 파일 관리자에서도 **추천 검토 경로** 또는 **추천 보류**를 표시한다. 추천은 계획을 만들거나 엔진을 실행하지 않는다. 사용자는 기존 후보에서 엔진을 직접 선택하고 계획을 확인한 뒤 별도로 승인한다.

- PE/MSI 후보, APK 후보, AppImage, Flash SWF 헤더(FWS/CWS/ZWS), WebAssembly v1 모듈 헤더가 확장자와 일치하면 해당 엔진을 검토 경로로 표시한다. SWF/Wasm 헤더는 최소한의 매직/버전 힌트이며 콘텐츠 검증, WASI import 해석이나 실제 실행 검사는 하지 않는다.
- Windows PE에 Wine이 없더라도 Mono 또는 DOSBox를 설치 여부만 보고 대체 추천하지 않는다. Wine prefix 및 APK 설치 작업을 구분한다. 관리 Wine 환경의 연결 엔진은 별도 확인하며 PATH 누락이 연결 엔진의 부재를 뜻하지 않는다.
- ELF는 CPU/class/byte order 및 알려진 호스트 CPU 계열을 비교한다. 같은 CPU 계열에서는 먼저 기본 Linux 실행 조건을 확인하도록 하고, 다른 CPU 계열에서는 발견된 정확한 QEMU user-mode 경로를 검토한다. ARM64 호스트에서 QEMU가 없고 발견된 특화 엔진이 하나일 때만 FEX/Box64 후보를 제시한다. 여러 후보 또는 불명 호스트에서는 보류한다. 이 순서는 성능 순위나 실제 ABI 검증이 아니다.
- 스크립트 확장자 및 ZIP+JAR/LÖVE 확장자는 약한 힌트로만 표시한다. 불명확한 MZ, 헤더와 확장자 불일치, 유효한 형식 힌트가 없는 구조화 실행 파일은 추천을 보류한다. 기존 명시적 후보 목록은 수정하지 않는다.
- `recommendation`의 `engine`은 보류 시 null이며, `basis`(none/header-hint/cpu-header-hint/extension-hint), `reason`, 표시용 `message`를 제공한다. 추천 엔진이 있으면 기존 후보의 `operation/status/requires_prefix`도 전달한다. AppImage의 실행 권한 누락은 별도 이유로 표시한다.
- 추천은 서명, 신뢰성, 준비 상태, 성능, 호환성, 파일·네트워크 접근 격리를 보장하지 않는다. 기존 명시 실행·승인·identity 확인·자동 fallback 금지 계약을 유지한다.


## 통합 런타임 관리자: 준비 계획 및 버전 진단

앱 센터 **런타임 준비**에서 발견/누락/파일 기반 개수, 엔진 검색과 누락 필터를 확인할 수 있다. 명시적으로 선택한 엔진의 버전만 조회하며, 설치 후보를 여러 개 선택한 뒤 묶음 계획을 확인하고 명령 전체를 복사한다. 동일 패키지(Flatpak user/system, QEMU user-mode 등)는 하나로 합친다. 선택 변경 시 기존 계획을 폐기한다. Ruby, Perl, Lua, PHP CLI, Tcl, 일부 R/Mono, LÖVE, ScummVM 배포판별 후보를 추가했다.

    python3 -B -m apps.compat setup
    python3 -B -m apps.compat setup --version wine
    python3 -B -m apps.compat setup --install-plan wine flatpak-user flatpak-system ruby
    python3 -B -m apps.compat setup --target "/path/to/program.rb"

`--target`은 파일 분석의 추천 경로와 해당 엔진의 준비 조건/설치 후보를 함께 제공한다. 추천을 보류한 경우 임의로 다른 엔진을 선택하거나 설치하지 않는다. `--install-plan`은 1~64개 정확한 엔진 ID, 고정 배포판/패키지 allowlist를 사용한다. 이미 명령이 발견된 대상은 재설치하지 않으며, 설치 후보가 없는 대상은 manual 목록으로 분리한다. 명령은 계획/복사 전용이며 실행하지 않는다. Arch 등에서는 기존 패키지 관리자 업데이트 정책을 먼저 확인해야 하며 부분 업데이트를 권장하지 않는다. 배포판/버전별 패키지 존재 여부는 저장소에서 직접 확인해야 한다.

`--version`은 고정된 일부 version-only 명령만 사용자 계정에서 실행한다. 3초, stdout 4096바이트 한도, stderr 폐기, 실행 전후 파일 identity 확인, 언어 시작 옵션을 포함하지 않는 최소 환경, 엄격한 버전 첫 줄 형식 검증을 적용한다. 다중 줄 출력을 사용하는 일부 엔진만 첫 줄을 사용한다. Wine 연결 번들의 정확한 버전은 기존 `prefix version NAME`으로 별도 확인한다. 명령 누락/지원하지 않는 CLI/출력 미인식/시간 초과/변경은 별도 상태이며 준비 완료를 뜻하지 않는다. 자동 설치, 업데이트, 버전 다운로드·전환, 저장소 변경, 권한 상승, 의존성 해결, 모든 런타임의 버전 조회는 미구현이다.

파일 관리자에서도 추천 경로의 준비 조건, 설치 후보 명령 및 공식 문서를 확인할 수 있다. 후보 검사와 승인 payload는 분리하며, 추가 안내가 실행 또는 패키지 설치 승인으로 사용되지 않는다.

## 재검증된 배포판 패키지 설치 및 설치 버전 (후속 통합 후보)

기존 `setup`은 계속 읽기 전용이다. `setup --version`의 실행 파일 보고 버전과 별개로 `runtime package-version ENGINE`은 고정 패키지 매핑을 통해 배포판 로컬 DB를 조회한다(apt/dpkg-query, dnf/rpm, pacman). 명령 존재 여부와 패키지 버전은 별개이며 다중 아키텍처 버전은 개별 표시한다. 4초/16KiB 한도, 실패 및 빈 결과는 미확인으로 표시한다. 사용자 PATH의 패키지 도구를 실행하지 않으며 자동 서비스 시작, 저장소 네트워크 조회, 설치/업데이트는 하지 않는다.

    python3 -B -m apps.compat runtime package-version wine
    python3 -B -m apps.compat runtime plan wine flatpak-user flatpak-system

`runtime plan`은 기존 고정 패키지 후보를 사용하고 같은 패키지를 중복 제거한다. 명령이 이미 발견된 엔진은 건너뛰고, 선택한 대상 중 수동 준비가 하나라도 있으면 자동 적용 경로를 만들지 않는다. Debian/Ubuntu의 apt-get 및 Fedora의 dnf만 재검증 적용을 허용한다(기존 x86-64 및 mutable 배포판 gate 유지). Arch는 부분 업그레이드 위험 때문에 수동 경로만 유지한다.

명령, 배포판, CPU, 선택 엔진의 상태, 패키지 목록 및 root 소유 비공유 쓰기 불가 /usr/bin 도구의 파일 identity를 포함한 SHA-256 계획을 생성한다. 앱 센터의 **재검증 설치 승인 명령 복사**는 이 계획의 명령만 복사하며 권한을 상승하거나 실행하지 않는다. 신뢰하는 checkout/설치 번들의 일반 사용자 대화형 터미널에서 사용자가 복사된 `runtime apply ENGINE ... --digest DIGEST`를 직접 실행한다. apply는 새 진단 및 계획의 digest와 도구 identity를 다시 비교하며 root/non-TTY/변경·잘못된 선택은 거절한다. sudo와 패키지 관리자는 고정 argv로 직접 호출하고 환경을 제한한다. apt-get은 --no-remove, apt/dnf는 assume-yes를 끈다. 사용자의 sudo 정책과 패키지 관리자 자체의 인증/설치 절차를 따른다.

이는 패키지 해결 결과, 저장소 서명/네트워크/의존성, 정확한 설치 버전, 설치 성공 또는 앱 실행 준비를 보장하지 않는다. OS 패키지 DB·저장소 상태는 승인 시점 이후에도 변할 수 있고 일반 패키지 관리자의 의존성 변경은 발생할 수 있다. 실패 후 자동 재시도·업데이트·삭제·롤백·저장소 추가·Wine prefix/Waydroid 초기화는 하지 않는다. 설치 후 엔진 진단을 다시 실행한다.

## 직접 의존성 진단 (후속 통합 후보)

`inspect FILE`, `routes FILE`, `setup --target FILE`에서 기존 포맷/CPU 정보 외에 PE import DLL, CLR 헤더 힌트, ELF PT_INTERP 및 DT_NEEDED, APK ABI 준비 힌트를 제공한다. 파일 관리자와 앱 센터의 **호환성 및 의존성 진단**에서도 같은 정보를 표시한다.

    python3 -B -m apps.compat catalog diagnose APP_ID

등록 진단은 실행 엔진 명령이 없더라도 가능하다. 등록 정보 및 파일/prefix identity를 전후 비교하고, 변경되면 진단을 거절한다. 설치된 앱 ID의 경우 준비 조건만 표시한다.

PE32/PE32+ 및 ELF32/64 little/big endian의 제한된 직접 메타데이터만 읽는다. DLL import에서 DXVK/Direct3D 8–11, VKD3D-Proton/Direct3D 12, 레거시 DirectX, Visual C++ 및 .NET 검토 항목을 표시한다. ELF는 게스트 로더/sysroot, Vulkan/OpenGL 검토 항목을 표시하고 APK는 네이티브 ABI와 호스트 CPU 계열의 불일치 가능성을 안내한다. 이는 필요 패키지 설치 명령 또는 최적 엔진 확정이 아니다.

섹션 96개, ELF program header 256개, 직접 import 256개, dynamic entry 4096개, 이름 256바이트 한도를 적용한다. 읽을 수 없는 구조는 unavailable로 표시한다. 지연 import, 런타임 동적 로딩, 전이 의존성, .NET 메타데이터 상세, 라이브러리 존재 여부, Vulkan 드라이버, 실제 호환성은 검증하지 않는다. `ldd`, 프로그램 자체, 설치기, 임의 DLL을 실행하지 않으며 자동 설치/설정/그래픽 DLL 교체는 하지 않는다. UI에서 라이브러리 이름은 처음 16개를 표시하고 전체 직접 목록은 JSON에서 확인할 수 있다.

## 로컬 실행 이력 및 Wine 앱별 프로필 (후속 통합 후보)

앱 센터에서 승인한 등록 앱 실행과 `catalog run APP_ID`에서 실행 호출이 반환된 경우에만 최근 20건을 사용자 전용 등록 폴더의 `.experience`에 저장한다. 시작 실패, 승인 거절, 종료되지 않은 앱, VM, 일반 파일 직접 실행, scope 별도 실행은 기록하지 않는다. 반환 코드(0 포함)는 정상 앱 사용의 증거가 아니며 실행 시간은 호출 반환까지의 시간이다. 실제 사용자 평가(미평가/정상 사용/부분 작동/작동 실패)를 해당 실행에 명시적으로 저장한다.

    python3 -B -m apps.compat catalog history APP_ID
    python3 -B -m apps.compat catalog rate APP_ID RUN_ID partial
    python3 -B -m apps.compat catalog clear-history APP_ID

전체 실행 계획의 SHA-256과 현재 계획을 비교한다. 파일/엔진/등록 설정 등 계획이 바뀌면 이전 이력으로 표시하고, 현재 계획 작성 실패 시 비교 불가로 표시한다. 동일 digest도 외부 라이브러리, 게스트 환경이나 모든 런타임 상태의 동일성을 입증하지 않는다. 계획/명령/경로/환경값/로그/출력은 저장하지 않으며 네트워크 공유도 없다. 기록에는 시간, 지속시간, 반환 코드, 평가, 로컬 ID와 계획 digest만 포함한다. 0700/0600 권한 및 한도, 중복 JSON 항목 검사, 기존 등록 쓰기 잠금 및 atomic replace를 사용한다. 기록 실패는 실행의 반환 코드를 변경하지 않으며 자동 재시도하지 않는다. 이력 삭제 이후 진행 중인 실행이 끝나면 새 이력이 생길 수 있다. 등록 해제는 해당 이력을 함께 지우며 원본 프로그램은 보존한다.

앱 진단에서 Wine 그래픽 DLL 우선순위, debug, DXVK HUD, FPS(0 또는 15–240)를 편집할 수 있다. 저장은 현재 revision CAS를 사용하고 앱 센터가 실행 중이면 거절한다. 기존 앱 등록과 대상 identity는 유지하며 실행/초기화/설치 없이 레시피만 저장한다. DLL, DXVK, VKD3D 설치 및 실제 적용 여부는 별도 검증 대상이다. 사용자 평가나 과거 기록으로 자동 실행 경로를 변경하지 않는다.

## Windows 구성요소 준비 및 백업 포함 승인 설치

Winetricks의 고정 13개 verb를 지원한다: Visual C++ 2005/2008/2010/2012/2013/2015–2022, D3DX9, D3DCompiler 47, XInput, Core Fonts, DXVK, VKD3D, .NET Framework 4.8(별도 수동 선택). PE 직접 import에서 구체적인 VC DLL 세대·DirectX 구성요소·그래픽 계층 검토 후보를 표시한다. CLR import는 .NET 버전을 확정하지 못하므로 자동 후보에 넣지 않는다. 실제 누락 여부나 적합한 그래픽 버전/드라이버는 별도 확인 대상이다.

    python3 -B -m apps.compat components status Creative
    python3 -B -m apps.compat components plan Creative before-creative vcrun2022 dxvk

앱 진단 화면에서 관리 환경의 후보와 선택지를 검토하고 새 백업 이름을 입력한 뒤 승인 명령을 복사할 수 있다. GUI는 다운로드·설치·백업을 시작하지 않는다. `plan`은 이름, 선택한 고정 verb, 시스템 Wine/Winetricks 도구 identity, prefix/주요 registry metadata 및 제한된 winetricks.log의 digest를 계산한다. `apply`는 이 digest가 일치하고 일반 사용자 대화형 터미널에서 `--confirm-offline`이 명시된 경우에만 실행한다.

설치 전 협력적 prefix lock, wineserver --wait (4초) 및 계획 재검사, 기존 BackupManager의 새 오프라인 백업 생성/내용 해시 검증, 전체 트리 metadata의 백업 전후 비교를 수행한다. 백업 실패 또는 변화 발견 시 설치하지 않는다. 백업 후 설치 직전 다시 exclusive lock을 잡으며 외부 프로세스의 완전한 배제나 원자적 스냅샷을 보장하지 않는다. 설치기는 `--no-isolate --optout`과 고정 verb로 실행하며 sudo, shell, --force, --unattended, 임의 스크립트를 전달하지 않는다. Winetricks 자체의 다운로드·라이선스·설치 및 구성 변경은 사용자 확인 및 해당 도구에 위임된다. 버전은 설치된 Winetricks 릴리스에 종속되며 최신 버전으로 강제하지 않는다.

초기화 구조가 있는 비공유 관리 환경 중 시스템 Wine만 지원한다. 명시적 Wine 번들, 외부 prefix, Proton/Bottles 환경은 미지원이다. 동일 prefix를 공유하는 모든 앱에 영향을 줄 수 있으므로 별도 환경을 권장한다. `winetricks.log`의 기록은 설치 증명이 아니고 DLL 실제 바이트 및 렌더러 검증은 기존 `graphics` 기능에서 별도 확인한다. 백업은 실패 후에도 보존하며 자동 재시도/롤백/삭제하지 않는다. 기존 `backup restore`로 새 이름에 복원하는 경로를 사용한다. 설치 결과의 반환 코드도 호환성 증명이 아니다.

공식 verb 및 옵션 참조: https://github.com/Winetricks/winetricks/blob/master/files/verbs/all.txt , https://github.com/Winetricks/winetricks/blob/master/src/winetricks.1

## Linux 네이티브 ELF 및 게스트 sysroot (후속 통합 후보)

`native-elf` 엔진은 호스트 CPU/ELF class/byte order가 정확히 일치하는 일반 ELF를 직접 실행한다. ET_EXEC/ET_DYN, entry point 및 bounded program header(최대 256개), PT_INTERP 경로, 실행 권한, setuid/setgid 및 파일 capability를 확인한다. AppImage, 공유 객체의 일반적인 entry=0, 불완전한 헤더, 다른 CPU, 로더 불일치는 거절한다. native-elf는 확장자 auto 경로를 변경하지 않는다. routes 및 파일 관리자에서 구조가 맞는 ELF에만 후보를 표시한다. 64비트 호스트의 32비트 실행 지원 여부는 별도이며 자동 추정하지 않는다. 기존 엔진 경로는 유지한다.

    python3 -B -m apps.compat plan native-elf /absolute/path/program
    python3 -B -m apps.compat catalog add "Linux app" native-elf /absolute/path/program

동적 게스트 실행에는 기존 QEMU user-mode 13개 엔진에 선택적인 `--sysroot`를 사용할 수 있다. 게스트 ELF의 PT_INTERP를 선택한 root 아래에서 찾고 CPU/class/byte order를 비교한다. root 자체 및 로더 identity를 실행 계획에 포함하고, 로더가 root 밖으로 해석되는 심볼릭 링크를 거절한다. root는 /가 아닌 현재 사용자 또는 root 소유이며 그룹/기타 쓰기가 불가능한 디렉터리여야 한다. -L 및 QEMU_LD_PREFIX를 동일한 경로로 지정한다. 등록 앱에서는 V3 레코드로 해당 root의 디렉터리 identity를 보존하고, 등록/계획/승인/진단 모두 같은 검증을 사용한다. 기존 V1/V2 및 sysroot 미지정 QEMU 동작은 유지한다.

    python3 -B -m apps.compat plan qemu-aarch64 /absolute/path/program --sysroot /usr/aarch64-linux-gnu
    python3 -B -m apps.compat catalog add "ARM app" qemu-aarch64 /absolute/path/program --sysroot /usr/aarch64-linux-gnu

파일 관리자와 앱 센터에서 경로를 직접 지정할 수 있다. 설치/다운로드/변경은 하지 않는다. 검증은 ELF 구조·로더와 파일 identity 수준이며 전이 라이브러리/ABI 세부 변형/호스트 CPU 확장 명령어/그래픽/실제 앱 호환성을 입증하지 않는다. sysroot는 chroot, 컨테이너 또는 보안 샌드박스가 아니며 QEMU는 일부 경로를 호스트로 전달할 수 있다. 반드시 신뢰하는 파일과 게스트 라이브러리를 선택한다. 문서: https://www.qemu.org/docs/master/user/main.html , https://man7.org/linux/man-pages/man5/elf.5.html .

QEMU 명령이 설치되지 않은 경우에도 `python3 -B -m apps.compat runtime check-sysroot FILE ROOT`로 게스트 로더를 먼저 확인할 수 있다. 반환된 status는 PT_INTERP/로더 메타데이터 상태이며 실행 확인이 아니다.

## 앱 등록 점검과 복구 (후속 통합 후보)

앱 센터의 **등록 상태 점검** 또는 `catalog audit`로 기존 카탈로그의 최대 등록 수 한도 내에서 파일/prefix/sysroot 식별 정보가 일치하는지 확인한다. 등록 일치/복구 필요/읽기 오류를 구분한다. 목록에는 경로나 실행 인수 없이 이름·ID·엔진·상태만 제공한다. 엔진을 실행하거나 설치하지 않으며 명령 존재, 앱 ID 설치 상태, 라이브러리 및 실제 호환성을 검사하지 않는다. 결과는 점검 시점의 관찰이며 자동 갱신/자동 복구는 하지 않는다.

    python3 -B -m apps.compat catalog audit
    python3 -B -m apps.compat catalog repair-info APP_ID
    python3 -B -m apps.compat catalog repair-plan APP_ID python /absolute/path/tool.py
    python3 -B -m apps.compat catalog repair-apply APP_ID python /absolute/path/tool.py --digest REVIEWED_DIGEST

프로그램이 업데이트되거나 이동하거나 Wine prefix/QEMU sysroot가 교체되면 기존 승인과 실행 계획은 계속 거절된다. **등록 복구 / 실행 경로 변경**에서 기존 등록을 삭제하지 않고 새 파일, 기존 prefix 또는 sysroot, 명시적 엔진을 선택할 수 있다. 미리보기는 읽기 전용이며 전체 새 실행 계획과 이전 레코드 및 식별 정보에 묶인 SHA-256 digest를 생성한다. 적용은 일반 사용자로만 허용하며 기존 디렉터리 쓰기 잠금에서 계획을 다시 작성·비교하고 최신 파일/환경/등록을 검증한다. 앱 ID·이름·메뉴 런처·이력을 보존하며 변경하지 않은 등록은 다시 쓰지 않는다. Wine→Wine 전환에서는 레시피 보존과 새 revision, Wine→다른 엔진 전환에서는 Wine 레시피 제거를 명시한다. 실제 프로그램, Wine 환경, sysroot 및 데이터는 이동/삭제/설치하지 않으며 실행하지 않는다. 변경 이후에는 별도의 새로운 실행 승인이 필요하다.

등록 파일은 Linux O_PATH로 일반 파일 inode를 먼저 고정하고 소유권·권한·링크 수·크기를 확인하며, 읽기 전후와 현재 이름의 stamp를 비교한다. 등록 디렉터리 교체 및 오래된 파일 관찰을 거부한다. 저장은 기존 0600 임시 파일 fsync와 atomic replace를 사용한다. 외부 동일 UID 작성자에 대한 보안 경계 또는 완전한 스냅샷은 아니다. 복구 적용 직후 fsync 실패는 변경 여부를 다시 조회하도록 안내한다. 전체 카탈로그 audit는 파일시스템 메타데이터만 확인하며 손상 레코드는 자동 삭제하지 않는다.

## 앱별 실행 인수, 작업 폴더 및 Python 가상환경

앱 등록과 등록 복구 화면에서 선택형 실행 프로필을 구성할 수 있다. CLI의 plan/run/catalog add/repair-plan/repair-apply에서도 `--profile-json`으로 같은 구조를 전달한다.

    python3 -B -m apps.compat plan python /absolute/tool.py --profile-json '{"args":["--project","my file"],"cwd":"/absolute/work","venv":"/absolute/venv"}'

    python3 -B -m apps.compat catalog add Tool python /absolute/tool.py --profile-json '{"args":[],"cwd":"/absolute/work","venv":"/absolute/venv"}'

native-elf, Wine(EXE 실행), Java, .NET, Mono, Python, Node, Ruby, Perl, Lua, Tcl, R 및 QEMU user-mode에서 명시적 앱 실행 인수와 작업 폴더를 지원한다. 설치 작업과 auto, 나머지 어댑터에는 비기본 프로필을 적용하지 않는다. 인수는 최대 32개(개별 2048자, 합계 UTF-8 8192바이트) 문자열로 전달하고 제어/형식 문자와 NUL을 거절한다. 셸 파싱·환경 변수 확장·명령 치환을 하지 않는다. 앱 자체의 인수 해석 및 파일 접근은 별도이며 보안 격리가 아니다. 비밀번호/토큰은 등록에 저장하거나 인수에 전달하지 않는다.

Python에서는 기존 venv의 비공유 root/bin 및 pyvenv.cfg, bin/python 실행 파일 식별 정보를 확인하고 원래 bin/python 경로로 -E -s 옵션을 붙여 실행한다. 일반 venv의 시스템 Python 심볼릭 링크를 지원하며 활성화 스크립트, pip, 설치, 인터넷 조회, 임의 환경 변수 설정은 실행하지 않는다. PATH/VIRTUAL_ENV를 활성화 상태로 변경하지 않으며 venv 내부의 패키지 설치 여부, 전체 트리 무결성, 신뢰성과 실제 호환성은 미검증이다. 문서: https://docs.python.org/3/library/venv.html .

기존 V1/V2/V3 등록은 유지하고 비기본 프로필만 V4로 저장한다. 등록 복구 계획은 기존/새 프로필과 해당 디렉터리·인터프리터 식별 정보를 포함한다. 같은 엔진 복구에서 생략한 프로필은 유지, 엔진 변경 시 비기본 기존 프로필은 명시적인 재검토를 요구한다. 빈 프로필 `{"args":[],"cwd":null,"venv":null}`로 초기화한다. 프로필 변경은 기존 실행 승인을 무효화하며 ID·메뉴·이력·Wine 레시피(Wine→Wine)는 유지한다. 작업 폴더 또는 venv 식별 정보가 바뀌면 새 복구 검토가 필요하다. 동일한 기본 설정 실행 이력의 기존 digest는 유지한다.

## Android·Flatpak 실행 준비 진단

앱 센터의 설치 앱 탐색 → Android 환경 준비 점검, 등록 앱의 호환성 진단(Android/Flatpak), 파일 관리자의 유효한 APK 후보 → Android 설치 준비 점검 또는 다음 CLI로 한 번씩 조회한다.

    python3 -B -m apps.compat runtime readiness waydroid
    python3 -B -m apps.compat runtime readiness android com.example.app
    python3 -B -m apps.compat runtime readiness apk /absolute/app.apk
    python3 -B -m apps.compat runtime readiness flatpak org.example.App
    python3 -B -m apps.compat runtime readiness flatpak-user app/org.example.App/x86_64/stable

Waydroid는 세션/컨테이너 상태와 Wayland 소켓, 일부 알려진 Binder 장치, 기본 시스템/벤더 이미지의 메타데이터만 관측한다. 사용자 정의 이미지·장치, 권한, 게스트 ABI와 번역 계층은 검증하지 않으며 관측되지 않는다고 부재를 확정하지 않는다. 컨테이너 실행/세션 중지 및 소켓 관측 시 일반 사용자용 `waydroid session start` 후보를 표시·복사할 수 있지만 자동 실행하지 않는다. 초기화, 권한 상승, 서비스 시작/중지, 이미지 설치는 공식 안내에서 별도로 검토한다. Android 앱 목록은 전후 실행 상태가 확인된 경우만 사용하며 빈/부분/실패 목록을 미설치로 판단하지 않는다.

APK는 중앙 디렉터리의 manifest 이름/알려진 ABI 디렉터리와 호스트 아키텍처를 비교한다. 게스트 ABI, native bridge, 분할 APK, 서명, 실제 호환성 또는 설치 성공은 보장하지 않는다. 파일 관리자는 기존 스캔/선택 identity를 조회 전후 확인하며 승인 계획의 조건으로 사용하지 않는다.

Flatpak은 사용자 및 기본 시스템 설치의 전체 ref(앱/아키텍처/브랜치)를 각각 관측한다. 일반 ID의 유일한 후보는 두 범위가 모두 정상 조회된 경우에만 제안한다. 중복/부분 조회를 자동 선택하거나 다른 엔진으로 등록하지 않는다. 정확한 참조에서 `flatpak info --show-runtime`으로 직접 런타임을 조회하고 같은 범위의 런타임 목록과 비교한다. 다른 시스템 설치 이름, 타 범위에서 제공되는 런타임, 런타임 확장, 앱 권한, 다운로드 가능 여부는 미검증이며 같은 범위에 없다는 것이 미설치 확정은 아니다.

조회는 명시적 1회만 수행한다. 공통 inventory의 Linux CLOCK_BOOTTIME 기반 제한(#997 변경을 이 브랜치로 통합), 전체 패키지 관측 8초/개별 명령 최대 4초, stdout 256 KiB 제한, 명령 파일 fingerprint 전후 비교를 사용한다. 프로세스 시작/커널 I/O/자식 정리 비용은 별도로 제한의 엄격한 wall-clock 보장을 제공하지 않는다. 목록·계획·승인 실행은 그대로 유지한다. 공식 안내: https://docs.waydro.id/usage/install-on-desktops , https://docs.waydro.id/usage/install-and-run-android-applications , https://docs.flatpak.org/en/latest/flatpak-command-reference.html .

## Bottles·Distrobox 외부 환경 탐색 및 등록

앱 센터의 **Bottles · Distrobox** 화면에서 원본 엔진을 선택하고 환경 목록을 명시적으로 조회한다. Bottles는 선택한 환경의 보고된 프로그램 이름을 다시 조회해 내 앱에 등록한다. Distrobox는 컨테이너 이름·이미지·상태만 관측하며, 사용자가 알고 있는 내부 명령 이름을 직접 입력하여 등록한다. 내부 프로그램 목록을 읽기 위해 컨테이너에 진입하거나 시작하지 않는다. 실행 시 기존 Distrobox 어댑터가 컨테이너를 시작할 수 있으므로 기존 별도 실행 승인을 유지한다.

    python3 -B -m apps.compat inventory bottles
    python3 -B -m apps.compat inventory bottles-flatpak --environment Work
    python3 -B -m apps.compat inventory distrobox
    python3 -B -m apps.compat inventory distrobox --environment dev

Bottles는 문서화된 `--json list bottles` 및 `--json programs -b NAME`, Distrobox는 `list --no-color`를 사용한다. 기존 native/Flatpak 어댑터를 구분하며 Flatpak 내부 설치 범위는 기존 어댑터의 기본 선택을 따른다. 기존 환경/프로그램 이름 검증을 그대로 사용하여 지원하지 않는 이름, 중복 이름, 잘못된 레코드, 불완전 출력 및 제거된 프로그램을 처리한다. 제거된 항목은 조회 측에서 제외하며 CLI가 보고하지 않은 숨은 중복은 알 수 없다. 등록 전 선택한 프로그램과 환경 및 실행 도구를 다시 조회하고 관측된 변경 시 거절한다. 등록은 기존 앱 ID 중복 방지 및 실행 승인 경로를 재사용한다. 단, 관측된 ID/설정 digest는 등록 전 검토용이며 향후 환경 이름 재사용, 프로그램 이름 변경이나 외부 도구의 숨은 선택 규칙을 영구적으로 고정하지 않는다. 등록 앱 진단에서 다시 조회할 수 있다.

총 관측 8초, 개별 명령 최대 4초, 출력 256 KiB, 최대 4096개 레코드 및 CLOCK_BOOTTIME 제한을 사용한다. 명령 파일 변경, 중복 JSON 키, 만료 결과 및 변경된 환경을 거절한다. 프로그램 경로/인수/전체 설정은 직접 표시하거나 등록하지 않는다. 진단은 관측된 선택자 수준이며 실제 설치·실행·권한·보안 격리 보장이 아니다. 외부 도구가 CLI 초기화 과정에서 자체 파일이나 서비스를 준비할 수 있으며, Mallow는 별도 실행·설치·권한 상승 명령을 보내지 않는다. 새 Bottles/Distrobox CLI 형식은 자동 추측하지 않는다. 공식 참고: https://docs.usebottles.com/advanced/cli , https://distrobox.it/usage/distrobox-list/ , https://distrobox.it/usage/distrobox-enter/ .

## Linux 공유 라이브러리 후보 및 연쇄 의존성 진단

파일 관리자의 ELF 호환 실행 화면에서 **공유 라이브러리 후보 진단**을 별도로 요청하거나, 등록된 native-elf 및 명시적 sysroot를 사용하는 앱의 진단 화면에서 확인할 수 있다. CLI는 추가 디렉터리를 최대 8개 지정할 수 있다.

    python3 -B -m apps.compat runtime check-libraries /absolute/program
    python3 -B -m apps.compat runtime check-libraries /absolute/arm-app --sysroot /usr/aarch64-linux-gnu
    python3 -B -m apps.compat runtime check-libraries /absolute/program --directory /opt/app/lib

DT_NEEDED 및 선택적인 DT_RPATH/DT_RUNPATH를 bounded parser로 읽는다. RUNPATH가 있으면 해당 태그의 제한된 $ORIGIN 확장만 관측하고, 그 외에는 RPATH를 참고한다. 검색 경로 문자열은 출력 가능한 UTF-8을 지원한다. 호스트와 정확히 일치하는 ELF class/endianness/machine 또는 명시적 게스트 root를 선택하며, 일반적인 /lib, /usr/lib, lib32/lib64, 알려진 multiarch triplet 경로를 확인한다. --directory는 호스트 절대 경로 또는 sysroot 안에서 해석하는 게스트 절대 경로이며 실행 환경 변수에는 추가하지 않는다. 게스트 경로는 canonical root 내부로 해석되는 경우만 읽고 호스트 fallback을 하지 않는다. 게스트 root 밖에 있는 대상의 $ORIGIN은 미확인으로 남긴다.

라이브러리는 동적 ET_DYN ELF 메타데이터 및 ABI 일치 여부를 확인한다. 같은 inode의 별칭은 한 후보로 합치고, 서로 다른 일치 후보가 있으면 실제 선택을 추측하지 않는다. 유일 관측 후보의 DT_NEEDED를 순환 없이 따라가며 대상·로더·관측 파일/별칭의 identity를 재검증한다. 단일 조회의 최대 객체 48개, 관계 128개, 후보 탐색 1024회, 객체별 디렉터리 24개 및 CLOCK_BOOTTIME 기반 4초 성공 허용 예산을 적용한다. OS I/O stall과 최종 identity 확인의 엄격한 wall-clock 상한은 보장하지 않는다. 일부 관측만 끝난 경우 limited로 표시한다.

미관측은 실제 미설치 확정이 아니다. ld.so.cache, LD_LIBRARY_PATH, $LIB/$PLATFORM, CWD/상대 경로, 절대 메타데이터 경로, 상속 RPATH, glibc-hwcaps, 심볼 버전, 세부 ABI, dlopen 및 실제 동적 로더 선택은 재현하지 않는다. 읽기 전용 메타데이터 관측이고 파일·실행 환경을 바꾸지 않으며 ldd, 인터프리터, 대상 파일 또는 라이브러리를 실행하지 않는다. 자동 설치나 실행 승인 조건으로 사용하지 않는다. 동일 UID 경로 경쟁을 완전히 방지하거나 샌드박스/실제 호환성을 보장하지 않는다. 참고: https://man7.org/linux/man-pages/man8/ld.so.8.html .
