# 6대 OS 접근성·일상 인체공학 심층 벤치마크 및 마시멜로 OS 도약 로드맵

> **작성일**: 2026-12-05 · **비교 대상**: Windows 11, macOS, iPadOS/iOS, Samsung One UI(Android), ChromeOS, GNOME / KDE Plasma 6  
> **진단 대상**: 마시멜로 OS (`companion-shell/`, `apps/`, `standalone/`, `docs/DESIGN.ko.md` 및 HIG 5부작)  
> **조사 원칙**: 각 OS의 공식 접근성·HIG·키보드·제스처 문서와 마시멜로 실제 소스 코드를 직접 대조하여 **확인된 사실만** 기록합니다.

---

## 요약 (Executive Summary)

사용자에게 **“오래 쓰고 싶고 손에 착 붙는 OS”**로 사랑받는 운영체제는 예외 없이 두 가지 축을 동시에 충족합니다. 첫째는 **일상적 기능 접근성(Everyday Ergonomics)**으로, `Super`/`Win`/`Cmd` 1키 호출·창 분할·빠른 설정·오작동 없는 터치 물리처럼 매일 수십 번 반복하는 행동의 마찰을 거의 `0`으로 낮추는 능력입니다. 둘째는 **포용적·보조 접근성(Inclusive Accessibility)**으로, 고대비·색각 보정·동적 글자 크기·키보드 완주·터치 유지 시간·시각 알림·모노 오디오·움직임 줄이기·스크린 리더 시맨틱 트리를 OS 뿌리부터 통합하는 능력입니다.

현재 마시멜로 OS를 6대 OS와 냉정하게 대조하면 **명암이 극명하게 갈립니다**.
- **세계 상위권 수준의 성취**: 터치 제스처의 실시간 손가락 추적·속도 인수인계(`ScreenShell.qml`, `SwipeGesture.qml`), 하단 앱 탭과 셸 제스처의 물리적 격리(`edgeArea` 144×20px), 스크롤 중 컨트롤 홀드 잠금(`FocusScrollView.qml` + `PointerPull.qml`), `움직임 줄이기`의 전방위 분리(`reducedMotion`·`behaviourKeys`), 자동 WCAG 4.5:1 대비 보정(`ThemeCatalog.js`), 초성·한영 오타 관용 검색(`LauncherLogic.js`)은 이미 매우 높은 완성도를 보입니다.
- **심각한 구조적 공백**: 반면 **Super 키 단독 탭/창 분할(`Super+화살표`)/잠금(`Super+L`) 같은 데스크톱 근육 기억 단축키**, **전용 ‘접근성’ 설정 허브**, **고대비(AAA 7:1+경계선)**, **투명도 줄이기 스위치**, **색각 이상 필터**, **화면 돋보기·커서 찾기**, **고정키/느린키/탄력키**, **터치 유지 시간(전역 탭)**, **화면 깜빡임 시각 알림**, **모노 오디오**, **스크린 리더(Orca/AT-SPI2) 실측·라이브 영역 발화**는 아직 없거나 반쪽짜리에 머물러 있습니다.

본 문서는 6대 OS의 공식 표준을 정밀 비교하고, 마시멜로의 **있는 것 / 반쯤 된 것 / 빠진 것**을 가감 없이 분류한 뒤, 즉시 구현 가능한 **P0·P1·P2 실행 규격**을 제시합니다.

---

## 1. 접근성의 두 축: 보편적 일상 도달성 × 포용적 보조 접근성

많은 OS 설계가 접근성을 “설정 맨 아래의 특수 옵션”으로 격리했다가 실패합니다. 반대로 사랑받는 OS는 **보편적 일상 도달성(Axis A)**과 **포용적 보조 접근성(Axis B)**을 하나의 연속선으로 설계합니다.

```
   [축 A: 일상적 기능 접근성]                    [축 B: 포용적·보조 접근성]
   Everyday Reachability & Ergonomics           Inclusive & Assistive Technology
  ┌───────────────────────────────────┐        ┌───────────────────────────────────┐
  │ • 1키·1제스처 즉시 도달 (Super/Swipe) │        │ • 시각: 고대비·투명도감소·색각·돋보기 │
  │ • 근육 기억 단축키 (창전환·분할·잠금) │ ◀────▶ │ • 운동: FKA·고정/느린키·터치유지·스위치│
  │ • 터치 오작동 격리·실시간 손끝 추적  │ 공유   │ • 청각: 시각 알림(점멸)·모노 오디오   │
  │ • 통합 검색·빠른 설정·15초 자동 원복 │ 물리   │ • 인지·보조: 모션축소·AT-SPI2/라이브영역│
  └───────────────────────────────────┘        └───────────────────────────────────┘
                    ▲                                            ▲
                    └────────── Curb-Cut Effect & ───────────────┘
                              Cross-Input Parity (동등성)
```

### 1.1 왜 두 축이 결합해야 “사랑받는 OS”가 되는가

1. **보도 턱 낮춤 효과 (Curb-Cut Effect)**:
   - 휠체어용 보도 턱 낮춤이 유모차·캐리어·자전거 이용자 모두에게 이롭듯, OS에서도 포용적 기능은 곧 일상 쾌적성이 됩니다.
   - **투명도 줄이기**와 **고대비 경계선**은 저시력자뿐 아니라 햇빛 아래 태블릿 사용자·노후 LCD 모니터 사용자에게 가독성을 돌려줍니다.
   - **움직임 줄이기**는 전정기관 어지럼증 보호뿐 아니라 빠른 작업 전환을 원하는 파워 유저의 체감 속도를 높입니다.
   - **전체 키보드 접근(FKA)**과 **제스처↔버튼 1:1 대칭**은 운동 보조 사용자뿐 아니라 마우스 없이 작업하는 개발자·트랙패드가 젖은 태블릿 사용자 모두를 살립니다.
2. **입력 방식 간 동등성 (Cross-Input Parity)**:
   - 특정 기능이 *오직 스와이프*로만 열리거나, 특정 칩이 *키보드 초점을 거부*하거나, 특정 버튼이 *의미 이름 없이 아이콘만* 가지면, 일상의 속도(단축키)와 보조 기술(스크린 리더·스위치)이 **동시에 같은 지점에서 부서집니다**.
3. **인지 부하와 근육 기억의 경제학**:
   - 사용자가 매번 UI를 눈으로 찾지 않고 `Super`(앱/검색) → `Alt+Tab`(창 전환) → `Super+←/→`(분할) → `Esc`(1단계 복귀)로 손이 먼저 움직일 때 OS는 도구가 아니라 신체의 연장이 됩니다.

---

## 2. 6대 OS 심층 비교 매트릭스 — 일상적 기능 접근성 (Everyday Ergonomics)

### 2.1 시스템 키·단축키 근육 기억 (Keyboard Muscle Memory)

| 비교 항목 | Windows 11 | macOS (Sequoia 기준) | iPadOS / iOS (외장 키보드) | Samsung One UI (Android / DeX) | ChromeOS | GNOME / KDE Plasma 6 |
| --- | --- | --- | --- | --- | --- | --- |
| **Super / Win / Cmd 단독 탭** | **`Win`** 단독 탭 → 시작 메뉴 + 즉시 타이핑 검색 | 단독 탭 전역 실행 없음 (`Cmd+Space`가 실질적 1키 역할) | 단독 탭 없음 (`Cmd` 길게 누르면 **단축키 치트시트** 표시) | One UI 홈/DeX에서 `Meta` 단독 탭 → 앱 서랍/검색 (터치는 하단 스와이프) | 전용 **`Launcher/Search` 키** (좌측 CapsLock 위치) 단독 탭 → 런처+검색 즉시 포커스 | **GNOME**: `Super` 단독 → Activities Overview<br>**KDE Plasma 6**: `Meta` 단독 → Application Launcher |
| **통합 검색 (앱·파일·계산·설정)** | `Win` 후 타이핑, `Win+S` / `Win+Q` | **`Cmd+Space`** (Spotlight: 앱·파일·계산·단위·시스템 설정) | **`Cmd+Space`** (Spotlight) / 홈 화면 아래로 스와이프 | Finder(홈 화면 아래로 쓸기) / 설정 내 검색 | **`Search`** 키 탭 후 즉시 타이핑 (앱·웹·드라이브·계산·설정) | **GNOME**: `Super` 후 즉시 타이핑<br>**KDE**: `Meta` 또는 `Alt+Space`(KRunner) |
| **창 전환 (MRU/개요)** | **`Alt+Tab`** (MRU 스트립), `Win+Tab` (Task View·가상 데스크톱) | **`Cmd+Tab`** (앱 단위), `Cmd+\`` (같은 앱 창), `Ctrl+↑` (Mission Control) | **`Cmd+Tab`** (앱 전환), `Globe+↑` / `Ctrl+↑` (App Switcher) | `Alt+Tab` (외장 키보드/DeX), 터치는 하단 쓸어 올려 멈춤 | **`Alt+Tab`**, 전용 **`Overview(F5)`** 키 (모든 창+데스크 보기) | **GNOME**: `Alt+Tab` / `Super+Tab`, `Super` 개요<br>**KDE**: `Alt+Tab` (TabBox), `Meta+W` (Overview) |
| **창 분할·타일링** | **`Win+←/→/↑/↓`** (좌우/사분면), **`Win+Z`** (Snap Layouts 시각 선택) | **`Fn+Ctrl+←/→/↑/↓`** (Sequoia 네이티브 타일링), `Fn+Ctrl+F` (채우기), `Fn+Ctrl+C` (중앙) | Stage Manager / Split View (`Globe+Ctrl+←/→` 등 타일 전환) | DeX `Meta+←/→/↑/↓`, 터치는 최근 앱 아이콘 탭 → 분할 화면 | **`Alt+[`** (좌측), **`Alt+]`** (우측), **`Alt+=`** (최대화) | **GNOME**: `Super+←/→/↑`<br>**KDE Plasma 6**: `Meta+←/→/↑/↓`, `Meta+T` (Quick Tile Editor) |
| **화면 캡처** | **`Win+Shift+S`** (Snipping Tool 영역/창/전체/녹화) | **`Cmd+Shift+3`** (전체), **`4`** (영역/창), **`5`** (캡처·녹화 패널) | `Cmd+Shift+3` / `4` / `5` (마크업 즉시 편집) | `전원+볼륨↓` 동시, 손날 쓸기, 빠른 설정 타일 | `Ctrl+Overview(F5)` (전체), **`Ctrl+Shift+Overview`** (영역·창·녹화 툴바) | **GNOME**: `PrtScn` (영역·전체·녹화 통합 UI)<br>**KDE**: `PrtScn` / `Meta+Shift+S` (Spectacle) |
| **빠른 설정 / 알림 센터** | **`Win+A`** (빠른 설정), **`Win+N`** (알림+달력) | **`Fn+C`** (Control Center), **`Fn+A`** (Notification Center) | 우상단 스와이프(제어) / 상단 중앙·좌측 스와이프(알림) | 우상단 쓸기(Quick Panel) / 좌상단 쓸기(알림), 2손가락 쓸기 | **`Alt+Shift+S`** (상태 트레이 빠른 설정) | **GNOME**: `Super+N`/`Super+V` (알림·달력), 우상단 퀵 메뉴<br>**KDE**: `Meta+V`(클립보드), 패널 위젯 |
| **즉시 잠금** | **`Win+L`** | **`Cmd+Ctrl+Q`** | **`Cmd+Ctrl+Q`** / 측면 전원 버튼 | 전원 버튼 / 잠금 위젯 | **`Search+L`** | **GNOME**: `Super+L` / **KDE**: `Meta+L` |
| **단축키 발견성** | 설정·PowerToys 치트시트 | 메뉴 바에 단축키 병기 | `Cmd`/`Globe` 길게 눌러 HUD 오버레이 | Samsung DeX 키보드 단축키 안내 | **`Ctrl+Alt+/`** 시각적 단축키 뷰어 | KWin/GNOME 설정 내 검색 가능 단축키 목록 |

### 2.2 터치·태블릿 제스처 및 오작동 방지 메커니즘 (Touch Ergonomics & Disambiguation)

| 비교 축 | iPadOS / iOS | Samsung One UI (Android) | Windows 11 (태블릿) | ChromeOS (태블릿) | 마시멜로 비교 기준점 |
| --- | --- | --- | --- | --- | --- |
| **하단 제스처 바 vs 앱 하단 탭 격리** | • **Safe Area**로 홈 인디케이터 영역 분리<br>• 게임/드로잉 앱은 **`preferredScreenEdgesDeferringSystemGestures`**로 1차 스와이프를 앱에 양보하고 2차 스와이프만 홈 호출 | • Edge-to-Edge(`WindowInsetsCompat`) + **`systemGestureExclusionRects`**<br>• 시스템 탈출권 보호를 위해 측면 배제 영역 총 높이를 **최대 `200dp`**로 하드 캡<br>• 하단 홈 바 영역은 시스템 우선 보호 | • 태블릿 자세에서 작업 표시줄 자동 축소(Slim bar)<br>• 하단 중앙 위로 쓸기 시 작업 표시줄 먼저 표시 후 한 번 더 쓸어야 시작 메뉴(2단계) | • 하단 선반(Shelf) 자동 숨김 시 가장자리 위로 쓸기로 호출<br>• 전체화면 앱과 비전체화면 간 히트 영역 분리 | 마시멜로의 `edgeArea` (`144×20px`, 양옆 패스스루, 터치 탭 무시)는 **iPad/ChromeOS 수준에 매우 근접** |
| **상단 제어 센터 실시간 추적** | • 우상단 드래그 시 블러 강도·카드 스케일·모듈 등장이 손가락 이동량에 **1:1 연속 추적**<br>• 중간에 위로 되돌리면 원복(취소) | • One UI 7+: 우측/좌측 상단 분리 드롭다운<br>• 드래그 거리에 따라 블러·타일 확장이 연속 연동되며 빠른 플릭 시 관성 전환 | • 하단 우측 빠른 설정은 주로 탭/일부 스와이프 기반 (iPadOS 대비 실시간 물리 추적 약함) | • 트레이 탭 또는 하단/상단 드래그(확장/축소 상태 추적) | 마시멜로 `beginPull`→`trackPull`→`commitPull`이 **Apple급 연속 추적** 구현 |
| **꾹 누름(Hold) 중 스크롤 격리** | • `UIScrollView` `delaysContentTouches` + `UIGestureRecognizer` 상태 머신(`Began`→`Failed`/`Recognized`)으로 슬라이더/버튼 홀드 중 스크롤 억제 | • **`TouchSlop`**(`getScaledTouchSlop()`) 임계 이내 떨림 허용<br>• 스크롤 시작 시 부모가 자식에게 **`ACTION_CANCEL`** 전달; 반대로 슬라이더/드래그 홀드 시 **`requestDisallowInterceptTouchEvent(true)`** | • DirectManipulation/Pointer Capture로 스크롤과 슬라이더 분리 | • Aura/Ash 제스처 인식기에서 축 판별(Slop) 후 수평/수직 소유권 고정 | 마시멜로 `FocusScrollView`의 `acquireScrollLock()` + `PointerPull.hold()`가 **동등 수준으로 구현됨** |
| **한 손 조작 영역 (Reachability)** | • **iOS**: 하단 바 아래로 쓸어 상단 절반을 내리는 **Reachability**<br>• **iPadOS**: 한 손 내리기 미제공(멀티터치/분할 키보드 중심) | • **Viewing(상단) vs Interaction(하단) 철학** (앱 헤더를 크게 내리고 조작부를 하단 배치)<br>• **One-handed mode**: 화면 축소 모서리 이동<br>• **One Hand Operation +**: 측면 엄지 핸들 | • 하단 작업 표시줄 중앙 정렬(손닿음 거리 단축), 별도 화면 내리기 모드 없음 | • 하단 선반 + 좌우 측 스와이프 제스처, 별도 화면 축소 모드 없음 | 마시멜로는 HIG에 Viewing/Interaction 분리를 선언했으나 **실제 한 손 화면 내리기 기능은 없음** |

### 2.3 통합 검색·빠른 설정·즉각 복구 패턴

- **통합 검색의 3단계 진화**:
  - **1세대 (앱 런처)**: 앱 이름만 검색 (`Alt+F2` 수준).
  - **2세대 (유니버설 커맨드 팔레트)**: macOS Spotlight, KDE KRunner, ChromeOS Launcher — 앱 + 계산기 + 단위 변환 + 시스템 설정 직접 이동 + 파일 검색을 한 입력창에서 처리.
  - **3세대 (관용·복구형 검색)**: 한국어 **초성 검색** + **한영 오타 자동 보정** + **결과 없음 즉시 복구 버튼** + **중복 목적지 제거**. (마시멜로 `LauncherLogic.js`는 2~3세대의 핵심을 이미 상당 부분 확보했으나, 파일 검색과 전역 `Super` 1키 호출이 빠져 있음)
- **위험 변경의 즉각 복구 패턴**:
  - Windows 디스플레이 설정·KDE Display Settings·macOS 해상도 변경·마시멜로 `outputctl.py` 모두 **변경 직후 15초 카운트다운 확인 + 미응답 시 자동 원복**을 표준 안전장치로 채택합니다.

---

## 3. 6대 OS 심층 비교 매트릭스 — 포용적 접근성 (Inclusive & Assistive Tech)

### 3.1 시각 접근성 (Visual Accessibility)

| 기능 항목 | Windows 11 | macOS | iPadOS / iOS | Samsung One UI | ChromeOS | GNOME / KDE Plasma 6 |
| --- | --- | --- | --- | --- | --- | --- |
| **고대비 / 대비 증가** | **Contrast Themes** 4종(Aquatic, Desert, Dusk, Night Sky) 시스템 전역 팔레트·경계선 강제 | **Increase Contrast**: 컨트롤 외곽선 선명화, 포커스 링·상태 구분 강화 | **Increase Contrast**: 버튼 윤곽·배경 대비 상향, WCAG 기준 강화 | **High contrast themes / fonts / keyboard**, 윤곽선·글자 그림자 강조 | **High contrast mode** (`Ctrl+Search+H` 색상 반전 계열 포함) | **GNOME**: High Contrast 테마+아이콘<br>**KDE**: 고대비 색 테마 + 창 색상 반전(`Meta+Ctrl+U`) |
| **투명도 줄이기** | `Transparency effects` OFF (Mica/Acrylic 전부 불투명 단색화) | **Reduce Transparency**: 메뉴·독·제어센터 블러 제거 후 고대비 단색 | **Reduce Transparency**: 반투명 머티리얼을 불투명 고대비 면으로 대체 | **Reduce transparency and blur** (One UI 시력 향상 내 공식 토글) | 별도 블러 감소/저사양 그래픽 경로 | GNOME/KDE 데스크톱 효과에서 Blur 비활성화 또는 테마 폴백 |
| **동적 글자 크기 + 리플로우** | `Text size` 슬라이더 (100%~225%) + 디스플레이 배율 | **Text Size** 앱별/시스템 크기 + 화면 해상도 스케일 | **Dynamic Type** (기본 7단계 + **AX1~AX5 최대 약 310%**까지 라벨 스택 리플로우) | **Font size & style** (8단계+) + **Screen zoom** | 브라우저 확대 + **Display size** 스케일 + 글꼴 크기 | **GNOME**: Large Text(1.25×) + 분수 배율<br>**KDE**: 글꼴 DPI/크기 + 5% 단위 Wayland 배율 |
| **색각 이상 필터 & 색상 외 구분** | **Color filters** (`Win+Ctrl+C` 즉시 토글): 적록(Protan/Deutan), 청황(Tritan), 흑백, 반전 + 강도 슬라이더 | **Color Filters** + **Differentiate Without Color** (색상 외 모양·레이블 병기) | **Color Filters** + **Differentiate Without Color** + **Smart/Classic Invert** | **Color adjustment** (적록/청황/개인화 보정) + **Color lens** + **Extra dim** | **Color correction** (Protanopia, Deuteranopia, Tritanopia, Grayscale + 강도 슬라이더) | **KDE Plasma 6**: KWin **Color Blindness Correction** 셰이더 내장<br>**GNOME**: 확장/GNOME Settings 색 필터 진화 중 |
| **화면 돋보기 / 확대** | **Magnifier** (`Win++` 켜기 / `Win+Esc` 끄기): 전체/렌즈/도킹 모드 | **Zoom** (`Opt+Cmd+8`): 전체 화면·PIP 창·분할 화면 확대 | **Zoom** (세 손가락 더블탭): 전체/창 확대 + 저조도 필터 | **Magnification**: 세 번 탭/플로팅 버튼으로 전체 또는 부분 창 확대 | **Fullscreen / Docked Magnifier** (`Ctrl+Search+D` 상단 1/3 고정 확대) | **GNOME**: Seeing → Zoom<br>**KDE**: KWin Zoom (`Meta++` / `Meta+-`) |
| **커서 크기·텍스트 캐럿·찾기** | 마우스 포인터 크기·색상 + **Text cursor indicator** (글자 입력 캐럿 색상·크기 강조) | 커서 크기/색상 + **Shake mouse pointer to locate** | (외장 포인터) 크기·대비·자동 숨김·스크롤 관성 | 마우스 포인터 크기·색상(대형 포인터) | **Large mouse cursor** + 커서 색상 + **Highlight mouse cursor / text caret** | **GNOME**: Cursor Size + **Locate Pointer** (좌측 `Ctrl` 원형 파동)<br>**KDE Plasma 6**: **Shake Cursor** (Wayland 내장) |

### 3.2 운동·신체 접근성 (Motor & Dexterity Accessibility)

| 기능 항목 | Windows 11 | macOS | iPadOS / iOS | Samsung One UI | ChromeOS | GNOME / KDE Plasma 6 |
| --- | --- | --- | --- | --- | --- | --- |
| **전체 키보드 접근 (FKA)** | 전 창 `Tab`/방향키/단축키 완주, 포커스 링 강조, Mouse Keys | **Full Keyboard Access**: 시스템 모든 UI를 `Tab`/방향키/`Space`로 탐색, 색상 포커스 프레임 | **Full Keyboard Access**: `Tab`+힌트 오버레이, 모든 컨트롤/독/제어센터 조작 | 외장 키보드 `Tab`/방향키 내비게이션 + 포커스 하이라이트 | `Tab` / `Alt+Shift+S` / Shelf(`Alt+Shift+L`) 키보드 포커스 완주 | **GNOME**: `Ctrl+Alt+Tab` 상단바 이동 + `F10`<br>**KDE**: `Tab`+`F10` 메뉴 포커스+KWin 창 키보드 제어 |
| **고정키 / 필터키 / 느린키 / 탄력키** | **Sticky Keys** (`Shift` 5회), **Filter Keys** (Slow+Bounce+Repeat), **Toggle Keys** (CapsLock 비프) | **Sticky Keys**, **Slow Keys** (지연 시간 조절), **Mouse Keys** | (외장 키보드) **Sticky Keys**, **Slow Keys**, **Key Repeat** 지연 | (외장 키보드) **Sticky keys**, **Slow keys**, **Bounce keys** | **Sticky keys**, key repeat delay/disable | **GNOME**: AccessX (**Slow Keys**, **Bounce Keys**, **Sticky Keys**, **Sound Keys**)<br>**KDE Plasma 6**: Wayland 네이티브 Sticky/Slow Keys (6.6+) |
| **터치 유지 시간 & 오작동 방지** | 기본 터치 길게 누름 설정 (접근성 세부 옵션은 제한적) | (트랙패드 클릭 압력·속도) | **Touch Accommodations**: **Hold Duration**(유지 시간), **Ignore Repeat**(반복 무시), **Tap Assistance**(최초/최종 위치 선택) | **Touch and hold delay** (Short/Medium/Long/**Custom ms**), **Ignore repeated touches**, **Tap duration** | 터치스크린 기본 지연/민감도 | libinput 팜/탭 거부, 데스크톱 자체 터치 수용 옵션은 제한적 |
| **제스처 ↔ 버튼 1:1 대칭** | 모든 터치 스와이프에 작업표시줄·타이틀바 버튼 대칭 | 트랙패드 제스처 ↔ 메뉴바/단축키/버튼 1:1 대칭 | **AssistiveTouch** 플로팅 버튼으로 모든 하드웨어·멀티터치 제스처 대체, HIG상 스와이프 버튼 대안 필수 | **Assistant menu** (플로팅 버튼) + 3버튼 내비게이션 선택 가능 + **Universal switch** | Shelf 버튼·키보드 단축키로 태블릿 제스처 100% 대체 | 모든 셸 제스처에 상단바/패널 클릭 대안 제공 |
| **스위치 / 드웰 / 음성 / 시선 제어** | **Eye control** (시선 추적), **Voice access**, 온스크린 키보드 | **Switch Control**, **Dwell Control**, **Voice Control**, **Head Pointer** | **Switch Control**, **Voice Control**, **Back Tap** (iPhone), **Eye Tracking** (iOS/iPadOS 18+) | **Universal switch**, **Voice Access**, **Action after pointer stops** (드웰 클릭) | **Switch Access**, **Automatic clicks** (드웰 클릭 플로팅 메뉴), 온스크린 키보드 | **GNOME**: **Dwell Click** / Secondary Click Assist, **Screen Keyboard**<br>**KDE**: 가상 키보드 연동, 서드파티 스위치/드웰 도구 |

### 3.3 청각·인지·전정기관 보호 (Hearing & Cognitive Accessibility)

| 기능 항목 | Windows 11 | macOS | iPadOS / iOS | Samsung One UI | ChromeOS | GNOME / KDE Plasma 6 |
| --- | --- | --- | --- | --- | --- | --- |
| **화면 깜빡임 시각 알림** | **Flash my screen during audio notifications** (제목 표시줄 / 활성 창 / 전체 화면 3단계 선택) | **Flash the screen when an alert sound occurs** (화면 1회 깜빡임 + 테스트 버튼) | **LED Flash for Alerts** (카메라 플래시/화면 알림 플래시) | **Flash notification** (카메라 플래시 + **화면 플래시** 앱별 색상 지정 가능) | 알림 소리 시 시각 배지/팝업 중심 (전역 화면 플래시는 제한적) | **GNOME**: Hearing → **Visual Alerts** (제목 표시줄 또는 전체 화면 깜빡임)<br>**KDE**: 시각 벨(Visual Bell) / 알림 설정 |
| **모노 오디오 & 좌우 밸런스** | **Mono audio** 토글 (`Accessibility > Audio`), 좌우 채널 개별 밸런스 | **Play stereo audio as mono** + L/R 밸런스 슬라이더 | **Mono Audio** + **L/R Balance** + Background Sounds | **Mono audio** + **Left/right sound balance** (연결 기기·스피커 분리) | **Mono audio** (`Audio and captions`) | PipeWire/PulseAudio 레벨 모노 싱크 및 밸런스 (GNOME/KDE 소리 설정 또는 접근성) |
| **움직임 줄이기 (전정기관 보호)** | **Animation effects** OFF | **Reduce Motion** (줌·패럴랙스·전환을 단순 페이드로 치환) | **Reduce Motion** + Prefer Cross-Fade Transitions + 자동 재생 미리보기 끄기 | **Remove animations** (시스템 전환 효과 제거) | **Reduce animations** (화면 전환·움직임 최소화) | **GNOME**: **Reduce Animation**<br>**KDE**: 애니메이션 속도 슬라이더(`0` 즉시 전환 포함) |
| **집중 모드 & 인지 부하 제어** | **Focus sessions** (타이머 + 자동 DND + 배지 숨김 + 휴식 주기) | **Focus** (상황별 앱·알림 필터 + 홈 화면 제한) | **Focus** + **Assistive Access** (인지 장애인용 극단적 단순 UI) | **Modes & Routines** (Sleep/Work 등 프로필 + 조건부 자동화) | Focus Mode / DND + 단순한 알림 트레이 | **GNOME/KDE**: Do Not Disturb + 간결한 HIG 문구 원칙 |

### 3.4 스크린 리더 & 시맨틱 트리 아키텍처 (Assistive Tech & Semantic Tree)

| 비교 항목 | Windows 11 | macOS | iPadOS / iOS | Samsung One UI (Android) | ChromeOS | GNOME / KDE Plasma 6 |
| --- | --- | --- | --- | --- | --- | --- |
| **기본 스크린 리더** | **Narrator** (`Win+Ctrl+Enter`) | **VoiceOver** (`Cmd+F5` / Touch ID 3회) | **VoiceOver** (측면 버튼 3회) | **TalkBack** (볼륨 상+하 길게) | **ChromeVox** (`Ctrl+Alt+Z`) + **Select-to-Speak** | **Orca** (`Super+Alt+S` / `Meta+Alt+S`) |
| **시맨틱 트리 API** | **Microsoft UI Automation (UIA)** (Element Tree / Automation Peers) | **`NSAccessibility`** (`AXUIElement` 계층) | **`UIAccessibility`** (`accessibilityLabel`, `Traits`, `Elements`) | **`AccessibilityNodeInfo`** / Compose Semantics | **ChromeOS Automation API / AXTree** | **AT-SPI2** (D-Bus 기반 GTK·Qt 공용 객체 트리) |
| **라이브 영역 동적 알림 (Live Regions)** | **`LiveSetting`** (`Off`, `Polite`, `Assertive`) | `NSAccessibility` Announcement notification 큐잉 | `UIAccessibility.post(notification: .announcement)` | **`accessibilityLiveRegion`** (`none`, `polite`, `assertive`) | ARIA `aria-live` / Views AX live status | AT-SPI2 **`Announcement` 이벤트 / `StateType`** (`SHOWING`, `FOCUSED`, `DEFUNCT`) |
| **초점 순서·복원 계약** | 모달 다이얼로그 내 탭 트래핑 + 닫기 시 호출 버튼 복원 | `accessibilityElements` 논리 순서 + 시트 닫힘 시 원점 복원 | 논리적 스와이프 순서 + 그룹화(`shouldGroupAccessibilityChildren`) | `accessibilityTraversalBefore/After` + 탐색 그룹 | `Search+←/→` 선형 탐색 + **Sticky Mode**(`Search` 2회) | `tabFocus` 체인 + `Accessible.role/name/description` + 장식 요소 `ignored` |

---

## 4. 마시멜로 OS 현재 수준 냉정한 진단 (Gap Analysis)

마시멜로는 문서(`docs/DESIGN.ko.md`, `docs/design/PATTERNS-AND-A11Y.ko.md`)에서 매우 높은 수준의 접근성·인간공학 이상향을 선언했습니다. 그러나 실제 코드베이스(`companion-shell/`, `apps/`, `standalone/`)를 위 6대 OS 매트릭스와 1:1로 대조해 보면, **일부 영역은 상용 OS를 능가할 만큼 정교한 반면, 일상·포용적 접근성의 핵심 기둥 여럿이 아직 코드에 존재하지 않습니다**.

### 4.1 종합 판정표: 이미 갖춘 것 vs 반쯤 된 것 vs 완전히 빠진 것

| 영역 | 세부 항목 | 현재 상태 | 마시멜로 실제 코드 근거 (관찰된 사실) | 6대 OS 대비 냉정한 평가 |
| --- | --- | :---: | --- | --- |
| **일상:<br>단축키** | `Super`/`Meta` 단독 탭 (앱/통합 검색) | ❌ 없음 | `session_profile.py`에 `Super+Shift+A/W/C/D`만 바인딩됨 | Windows(`Win`)·GNOME(`Super`)·ChromeOS(`Search`) 대비 진입 마찰 큼 |
| **일상:<br>단축키** | `Alt+Tab` / `Super+Tab` 창 전환 | ✅ 있음 | `NativeSwitcher.qml` (`Tab`/`Arrows`/`Home`/`End`/`Esc`, 모디파이어 릴리스 커밋), `session_profile.py` `Super+Tab` | MRU 정렬·실시간 리스트 prune·`Accessible.List`까지 완성도 높음 |
| **일상:<br>단축키** | `Super+화살표` 창 분할/최대화 | ❌ 없음 | `StandaloneWindowMonitor`는 `snap-left/right` IPC를 지원하나 `session_profile.py`에 **키보드 바인딩 0건**, Plasma는 마우스/터치 `PairingPanel` 중심 | Windows(`Win+←/→`)·macOS(`Fn+Ctrl+←/→`)·KDE(`Meta+←/→`)의 핵심 근육 기억 부재 |
| **일상:<br>단축키** | `Super+L` 잠금 / `Super+A/N` 알림·제어 / 치트시트 | ❌ 없음 | `session_profile.py`에 잠금·제어·알림 단축키 바인딩 없음, 단축키 도움말 오버레이 없음 | 데스크톱 키보드 사용자가 잠금·알림에 1키로 닿을 수 없음 |
| **일상:<br>단축키** | 통합 검색 (초성·오타·계산·설정) | ✅ 강점 | `LauncherLogic.js`: 초성(`initials`), 한영 오타 역변환(`keyboardText`), 수식 계산(`calculate`), 설정 딥링크(`settingPages` + `settingFocusTargets`) | 앱·설정 검색 경험은 GNOME/Spotlight에 버금감 (단, 파일 검색·전역 `Super` 연결 필요) |
| **일상:<br>터치** | 하단 제스처 바 vs 앱 하단 탭 격리 | ✅ 강점 | `ScreenShell.qml`: `edgeArea` (`144×20px` when `gesturesEnabled`), 양옆 앱 터치 패스스루, 터치 탭 무시(`edgePress`), 위로 스와이프만 반응 | iPadOS/Android의 Edge Guard에 필적하는 훌륭한 설계 |
| **일상:<br>터치** | 상단 제어 센터·앱 바 실시간 추적 | ✅ 강점 | `ScreenShell.qml` (`beginPull`→`trackPull`→`commitPull`), `Surface.qml` (`pullTracking`), `dockTransition` | Apple HIG 수준의 연속 손끝 추적 및 속도 인수인계 |
| **일상:<br>터치** | 홀드 중 스크롤 격리 & 방향 판별 | ✅ 강점 | `FocusScrollView.qml` (`acquireScrollLock`), `PointerPull.qml` (`hold`), `SwipeGesture.qml` (`dragThreshold: 12`, 멀티터치/회전 취소) | Android `TouchSlop` + `requestDisallowInterceptTouchEvent` 수준의 정밀도 |
| **일상:<br>터치** | 한 손 조작 영역 (Reachability) | ⚠️ 반쪽 | `FOUNDATIONS.ko.md`에 상단 보기/하단 조작 원칙 선언 및 하단 앱 바 배치. 단, **상단 칩(`lead`/`top`)을 아래로 내리는 한 손 모드 없음** | 큰 태블릿에서 상단 좌·우 칩 터치 시 여전히 두 손 또는 팔 이동 강요 |
| **시각** | 명도 대비 자동 보정 (`4.5:1` AA) | ✅ 있음 | `ThemeCatalog.js` (`readable()`, `textBackgrounds()`에서 `82~96%` 반투명 최악 `#000`/`#FFF` 대비 검증) | 커스텀 색상에서도 가독성이 무너지지 않는 뛰어난 보호 장치 |
| **시각** | **고대비 모드** (AAA `7:1` + 경계선) | ❌ 없음 | `Config.qml`·`ThemeCatalog.js`에 고대비 모드 없음. `apps/Marshmallow.qss.in`·`apps/gtk3/gtk.css.in`은 `border: none` | 저시력 사용자용 고대비 테마·강한 경계선 전무 |
| **시각** | **투명도 줄이기** 전용 스위치 | ⚠️ 반쪽 | `ThemeStudio.qml`에서 `opacityPercent`(`82~96%`) 조절·`milk` 재질 변경은 가능하나 **원클릭 접근성 토글 없음** | Apple/Win11/One UI의 1탭 불투명 모드 대비 탐색 비용 높음 |
| **시각** | 동적 글자 크기 + 리플로우 | ⚠️ 반쪽 | `Config.qml` `textScale` (`0.9, 1.0, 1.15, 1.3`), `AdjustRow.qml` 2행 적층. 단, **상한 `1.3×` 제한**, QSS/GTK 앱 미연동 | `1.5×~2.0×` 저시력 확대 미지원, 셸과 일반 앱 글자 배율 불일치 |
| **시각** | 색각 이상 필터·색상 외 구분·Extra Dim | ❌ 없음 | 코드베이스 내 `colorBlind`·색각 필터 셰이더·색상 외 구분 토글·`brightness` 5% 미만 감광(Extra Dim) 없음 | 6대 OS 전부 기본 제공하는 필수 시각 접근성 전무 |
| **시각** | 화면 돋보기 / 커서 크기·찾기 | ❌ 없음 | 돋보기(`Zoom`), 커서 크기, 흔들어 찾기, 캐럿 강조 기능 없음 | 큰 모니터·저시력 사용 시 커서/글자 추적 수단 부재 |
| **운동** | 전체 키보드 접근 (FKA) | ⚠️ 반쪽 | 시트 내부(`TouchButton`, `ListRow`, `Segmented`, `Surface` `Esc`+`restoreFocusOrigin`)는 탄탄함. 단, **상단 칩(`lead`/`top`)이 `WlrKeyboardFocus.None`**, `WidgetBoard`/`Dock` 간 영역 순환(`F6`) 없음 | 바탕 화면에서 키보드만으로 상단 칩·알림·위젯으로 바로 이동 불가 |
| **운동** | 고정키 / 느린키 / 탄력키 | ❌ 없음 | 셸 UI 및 `session_profile.py` 컴포지터 설정에 키보드 필터 옵션 없음 | 손 떨림·한 손 타이핑 사용자 지원 전무 |
| **운동** | 터치 유지 시간 & 제스처↔버튼 대칭 | ⚠️ 반쪽 | `SwipeGesture.qml`에 `holdDuration`(스와이프 후 유지 `0~350ms`)과 버튼 대칭(`TABLET-GESTURES.ko.md`) 존재. 단, **전역 탭 유지 시간·반복 터치 무시 없음** | 제스처 물리 커스터마이징은 최상급이나 일반 터치 버튼용 수용 옵션 부재 |
| **운동** | 스위치 / 드웰 제어 / OSK 호출 버튼 | ❌ 없음 | Fcitx5 `ImePopup` 후보창만 존재. 화면 키보드(OSK) 호출 버튼·드웰 클릭·스위치 스캐닝 없음 | 태블릿/무마우스 보조 입력 경로 부재 |
| **청각** | 화면 깜빡임 시각 알림 / 모노 오디오 | ❌ 없음 | `VolumeState.qml`·`Controls.qml`은 음량/음소거/출력장치/마이크만 제어. 시각 알림 점멸·모노 오디오·좌우 밸런스 전무 | 청각 장애·한쪽 이어폰 사용자 배려 전무 |
| **인지** | 움직임 줄이기 & 집중 타이머 | ⚠️ 반쪽 | `reducedMotion`·`animationsEnabled` 분리 및 `TimerState` 집중 모드 우수. 단, **접근성 허브 없이 `모양과 움직임`에 숨어 있고**, 독립 세션에서 `notify` 미사용 시 `ScreenShell.qml:1120`에서 `dnd` 차단 | 기능 품질은 높으나 발견성과 독립 세션 일관성 부족 |
| **보조기술** | 스크린 리더 & 시맨틱 트리 (AT-SPI2) | ⚠️ 반쪽 | `Accessible.role/name/description` 다수 적용. 단, **런타임 Qt 트리·Orca·AT-SPI2 실검증 0회**(`ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md`), **Live Region 발화 계약 미비** | 정적 속성은 적혀 있으나 실제 스크린 리더로 읽히는지는 미검증 |

---

## 5. 마시멜로 OS 접근성 도약 실행 로드맵 (P0 → P1 → P2)

> **설계 원칙**: 마시멜로의 강점인 **단순성(1~3어절 문구 예산)**과 **시맨틱 토큰·성능 규율**을 해치지 않으면서, 가장 적은 변경으로 가장 큰 체감 도약을 만드는 순서로 배치합니다.

### P0 — 즉시 구현 (고체감·저위험: 이번 마일스톤 최우선 착수)

#### P0-1. `접근성` 전용 허브 신설 + 제어 센터 빠른 접근 연결
- **현재 문제**: `움직임 줄이기`와 `글자 크기`가 `모양과 움직임(AppearanceSettings.qml)` 안에 흩어져 있고, `LauncherLogic.js`에서도 `"움직임과 접근성"`이 모션 스튜디오로만 연결됨.
- **UX 규격**:
  - 제어 센터 `바로 가기 → 더 보기` 또는 `모양과 움직임` 최상위 탭에 **`접근성`** 구획 신설 (및 `설정: 접근성` 검색 키워드 등록).
  - `SettingsSchema.js` `behaviourKeys`에 모든 접근성 키를 격리해, 사용자가 테마·레시피·프리셋을 바꾸거나 `기본값으로` 초기화해도 접근성 설정이 절대 풀리지 않도록 보장.
  - 제어 센터에서 1탭으로 켤 수 있는 선택적 **‘접근성 빠른 타일’** 노출 토글 제공(ChromeOS의 *Always show accessibility in system menu* 패턴).

#### P0-2. Super 키 & 일상 근육 기억 단축키 세트 완성
- **대상 파일**: `companion-shell/standalone/session_profile.py`, `companion-shell/shell.qml`, `companion-shell/ScreenShell.qml`, `companion-shell/bridge.py`
- **UX 규격 (6대 OS 공통 근육 기억 정합)**:
  1. **`Super` 단독 릴리스(Tap without chord)** → 앱 보관함 & 통합 검색 열기(`toggleApps`). 다른 조합키(`Super+Tab` 등)를 함께 누른 경우에는 발동하지 않음.
  2. **`Super + ← / → / ↑ / ↓`** → 독립 세션 컴포지터(`Hyprland`, `Niri`, `Wayfire`, `Labwc`, `KWin`)와 연동해 활성 창 좌/우 절반 스냅(`snap-left`/`snap-right`), 최대화(`maximize`), 복원/최소화(`restore`/`minimize`).
  3. **`Super + L`** → 즉시 화면 잠금(`bridge.py` `session lock`).
  4. **`Super + A` / `Super + N`** → 제어 센터(`toggleControls`) / 알림 센터(`toggleNotifications`).
  5. **`Super + /` (또는 `Ctrl + Alt + /`)** → 현재 세션에서 사용 가능한 **단축키 치트시트 오버레이** 표시 (`Esc`로 닫고 원래 초점 복원).
  6. Plasma 세션에서도 `touch_session.py` / `start-here.py` 설치·온보딩 단계에서 충돌 없는 opt-in 전역 단축키 등록 안내 제공.

#### P0-3. 고대비 모드 (WCAG AAA `7.0:1` + 경계선) & 투명도 줄이기
- **대상 파일**: `companion-shell/SettingsSchema.js`, `companion-shell/Config.qml`, `companion-shell/ThemeCatalog.js`, `companion-shell/MaterialSurface.qml`, `apps/Marshmallow.qss.in`, `apps/gtk3/gtk.css.in`
- **UX 규격**:
  - **`highContrast` 토글**:
    - `ThemeCatalog.js` `readable()` 목표 대비를 `4.5` → **`7.0` (WCAG AAA)**으로 상향.
    - `Config.qml` `stroke`를 옅은 반투명(`0.24`) 대신 **`1.5px~2px` 고대비 실선**으로 강제해 카드·버튼·입력창 경계를 명확히 분리.
    - `ListRow`, `TouchButton`, `Segmented`, `ThemeRecipeCard`가 `highContrast` 시 장식 토핑(`decoration`)과 저대비 그림자만 의존하지 않고 명시적 테두리 표시.
    - `apps/styles/` 및 `apps/gtk3/`에서도 `highContrast`용 고대비 QSS/CSS 스냅샷 생성 및 `styleApps` 연동.
  - **`reduceTransparency` 토글**:
    - 활성화 시 `Config.qml`에서 `usesBackdropBlur`를 `false`로, `translucentOpacity`를 `1.0`으로 고정하고, `"glass"`/`"translucent"`/`"wallpaper"` 재질을 불투명 고대비 `"milk"` 표면으로 즉시 치환(기존 사용자 테마 선택값은 보존해 끄면 원복).

#### P0-4. 색각 이상 필터 · 색상 외 구분 · 시각 알림 · 모노 오디오
- **대상 파일**: `companion-shell/shaders/`, `companion-shell/VolumeState.qml`, `companion-shell/bridge.py`, `companion-shell/ToastStack.qml`, `companion-shell/ScreenShell.qml`, `companion-shell/ListRow.qml`
- **UX 규격**:
  1. **색상 외 구분 (`differentiateWithoutColor`)**: 스위치 켜짐/꺼짐에 `|` / `○` 또는 `✓` 기호 병기, 선택된 탭·칩에 밑줄/체크 아이콘 추가, 알림 긴급도·연결 상태에 색 외 텍스트/아이콘 상태 병행.
  2. **색각 이상 보정 (`colorFilter`: `none | protanopia | deuteranopia | tritanopia | grayscale | invert`)**: 셸 오버레이 및 지원 컴포지터 셰이더 파이프라인에 실시간 LMS/선형 RGB 보정 행렬 + 강도(`0~100%`) 적용.
  3. **시각 알림 (`visualAlerts`: `off | edge | screen`)**: 알림 도착 또는 타이머 완료 시 소리 대신 화면 상단 바 또는 전체 화면 가장자리 테두리가 **단발성(1회 `180ms` 내외, 3Hz 이상 반복 점멸 금지)** 고대비 펄스로 시각 통지.
  4. **모노 오디오 & 밸런스 (`monoAudio`, `audioBalance`)**: `VolumeState.qml` / PipeWire 연동으로 스테레오 좌우 채널을 단일 모노로 합산(`remix`/`combine`)하거나 좌우 밸런스 조절.

#### P0-5. 전체 키보드 접근(FKA) 빈틈 제거 & 글자 배율 `1.5×~1.75×` 확장
- **대상 파일**: `companion-shell/ScreenShell.qml`, `companion-shell/SettingsSchema.js`, `companion-shell/AppearanceSettings.qml`, `companion-shell/WidgetBoard.qml`
- **UX 규격**:
  - **바탕 화면 영역 순환 단축키 (`F6` 또는 `Ctrl+Alt+Tab`)**: `WlrKeyboardFocus.None`으로 묶여 키보드가 닿지 못하던 상단 좌측 앱 칩(`lead`)·우측 상태 칩(`top`)·알림 팝업(`ToastStack`)에 키보드 순환 포커스를 부여(`OnDemand` 전환 후 `Esc`로 원위치 복귀).
  - **동적 글자 크기 확장**: `SettingsSchema.js` `textScale` 상한을 `1.3` → **`1.75`** (`[0.9, 1.0, 1.15, 1.3, 1.5, 1.75]`)로 넓히고, `Controls.qml`·`AppearanceSettings.qml`·`Launcher.qml`에서 `1.75×` 기준 2행 적층 및 잘림 `0건` 회귀 테스트 추가.

---

### P1 — 단기 (1~2 스프린트: 태블릿·보조기술 실사용성 완성)

#### P1-1. 전역 터치 수용(Touch Accommodations) & 한 손 조작 모드(Reachability)
- **전역 터치 수용**: `SwipeGesture.qml`의 스와이프 유지 확인(`holdDuration`) 외에, `TouchButton`·`ListRow` 등 모든 탭 컨트롤에 적용되는 **`터치 유지 시간(Tap Hold Delay: 0~500ms)`** 및 **`반복 터치 무시(Ignore Repeated Touches: 0~500ms)`** 옵션 추가.
- **한 손 조작 모드 (Reachability)**: 태블릿/세로 화면에서 하단 중앙 아래로 스와이프(또는 단축키) 시 화면 상단 시트·칩 영역을 하단 엄지 도달 반경(화면 높이 `55~60%`)으로 끌어내리고, 상단 여백을 탭하면 복귀.

#### P1-2. AT-SPI2 / Orca 실기기 검증 및 Live Region 계약 완성
- `docs/research/ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md`의 **`AX-01`~`AX-06`** 실행:
  - 실제 Wayland + Qt 6 환경에서 `at-spi2-core` 트리 스냅샷 및 **Orca** 실사용 검증 수행.
  - `Island.qml`(음량 조절·타이머 완료·미디어 곡 변경), `ToastStack.qml`(새 알림 도착), `AppearanceSettings.qml`(`저장 중/적용됨/실패`)에 **Polite/Assertive 라이브 영역 발화** 연결.
  - `MaterialDecoration.qml`·배경 `Mascot.qml` 등 장식 노드의 `Accessible.ignored: true` 전수 점검.

#### P1-3. 키보드 운동 보조(AccessX) & 가상 키보드(OSK) 즉시 호출
- **고정키·느린키·탄력키**: 독립 세션 컴포지터(`KWin`/`Wayfire`/`Labwc`/`Hyprland`/`Niri`)의 XKB/libinput 키보드 필터 설정 연동 + **고정키 활성 시 상단 상태 칩에 `Ctrl/Shift/Alt/Super` 래치 배지** 실시간 표시.
- **가상 키보드(OSK) 토글**: 제어 센터 및 앱 보관함/잠금 화면에서 1탭으로 시스템 OSK를 띄우고, 물리 키보드 미연결 태블릿에서 텍스트 입력 포커스 시 자동 호출 확인.

---

### P2 — 중장기 (플랫폼 격차 완전 해소 및 생태계 통합)

1. **컴포지터 레벨 화면 돋보기(Zoom) & 커서 찾기**: `Meta + + / -` 실시간 화면 확대(포커스/텍스트 캐럿 추적 포함) 및 마우스 흔들기 확대(`Shake Cursor`)·좌측 `Ctrl` 원형 파동(`Locate Pointer`) 내장.
2. **스위치 제어(Switch Access) & 드웰 클릭(Dwell Control)**: 외부 1~2버튼 스위치 순차 스캐닝 하이라이트 오버레이와 포인터 정지 자동 클릭(좌클릭/우클릭/스크롤/드래그 플로팅 팔레트).
3. **모드와 루틴 (Modes & Routines)**: 시간대·배터리·연결 디스플레이·실행 앱에 따라 `방해 금지 + 고대비 + 투명도 줄이기 + 움직임 줄이기 + 큰 글자` 접근성 프리셋을 자동 전환(기존 테마·개인 데이터 비파괴 계약 유지).
4. **MallowKit / GTK / Qt 앱 통합 접근성 계약**: `apps/styles/` 및 `apps/native/` 앱들이 셸의 `textScale`, `highContrast`, `reduceTransparency`, `reducedMotion` 4대 접근성 신호를 실시간 D-Bus/환경 스냅샷으로 상속받도록 단일화.

---

## 참고 공식 출처 (Official References)

- **Apple**: [Accessibility — Apple Human Interface Guidelines](https://developer.apple.com/design/human-interface-guidelines/accessibility) · [Gestures](https://developer.apple.com/design/human-interface-guidelines/gestures) · [`preferredScreenEdgesDeferringSystemGestures`](https://developer.apple.com/documentation/uikit/uiviewcontroller/2887512-preferredscreenedgesdeferringsys) · [macOS Window Tiling & Shortcuts](https://support.apple.com/guide/mac-help/mh35565/mac) · [iOS/iPadOS Touch Accommodations & Reachability](https://support.apple.com/guide/iphone/iph77bcdd132/ios)
- **Microsoft Windows 11**: [Windows 11 Accessibility Features](https://support.microsoft.com/windows/windows-accessibility-features-8b1068e6-d3b8-4ba8-b027-133dd8911df9) · [Keyboard Shortcuts in Windows](https://support.microsoft.com/windows/keyboard-shortcuts-in-windows-dcc61a57-8ff0-cffe-9796-cb9706c75eec) · [UI Automation `LiveSetting`](https://learn.microsoft.com/windows/win32/api/uiautomationcore/ne-uiautomationcore-livesetting)
- **Samsung One UI & Android**: [Samsung One UI Accessibility & Interaction](https://www.samsung.com/us/support/answer/ANS00083651/) · [One UI Viewing vs Interaction Design](https://developer.samsung.com/one-ui) · [Android Gesture Navigation & `systemGestureExclusionRects`](https://developer.android.com/develop/ui/views/layout/edge-to-edge) · [Android `AccessibilityNodeInfo` & `accessibilityLiveRegion`](https://developer.android.com/reference/android/view/View#attr_android:accessibilityLiveRegion)
- **Google ChromeOS**: [Turn on Chromebook accessibility features](https://support.google.com/chromebook/answer/177893) · [Use the ChromeVox screen reader](https://support.google.com/chromebook/answer/7031755) · [Chromebook keyboard shortcuts](https://support.google.com/chromebook/answer/183101)
- **GNOME & KDE Plasma 6**: [GNOME Human Interface Guidelines — Accessibility](https://developer.gnome.org/hig/guidelines/accessibility.html) · [GNOME Help — Universal Access](https://help.gnome.org/users/gnome-help/stable/a11y.html) · [KDE UserBase — Plasma Accessibility](https://userbase.kde.org/Accessibility/Plasma) · [KDE Accessibility Developer Guidelines](https://accessibility.kde.org/) · [AT-SPI2 Architecture (freedesktop/GNOME)](https://gnome.pages.gitlab.gnome.org/at-spi2-core/devel-docs/architecture.html)
- **마시멜로 내부 기준 문서**: [마시멜로 HIG 포털](../DESIGN.ko.md) · [패턴·접근성·게이트](../design/PATTERNS-AND-A11Y.ko.md) · [태블릿 제스처](../TABLET-GESTURES.ko.md) · [접근성·의미 기반 UI 연구](ACCESSIBILITY-SEMANTICS-GRAPHEMES.ko.md) · [독립 Wayland 셸](../STANDALONE.ko.md)
