# Marshmallow 개발 인수인계

2026년 12월 6일 확인했습니다. 시작 시점의 원격 `main`은 `82a3c1fc`였고, 복구 PR 여섯 건을 함께 적용한 검증 기준은 `144e32fd`입니다. 개발 기준은 Linux/Wayland의 독립 Quickshell 세션과 Rust 데몬입니다. 기존 Plasma 경로의 상단바 32px 예약 및 독 호출 회귀 기록은 [상단바·창 상태 검증](docs/상단바-창-상태.md)에 있습니다.

## 검토 범위

- Claude 상위 JSONL 37개와 하위 에이전트 JSONL 144개에서 요청, 구현 보고, 편집 경로, 브랜치 및 PR 참조를 대조했습니다. 직접 확인하지 않은 과거 설치·실기 결과는 이번 검증 집계에서 제외했습니다.
- 최초 Git 등록 작업 트리 165개를 읽기 전용 상태 조회했습니다. 이 중 프로젝트 내부 Claude 트리 33개와 Claude 임시 트리 36개가 인수 대상입니다. 69개 트리의 HEAD, 인덱스, 작업 파일 상태를 확인했고, 추적 또는 비무시 파일에 미커밋 내용이 있는 Claude 트리는 1개였습니다.
- 최초 GitHub PR 259건(병합 249·닫힘 6·열림 4), 원격 브랜치 262개 및 로컬 브랜치 120개를 대조했습니다. 조상 관계와 패치 동등성 검사 후, 스쿼시나 충돌 해결로 동등성이 깨진 후보는 최신 소스·회귀 검사·PR의 실제 변경을 확인했습니다. 검토 중 도착한 PR과 main 변경은 아래에 따로 반영했습니다.
- 기존 작업 트리, 로컬 main, 설치본 및 stash는 그대로 두었습니다. 이 기록에는 대화 원문, 개인 파일 경로 또는 비밀 값을 싣지 않습니다.

## 복구 결과

| PR | 사용자 동작 | 로컬에서 이어받은 작업 |
| --- | --- | --- |
| [#264](https://github.com/choru06/Marshmallow/pull/264) | 도구 드롭다운의 한국어 옵션에 접근성 이름 제공. `bd0edfb2`로 병합됨 | #217의 테스트는 병합됐고 당시 보고한 옵션 이름 결함이 남아 있었음 |
| [#268](https://github.com/choru06/Marshmallow/pull/268) | 셸 조절 막대·분할 선택·시트 손잡이·도구의 상태 피드백 | `motion/controls`, `motion/templates`의 손잡이, `motion/tools`의 도구 컨트롤. #264의 접근성 수정 위에서 확인 |
| [#269](https://github.com/choru06/Marshmallow/pull/269) | 재생 위치와 앨범 표지 전환. 드래그를 시작하면 즉시 포인터에 맞춤 | `motion/media`. #211의 키·낭독, #261의 재생기 조작 대상 보호 보존 |
| [#270](https://github.com/choru06/Marshmallow/pull/270) | 마스코트 호흡·눈 깜빡임, 습관 진행률, 날씨·빠른 앱 기호와 할 일 완료 표시 | `motion/ambient`, `motion/widgets`, `motion/settings`의 빠른 앱. #248·#252의 안정된 행과 정렬 상태 사용 |
| [#271](https://github.com/choru06/Marshmallow/pull/271) | 테마·메모·추천 팔레트의 시각 상태, 사진 배경 교차 전환, 창 전환기 테두리 | `motion/settings`, `motion/tools`의 색 견본, `motion/switcher`. #135의 사진 적용과 #260의 전환기 작업 공간·출력 문맥 보존 |
| [#272](https://github.com/choru06/Marshmallow/pull/272) | 네이티브 스위치 손잡이와 입력창 초점 테두리 | `motion/kit`. #51의 MallowKit 테마·모션 계약 사용 |
| [#273](https://github.com/choru06/Marshmallow/pull/273) | 관리자 인증 안내 진입과 두 창 배치 선택 배지 | `motion/lock`, `motion/panels`. 인증 입력란·버튼의 좌표와 안내의 읽기 역할 유지 |

모션 원본은 `feat/motion-delight-1206`의 `d3187984`입니다. 12개 영역 브랜치에 일반 커밋 41개(토스트 이동 및 그 되돌림 포함)가 있었고 통합 브랜치에서 34개 QML 파일에 순변경이 남았습니다. 복구 PR은 기능별로 독립 검토할 수 있습니다.

## 기존 PR과 대체 구현

| 영역 | 확인한 상태 |
| --- | --- |
| 초기 테마·제스처·빠른 도구 | 닫힌 #2·#3·#4·#6의 실제 기능은 `29cf872d`, `c58214c4`, `edce7157`, `d70f9ddc`, `d141b8f5`를 통해 들어왔습니다. 테마 공방, 위젯 설정, 독·시트 제스처, 모션 레시피, 캡처·복구 도구가 현재 소스 및 검사에 있습니다. |
| Claude 사용성 감사와 작업 묶음 | 첫 실행 안내와 복구, 검색 우선순위, 입력·초점, 짧은 제어 센터, 서체·테마 및 독립 배경/창 전환을 실제 소스와 비교했습니다. 예를 들어 `start_here.py`의 복구 작업, `Tips.qml`의 명시적 완료, `AppLauncher.qml`의 비동기 실패 대상 보호(#43·#173), `LauncherLogic.js`의 설정 검색(#166), `focus_scroll`의 즉시 드래그·길게 누르기 검사가 반영돼 있습니다. 화면 조립 템플릿은 [템플릿 안내](docs/design/TEMPLATES.ko.md)에 있습니다. |
| 병합 대기였던 기능 묶음 | 마지막 Claude 기록의 #204·#206~#217 가운데 기록에 열거된 13건은 병합됐습니다. 더치페이·할인, 무작위 뽑기, 날씨, 세계 시계, 무선 연결·브리지, 미디어 탐색, 단축키·빠른 앱, 문서, 조절과 공통 접근성 및 QML 검사에서 구현을 확인했습니다. #217에서 별도로 발견된 결함은 #264에 있습니다. |
| 이전 통합 체크아웃 | `integrate/batch-1206`, `integrate/new-fixes-1206`와 임시 충돌 해결 및 리베이스 스냅샷을 대조했습니다. 앱별 믹서는 #137 및 #243·#244의 `AudioDeviceState.qml`·`AudioDevicePanel.qml`을 사용합니다. 자동 시작은 #112·#173의 `Controls.qml`·공유 런처, 배경 읽기 검증은 #135, 동일 세션 배치 복원은 #142, 날씨 위치 변경은 #163·#167에 있습니다. |
| 날씨 미커밋 변경 | Claude 트리에 남은 두 파일은 `WallpaperMedia.js`·`WeatherLogic.js`의 생성 사본입니다. 원본의 surrogate 방어는 #189·#195, 배포 사본은 #207 이후 main에 들어왔고 최신 생성 파일 재현 검사를 통과했습니다. 닫힌 [#235](https://github.com/choru06/Marshmallow/pull/235)도 같은 사본에 관한 PR입니다. |
| 최근 앱 기록과 RDP | 닫힌 [#230](https://github.com/choru06/Marshmallow/pull/230)은 같은 기능의 [#228](https://github.com/choru06/Marshmallow/pull/228)로 대체됐습니다. 로컬 RDP stash는 #9 이전 스냅샷입니다. 현재 RDP는 #9 및 취소·계정별 자격 증명·삭제·조회 회복 후속 PR을 사용합니다. |
| 알림, 토스트와 트레이 모션 | 알림 빈 상태는 `Notifications.qml`의 공통 `emptyPose`, 트레이의 진입·퇴장은 #123의 `DisclosureSection`을 사용합니다. 원본의 토스트 재배치는 같은 브랜치에서 되돌렸습니다. 앱 실험실·트레이 목록과 캡처 카드 전체에 변환을 걸면 조작 자식의 좌표도 이동합니다. IME 팝업도 같은 이유로 기존 입력 마스크와 후보 위치를 사용합니다. |
| 잠금과 네이티브 탭 | #123은 잠금 입력란을 고정한 채 오류 문구를 표시합니다. 인증 폼 흔들기는 이 계약과 충돌합니다. 네이티브 탭의 글자와 바탕색 동시 보간은 반대 방향의 테마 역할 전환에서 중간 대비를 떨어뜨릴 수 있어 기존 선택 표시를 사용합니다. |

## 검토 중 갱신된 PR

| PR | 의존성과 상태 |
| --- | --- |
| [#254](https://github.com/choru06/Marshmallow/pull/254) | 앱별 일반 알림 팝업 정책. #218 읽음 상태 및 #253 읽지 않음 필터와 함께 `e8ba98af`로 병합됐습니다. |
| [#256](https://github.com/choru06/Marshmallow/pull/256) | #251 좌우 반분 스냅 위의 사분면·드래그 스냅·미리보기. 전용 컴포지터 소유이며 `43e240f5`로 병합됐습니다. |
| [#258](https://github.com/choru06/Marshmallow/pull/258) | #160 작업 관리자와 #247 Intel 지표 이후 독립 설치 번들 통합. `16499a4c`로 병합됐고 런타임 검증 #263 및 새로 고침 선택 보존 #266도 병합됐습니다. |
| [#259](https://github.com/choru06/Marshmallow/pull/259) | RDP 상태·프로필 관리가 공유 `BridgeProcess`의 시작·종료·응답 수명주기를 사용합니다. `50bd2b5e`로 병합됐습니다. |
| [#274](https://github.com/choru06/Marshmallow/pull/274) | 검토 중 도착한 캡처 기록 개별 제외 및 조작 대상 보호 PR입니다. #232·#257의 기록 선택과 실패 요청 회복 이후 변경이며, 기존 검토 흐름에 남겼습니다. |
| [#275](https://github.com/choru06/Marshmallow/pull/275) | #266의 작업 관리자 선택 보존 이후 키보드 탐색과 정렬 전환을 다룹니다. 기존 검토 흐름에 남겼습니다. |
| [#276](https://github.com/choru06/Marshmallow/pull/276) | #155의 저장된 즐겨찾기와 #267의 등록 동작에 이어 앱 보관함에서 즐겨찾는 폴더를 검색하고 엽니다. 기존 검토 흐름에 남겼습니다. |
| [#277](https://github.com/choru06/Marshmallow/pull/277) | #265의 번호 작업 공간 이후 상단바 표시·전환을 연결합니다. 전용 컴포지터의 작업 공간 프로토콜, 데몬 어댑터, 셸 변경을 함께 검토해야 하므로 기존 검토 흐름에 남겼습니다. |

## 전용 컴포지터의 인수 경계

Claude의 `feat/compositor-stage0` 체크포인트는 `1c8c375c`의 Smithay 기반 중첩·headless 구현으로 이어졌습니다. 창 순환 [#238](https://github.com/choru06/Marshmallow/pull/238), 바탕 화면 보기 [#245](https://github.com/choru06/Marshmallow/pull/245), 좌우·모서리 스냅 #251·#256, 번호 작업 공간 [#265](https://github.com/choru06/Marshmallow/pull/265)이 main에 있습니다. 별도 Codex 작업의 `codex/compositor-layer-seat`와 작업 파일은 계속 그 채팅이 담당합니다. TTY·DRM·좌석, 설치 및 실기 범위는 [컴포지터 문서](docs/COMPOSITOR.ko.md)의 단계 구분을 따릅니다. 복구 PR에는 `compositor/` 변경이 없습니다.

[독립 데스크톱 필수 기능 확장 기획](docs/MODERN-OS-FOUNDATION.ko.md), [모션 로드맵](docs/MOTION-ROADMAP.ko.md)에 남은 설계는 기능별 구현 상태를 문서에서 확인할 수 있습니다. 시스템 패키지·업데이트·계정, 범용 파일 검색과 ScreenCast, 실제 터치·GPU 프레임 측정에는 제품 및 장비 검증 범위가 남아 있습니다.

## 이후 main 병합 이력 (#274–#297, ~ `df8ca143`)

위 `144e32fd` 검토 이후 원격 `main`에는 `#274`~`#297`까지의 후속 작업이 추가로 병합되었습니다.

- **전용 컴포지터 전환 목표**: 저장소 내 [`compositor/`](compositor/) (`marshmallow-compositor`, Smithay 0.7 · GPL-3.0-or-later)는 현재 0단계로 개발 중이며, 차기적으로 마시멜로의 주력 전용 컴포지터로 사용할 예정입니다. 독립 셸과는 `ext-foreign-toplevel-list-v1`·`ext-workspace-v1`·`marshmallow-window-workspace-v1`(`companion-shell/standalone/`의 `ext-toplevel` 경로)으로 연결됩니다([컴포지터 문서](docs/COMPOSITOR.ko.md)).
- **주요 반영 PR 요약 (`#274`–`#297`)**: 타이머 `-1분` 단축([`#297`](https://github.com/choru06/Marshmallow/pull/297)), 단위 결과 역변환([`#295`](https://github.com/choru06/Marshmallow/pull/295)), 작업 관리자 `pid:` 정확 검색 및 이름·PID 정렬([`#294`](https://github.com/choru06/Marshmallow/pull/294)), 투명 로컬 배경 뒤 테마 보존([`#293`](https://github.com/choru06/Marshmallow/pull/293)), 최근 파일 이미지·텍스트 빠른 미리보기 및 초성 검색([`#291`](https://github.com/choru06/Marshmallow/pull/291)·[`#285`](https://github.com/choru06/Marshmallow/pull/285)), 세계 시계 지정 날짜·시각 변환([`#290`](https://github.com/choru06/Marshmallow/pull/290)), 단축키 검색([`#289`](https://github.com/choru06/Marshmallow/pull/289)), 새 알림 개별·검색 결과 읽음 처리([`#288`](https://github.com/choru06/Marshmallow/pull/288)·[`#284`](https://github.com/choru06/Marshmallow/pull/284)), 그래픽 복구 창(`--recovery-ui`, [`#287`](https://github.com/choru06/Marshmallow/pull/287)), 메모 리터럴 찾기·바꾸기([`#286`](https://github.com/choru06/Marshmallow/pull/286)), 9개 작업 공간 셸 연동([`#277`](https://github.com/choru06/Marshmallow/pull/277)), 즐겨찾는 폴더 런처 검색([`#276`](https://github.com/choru06/Marshmallow/pull/276)), 작업 관리자 키보드 탐색·정렬 유지([`#275`](https://github.com/choru06/Marshmallow/pull/275)), 캡처 기록 선택 제외([`#274`](https://github.com/choru06/Marshmallow/pull/274)), 앱별 재생 스트림 구분([`#283`](https://github.com/choru06/Marshmallow/pull/283)), 클립보드 간결 보기([`#281`](https://github.com/choru06/Marshmallow/pull/281)).

## 검증 환경

- Qt 6.12.1 offscreen 및 Quickshell 대역으로 기존 main, 접근성 수정, 복구 PR 여섯 건의 합본에서 각각 전체 QML 79개 스위트를 통과했습니다. 합본에서 JavaScript 490개, 네이티브 Python/PySide6 198개, 설치·생성 23개, 첫 실행 29개, 시스템 표면 12개, 보안 20개, 메모 입력 4개, 스킬·CI 등록 및 셸 실행 준비 검사를 통과했습니다. PySide6 엔진 종료 시 객체 정리 경고는 기준 main에서도 발생했습니다.
- Rust 독립 세션 데몬은 68개 통과, 기존 22개 무시입니다. 중첩 Hyprland 0.57.2에서 `standalone/start.sh --probe`가 출력 1개와 IPC capability를 반환했습니다. 가상 세션에서 데몬 연결을 확인한 검사이며, 물리 태블릿과 실제 Polkit 인증, 다중 물리 출력, GPU별 모션 프레임 시간은 미검증입니다.
- 실행 명령과 설치 절차는 [기여 안내](CONTRIBUTING.md), [독립 세션](docs/STANDALONE.ko.md), [세션 프로필](docs/SESSION-PROFILES.ko.md)을 기준으로 합니다.
