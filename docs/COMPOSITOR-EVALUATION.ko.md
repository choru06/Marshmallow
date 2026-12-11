# Marshmallow 컴포지터 후보 검증 및 최종 선택

> **2026-12-06 갱신**: 현재 독립 Wayland 셸은 아래 5개 외부 컴포지터(KWin, Wayfire, Hyprland, Niri, Labwc)에 더해 표준 `ext-toplevel` 어댑터를 지원합니다. **한편 마시멜로는 차기적으로 전용 Wayland 컴포지터 [`compositor/`](../compositor/) (`marshmallow-compositor`, Smithay 0.7 기반)를 자체 개발해 주력 컴포지터로 사용할 예정입니다([COMPOSITOR.ko.md](COMPOSITOR.ko.md)).** 따라서 아래 5종 후보 비교는 과도기 독립 세션의 호환성·실측 기준과 전용 컴포지터가 달성해야 할 기준선(baseline)으로 유지합니다. KDE Plasma 6 경로는 곧 제거할 예정입니다.

과도기 어댑터 경로에서는 KWin, Wayfire, Hyprland, Niri, Labwc(및 `ext-toplevel`)를 지원한다.
QML UX와 시스템 서비스는 공통 유지한다. 컴포지터 고유 동작은 adapter에만 구현한다.
개발 언어는 Rust/C++/Qt/스크립트 중 가장 안전하고 유지보수 가능한 것을 사용한다.

## 필수 통과 조건 (실제 동일 장비)

- 터치 화면 1손가락 스크롤, 스와이프/핀치, 제스처와 팝업 입력 충돌 없음.
- 태블릿 회전, 터치 좌표 동기화, 외부 화면 hotplug, 125%/150% 분수 배율.
- fcitx5 한글 조합, Qt/GTK/XWayland 앱, Blender 등 3D 앱의 입력/렌더링.
- 잠금 및 절전 복귀, 세션 종료, portal 화면 공유, 권한 정책.
- 앱 전환/닫기/최소화/창 분할, 도크/시트/패널의 layer 및 focus.
- 독립 알림/캡처, 접근성, 실패 시 데이터 손실 및 기존 세션 영향 없음.

## 실측과 가중치

기기/커널/드라이버/해상도/배율/주사율/앱/버전을 기록하고 세션별로 동일 작업을 3회 이상 반복한다.
기존 KDE Plasma 세션을 기준군으로 포함한다. 측정 결과는 미측정과 실패를 구분한다.

| 평가 항목 | 가중치 | 측정/검증 |
|---|---:|---|
| 터치/태블릿/제스처 | 25 | 수동 시나리오, 입력 누락, 회전/터치 매핑 |
| 안정성/앱 호환성 | 25 | 멀티모니터/IME/포털/절전/3D 앱 |
| 프레임 및 반응성 | 20 | 프레임 시간 p95/p99, 창 전환 지연 p95 |
| 메모리/배터리 | 15 | compositor+shell+daemon PSS, idle CPU, 동일 부하 전력 |
| 유지보수/패키징 | 10 | API 안정성, 필요한 플러그인, 설치 및 업데이트 |
| 시각 효과 확장 | 5 | 블러, 애니메이션, 플로팅/분할 |

필수 조건을 모두 통과한 후보만 각 항목 0~5점으로 평가한다.
가중 합계(점수/5*가중치)와 결함 목록을 검토하여 하나의 주력 compositor를 선택한다.
개발 중에는 KWin/Wayfire를 우선 검증하되 다른 후보를 제거하지 않는다.
최종 결정 이후 선택된 backend를 기본으로 전환하고 나머지 코드는 보존 여부를 결정한다.
아직 실측 결과는 없다.

## 현재 상태

| 후보 | 창 상태/제어 | 실제 기기 | 남은 핵심 |
|---|---|---|---|
| KWin | 실험 Wayland adapter | 미검증 | restricted global, 독립 세션, 잠금, portal |
| Wayfire | IPC adapter | 미검증 | plugin 버전, 타일링/제스처, portal |
| Hyprland | IPC adapter | 미검증 | 멀티모니터/태블릿, 잠금 |
| Niri | IPC adapter | 미검증 | 플로팅/분할 UX, 태블릿 |
| Labwc | foreign-toplevel adapter | 미검증 | seat 정책, 플로팅/분할, portal |

## 실제 기기 측정 도구

먼저 각 세션에서 standalone/start.sh --probe로 IPC 기능을 확인한다. 선택 후보의
compositor, Quickshell, Rust daemon, 기타 같은 조건의 필수 helper PID를 직접 지정한다.
예시는 실제 PID로 바꿔 사용한다. baseline Plasma에는 plasmashell 등 필요한 프로세스도 포함한다.

    python3 -B source/benchmark_compositors.py --label kwin-idle \\
        --pid compositor=1234 --pid shell=1235 --pid daemon=1236 --duration 60

표준 출력 JSON은 1회 실행의 관측치다. 3회 이상 따로 저장한다. CPU 사용률은 코어 한 개를
100%로 정의하며, 합계가 100%를 넘을 수 있다. PSS는 /proc/PID/smaps_rollup을 읽으며,
권한 부족 시 null을 표시하고 불완전한 합계는 계산하지 않는다. PID 재사용/프로세스 종료 시
비교 가능한 샘플로 간주하지 않는다. 동일 장비의 배터리/프레임 지연/하드웨어 기능은 별도 측정한다.

최소화/복원: KWin, Labwc는 native protocol, Wayfire는 wm-actions 플러그인 기반. Hyprland/Niri는 현재 미지원으로 평가한다(특수 작업공간 이동은 동일한 의미가 아니다).

잠금 테스트 후보: KWin 기존 ScreenSaver API / 기타 swaylock (ext-session-lock-v1). 반드시 인증 실패, 다중 출력, 절전 복귀 및 실제 잠금 여부를 검증한다. 미확인 또는 미지원 환경은 통과로 기록하지 않는다.

그림자 A/B 실험: 동일 compositor/화면/작업에서 MARSHMALLOW_GPU_SHADOWS=0과 =1로 셸을 각각 시작해 CPU/PSS, 프레임 시간과 시각적 차이를 비교한다. GPU 경로가 모든 장치에서 더 빠르다고 가정하지 않는다.

다섯 후보에 동일한 셸과 독립 설정 디렉터리를 준비하는 도구는 [SESSION-PROFILES.ko.md](SESSION-PROFILES.ko.md)를 참고한다. 프로필 생성 성공은 실제 로그인 성공이 아니다.

세션 진단 결과(JSON)를 실측 기록과 함께 저장한다. Portal 인터페이스 존재 여부는 ScreenCast 권한 승인·영상 스트림 성공과 별개이며, fcitx5 소유권도 실제 한글 조합 성공으로 계산하지 않는다.

## 실측 기록 집계

    python3 -B source/evaluate_compositors.py --template > evidence.json
    python3 -B source/evaluate_compositors.py --evaluate evidence.json

동일 장비/환경/작업/셸 revision을 context에 기록한다. baseline은 기존 Plasma를 포함한다. 각 후보의 버전, 6개 필수 조건과 결과 증빙, 6개 평가 점수(0~5) 및 근거를 입력한다. samples에는 서로 다른 측정 ID와 idleCpuPercent, pssKiB, frameP95Ms, frameP99Ms, switchP95Ms, powerWatts를 넣는다. 미측정값은 null이다. 각 지표가 3회 이상 수집됐을 때만 중앙값을 계산한다. 모든 필수 조건에 증빙이 있고 baseline과 후보가 반복 측정을 충족해야만 점수가 계산된다. 근거가 있는 필수 조건 실패만 후보 제외로 인정한다. selectionReady는 선택 자료가 모두 준비됐다는 뜻이며 자동으로 기본 컴포지터를 변경하지 않는다. 동점과 실사용 결함을 최종 검토한다.

5개 후보의 배율/회전은 `marshmallow-daemon --outputctl`의 읽기·미리보기·관리형 단일 출력 적용을 이용해 검증할 수 있다. 자동 회전/터치 좌표 동기화는 실제 별도 시나리오에서 확인한다.
