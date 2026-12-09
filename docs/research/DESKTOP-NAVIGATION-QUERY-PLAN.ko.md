# 통합 탐색의 요청 단위 검색 계획

기준 main: `16a4d8c568bd56edc8df0052e80f53591b2b710f` (Wave 5B). 기존 #1415/desktop catalog의 페이지 부분 정렬과 #1434의 Unicode 입력 계약, #1414/#1435의 누름 의도, #1502 창 이동 의도 및 #1489 프레임 복구와 별개다. 기존 검색 표면에서 반복 비용을 줄이며 UX·권한·페이지 계약을 바꾸지 않는다.

## 비교 연구와 선택

- [Windows DXGI 유휴](https://learn.microsoft.com/en-us/windows/win32/direct3ddxgi/waiting-when-occluded): 불필요한 작업 생략이 중요하다. 앱/그래픽 API에 따른 별도 통합이 필요하다.
- [macOS Core Animation hitch](https://developer.apple.com/documentation/xcode/understanding-hitches-in-your-app): main-thread와 render server의 deadline 분리, 느린 앱 코드도 프레임을 놓칠 수 있다. Apple 전용 렌더 경로는 그대로 가져오지 않는다.
- [iPadOS multitasking](https://developer.apple.com/design/human-interface-guidelines/multitasking): 여러 창의 일관된 탐색, 터치 레이아웃과 상태 복원; 앱의 다중 창 대응이 필요하다.
- [Android SurfaceFlinger / WindowManager](https://source.android.com/docs/core/graphics/surfaceflinger-windowmanager): 버퍼 합성과 입력/창 정책 분리. 모바일 스택과 Linux 데스크톱 프로토콜이 다르다.
- [GNOME Shell overview](https://blogs.gnome.org/shell-dev/author/tbernard/): 실행·전환·시스템 검색을 한 곳으로 통합. 검색과 공간 모델 전환의 일관성이 과제다.
- [KDE KRunner](https://userbase.kde.org/Plasma/Krunner): 다양한 명령/검색 제공자. 제공자 수에 따른 비용을 제어해야 한다.
- [COSMIC launcher](https://system76.com/support/pop-cosmic-keyboard-shortcuts): 열린 창과 설치 앱을 함께 검색. 여러 출처의 순위를 그대로 혼합하지 않는다.
- [Hyprland dispatchers](https://wiki.hypr.land/configuring/core/dispatchers/): 풍부한 창·레이아웃 제어. 사용자 설정과 검색 대상의 동기화 필요.
- [Niri design principles](https://niri-wm.github.io/niri/Development%3A-Design-Principles.html): Overview 전환 중에도 입력 가능, 스크롤 타일링은 임시 창을 기존 배치 변경 없이 열 수 있다. 공간 모델은 현재 Marshmallow와 다르다.

위 자료의 개념을 설계 판단에 사용했으며 외부 코드 복사 없음. 현재 QML의 팔레트/탐색기는 최대 17 프로필×32 앱을 키 입력마다 검색하고, 컴포지터의 창 검색 및 실행 앱·그룹 catalog는 토큰마다 필드를 검사한다. 실제 QML에서 이 검색은 동기 binding으로 실행된다. 검색 점수를 바꾸지 않고 동일한 요청의 중복 정규화·후보 계산만 제거하는 접근을 선택했다. 프레임 스케줄러/입력 처리의 독립 PR과 충돌하지 않도록 범위를 한정했다.

## 구현

- QML JS: query token 파생 값은 요청마다 한 번 생성. 필드의 compact·한글 초성은 해당 row 안에서 필요할 때만 한 번 생성. 최고 점수 100이면 해당 토큰의 나머지 후보를 검사하지 않는다. 빈 검색에는 필드 정규화 없음. 팔레트의 word 75 및 slash delimiter와 탐색기의 기존 delimiter/점수 차이는 각각 유지.
- Rust: 동일 요청의 lowercase token, compact, 초성 여부와 약어 조건을 준비하여 창/그룹/앱 필드 전체에 공유. substring이 없는 필드는 word split 불필요. exact score에서는 동일 토큰의 후속 후보 생략. direct/peer 가중치, 그룹 식별, 페이지 정렬, 128 scalar/8 token, 기존 권한 및 Wayland IPC 형식 그대로.
- 캐시는 요청/row 내에만 존재하며 제목·프로필을 다음 관측으로 보관하지 않는다. 공개 프로토콜, 의존성, 디자인 토큰, 입력·모션·터치 영역 변화 없음.

## 검증과 재현

고정 main의 실제 전체 JS 모듈 원문과 후보를 같은 V8 격리 환경에서 실행. 기존 두 Node 테스트 파일과 추가 테스트 본문을 assertion/require 대역으로 실행하여 10 테스트 통과. 44176 assertions (20,000개 결정적 무작위 query/fields × 2 scorer, 99개 localRows 필터/쿼리 비교, 신규 reference 및 기존 테스트 포함). Node runner 및 Qt로 실행한 것은 아니다. 후보의 결과는 기준과 일치.

동일 17×32 profile fixture, 9개 query (빈 검색, 두/여섯 토큰, compact, 한글 초성, miss, workspace, tool, app), 12회 반복씩 15쌍 교대 측정, 3회 warmup. V8 Date.now() ms, 108 localRows 호출/표본; GPU, 실제 키 입력 또는 프레임 시간 측정이 아님.

| 경로 | main P50 / P95 (ms) | 후보 P50 / P95 (ms) |
| --- | --- | --- |
| Palette | 335 / 372 | 167 / 180 |
| Navigator | 228 / 262 | 103 / 120 |

실제 checkout에서 재현:
```sh
node --test tests/test_desktop_palette_logic.js tests/test_desktop_navigator_logic.js
node tests/benchmark_desktop_navigation_rank.js 16a4d8c568bd56edc8df0052e80f53591b2b710f
cargo test --locked --manifest-path compositor/Cargo.toml
python3 -B tests/shell_components.py --require-runtime --suite desktop_palette --suite desktop_navigator --suite window_search
```

Rust에 원래 scorer를 독립 reference로 둔 Unicode/compact/약어 회귀 및 exact short-circuit 검사 추가. Rust compiler/cargo, Qt, Wayland/GPU 환경 부재 및 git clone DNS 실패로 Rust 테스트, 전체 Node suite, Qt, 물리/가상 Wayland, GPU/전력, 프로토콜 적합성 미실행. 새 JS 테스트는 기존 check.yml의 tests/test_*.js, Rust는 기존 compositor CI에 포함. CI 대기 상태에서는 draft 유지. 결과 비교는 순수 검색만 증명하며 체감 입력 지연 개선량은 주장하지 않는다.
