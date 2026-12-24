# 마시멜로 OS 기술 연구 리포트 — 전환·그래픽·Wayland·AI·복구

**초기 조사일 2026-12-04 (2026-12-06 기준 PR #9–#16은 `main`에 통합·확장됨) / 연구 결과 및 후속 실험 제안 / 런타임 변경 없음.**
상위 기획: [기술 흡수·독립 데스크톱 확장 전략](../OS-TECHNOLOGY-STRATEGY.ko.md) · [인수인계](HANDOFF-2026-12-06.ko.md).
이 리포트는 조사 당시(`4c5c224`) GitHub 변경 파일/소스와 공개 기술 문서를 대조하고 계산 모델을 실행한 역사적 연구 기록입니다. 이후 `compositor/` 0단계, 독립 세션, `apps/native`, `apps/compat`, `mallow_agent`가 `main`에 통합되었으며 최신 상태는 [README.md](../../README.md)와 [VERIFICATION.md](../../VERIFICATION.md)에서 확인합니다. 미실행 시험은 계획으로 분리한다. 폐쇄형 바이너리 역공학, 실제 기기 벤치마크, REA 실행, 전체 PR 코드 감사, GitHub Actions 로그 재검증은 당시 조사 범위 밖이다.

## 1. 저장소 증거: 통합 충돌 가능성

기준 main: [4c5c224](https://github.com/choru06/Marshmallow/tree/4c5c224cfbe725c6f09cb2514af867ab9d40baf3). 조사 시작 시 open PR 8개. GitHub REST pull files 목록(페이지당 100)을 읽어 PR의 실제 변경 경로 집합을 대조했다. #14는 main이 아닌 standalone을 base로 한다. 이전 대화 이후 #11 head가 진전되었으므로 아래 head를 사용한다.

| PR | head (고정) | 변경 파일 | 추가/삭제 줄 | base |
| --- | --- | ---: | ---: | --- |
| #9 | [5dd3a4c](https://github.com/choru06/Marshmallow/tree/5dd3a4c5cbf91cbdcf379696351bb8a5076d478f) | 16 | 2377/23 | main |
| #10 | [ade3939](https://github.com/choru06/Marshmallow/tree/ade39396e65230c13a41ef6048188577fefc62e4) | 59 | 1445/170 | main |
| #11 | [9fd1e32](https://github.com/choru06/Marshmallow/tree/9fd1e32d9a489e15fe28537873ba1c7f42dc8d49) | 63 | 8754/349 | main |
| #12 | [404f6a3](https://github.com/choru06/Marshmallow/tree/404f6a34acc8bcfc0997606c6b37c38510fed01c) | 25 | 617/129 | main |
| #13 | [781f5aa](https://github.com/choru06/Marshmallow/tree/781f5aa5af40b6cc28fdc5e6cfc12fd444a01052) | 46 | 3394/36 | main |
| #14 | [ed8e728](https://github.com/choru06/Marshmallow/tree/ed8e728536818cf02c49b894740e804988351273) | 13 | 398/17 | standalone |
| #15 | [993416b](https://github.com/choru06/Marshmallow/tree/993416b4642ca16c6ae827747732ae073a3196ce) | 19 | 2243/0 | main |
| #16 | [cc714d4](https://github.com/choru06/Marshmallow/tree/cc714d48fba7597ed64ef7d90277acd60367c8e6) | 30 | 2630/0 | main |

동일 경로 교집합 (대칭, 대각선 제외; 테스트·문서 포함):

| PR | #9 | #10 | #11 | #12 | #13 | #14 | #15 | #16 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| #9 | — | 10 | 9 | 3 | 10 | 0 | 0 | 0 |
| #10 | 10 | — | 17 | 12 | 14 | 0 | 0 | 0 |
| #11 | 9 | 17 | — | 6 | 13 | 0 | 0 | 0 |
| #12 | 3 | 12 | 6 | — | 5 | 0 | 0 | 0 |
| #13 | 10 | 14 | 13 | 5 | — | 0 | 0 | 0 |
| #14 | 0 | 0 | 0 | 0 | 0 | — | 0 | 0 |
| #15 | 0 | 0 | 0 | 0 | 0 | 0 | — | 0 |
| #16 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | — |

**발견 R-INT-01:** #10↔#11의 17개 중 Config.qml, AppearanceSettings.qml, DeviceState.qml, MaterialSurface.qml, SurfaceShadow.qml, ScreenShell.qml, Launcher.qml, bridge.py, doctor.py, start.sh가 겹친다. #10↔#12의 12개에는 DeviceState, AdjustRow, MaterialDecoration, SurfaceShadow, KWinWindowFeed/WindowStateLogic이 있다. #9↔#13의 10개에는 Controls, Launcher, ScreenShell, bridge, doctor, shell, start가 포함된다. #15↔#16은 0개라도 AI transport와 승인 계약이라는 의미상 의존성이 있다. 0은 Git 충돌/동작 충돌이 없다는 보장이 아니다. #14의 경로 교집합은 다른 base라 직접 통합 지표로 쓰지 않는다.

권고: #10의 안정화 계약(설정·장치·프로세스)과 #11의 상태 완료 계약, #12의 렌더/프로토콜 계약을 각각 정의하고 통합 후보를 만든다. 테스트 fixture 중복은 생산 코드 계약에 맞춰 수정하되 경고·검사를 삭제하지 않는다. #13은 같은 상태/설치 계약을 사용하게 하고 #9는 현재 base 및 원격 연결을 재검증한다. #14는 standalone 전용. 별도 작업 브랜치에서 cherry-pick/merge 시도 후 실제 diff를 비교하기 전에는 텍스트 충돌 수를 단정하지 않는다. #15/#16은 독립 검증 이후 native intent 계약만 연결한다.

재현 예: GitHub CLI가 인증된 환경에서 아래 스크립트는 새로운 PR head를 조회한다. 이 리포트의 수치는 위 고정 head 당시 스냅샷이며, 스크립트가 미래에 동일 숫자를 내야 하는 것은 아니다.

```python
import json, subprocess, itertools
repo = "choru06/Marshmallow"
paths = {}
for n in range(9, 17):
    rows = json.loads(subprocess.check_output([
        "gh", "api", "--paginate", "--slurp",
        f"repos/{repo}/pulls/{n}/files?per_page=100"
    ]))
    paths[n] = {f["filename"] for page in rows for f in page}
for a, b in itertools.combinations(paths, 2):
    print(a, b, len(paths[a] & paths[b]))
```

## 2. R-MOT-01: 물리 모션과 전환 상태 머신

### 확인한 공개 구현과 기존 소스

- Apple [SwiftUI Animation.spring](https://developer.apple.com/documentation/swiftui/animation/spring)은 동일 속성의 후속 스프링에 현재 속도를 전달하는 동작을 문서화한다. 폐쇄형 구현 내부 상수나 알고리즘을 조사한 것은 아니다.
- AOSP [Transitions.java @002dd68](https://android.googlesource.com/platform/frameworks/base.git/+/002dd68fa1d7c1a0b1b08d17b871bcabc5404518/libs/WindowManager/Shell/src/com/android/wm/shell/transition/Transitions.java)에서 전환 트랙별 active/ready/merged 관계, 서로 충돌하는 트랙의 동기화 경계, 완료 시 시작/종료 트랜잭션 결합과 각 token의 종료 콜백 처리를 확인했다. Java 코드나 Android SurfaceControl을 직접 이식하지 않는다.
- 마시멜로 [#11 motion.js](https://github.com/choru06/Marshmallow/blob/9fd1e32d9a489e15fe28537873ba1c7f42dc8d49/companion-shell/motion.js)에는 감쇠 곡선, 단조 Hermite 복귀, 후반 quintic taper, 속도·저항 모델이 이미 있다. [MOTION-ROADMAP](https://github.com/choru06/Marshmallow/blob/9fd1e32d9a489e15fe28537873ba1c7f42dc8d49/docs/MOTION-ROADMAP.ko.md)에는 거리/속도 연동 시간, 재접촉, 물리 매개변수, Predictive Back, 공유 요소, 렌더 진단 등 상세 진척/계획이 있다. 따라서 신규 spring 수학 엔진을 병렬로 만들 이유가 없다.

### 적용 제안: 기존 Kinetic 위에 논리 트랜잭션을 분리

아래는 **개념 계약**, 현재 생산 API가 아니다.

| 상태 | 의미 | 허용 변경 |
| --- | --- | --- |
| idle | 유효한 정착 상태 | 새 요청 |
| interactive | 포인터가 소유하는 presentation | 위치/속도만 업데이트, 임계값 표시 |
| settling | 취소 가능한 정착 | 동일 surface generation의 목표 재지정; 위치·속도 인계 |
| committing | 검증된 논리 상태 전환 | 동일 transaction ID 1회, 외부 부작용은 성공 확인 |
| cancelled/finished | terminal | 늦은 completion 무시, 리소스 해제 |

surface/출력마다 단일 소유자와 generation을 두고 독립 영역만 병렬화한다. 서로 다른 logical action(앱 열기, 닫기, 설정 저장)은 시각 전환을 합칠 수 있어도 부작용을 함부로 합치지 않는다. 사용자 재접촉으로 기존 프레젠테이션을 이어받아도 이전 completion은 현재 세대에 효력이 없다. 회전·잠금·화면 제거는 강제 cancel 경계다. reduced motion은 항상 동일 논리 결과와 포커스를 보장한다. 창 전환은 compositor adapter가 소유하며 QML surface의 스케일을 실제 앱 geometry로 착각하지 않는다.

### 수학 검토와 시험 계획

정규화 진행률 p를 duration T초, 거리 Δ 논리 픽셀로 재표현하면 초기 기울기 dp/du = v*T/Δ (u=t/T). 방향 전환 시 signed Δ를 유지해야 한다. Δ≈0에서는 나눗셈으로 과도한 값이 되므로 별도 bounded 정착 정책 또는 현재 상태 종료가 필요하다. 기존 #11은 이미 유한한 slope 제한/감쇠 및 정확한 끝점 모델을 제공한다. 후속 연구는 곡선 자체보다 **논리 완료와 렌더러 수명**에 집중한다.

- 테스트 A: open→close→re-grab→open에서 직전/직후 position 및 velocity, 최종 논리 상태와 완료 횟수 기록.
- 테스트 B: 두 출력에서 서로 다른 패널 전환; 하나 출력 제거 시 나머지 정상, UI 세대 재사용 금지.
- 테스트 C: visual transition이 합쳐져도 실제 앱 실행/저장/알림 dismiss는 각각 최대 한 번.
- 테스트 D: IME·키보드·reduced motion·절전 복귀에서 이전 애니메이션이 뒤늦게 논리 상태를 되돌리지 않음.

실제 장치 프레임 시간/입력 지연은 측정하지 않았다. Qt offscreen 곡선/좌표 검사는 Wayland frame presentation의 증거가 아니다.

## 3. R-MAT-01: 셰이더 물리 픽셀 비용 분석 (계산 실행 완료)

### 확인한 제약

[Qt ShaderEffect](https://doc.qt.io/qt-6/qml-qtquick-shadereffect.html) 문서: Qt 6은 사전 빌드한 .qsb 셰이더를 사용하며 software backend에서 효과를 그리지 못한다. [QSB](https://doc.qt.io/qt-6/qtshadertools-qsb.html), [Scene Graph](https://doc.qt.io/qt-6/qtquick-visualcanvas-scenegraph.html) 참조. [Wayland background effect](https://wayland.app/protocols/ext-background-effect-v1)는 compositor가 제공하는 capability 경계이며 앱 셰이더에 임의의 다른 앱 픽셀을 제공한다고 가정하지 않는다.

[#12 리포트](https://github.com/choru06/Marshmallow/blob/404f6a34acc8bcfc0997606c6b37c38510fed01c/docs/REPORT-FOLLOWUP.ko.md)는 blur bit, 비지원/끊김 fallback, Canvas 캐시 및 제한을 정의한다. #11 최신 [motion.js](https://github.com/choru06/Marshmallow/blob/9fd1e32d9a489e15fe28537873ba1c7f42dc8d49/companion-shell/motion.js)의 surfaceGpuBudget은 유효한 양수 입력에 대해 ratio=max(1,dpr)*max(1,scale), ceil(w*ratio)*ceil(h*ratio) <= 1,000,000을 적용한다. [SurfaceShadow.qml](https://github.com/choru06/Marshmallow/blob/9fd1e32d9a489e15fe28537873ba1c7f42dc8d49/companion-shell/SurfaceShadow.qml)은 GPU trail의 scale 인자 1.04와 환경 플래그/GraphicsInfo 조건, 기존 Canvas 그림자와 비입력 Loader를 사용한다. 즉, 물리 픽셀 고려와 저비용 fallback은 이미 구현 진행 중이다.

### 실행한 독립 산술 모델

동일 산식을 JavaScript로 계산했다. 아래는 직접 재현 가능한 Python 등가식이다. W,H는 해당 함수에 전달되는 표면의 논리 크기로 가정한다(실제 호출의 padding 포함 여부를 별도 계측). 표는 **budget의 판정 모델**이며 실제 GPU 실행/메모리/화질 측정값이 아니다.

```python
from math import ceil
for w, h in [(600,400),(1000,700),(1920,1080)]:
    for dpr in (1,1.25,1.5,2):
        p = lambda s: ceil(w*max(1,dpr)*max(1,s))*ceil(h*max(1,dpr)*max(1,s))
        print(w,h,dpr,p(1),p(1)<=1_000_000,p(1.04),p(1.04)<=1_000_000)
for hz in (60,90,120,144,240):
    print(hz,1000/hz)
```

| 논리 표면 | DPR | pixels @1.0 | 통과 | pixels @1.04 | 통과 |
| --- | ---: | ---: | --- | ---: | --- |
| 600×400 | 1 | 240,000 | Y | 259,584 | Y |
| 600×400 | 1.25 | 375,000 | Y | 405,600 | Y |
| 600×400 | 1.5 | 540,000 | Y | 584,064 | Y |
| 600×400 | 2 | 960,000 | Y | 1,038,336 | N |
| 1000×700 | 1 | 700,000 | Y | 757,120 | Y |
| 1000×700 | 1.25 | 1,093,750 | N | 1,183,000 | N |
| 1000×700 | 1.5 | 1,575,000 | N | 1,703,520 | N |
| 1000×700 | 2 | 2,800,000 | N | 3,028,480 | N |
| 1920×1080 | 1 | 2,073,600 | N | 2,244,628 | N |
| 1920×1080 | 1.25 | 3,240,000 | N | 3,504,384 | N |
| 1920×1080 | 1.5 | 4,665,600 | N | 5,048,260 | N |
| 1920×1080 | 2 | 8,294,400 | N | 8,974,518 | N |

**발견:** 600×400/DPR2는 일반 면적이면 허용되나 4% scale 보정으로 기존 cap을 넘는다. 1000×700은 125%에서도 cap을 초과한다. 이 제한은 안전한 보수 정책이지만 고배율 사용자가 품질 차이를 설명 없이 겪지 않도록 capability 표시/폴백을 확인해야 한다.

또한 600×400/DPR1.5/scale1.04 세 면은 각각 584,064 pixels로 cap 미만이나 합계 1,752,192 pixels이다. RGBA8 한 버퍼씩 가정하면 총 6.684 MiB, 각 세 버퍼이면 20.052 MiB(메모리 모델). 여기에 alignment, 캐시, compositor buffer, 텍스처, HDR, overdraw, 샘플 횟수, 드라이버 할당은 포함하지 않는다. 따라서 실측 메모리로 인용하지 않는다. 개별 cap만으로 출력 전체 비용을 보장하지 않는다는 설계 근거다.

| refresh | 이론 프레임 간격 ms |
| ---: | ---: |
| 60 Hz | 16.667 |
| 90 Hz | 11.111 |
| 120 Hz | 8.333 |
| 144 Hz | 6.944 |
| 240 Hz | 4.167 |

권고: 기존 1M per-surface cap을 보존하고, **per-output/전체 활성 표면의 aggregate budget 실험**을 추가한다. 실제 렌더 비용 및 frame miss로 cap을 조절하며 고정값을 성능 보증으로 삼지 않는다. blur capability / GPU backend / qsb status / visible / reduced motion / 배터리 프로필을 독립 판정한다. 안전한 대체 렌더가 먼저 존재해야 한다. 임계점 주변에서 계속 on/off를 반복하지 않도록 hysteresis 실험, 질감별 cost class, 비활성 표면 제거. 초기 품질 단계: 불투명 기본→캐시된 raster→GPU 표면 효과→compositor 지원 blur. 배경 굴절은 실제 배경 샘플 권한/프로토콜을 확인하기 전 가짜 optical highlight와 명확히 구분한다.

후속 실측: 기존 [COMPOSITOR-EVALUATION](https://github.com/choru06/Marshmallow/blob/refactor/standalone/docs/COMPOSITOR-EVALUATION.ko.md) 및 #11 스튜디오를 사용해 동일 GPU/출력/DPR/주사율/Qt render loop에서 A/B. 각 3회 이상, 5초 warm-up 후 같은 동작 60초, p50/p95/p99 frame interval, missed-vsync 비율, CPU/PSS/GPU memory(가능 시), 전력(가능 시), 효과 전환 횟수. 미지원/미측정은 null. 권고 목표는 baseline 대비 회귀 없음과 주사율 예산 충족; 실제 수치 수용 기준은 baseline 측정 뒤 승인한다.

## 4. R-WIN-01: 창 목록 capability와 프로젝트 배치

[ext-foreign-toplevel-list-v1](https://wayland.app/protocols/ext-foreign-toplevel-list-v1)은 창 핸들·식별 정보 열거가 중심인 staging 프로토콜이며, 상태 및 동작은 추가 프로토콜이 필요하다. 접근 허용 범위도 compositor 정책이다. [standalone 설계](https://github.com/choru06/Marshmallow/blob/refactor/standalone/docs/STANDALONE.ko.md)와 #14의 읽기 전용 fallback 방향이 타당하다. 최소 공통 분모에서 읽기/쓰기 capability를 분리해야 한다.

| 능력 | ext-foreign-toplevel-list만 사용 | 전용 adapter |
| --- | --- | --- |
| 창 목록/앱 ID/제목 | compositor가 허용한 범위 | 실제 지원에 따름 |
| 창 활성화/닫기 | 미제공 | 개별 확인 |
| 최소화/최대화/타일링 | 미제공 | 개별 확인 |
| 작업 공간 이동/출력 매핑 | 미제공 | 개별 확인 |
| 라이브 미리보기 | 미제공 | 별도 screencast 권한/프로토콜 필요 |
| 잠금/세션 종료 | 미제공 | 실제 OS 세션 서비스 담당 |

[PowerToys Workspaces 공식 설명](https://learn.microsoft.com/en-us/windows/powertoys/workspaces)도 앱을 시작한 뒤 위치/크기를 적용하며, 기존 창 재사용 및 snap 복원에 제약이 있음을 설명한다. Linux에서도 임의 x/y와 모든 앱의 현재 문서/탭 복원을 약속하면 안 된다.

**제안 Workspace Manifest v1 (계획):** persistent ID는 사용자가 선택한 desktop app ID와 역할/그룹, monitor preference, normalized zone, launch mode(existing/new/ask), 선택적 사용자 파일 grant로 구성한다. 현재 Wayland window opaque ID는 세션 한정이므로 디스크에 저장하지 않는다. raw command/env/비밀을 가져오기 파일에서 실행하지 않는다. restore 계획은 앱/파일 접근 확인→사용자가 preview→필요한 앱 시작→실제 창 매칭→capability 확인 후 배치→결과 재조회. 여러 창이 일치하면 사용자 선택, 닫힌 앱/출력 부족/adapter 미지원은 부분 완료. 배치 적용 실패나 timeout은 재실행이 아니라 재관찰. 이미 열린 앱의 미저장 문서를 닫지 않는다. 환경 재현은 장기적으로 Nix/Guix 같은 도구와 별도 지원 계약을 만들고 시스템 패키지 변경은 사용자 승인.

주력 compositor 선정은 기존 필수 조건/가중치 기준을 유지한다. 후보: KWin, Hyprland, Wayfire, Niri, Labwc. 실제 동일 장치 결과가 없으므로 순위나 승자를 선정하지 않는다. 5종 adapter를 전부 유지할지 여부도 성능뿐 아니라 portal·IME·lock·장기 유지 비용으로 결정한다.

## 5. R-AI-01: MallowKit + AI 신뢰 경계

### 공식 인터페이스와 저장소 계약 대조

- Apple [AppIntent](https://developer.apple.com/documentation/appintents/appintent), [AppEntity](https://developer.apple.com/documentation/appintents/appentity)는 앱 동작과 앱이 노출하는 엔티티를 구분한다. MallowKit에서도 문서 모델과 실행 동작을 분리하고, 모든 내부 객체를 노출하지 않는다.
- Fuchsia [Capabilities](https://fuchsia.dev/fuchsia-src/concepts/components/v2/capabilities)는 제공/소비 컴포넌트 사이에 유효한 권한 경로가 있을 때 연결하는 모델이다. 이는 설계 참고이지 Linux에서 동일한 강제 격리가 자동 제공된다는 뜻은 아니다.
- [AT-SPI Accessible](https://gnome.pages.gitlab.gnome.org/at-spi2-core/libatspi/class.Accessible.html)는 role/name/state 및 Action, Value, Text 등의 인터페이스를 제공한다. 실제 앱 지원·신뢰 경계는 별도 확인한다.
- [XDG RemoteDesktop](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.RemoteDesktop.html) 및 [ScreenCast](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html): 승인된 세션에서 Start 이후 ConnectToEIS 호출(버전 2, 세션당 1회), 성공 시 Notify* 방식과 혼용 금지, 스트림과 입력 region의 mapping_id 확인. EIS가 끊기면 세션 닫기. backend 기능·승인 결과는 장치에서 검증해야 한다.

[#15 AI-PROTOCOL](https://github.com/choru06/Marshmallow/blob/993416b4642ca16c6ae827747732ae073a3196ce/docs/AI-PROTOCOL.ko.md)은 65,536-byte JSON Lines, strict schema, mock preview, revision 및 120초 일회 승인, provider와 host 승인 분리를 정의한다. [#16 NATIVE-APP-AI](https://github.com/choru06/Marshmallow/blob/cc714d48fba7597ed64ef7d90277acd60367c8e6/docs/NATIVE-APP-AI.ko.md)는 계산기 5분 opt-in lease, 값 비공개 semantic observation, UI 승인, 수동 편집/IME 무효화, 기존 #15 계약과의 비교를 이미 구현/기획했다. 둘 다 실제 인증된 프로세스 간 transport 및 portal 구현을 보장하지 않는다. 기존 계약을 우선 사용한다.

### 최소 통합 실험 명세

1. trusted host가 사용자 선택 app instance로 session/lease를 생성하고 app이 허용한 tool schema를 discovery한다. 모델은 hello/observe/prepare 등 최소 도구만 사용하고 승인·revoke 명령을 직접 호출할 수 없다.
2. 계산기 preview만 최초 연결한다. 현재 입력/결과/클립보드는 계속 비공개. 앱과 host는 transport peer의 신원뿐 아니라 사용자 동의, app instance, session, generation을 함께 확인한다. 같은 UID만으로 충분한 보안 경계라고 주장하지 않는다.
3. proposal ID와 승인 상태는 host/UI 전용. app model의 revision/IME/lease를 적용 직전 다시 읽고 1회 consume. 성공은 model의 변경 결과/새 revision으로 확인한다.
4. AT-SPI는 role/name/state, 최소 범위의 action으로 후속. scope 변경과 screenshot/입력 권한은 독립 승인. visual fallback은 사용자 선택 출력/창과 capture ID, mapping, logical/pixel rect, 배율, transform, expiry, 세션 세대를 확인한다.
5. Agent workspace는 별도 프로세스만으로 강제 격리가 아니다. 별도 계정/VM/네임스페이스/샌드박스 중 위협 모델에 맞는 경계, 제한적 D-Bus, 파일 grant, 클립보드 및 네트워크 deny-by-default를 평가한다. [Flatpak sandbox permissions](https://docs.flatpak.org/en/latest/sandbox-permissions.html)는 좁은 권한/portal 접근의 출발점이다. 사용자 화면이나 기기 전체 권한을 자동 획득하지 않는다.

| 적대적/실패 시나리오 | 요구 결과 |
| --- | --- |
| 문서나 accessible name이 승인/셸 명령을 요구 | 불신 데이터로만 표시, 권한 불변 |
| 잘못된 schema, NaN/Infinity/중복 키, oversized frame | 거절, 기존 정상 상태 유지 |
| proposal 이후 사용자 편집 또는 IME 시작 | proposal 폐기, 사용자 입력 보존 |
| 다른 app/session/revision, 만료 또는 replay | 거절, side effect 0 |
| 실행 후 응답 timeout | unknown-outcome, observe/reconcile; 자동 재실행 금지 |
| 사용자가 취소/잠금/로그아웃, EIS 끊김 | lease 및 스트림/입력 폐기, 늦은 응답 무시 |
| backend에 read-only capability만 있음 | close/activate 등 쓰기 도구 미노출 |
| visual 좌표의 화면 회전/배율 변경/오래된 capture | 무효화 및 재관찰, 오클릭 없음 |

시험 결과가 아닌 수용 테스트 명세다. #15와 #16의 오프라인/host 내 테스트를 통과한 사실과 실제 권한 브로커 연결 성공을 별개로 기록한다.

## 6. R-REC-01: 장애 복구와 자원 관리

[systemd.service](https://www.freedesktop.org/software/systemd/man/257/systemd.service.html)의 Restart 정책, watchdog 및 start rate limiting은 MINIX식 실패 서비스 재시작 목표를 Linux에서 구현할 현실적인 수단이다. 기존 #8/#10의 원본 보호/원자적 저장과 충돌 없이 systemd --user unit을 검토한다. systemd 미지원 환경에서는 명시적 fallback을 사용한다.

- supervisor: service exit, heartbeat, D-Bus name owner 변화에 따라 ready/unknown/failed/degraded 상태를 구분. 재시작은 제한된 backoff와 crash-loop cap, 사용자에게 안전 모드 제공.
- 단일 저장 주체: 임시 파일→검증→원자적 교체→디렉터리 동기화 및 기존 정상본 보호. 저장 quarantine 상태에서는 AI·테마 자동 저장을 금지. daemon generation이 바뀌면 이전 액션은 자동 재전송하지 않는다.
- 업데이트는 셸/앱 패키지 롤백과 OS deployment 롤백을 별개로 설계. 데이터 schema가 뒤로 호환되지 않으면 사전 백업과 복구 지시 필요. 기본 OS 변경은 자체 배포 시점까지 보류.
- audit는 error code, component/version, transaction ID, 시간과 결과 위주; 사용자 경로, Wi-Fi SSID, 문서/프롬프트/비밀은 기본 제외.

[Linux cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html)와 [PSI](https://www.kernel.org/doc/html/v6.6/accounting/psi.html)는 CPU/memory/IO stall 관찰·자원 정책을 위한 공개 인터페이스다. 작업별 압력 관찰은 가능하나 GPU VRAM·렌더링 완료 시간·온도는 별도 telemetry가 필요하다. PSI가 높은 것을 특정 프로그램의 원인으로 단정하지 않는다.

Creator/Game/Quiet 프로필의 최초 실험은 read-only 진단으로 시작한다: 셸/렌더 작업 그룹, PSI 변화, 실제 frame p95/p99, PSS, CPU, 전력을 같은 부하에서 비교한다. 다음에만 사용자 승인한 cgroup CPU/IO weight 또는 power profile 변경을 테스트한다. 위임된 cgroup 권한이 없으면 지원되지 않음, root 요구 금지. 전력 정책과 UI 접근성 설정을 분리하고, 사용자가 변경한 전원 설정을 무조건 이전 값으로 덮어쓰지 않는다.

## 7. 우선 실험과 완료 증거

| ID | 우선 | 실험 | 현재 근거 | 다음 증거 |
| --- | --- | --- | --- | --- |
| R-INT-01 | P0 | 열린 PR 변경 경로 교차 비교 | 실제 API 조회/계산 | 각 최신 head 다시 고정하고 통합 후보 merge diff 및 CI |
| R-MOT-01 | P1 | 전환 상태·속도 인계 | AOSP 소스/Apple 문서/#11 코드 정적 확인 | 기존 코드에서 취소·완료 계약 회귀 |
| R-MAT-01 | P1 | 셰이더 per-output 예산 | #11 함수 산식 및 12개 크기/배율 조합 계산 | 실제 GPU A/B 및 통합 fallback |
| R-WIN-01 | P1 | capability 기반 Workspace | 프로토콜/PowerToys 문서/#14 설계 | 5종 compositor 동일 장치 증거 |
| R-AI-01 | P1 | native intent broker | 공식 API/두 PR의 설계·참조 구현 문서 | 인증 transport, 실제 승인/revoke 테스트 |
| R-REC-01 | P1/2 | supervisor 및 자원 관측 | systemd/cgroup/PSI 공개 명세 | 장애 주입·장시간 부하 실측 |

이상의 연구는 기존 개발을 덮어쓰지 않는 근거와 실험 계약이다. 구현 PR은 각 ID를 참조하고 수정 코드, upstream revision/라이선스 기록, 회귀 테스트, 실행 환경, 미확인 항목을 추가한다. 외부 코드 복사나 신규 의존성 도입은 이번 PR에 없다.
