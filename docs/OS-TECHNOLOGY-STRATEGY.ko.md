# 마시멜로 기술 흡수·독립 데스크톱 확장 전략

> **2026-12-06 상태 갱신 (`df8ca143`)**: 이 문서는 2026-12-04 기준의 초기 전략 제안서로 작성되었으나, 이후 핵심 방향이 다음과 같이 구체화되었습니다.
> 1. **전용 컴포지터 자체 개발 확정**: 아래 1절의 "자체 커널/컴포지터는 필수 목표가 아니다" 및 6절의 "6단계 독자 컴포지터는 조건부 RFC" 계획은 **폐기·상향**되었습니다. 현재 저장소의 [`compositor/`](../compositor) (`marshmallow-compositor`, Smithay 0.7 · GPL-3.0-or-later)가 0단계로 구현되었으며, **차기적으로 전용 컴포지터를 완성해 주력 컴포지터로 사용할 예정입니다([COMPOSITOR.ko.md](COMPOSITOR.ko.md)).**
> 2. **현재 과도기 기준과 Plasma 제거 예정**: 독립 Wayland 세션(`companion-shell/standalone/` + Rust 데몬)이 현행 개발·검증 기준이며, Plasma 6 경로는 곧 제거할 예정입니다.
> 3. **PR #9–#18 통합 반영**: 아래 표에서 "열린 PR"로 적힌 초기 기초(#9 RDP, #10 안정화, #11 모션, #12 그래픽/재질, #13 편의/입력, #14 standalone, #15 Mallow AI, #16 MallowKit, #18 Mallow Compat)는 모두 `main`에 통합·확장되었습니다(현재 PR #297 기준, [`HANDOFF.ko.md`](archive/HANDOFF-2026-12-06.ko.md)).

초기 기준일: **2026-12-04** · 초기 main `4c5c224cfbe725c6f09cb2514af867ab9d40baf3`.
관련: [제품 방향](PRODUCT-DIRECTION.ko.md) · [디자인](DESIGN.ko.md) · [전용 컴포지터](COMPOSITOR.ko.md) · [현대 OS 확장](MODERN-OS-FOUNDATION.ko.md) · [검증](../VERIFICATION.md) · [기술 연구 리포트](archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md).

## 1. 제품 목표 및 결정 요청

Marshmallow는 단순히 다른 OS처럼 보이는 테마가 아니라, Linux 위에서 사용자 경험, 앱, 개인화, AI 도구 계약을 직접 설계하는 **디저트 데스크톱 플랫폼**을 지향한다. 장기적으로 독립 로그인 세션 및 선택적 자체 배포 이미지까지 확장할 수 있다. 자체 커널/컴포지터는 필수 목표가 아니다. 초보자가 이름을 읽고 조작할 수 있고, 숙련 사용자는 작업 환경을 세밀하게 구성하며, AI는 사람과 동일한 의미 계약을 제한된 권한으로 이용한다.

- 제품의 약속: 기존 PRODUCT-DIRECTION의 쉬운 진입, 실제 상태 표시, 되돌리기, 48px 터치 목표, 키보드/IME/접근성, 디저트 시각 언어를 유지한다.
- 차별화: 손끝과 이어지는 모션, 물리감을 표현하는 재질, 모듈형 개인화, 의미 기반 AI, 프로젝트 중심 생산성.
- 비목표: OS 코드를 무차별 혼합, 폐쇄형 앱 복제, root 기반 전역 입력 우회, 모든 플랫폼/컴포지터 영구 지원, 검증 전 성능 보장, 기존 사용자 데이터 강제 이전.
- 승인할 결정: (A) 아래 단계 및 우선순위 (B) 주력 컴포지터는 실측 후 선정 (C) MIT 원본 코드와 외부 의존성 라이선스 경계 (D) 실제 세션 기준 출시 gate. 이 문서는 기존 로드맵을 대체하거나 PR을 자동 병합하지 않는다.

## 2. 현황: 이미 개발 중인 작업을 중복 기획하지 않기

main은 Plasma 6/Wayland·Quickshell/QML/Python 기반으로 앱 바, 앱 보관함, 제어 센터, 위젯, 아일랜드, 테마 공방(24종), 재질 14종/토핑 10종, 기본 모션 40조합, 두 창 배치, 설치·업데이트·복구 도구를 제공한다. 최신 후보의 네이티브 세션 및 물리 태블릿 검증은 별도다.

| 작업 | 기준 PR/브랜치 | 현재 상태 / 후속 연결 |
| --- | --- | --- |
| 기존 디자인·개인화·런타임 | #1–#8, main | 병합/별도 통합된 범위를 실제 소스 기준으로 확인; 닫힌 PR의 모든 최신 변경을 포함한다고 가정하지 않는다. |
| 원격 데스크톱 | [#9](https://github.com/choru06/Marshmallow/pull/9) | FreeRDP/SDL Wayland, HiDPI, HDR host 보정 후보; 포커스·IME·비밀 저장·밝기 복구 실기기 검증 |
| 안정화 | [#10](https://github.com/choru06/Marshmallow/pull/10) | 저장·장치·입력·설치 회귀, v1.0 백로그; 공통 계약 우선 |
| 물리 모션 | [#11](https://github.com/choru06/Marshmallow/pull/11) | Kinetic Motion, 재접촉·곡선 분석·GPU 실험; 별도 모션 엔진 재작성 금지 |
| 그래픽 | [#12](https://github.com/choru06/Marshmallow/pull/12) | 블러 capability·캐시·스퀴클·장치 상태; #11과 효과 및 캐시 책임 조율 |
| 편의 및 입력 | [#13](https://github.com/choru06/Marshmallow/pull/13) | 클립보드 opt-in, 전원, Kimpanel, HCT, 미리보기; 지원 탐지 및 충돌 확인 |
| 독립 셸 | [refactor/standalone](https://github.com/choru06/Marshmallow/tree/refactor/standalone), [#14](https://github.com/choru06/Marshmallow/pull/14) | Rust 데몬/5종 어댑터; #14는 standalone 대상이며 독립 로그인 세션 완료 아님 |
| Mallow AI | [#15](https://github.com/choru06/Marshmallow/pull/15) | mock/선택 API·CU0 fixture; 실제 native/AT-SPI/portal 조작 미완료 |
| MallowKit | [#16](https://github.com/choru06/Marshmallow/pull/16) | 16종 앱 기획, 계산기·메모 참조 host 및 승인형 intent; 실제 #15 연동 미완료 |

상세 기획은 각 PR의 ROADMAP, MOTION-ROADMAP, STANDALONE, COMPOSITOR-EVALUATION, AI-PROTOCOL, AI-COMPUTER-USE, NATIVE-APPS, NATIVE-APP-AI 문서에서 유지한다. 이 문서는 그 위의 기술 선택·의존성·연구 게이트를 정의한다.

## 3. 기술 흡수 카탈로그

우선순위: P0 출시 차단 / P1 다음 핵심 / P2 확장 / P3 장기 연구. 표의 기술은 연구 후보이며 도입/동작 보장이 아니다. A=공개 소스/공식 API 우선, B=공개 문서·동작 비교 및 독립 설계, C=현 아키텍처에 직접 이식하지 않고 개념만 연구. 상용 OS 내부 구현에 대한 추정과 검증된 공개 기능을 구분한다.

### 3.1 상용 데스크톱·모바일

| 대상 | 기술 후보 | 마시멜로 적용 | 우선/방식 |
| --- | --- | --- | --- |
| macOS | Core Animation, Spotlight, Quick Look, Mission Control, Time Machine, Continuity | 모션, 통합 검색, 미리보기, 복구, 기기 연결 | P1/B |
| iOS | 스프링 속도 연속성, Live Activities, App Intents, Shortcuts, 햅틱 | Kinetic, 아일랜드, Mallow AI | P1/B |
| iPadOS | Stage Manager, 멀티터치, 스타일러스, 외부 화면 | 작업 공간 및 터치 모드 | P1/B |
| Windows | Snap Groups, UI Automation, DirectComposition, HDR, 앱 호환 | 창 배치, 의미 조작, 색 관리, RDP | P1/B |
| PowerToys | FancyZones, Workspaces, Peek, Awake, Command Palette | 배치·복원·미리보기·검색 | P1/A |
| Android AOSP | WM Shell, SurfaceFlinger, Predictive Back, Binder, A/B 업데이트, 앱 권한 | 전환 계약, 입력, IPC 설계, 배포 연구 | P1/A |
| Samsung One UI | Good Lock, DeX, Edge Panel, MultiStar | 개인화 모듈, 큰 화면 및 한 손 조작 | P1/B |
| HyperOS | 배경 연속 전환, 잠금화면, 연결 | 배경/잠금 효과, 기기 연동 | P2/B |
| ColorOS | 앱 전환 체감, 플로팅 창 | 다중 전환 및 창 모드 연구 | P2/B |
| OriginOS | 위젯·홈 인터랙션 | 위젯 편집 | P2/B |
| Nothing OS | 일관된 아이콘·위젯 언어 | 브랜드 접근성 | P2/B |
| visionOS | 시각 깊이, 반투명 레이어 | 재질 및 합성 연구, VR 자체 구현 아님 | P2/B |
| HarmonyOS/OpenHarmony | 분산 서비스, 서비스 카드 | 기기 연동/분산 intent; 공개 부분 별도 확인 | P3/A/B |
| ChromeOS | Verified Boot, 복구, 앱 격리 | 향후 배포 이미지 | P3/A/B |
| Sailfish OS | 제스처, Ambience | 탐색·테마 | P2/B |
| webOS / BlackBerry 10 / Windows Phone | 카드·Peek·라이브 타일 | 앱 전환, 정보 표시 | P2/B |
| Palm OS | 단순한 조작 경로 | 초보자 UX | P2/B |

### 3.2 Linux 데스크톱·그래픽 스택

| 대상 | 기술 후보 | 마시멜로 적용 |
| --- | --- | --- |
| Plasma/KWin | KRunner, Baloo, KIO, KDE Connect, 창 효과, 출력·색 관리 | 검증된 기본 경로 및 서비스 |
| GNOME/Mutter/Clutter | 프레임 클럭, 개요, 확장, 장면 그래프 | 모션·작업 공간 |
| COSMIC/libcosmic/cosmic-comp | Rust 컴포지터, 작업 공간별 타일링, 앱/애플릿 | MallowKit, workspace |
| Hyprland | 이벤트 IPC, 동적 타일링, 창별 모션 | 기존 adapter 실험 |
| Niri | 스크롤형 타일링 | workspace 정책 |
| Wayfire | 플러그인, 3D 효과 | 기존 adapter 및 효과 실험 |
| Labwc | 경량 전통 창 관리 | 기존 adapter 및 저사양 |
| Sway / River | 설정·창 정책 분리 | 구성 모델 |
| Smithay / wlroots | Wayland 구현 기반 | 자체 컴포지터 필요 시만 검토 |
| elementary / libadwaita | 일관된 기본 앱·adaptive pane | MallowKit |
| Cinnamon / Budgie | 애플릿, 사이드바, 알림 | 위젯 SDK |
| Deepin | 통합 설정과 기본 앱 | 제어 센터 |
| XFCE / LXQt | 경량 모듈화 | 저전력 품질 |
| Enlightenment / PaperWM | 효과·연속 스크롤 | 시각 및 배치 연구 |
| Gamescope / SteamOS | 합성·프레임 페이싱, Proton | 게임·전력 프로파일 |
| Qt Quick / RHI / QSB / Skia | 렌더 루프, 셰이더, 2D 캐시 | 재질/모션; 기존 Qt 우선 |
| Linux / Mesa | PSI, cgroups v2, DRM/KMS, 색 관리, 드라이버 | 응답성·하드웨어 지원 |

### 3.3 시스템 신뢰성·보안·과거 OS

| 대상 | 흡수 기술 (대부분 설계 참고) | 적용 |
| --- | --- | --- |
| FreeBSD / OpenBSD | Capsicum, Jails, pledge, unveil, W^X | 최소 권한/격리, Linux 대응 기술 선택 |
| NetBSD / DragonFly BSD | 이식성, HAMMER2 | 추상화/스토리지 장기 연구 |
| Solaris / illumos | ZFS, DTrace, FMA, Zones | 데이터·장애 진단 |
| MINIX 3 / QNX | 실패 서비스 재시작, 장애 격리, 예측 가능한 응답 | 서비스 supervisor |
| seL4 / Fuchsia / Genode | capability·권한 라우팅 및 컴포넌트 격리 | AI broker·플러그인 |
| Redox OS | Rust와 메모리 안전 | 독립 데몬 |
| Plan 9 / Inferno | 네임스페이스, 9P 및 분산 자원 | 프로젝트/AI 영역 및 연동 연구 |
| Barrelfish | 이기종 멀티코어 구조 | 장기 연구, 커널 교체 금지 |
| OpenVMS / z/OS / AIX / HP-UX | 가용성, 목표 기반 자원 관리 | 복구/작업 프로파일 |
| NixOS / Guix | 선언형·재현 가능한 빌드 및 환경 | 작업 공간·빌드 |
| Fedora Kinoite/Silverblue / openSUSE MicroOS | 원자적 시스템 업데이트·스냅샷 | 배포 이미지 후보 |
| Qubes OS / Tails | 작업 격리·일회 세션 | AI 전용 환경, 위협 모델 |
| OpenWrt / Zephyr / FreeRTOS | 경량 서비스, 이벤트, 센서 | 주변 기기/임베디드 장기 연구 |
| BeOS / Haiku | 멀티미디어, BFS 속성·쿼리 | 파일/프로젝트 탐색 |
| AmigaOS / RISC OS | Datatypes, 드래그 앤 드롭 | 미리보기/파일 조작 |
| NeXTSTEP / OS/2 / Oberon / Smalltalk | 객체지향 UI, 데스크톱, 검사 가능한 객체 | MallowKit 및 개발 도구 |
| IRIX | 그래픽 워크스테이션 지향 | 제작자 UX |

## 4. 목표 아키텍처 (신규 이름은 가칭)

    Marshmallow Shell + MallowKit native apps
      ├─ Motion / Material / Workspace / Search / Connect
      ├─ Candy Store (declarative recipes, widgets, extensions)
      └─ Mallow AI host (provider, planner, native/semantic/visual adapter)
          → Capability Broker (lease, scope, approval, audit, revoke)
          → typed app/service API / versioned IPC
      → Rust system services + 기존 검증된 Python adapters
      → compositor adapter (주력 1 + Plasma fallback)
      → Qt Quick/RHI + Wayland + system D-Bus/portals
      → Linux kernel + Mesa/drivers

UI가 권한을 부여하거나 서비스 상태를 추측하지 않는다. 실제 장치 권한 및 상태는 서비스/컴포지터가 소유한다. MallowKit은 Quickshell 전용 타입을 직접 요구하지 않고 공통 토큰을 사용한다. AI가 사용하는 API는 UI와 같은 model/action을 호출하며 별도 승인 API는 provider에 노출하지 않는다. IPC마다 버전, capability, generation/session, request ID, deadline, 결과, 오류, 재조회 규칙을 명시한다. 전역 singleton은 여러 출력/앱 간 공유 상태와 UI별 presentation을 분리한다.

| 영역/ID | 구체적 산출물 | 다음 작업 및 합격 조건 |
| --- | --- | --- |
| INT-01 | 설정·런타임 공통 계약 | #10–#13 공통 변경 정리; 기존 JSON/개인 데이터 보존, 실패/종료/재시작·중복 신호 0 |
| MOT-01 | Motion Engine | #11의 기존 수학 모델/스튜디오 유지; 동일 역할에서 재접촉·역전·reduced motion 및 상태 완료 1회; 실제 창 효과는 adapter |
| MAT-01 | Material Engine | #11/#12 통합; capability·QSB·physical pixel budget·캐시·software fallback, 기본 읽기 대비 보존 |
| KIT-01 | MallowKit | #16의 토큰/앱 모델/IME/접근성 계약을 공통화; Plasma 및 standalone 동일 앱 |
| WIN-01 | Workspace Engine | 창/출력/작업공간 capability; 배치 preview, 창 사라짐/출력 변경/부분 실패, 원위치 복원 가능 범위 명시 |
| SRCH-01 | Mallow Search | KRunner/Baloo 등 제공자 우선; 앱/설정/파일/앱 엔티티 권한 구분, 검색만으로 쓰기 없음 |
| CON-01 | Mallow Connect | KDE Connect 및 #9 FreeRDP; 선택적 장치 연동, 비밀 저장, 접속 종료/실패 복구 |
| EXT-01 | Candy Store | 테마/모션/아이콘/위젯/배경/레이아웃/제스처/소리/마스코트/AI skill; 선언형부터, 코드 확장은 격리 |
| REC-01 | Recovery Engine | #8/#10 저장 보호 및 systemd user supervision; 마지막 정상 설정·안전 모드·진단 redaction |
| AI-01 | Mallow AI/Agent Desktop | #15/#16 연결; 인증된 broker·Native Intent→AT-SPI→승인 visual 경로; lease revoke·stale·replay·unknown outcome |
| RES-01 | 작업 리소스 프로파일 | cgroup v2/PSI 관측 → opt-in 정책; 측정 후 CPU/IO 정책, GPU/전력은 별도 실제 지원 확인 |

## 5. 네이티브 앱 및 제작 환경

16종 계획은 #16을 권위 있는 앱 백로그로 삼는다. 다음은 기능 연구 후보이며 앱을 다시 만들자는 뜻이 아니다.

| 앱 | 참고 대상 | 추가 가치 |
| --- | --- | --- |
| 계산기 | Windows Calculator / Numi | 계산 기록·단위 및 안전한 intent |
| 메모 | Apple Notes / Obsidian | 태그·문서 링크·충돌/버전 복구 |
| 시계·날씨 | iOS Clock / Apple Weather | 공용 timer/weather model, 아일랜드 |
| 파일 | Finder / Dolphin / Haiku | 태그, Quick Look, 동적 컬렉션, 파일 작업 상태 |
| 사진·영상 | Photos / Gwenview / VLC / mpv | 비파괴 편집, HDR 정보, 자막 |
| 텍스트·문서 | Kate / Zed / Preview / Okular | 큰 파일, 인코딩, PDF 검색/주석 |
| 화면 캡처 | Spectacle / ShareX / CleanShot X | 녹화·OCR·마스킹, portal 권한 |
| 달력·음악 | Calendar / Fantastical / MPRIS 플레이어 | 시간대·반복·큐 및 메타데이터 |
| 터미널 | Kitty / Windows Terminal / Warp | PTY·세션·명령 블록, 실행 승인 |
| 설정·스토어 | macOS Settings / One UI / Discover | 검색·적용 범위·변경 미리보기·권한 |
| 원격 연결 | FreeRDP / Moonlight | #9 기반 HiDPI, 안정적인 입력 및 연결 종료 |

선택적 Creator Workspace는 Blender 등 공식 API를 먼저 연동한다. 3D 미리보기(GLB/glTF/OBJ/STL)는 격리된 읽기 전용 parser 및 크기 제한, 외부 참조/네트워크 차단, 취소/오류 fallback이 전제다. 텍스처 크기·알파·색 공간 확인, 프로젝트별 앱/플러그인/경로/창 배치 복원, 렌더 진행 아일랜드, 스타일러스, ICC/HDR/OCIO 정보 표시, 작업 환경 재현을 목표로 한다. Blender 자체를 복제하거나 GPU 정책을 강제로 변경하지 않는다.

## 6. 단계별 실행 순서

순서는 기존 v0.1–v1.0 백로그와 병행 검토할 상위 의존성이다. 일정/버전 약속은 아니다.

| 단계 | 범위 | 완료 게이트 |
| --- | --- | --- |
| 0 안정화 (P0) | #10 기반 공통 회귀, #11/#12/#13 겹치는 상태/설치/효과 계약, #9 재기반, #14는 standalone | 동일 통합 commit 전체 CI, 실제 Wayland smoke, 24시간 RSS/CPU/타이머, 물리 터치/IME/회전, 사용자 데이터 보존 |
| 1 공통 엔진 (P1) | Motion/Material/KIT 공통 token, 서비스 및 capability 인터페이스 | 실제 GPU/소프트웨어 fallback A/B, 입력 영역·접근성·스키마 이전·실패 복구 |
| 2 독립 데스크톱 (P1) | 5종 컴포지터 평가, 주력 선정, 기존 Plasma 유지, 독립 세션 패키징 | 기존 COMPOSITOR-EVALUATION 필수 조건/가중치 충족; portal·잠금·로그아웃·입력기·XWayland·Blender |
| 3 앱/생태계 (P1/2) | 16종 앱 단계별 출시, workspace/search, 선언형 공유 | 공통 SDK, 앱 데이터 마이그레이션, 안전한 파일 작업, 테마 package 검증 |
| 4 AI (P1/2) | #15/#16 인증 transport → 의미 UI → portal → 격리 → 외부 MCP | 승인 UI 분리, 범위 밖 관찰/행동 거부, timeout 재조회, lock/revoke, fixture와 실제 측정 구분 |
| 5 OS 배포 (P3) | 검증된 배포판 기반 설치 이미지, 시스템 업데이트 및 롤백 | 새/기존 설치, 서명, 부팅 복구, 업데이트 중 강제 종료, 사용자 파일 백업 및 마이그레이션 |
| 6 독자 컴포지터 (P3) | 기존 backend 한계가 입증된 경우만 RFC | 구체적 미해결 요구/비용·보안·유지보수 비교 및 실험 증거 |

통합은 공통 원인 테스트를 먼저 확보하고 각 기능별 merge queue로 진행한다. #10–#13은 서로 테스트 대역까지 겹치므로 단순 순차 merge가 아니라 통합 후보에서 실제 계약을 다시 검증한다. #15/#16은 파일 겹침이 없어도 의미상 transport·테마·권한에 의존한다. 기존 draft/열린 PR의 유지보수 주체와 협의 없이 닫거나 병합하지 않는다.

## 7. 기술 수용·라이선스·연구 원칙

- 공개 원본 및 API를 우선한다. 소스/문서 확인과 폐쇄형 바이너리 역공학을 혼동하지 않는다. REA는 역공학 도구 보조 수단이며 자동 원본 복원이나 적법성 보증이 아니다. 이번에는 바이너리 역공학을 하지 않았다.
- 신규 코드를 작성하기 전 참고 파일의 upstream URL, 고정 revision, 파일별 SPDX/license, 도입 방식(의존성/프로세스 IPC/독립 재구현/복사), 고지·소스 제공 의무를 기록한다. MIT LICENSE의 범위를 임의로 확장하지 않는다. GPL/LGPL/Apache 등의 조합은 실제 배포 방식과 라이선스에 맞춰 개별 검토한다. 필요시 별도 컴포넌트 및 법률 검토.
- 상용 기술은 공개 문서, 관찰 가능한 동작, 허용된 분석에서 요구사항을 만들고 원본 복제 없이 독립 구현한다. 라이선스, 계약, 접근 통제·법률을 확인하고 원본 자산·키·코드를 가져오지 않는다.
- 문헌 분석 결과, 코드 분석 결과, 모델 계산, CI, 가상 세션, 물리 장치 측정은 서로 다른 증거다. 문서 연구만 통과한 항목은 구현 완료로 표시하지 않는다.
- 외부 데이터는 신뢰하지 않는다. 테마 패키지 JSON schema 및 크기/파일 타입/경로 제한, ZIP path traversal/압축 폭탄 방지, 실행 코드 별도 권한 및 서명, 안전 모드. AI가 읽은 페이지/파일/접근성 텍스트를 승인 명령으로 사용하지 않는다.
- 보안, 접근성, 복구, 실제 하드웨어 검증을 통과하지 못한 기능은 opt-in 또는 보류. 브랜치별 세부 계획을 확장할 때 이 문서의 ID를 참조하고 측정 자료를 연결한다.

## 8. 승인 후 첫 실행 항목

1. INT-01: 통합 후보와 겹치는 파일별 담당/계약 표 작성, main CI 기준선 및 현재 head 고정.
2. MOT-01/MAT-01: #11/#12와 모션 완료/그림자 캐시/물리 픽셀 budget의 단일 소유권 결정, 재현 가능한 A/B 시나리오.
3. WIN-01: 기존 독립 셸의 5종 평가 문서를 실행하고 지원 capability 표를 실제 장치에서 채움.
4. AI-01/KIT-01: #15/#16 계산기 preview만 통과하는 인증 broker 실험; 기존 UI-only 승인 계약 유지.
5. SRCH-01/EXT-01/REC-01: 읽기 전용 검색, 선언형 테마 패키지, 안전 모드의 작은 RFC부터 시작.

상세 근거, PR 파일 교차 분석, 측정 모델 및 실험 방법: [기술 연구 리포트](archive/OS-TECHNOLOGY-RESEARCH-20261204.ko.md).
