# Apple Micro-Interaction & Craft Deep Study — Marshmallow OS 엔지니어링 블루프린트

> **문서 성격**: macOS · iOS · iPadOS · visionOS 전반에 축적된 Apple의 마이크로 인터랙션·광학·인체공학 디테일을 수학/물리 모델 및 WWDC 원전 기준으로 해부하고, 현재 Marshmallow OS 코드베이스(`companion-shell/`, `source/`, `standalone/rust/`)의 실측 상태와 대조하여 **즉시 구현 가능한 QML · GLSL 셰이더 · Rust 스펙**으로 번역한 연구 블루프린트.
>
> **작성일**: 2026-12-05 · **대상 브랜치 기준**: Marshmallow workspace (`companion-shell`, `source`, `docs/research`)

---

## 목차

0. [현재 Marshmallow 코드베이스 정밀 감사 요약](#0-현재-marshmallow-코드베이스-정밀-감사-요약)
1. [기하학과 광학 디테일 (Geometry & Optical Craft)](#1-기하학과-광학-디테일-geometry--optical-craft)
2. [유체 물리 · 스프링 · 제스처 디테일 (Fluid Interfaces & Physics Craft)](#2-유체-물리--스프링--제스처-디테일-fluid-interfaces--physics-craft)
3. [포인터 · 터치 · 메뉴 인체공학 디테일 (Pointer & Touch Micro-Ergonomics)](#3-포인터--터치--메뉴-인체공학-디테일-pointer--touch-micro-ergonomics)
4. [피드백 · 청각/촉각 대용 · 상태 전환의 미세한 배려 및 마시멜로 정체성 번역](#4-피드백--청각촉각-대용--상태-전환의-미세한-배려-및-마시멜로-정체성-번역)
5. [마시멜로 즉시 적용 우선순위 (Top 10 High-ROI Micro-Details)](#5-마시멜로-즉시-적용-우선순위-top-10-high-roi-micro-details)

---

## 0. 현재 Marshmallow 코드베이스 정밀 감사 요약

Apple의 디테일을 맹목적으로 나열하기 전에, Marshmallow가 **이미 잘 구현한 기반**과 **결정적으로 비어 있는 틈(Gap)**을 코드 레벨에서 정확히 짚는다.

| 영역 | 현재 Marshmallow 구현 상태 (관찰 근거) | Apple Craft 대비 핵심 갭 (Gap) |
| :--- | :--- | :--- |
| **연속 곡률 (Squircle)** | [SquircleSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/SquircleSurface.qml)에 2-세그먼트 큐빅 근사가 있으나 [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml#L2778) 1곳만 사용. [MaterialSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialSurface.qml)과 [PressSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PressSurface.qml)은 Qt `Rectangle.radius`(G1 원호) 사용. [rounded_geometry.py](file:///home/choru/Projects/Marshmallow/source/rounded_geometry.py)는 Plasma SVG용 $x^4+y^4=1$ 근사(`0.5624`). | 셸 UI의 95%가 G1 원호(`Rectangle`). 셰이더([surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag), [glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/glass.frag))의 SDF도 원호 기반(`length(max(q,0.0))-r`). |
| **동심원 모서리** | [Surface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Surface.qml#L134)에서 `surfaceRoundness + 12`, [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml#L3063)에서 `panelRadius + pad`로 수동 합산. | 중첩 카드·그룹·버튼·인셋 간 공용 `concentricRadius(outer, pad)` 계약 부재로 일부 컴포넌트 모서리 불일치. |
| **광학 정렬 & 숫자** | [ShellGlyph.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ShellGlyph.qml)이 `Image { anchors.fill: parent }`로 단순 중앙 배치. [Format.js](file:///home/choru/Projects/Marshmallow/companion-shell/Format.js), [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml), [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml), [MediaSeekBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MediaSeekBar.qml)에서 `font.features`(`tnum`) 미사용. | 재생 삼각형 좌측 쏠림 현상, 타이머/시계/미디어 탐색/퍼센트 카운트 시 수평 미세 떨림(jitter) 잔존. |
| **스페큘러 림 & Vibrancy** | [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag)가 `exp(-depth/1.8)` 상좌측 림 + 반대편 틴트 림을 이미 구현. [MaterialDecoration.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialDecoration.qml)은 `Canvas`로 `topGlint`·`outline` 렌더. | 일반 카드/다크모드에 물리 1px(`1 / DPR`) 외곽 헤어라인 + 상단 스페큘러 구분이 표준화되지 않음. Vibrancy(배경 색 침투 보정) 없이 단순 알파 혼합 시 `muted`/`accent` 대비 4.5:1 미만 하락([MALLOWKIT-THEME-CONTRACT.ko.md](file:///home/choru/Projects/Marshmallow/docs/research/MALLOWKIT-THEME-CONTRACT.ko.md#L55)). |
| **유체 물리 · 아일랜드** | [motion.js](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js)에 C1 유리식 러버밴드(`dragResponse`), 재접촉 역산(`anchoredDragResponse`), C1 소프트 스톱(`boundaryPose`), 해석적 스프링(`KineticDriver`) 구현 완료. [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml)은 단일 `pill` 컨테이너 + `contentMix` 스케일/이동 안무 구현. | `project(v, 0.998)` 감속 착지 예측기 부재. 아일랜드 콘텐츠 전환 시 블러 크로스페이드 부재, 음량/밝기 0%·100% 끝단 탄성 스쿼시·스트레치 부재. 제스처 진행률(`pullProgress`)에 비례한 배경 블러/딤/스케일 램프 미흡. |
| **포인터 · 터치 · 메뉴** | [PointerPull.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PointerPull.qml)이 눌림(`pressed`) 시 최대 6px 따라 끌림 + 조상 스크롤 락(`acquireScrollLock`) 구현. [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml)이 에코 대기·롤백(`unconfirmed`, `echoWait`) 구현. | `PointerPull`이 **호버(Hover)**에는 무반응(마그네틱 자석 끌림 + 실시간 광택 이동 없음). 슬라이더에 **Fine Scrubbing**(수직 거리 감속) 없음. 서브메뉴 **Safe Triangle** 없음. 인접 버튼 **Dead Zone** 존재. |

---

## 1. 기하학과 광학 디테일 (Geometry & Optical Craft)

### 1.1 Continuous Squircle (G2/G3 연속 곡률 vs 단순 원호)

#### 왜 단순 원호(CSS `border-radius` / Qt `Rectangle.radius`)가 싸구려로 보이는가
기하학적 연속성(Geometric Continuity) 관점에서:
- **$G^0$ (위치 연속)**: 두 곡선의 끝점이 맞닿음 (직각 사각형).
- **$G^1$ (접선 연속 — 일반 원호)**: 직선과 반지름 $r$인 원호가 만나는 지점에서 1차 미분(접선 방향)은 같지만, **곡률 $\kappa = 1/R$가 $0 \to 1/r$로 계단 함수처럼 불연속 점프**한다. 인간의 시각 피질(V1/V4의 곡률 민감 뉴런)은 이 $0 \to 1/r$ 급변 지점을 미세한 "꺾임(kink)"과 음영 단절로 포착한다.
- **$G^2$ (곡률 연속 — Apple Continuous Corner)**: 직선 구간($\kappa = 0$)에서 코너 정점($\kappa_{\max}$)까지 곡률 $\kappa(s)$가 연속적으로 증가했다가 감소한다.
- **$G^3$ (곡률 변화율 연속)**: $d\kappa/ds$까지 연속이어서 스페큘러 하이라이트가 모서리를 타고 흐를 때 빛의 밴딩(highlight pinch)이 전혀 생기지 않는다(Apple 하드웨어 베젤·Liquid Glass 모서리의 정체).

#### Apple의 실제 수학: 순수 Superellipse가 아니라 `1.52866483` 기반 Piecewise Cubic Bézier
흔한 오해와 달리 Apple의 UIKit(`UIBezierPath(roundedRect:cornerRadius:)`, `CALayerCornerCurve.continuous`, SwiftUI `.rect(cornerRadius:style:.continuous)`)은 순수 수퍼엘립스 $|x/a|^n + |y/b|^n = 1$를 쓰지 않는다. 수퍼엘립스는 $n \approx 4\text{--}5$일 때 45° 대각선 부근 테두리 두께가 시각적으로 부풀거나 얇아지는 왜곡이 있기 때문이다.

PaintCode의 역공학 및 공개 검증으로 알려진 Apple iOS 7+ Continuous Corner의 핵심 상수는 **`1.52866483`** (`_reach` 배율)이다:
$$r_{\text{eff}} = \min\!\left(r_{\text{req}},\; \frac{\min(W, H)}{2 \times 1.52866483}\right)$$
즉, 일반 원호는 모서리 시작점이 코너에서 $1.0 \cdot r$ 거리에 있지만, Apple 연속 코너는 **직선 변을 $1.52866483 \cdot r$ 깊이까지 미리 침투해 들어가며 서서히 휘기 시작**한다. (Figma의 `cornerSmoothing = 0.60`(60%)이 이 분포를 정밀 모사한다.)

사분면 1개(우상단 기준, 원점=우상단 코너에서 안쪽으로 정규화 좌표 $(x, y) \times r_{\text{eff}}$)의 제어점 비율은 다음과 같다:

| 구간 | 시작점 | 제어점 1 (`c1`) | 제어점 2 (`c2`) | 끝점 | 기하학적 의미 |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **진입 직선→곡선** | `(1.52866483, 0.0)` | `(1.08849323, 0.0)` | `(0.86840689, 0.0)` | `(0.66993427, 0.06549600)` | `c1`, `c2`가 $y=0$ 위에 공선(collinear) $\Rightarrow \kappa(0) = 0$ ($G^2$ 진입) |
| **짧은 연결선** | `(0.66993427, 0.06549600)` | — | — | `(0.63149399, 0.07491100)` | 곡률 변곡 전이 미세 선분 |
| **코너 중앙 호** | `(0.63149399, 0.07491100)` | `(0.37282392, 0.13702131)` | `(0.13702131, 0.37282392)` | `(0.07491176, 0.63149399)` | $45^\circ$ 대칭 최대 곡률 구간 |
| **짧은 연결선** | `(0.07491176, 0.63149399)` | — | — | `(0.06549600, 0.66993427)` | 대칭 전이 선분 |
| **탈출 곡선→직선** | `(0.06549600, 0.66993427)` | `(0.0, 0.86840689)` | `(0.0, 1.08849323)` | `(0.0, 1.52866471)` | `c1`, `c2`가 $x=0$ 위에 공선 $\Rightarrow \kappa(1) = 0$ |

#### Marshmallow 셰이더/SDF 번역 스펙 (GLSL + QML)
- **벡터 경로([SquircleSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/SquircleSurface.qml))**: 현재 `0.45 / 0.18 / 0.10` 임의 비율을 위 `1.52866483` Apple 연속 곡률 테이블로 교체하면 Figma 60% 스무딩과 오차 `< 0.1px`로 일치한다.
- **GPU SDF 셰이더([surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag), [glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/glass.frag))**: 매 프레임 베지에 20개를 셰이더에서 풀 필요 없이, **초타원($L_p$-norm) 근사 SDF**를 쓰면 $O(1)$ ALU 비용으로 $G^2$에 가까운 연속 곡률 림을 얻는다(여기서 $p \in [3.8, 4.4]$, Apple 아이콘에 가장 근접한 값은 $p = 4.0\text{--}4.2$):
```glsl
// Smooth Squircle SDF (G2-like continuous bevel without corner curvature jump)
// halfSize = resolution * 0.5, r = clamped corner radius, reach = r * 1.32
float sdSquircleBox(vec2 p, vec2 halfSize, float r, float pNorm) {
    float reach = min(r * 1.32, min(halfSize.x, halfSize.y));
    vec2 inner = max(halfSize - vec2(reach), vec2(0.0));
    vec2 q = max(abs(p) - inner, vec2(0.0));
    // L_p norm with edge safeguard against pow(0, p) NaN
    vec2 qn = q / max(reach, 1e-4);
    float lp = pow(pow(qn.x, pNorm) + pow(qn.y, pNorm), 1.0 / pNorm);
    float outside = (lp - 1.0) * reach;
    float inside = min(max(abs(p.x) - halfSize.x, abs(p.y) - halfSize.y), 0.0);
    return (q.x > 0.0 || q.y > 0.0) ? outside : inside;
}
```
> **주의**: `q.x == 0 && q.y == 0` 영역(직사각형 내부 직선부)에서는 일반 `inside` 부호 거리를 취해야 리플·스페큘러 림의 `depth = max(0.0, -sdf)`가 왜곡되지 않는다.

---

### 1.2 동심원 모서리 수학 (Concentricity: `R_outer = R_inner + padding`)

WWDC 2025 **Liquid Glass**에서 Apple이 **Concentricity(동심성)**를 일급 레이아웃 개념(`ConcentricRectangle`, `.containerRelativeShape`)으로 격상시킨 이유:
- 외곽 컨테이너 곡률 반지름이 $R_{\text{outer}}$이고, 안쪽 여백(padding)이 $p$이며, 내부 요소 반지름이 $R_{\text{inner}}$일 때:
  - 만약 $R_{\text{inner}} = R_{\text{outer}}$로 똑같이 주면 모서리 대각선 방향 두께가 $\sqrt{2}p - (\sqrt{2}-1)R$ 만큼 어긋나 두 겹이 서로 찌그러져 보인다.
  - 정확한 평행 곡선(offset curve)은 코너 곡률 중심을 공유해야 한다:
    $$R_{\text{inner}} = \max\!\left(R_{\min},\; R_{\text{outer}} - p\right) \quad \Longleftrightarrow \quad R_{\text{outer}} = R_{\text{inner}} + p$$
  - **캡슐/필(Pill) 붕괴 예외**: 내부 버튼이 높이 $H_{\text{inner}}$의 완전한 알약 형태($R_{\text{inner}} = H_{\text{inner}} / 2$)이거나, $R_{\text{outer}} - p \le 0$일 때는 직선과 만나는 시각적 긴장이 없도록 아래 **역삼항 클램프**를 적용한다:
    $$R_{\text{inner}}(R_{\text{outer}}, p, W, H) = \min\!\left(\frac{\min(W, H)}{2},\; \max\!\left(r_{\text{floor}},\; R_{\text{outer}} - p\right)\right)$$
    여기서 $r_{\text{floor}}$는 브랜드 최소 안전 곡률(Marshmallow 기준 `4px`, 완전 직각 방지).

#### Marshmallow 적용 표 (`source/design.json` & `Surface.qml` 기준)
현재 [design.json](file:///home/choru/Projects/Marshmallow/source/design.json)의 `geometry.radius = 16`, `spacing = [4, 8, 12, 16, 24, 32, 48]`과 [Surface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Surface.qml#L134)의 `pad = 16` 또는 `20`에 동심원 공식을 적용하면:

| 계층 | Padding ($p$) | 계산식 | 결과 반지름 ($R$) | 현재 코드 대비 개선 |
| :--- | :--- | :--- | :--- | :--- |
| **최외곽 시트 (`Surface.qml` `panel`)** | — (기준) | $R_{\text{card}} + \text{pad}$ | `32px` (`16+16`) 또는 `36px` (`16+20`) | 현재 `+12` 고정(`28px`)으로 인해 `pad=20`일 때 8px 오차 발생 $\to$ 동적 `cardRadius + pad`로 통일 |
| **내부 그룹 카드 (`Group.qml`)** | `pad = 16~20` | $R_{\text{panel}} - \text{pad}$ | `16px` (`theme.radius`) | 기준 토큰 일치 |
| **그룹 내부 행/버튼 (`ListRow`, `TouchButton`)** | `inset = 6` 또는 `8` | $\max(6, R_{\text{card}} - \text{inset})$ | `10px` (`16-6`) 또는 `8px` (`16-8`) | 현재 모든 버튼이 일괄 `radius=16` 또는 `height/2`여서 카드 모서리와 충돌 $\to$ 동심 규칙 적용 |
| **토글 트랙 / 배지 칩** | `inset = 4` | $\min(H/2, \max(4, R_{\text{row}} - 4))$ | 알약 또는 `6px` | — |

---

### 1.3 광학 정렬 (Optical Alignment)

기하학적 바운딩 박스(Bounding Box)의 중앙은 **시각적 무게중심(Optical Center of Mass)**과 다르다.

1. **재생(Play) 삼각형 보정**:
   - 정삼각형(폭 $w$, 높이 $h$)의 기하학적 무게중심은 왼쪽 수직 변에서 $1/3\,w$ 지점에 있고, 바운딩 박스 중심은 $1/2\,w$에 있다.
   - 따라서 바운딩 박스 정중앙에 놓으면 삼각형이 **왼쪽으로 $\frac{1}{2}w - \frac{1}{3}w = \frac{1}{6}w \approx 16.7\%$ 치우쳐** 보인다.
   - 완전 기하 도심 이동($+16.7\%$)은 반대로 오른쪽 끝이 너무 가까워 보이므로, 인간 시각이 가장 안정적으로 느끼는 **경험적 광학 보정치**는 우측 변의 끝 뾰족함(면적 밀도 감소)을 감안한 **아이콘 폭의 $+6\% \sim +8\%$** (20px 아이콘 기준 **`+1.2px ~ +1.6px`**, 즉 1~2px 우측 이동)이다.
   - 주의: 일시정지(`pause`, 두 수직 막대)로 상태 전환할 때는 반드시 `offsetX: 0`으로 복귀해야 아이콘이 좌우로 튀지 않는다.

2. **원형 vs 사각형 아이콘 시각 무게 균형**:
   - 변 길이가 $s$인 정사각형의 면적은 $s^2$, 지름 $s$인 원의 면적은 $\frac{\pi}{4}s^2 \approx 0.785\,s^2$이다.
   - 같은 `20×20` 프레임 안에 원형/마름모형/삼각형 아이콘과 사각형 아이콘을 나란히 두면 원형 아이콘이 **약 21.5% 작아 보인다**.
   - **면적 등가 스케일 공식**:
     $$d_{\text{circle}} = s_{\text{square}} \cdot \sqrt{\frac{4}{\pi}} \approx 1.128 \cdot s_{\text{square}}$$
     SF Symbols 및 Apple icon grid는 이에 따라 24px 캔버스 기준 정사각형 핵심 영역을 `18px`, 원형/대각선 돌출 허용 영역을 `20.5px`(약 $+12\%$)로 설계한다.
   - **Marshmallow 적용**: [ShellGlyph.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ShellGlyph.qml)에 `opticalOffsetX` / `opticalScale` 메타데이터 맵(예: `"play": { ox: 0.07, scale: 1.0 }`, `"record-circle": { ox: 0, scale: 1.08 }`)을 도입한다. (단, 20px 소형 아이콘에서는 서브픽셀 블러를 피하기 위해 `Math.round(offset * dpr) / dpr` 디바이스 픽셀 스냅 권장.)

---

### 1.4 고정폭 숫자 (`tabular-nums` / `tnum`)로 수평 떨림 0화

시계(`12:59`), 타이머 카운트다운(`04:11` $\to$ `04:10`), 미디어 경과 시간([MediaSeekBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MediaSeekBar.qml)), 볼륨/밝기 퍼센트([LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml)), 설정 슬라이더 수치([AdjustRow.qml](file:///home/choru/Projects/Marshmallow/companion-shell/AdjustRow.qml))는 **가변폭 숫자(Proportional numerals)**를 쓰면 `1`과 `8`/`0`의 advance width 차이로 인해 매 프레임·매초 문자열 전체 폭이 요동친다.

Apple SF Pro는 기본적으로 가변폭 숫자를 쓰되, 동적 숫자 UI에서는 `UIFont.monospacedDigitSystemFont` / SwiftUI `.monospacedDigit()` / CSS `font-variant-numeric: tabular-nums`로 OpenType **`tnum`** 피처(및 콜론 수직 중앙 정렬 `case` 피처)를 켠다.

#### Marshmallow 현황 & Qt 6 구현 스펙
현재 `companion-shell/` 내 **어디에도 `font.features`가 적용되어 있지 않다**.
[design.json](file:///home/choru/Projects/Marshmallow/source/design.json)의 기본 폰트 `NanumSquareRound`와 보조 폰트 `SUIT Variable` 중:
- `SUIT Variable`은 OpenType `tnum` 테이블을 지원하는지 사전 검증해야 하며, `NanumSquareRound`처럼 `tnum` 테이블이 없거나 일부 웨이트에서 누락된 폰트를 사용자가 커스텀 선택했을 때는 **`font.features: { "tnum": 1 }`만으로는 방어되지 않는다**.
- **2중 방어 Blueprint**:
  1. **1차 (Qt 6.6+ 네이티브 OpenType 피처)**:
     ```qml
     // Format.js 또는 전용 NumericText.qml 컴포넌트
     font.features: ({ "tnum": 1, "ss01": 1 }) // ss01은 폰트가 지원할 경우만 적용
     ```
  2. **2차 (폰트 독립 고정 셀 슬롯 폴백 — 커스텀 폰트 환경 필수)**:
     `FontMetrics`로 `0..9` 중 최대 advance width $W_{\max} = \max_{d \in 0..9} \text{advanceWidth}(d)$ 를 한 번 계산해 캐시하고, 시계/퍼센트/타이머 전용 `TabularText.qml`에서는 각 숫자 글자마다 고정 폭 `Item { width: W_max }` 안에 `AlignHCenter`로 그리거나, 콜론(`:`)은 고정폭 절반으로 분리한다. 이렇게 하면 **사용자가 Candy Store에서 어떤 귀여운 손글씨/둥근 폰트를 고르든 수평 떨림이 정확히 `0.00px`가 된다.**

---

### 1.5 1px 스페큘러 내부 림 하이라이트 & Vibrancy (배경 색 침투 보정)

#### (1) 물리 1px 스페큘러 내부 림 + 다크모드 외곽 헤어라인
Apple macOS / iOS / visionOS의 카드·팝오버·시트가 평면(flat)처럼 보이지 않고 "두께를 가진 유리/아크릴 판"처럼 보이는 결정적 비결은 그림자보다 **가장자리 1 device pixel 광학 처리**다:
- **라이트 모드**:
  - 내부 상단 1px(또는 상단→하단 그라데이션): `rgba(255, 255, 255, 0.55 → 0.12)` — 위쪽 광원(천장/하늘)이 베벨 상단 모서리에 맺히는 스페큘러 하이라이트.
  - 외곽 1px 헤어라인: `rgba(0, 0, 0, 0.06)` — 밝은 배경 위에서 반투명 카드의 경계가 녹아 사라지는 것을 방지.
- **다크 모드** (Apple HIG 핵심 — 그림자가 어두운 배경에 묻히므로 경계 분리 필수):
  - **내부 상단/둘레 1px 스페큘러 림**: 상단 `rgba(255, 255, 255, 0.18 ~ 0.24)`, 측면/하단 `rgba(255, 255, 255, 0.06 ~ 0.08)`의 수직 방향성 림(directional gradient stroke).
  - **외곽 1px 어두운 헤어라인(Outer Hairline)**: `rgba(0, 0, 0, 0.45 ~ 0.65)`를 카드 바깥 경계 1 물리 픽셀(`1.0 / Screen.devicePixelRatio`)에 두른다. 어두운 바탕 위에 또 다른 어두운 시트가 겹칠 때 이 얇은 검은 틈(gap shadow)이 없으면 두 레이어가 하나로 붙어 보인다.

> **Marshmallow 코드 대조**: [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag#L26-L35)는 이미 `rim = exp(-depth / 1.8)`, `light = normalize(vec2(-0.65, -1.0))`로 훌륭한 방향성 스페큘러 림을 구현했으나, **1) `MARSHMALLOW_SURFACE_GLASS_SHADER=1` + 블러 지원 시에만 켜지고**, **2) 다크모드 외곽 1px 검은 헤어라인이 빠져 있으며**, **3) 일반 `MaterialSurface`(카드/리스트/팝오버)에는 셰이더/캔버스 표준 림 계약이 없다.**
> - `MaterialDecoration.qml` 또는 경량 `Border` 레이어에서 `width: 1 / Screen.devicePixelRatio` 단위의 방향성 상단 스페큘러 + 다크모드 외곽 헤어라인을 기본 장착해야 한다(GPU 셰이더가 꺼진 `"simple"` 제외한 표준 품질에서도 동작 가능).

#### (2) Vibrancy (배경 색 침투 보정)
Apple의 `UIVibrancyEffect` / `NSVisualEffectView`는 단순히 텍스트에 `opacity: 0.6`을 주지 않는다. 반투명 유리 위에 회색 글씨(`#666` + `alpha`)를 올리면 배경의 채도 높은 색이 비쳐 글씨가 탁한 진흙색이 되거나([MALLOWKIT-THEME-CONTRACT.ko.md](file:///home/choru/Projects/Marshmallow/docs/research/MALLOWKIT-THEME-CONTRACT.ko.md#L55)의 실험 결과처럼 `muted`/`accent` 대비가 4.5:1 아래로 붕괴), 반대로 흰 배경에선 안 보인다.

Apple식 **Vibrancy 블렌드 수학**:
1. 배경 색 $B$(블러된 월페이퍼/창 샘플)의 상대 휘도 $L(B)$를 계산하고, 전경(아이콘/보조 텍스트)을 단순 `SrcOver`가 아니라:
   - 어두운 배경 위 밝은 보조 요소: `plusLighter`(Additive) 또는 $C_{\text{out}} = \text{clamp}(B \cdot k_{\text{sat}} + F \cdot (1 - \alpha_{\text{bg}}))$로 배경 색조를 전경에 끌어들여 **유리 안에 각인된 듯한 발광감** 생성.
   - 밝은 배경 위 어두운 보조 요소: `plusDarker`(Multiply/ColorBurn 혼합)로 배경의 채도를 유지하면서 휘도만 내려 가독성 확보.
2. **Marshmallow 적용 주의 (WCAG 4.5:1 가드 유지)**:
   - 본문(primary `ink`)은 절대 Vibrancy만으로 가독성을 맡기지 않고 [MALLOWKIT-THEME-CONTRACT.ko.md](file:///home/choru/Projects/Marshmallow/docs/research/MALLOWKIT-THEME-CONTRACT.ko.md)의 대비 안전 backing을 유지한다.
   - 보조 캡션(`secondary`/`muted`), 아이콘(`ShellGlyph`), 구분선(`divider`), 슬라이더 비활성 트랙(`MediaSeekBar` track)에만 `L_bg` 기반 Vibrancy 틴트 보정(채도 보존 + 최소 대비 3.0:1/4.5:1 자동 클램프)을 적용한다.

---

## 2. 유체 물리 · 스프링 · 제스처 디테일 (Fluid Interfaces & Physics Craft)

### 2.1 WWDC 2018 *Designing Fluid Interfaces* 핵심 3원칙

#### 원칙 1: 100% 중단 가능성 (Interruptibility & Velocity Continuity)
애니메이션이 진행 중인 UI는 "잠긴 상태"가 아니라 언제든 손가락/포인터로 다시 낚아챌(catch) 수 있어야 하며, 방향이 반전(retarget)되더라도 **위치($C^0$)와 속도($C^1$)가 모두 연속**이어야 한다.
- **속도(Velocity)의 물리적 의미**: 방향이 바뀔 때 현재 속도를 0으로 리셋하거나 강제로 뒤집으면 "유리벽에 부딪힌 느낌"이 난다. 현재 위치 $x(t)$와 현재 속도 $v(t)$를 그대로 새 목표 $X_{\text{new}}$를 향한 감쇠 스프링의 초기 조건 $(x_0, v_0)$로 넘기면, 관성에 의해 잠깐 기존 방향으로 더 흘렀다가 부드럽게 곡선을 그리며 돌아온다.
- Marshmallow는 [RENDER-MOTION-PRECISION.ko.md](file:///home/choru/Projects/Marshmallow/docs/research/RENDER-MOTION-PRECISION.ko.md#L12-L48) 및 [motion.js](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js)에서 이미 해석적 스프링 해와 속도 인계를 검증·구현하고 있다. 단, `PressSurface.qml`과 `Island.qml`의 `ActionSurface`처럼 `NumberAnimation` + cubic-bezier `Behavior`를 쓰는 작은 컨트롤은 중간 재눌림 시 속도 인계가 끊기는 틈이 남아 있다.

#### 원칙 2: 감속 착지 예측 공식 (`project(velocity, decelerationRate)`)
사용자가 PiP 창, 드로어, 카드, 아일랜드를 "던졌을(fling)" 때, Apple은 무거운 적분 루프나 물리 마찰력 공식($v^2 / 2\mu g$) 대신 **1밀리초마다 속도가 비율 $d$로 감쇠하는 등비급수의 무한 합(Closed-form Exponential Decay Projection)**을 사용한다:

$$\Delta x = \sum_{k=1}^{\infty} \frac{v_0}{1000}\, d^k = \frac{(v_0 / 1000) \times d}{1 - d}$$
$$\text{projectedPosition} = x_{\text{current}} + \frac{(v_0 / 1000) \times d}{1 - d}$$

- $v_0$: 릴리즈 시점 속도 (`pt/s` 또는 `px/s`). `1000`으로 나누어 `ms` 단위로 환산.
- $d = \text{decelerationRate}$:
  - **`0.998`** (`UIScrollView.DecelerationRate.normal`): 스크롤, 자유 드래그 PiP/위젯 투척. 예: $v_0 = 1000\,\text{px/s}$이면 $\Delta x = 1 \times \frac{0.998}{0.002} = 499\,\text{px}$ 앞을 착지점으로 예측.
  - **`0.990`** (`UIScrollView.DecelerationRate.fast`): 페이지 스냅, 시트 열기/닫기, 피커, 캐러셀. 예: $v_0 = 1000\,\text{px/s}$이면 $\Delta x = 1 \times \frac{0.99}{0.01} = 99\,\text{px}$ 앞을 착지점으로 예측.
- **왜 이 공식이 마법 같은가?**: 기존처럼 "속도 > 650 px/s이면 무조건 닫힘" 같은 이분법(binary threshold)은, 사용자가 시트를 거의 다 내려놓고 반대로 살짝 튕겼을 때나(오작동), 멀리서 중간 속도로 던졌을 때(미달) 부자연스럽다. 반면 `project(v, 0.99)`를 쓰면 **실제로 손에서 떠난 물체가 관성으로 멈출 예상 좌표를 기준으로 가장 가까운 자석 스냅 포인트(열림 / 반열림 / 닫힘 / 4개 모서리)를 고르므로** 사람의 물리 직관과 100% 일치한다.
- **초기 스프링 속도 정규화**: 착지 목표 $X_{\text{target}}$을 선택한 뒤, 스프링에 넘기는 초기 정규화 속도(Apple `UISpringTimingParameters.initialVelocity`)는:
  $$v_{\text{norm}} = \frac{v_0}{X_{\text{target}} - x_{\text{current}}}$$
  (단, $|X_{\text{target}} - x_{\text{current}}| < \epsilon$일 때 0 나눗셈 클램프 필수 — 이는 Marshmallow [motion.js:887](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js#L887)의 `Math.abs(delta) > 0.0001` 가드와 정확히 맥락을 같이한다.)

#### 원칙 3: 고무줄 점근 저항 공식 (`rubberBand`)
경계(최대/최소 스크롤, 시트 상단 한계 등)를 넘긴 초과 거리 $x$에 대해, Apple은 절대 $d$(뷰포트 크기)를 넘지 않고 점근적으로 수렴하는 유리 함수 저항 공식을 쓴다:

$$b(x, d, c) = \left(1 - \frac{1}{\frac{x \cdot c}{d} + 1}\right) \cdot d = \frac{c \cdot d \cdot x}{c \cdot x + d}$$

- $x$: 경계 초과 원시 이동량 (`offset > 0`), $d$: 기준 크기(`dimension`), $c$: **iOS 표준 저항 상수 `0.55`**.
- $x = 0$에서의 미분계수(초기 이득, gain): $b'(0) = c = 0.55$ ($C^0$ 연속, $b'(0^-) = 1 \to b'(0^+) = 0.55$).
- **Marshmallow [motion.js:900-909](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js#L900-L909)과의 수학적 비교**:
  Marshmallow의 `dragResponse(distance, detent, resistance)`는:
  $$\text{offset} = \text{detent} + \frac{\text{excess}}{1 + \text{resistance} \cdot \frac{\text{excess}}{\text{detent}}}$$
  이를 정리하면 $\text{excess} \to \frac{\text{detent}}{\text{resistance}}$ 로 점근하며, $x=0$에서의 도함수 `gain`이 `1`이므로 **$C^1$ 연속**이라는 장점까지 이미 갖추고 있다! (Apple의 `0.55` 식과 형태가 동치이며 `d_eff = detent / resistance`에 해당한다.)
  - **역산(Re-grab) 주의**: Marshmallow의 `anchoredDragResponse`처럼 `excess >= cap * 0.98` 특이점 방어를 유지하면서, **릴리즈 속도 또한 반드시 현재 도함수 `gain`을 곱해 전달**(`v_painted = v_raw * gain`)해야 오버스크롤 끝에서 놓았을 때 과도하게 튕겨 나가지 않는다.

#### WWDC 2023 *Animate with Springs*: Perceptual Duration + Bounce 모델
Apple은 엔지니어에게 `mass, stiffness, damping`을 직접 노출하는 대신 **디자이너가 직관적으로 다루는 2개 파라미터**로 통합했다:
- **`duration` ($\tau$, perceptual duration, 초)**: 스프링이 목표 근처에 시각적으로 안착하는 체감 시간.
- **`bounce` ($b \in [-1, 1]$)**:
  - $b = 0$: 임계 감쇠 ($\zeta = 1$, 오버슈트 0 — Apple `.smooth`).
  - $b > 0$: 부족 감쇠 ($\zeta = 1 - b$, 예: `.snappy`는 $b \approx 0.15$, `.bouncy`는 $b \approx 0.30$).
  - $b < 0$: 과감쇠 ($\zeta = \frac{1}{1 + b}$).
- **내부 물리 상수 변환 공식** (단위 질량 $m = 1$ 기준):
  $$\zeta = \begin{cases} 1 - b & (b \ge 0) \\ \frac{1}{1 + b} & (b < 0,\, b > -1) \end{cases}, \qquad \omega_n = \frac{2\pi}{\tau}, \qquad k = \omega_n^2, \qquad c = 2\zeta\omega_n$$
  > **Marshmallow 적용**: [MotionSettings.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MotionSettings.qml)은 현재 40개가 넘는 미세 물리 키(`gestureMass`, `gestureStiffness`, `gestureDampingRatio`, `gestureNonlinearDamping` 등)를 갖고 있다. 기본 UI 프리셋("말랑하게 / 또렷하게 / 잔잔하게")에서는 WWDC 2023식 `(perceptualDuration, bounce)` 2축 슬라이더를 최상단 마스터 컨트롤로 제공하고, 기존 40개 키는 내부 파생값 또는 고급(Pro) 모드로 접어두면 사용자가 망가진 발산 곡선을 만들 위험을 차단할 수 있다.

---

### 2.2 다이나믹 아일랜드 단일 컨테이너 유체 모핑 & 끝단 탄성 (Dynamic Island Craft)

Apple의 Dynamic Island(iPhone 14 Pro ~ WWDC 2025 Liquid Glass)가 "작은 화면 전환"과 근본적으로 다른 4가지 엔지니어링 규칙:

1. **단일 컨테이너 원칙 (Single Container, Zero Box Split)**:
   - Compact pill $\leftrightarrow$ Expanded card $\leftrightarrow$ Minimal detached pill로 변할 때 **절대 두 개의 별도 사각형을 cross-fade하지 않는다**.
   - 하나의 `clip: true` 외곽 컨테이너(Marshmallow [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml)의 `pill` + `SquircleSurface`)만이 목표 `(x, y, width, height, radius)`로 스프링 모핑한다.
   - 주의: 코너 반지름 `radius`도 상태 전환 중 항상 `Math.min(targetRadius, pill.height / 2)`로 매 프레임 clamp되어야 모서리가 뒤집히거나 뾰족해지지 않는다.

2. **콘텐츠 안무: 스케일 + 블러 크로스페이드 (Scale + Blur Cross-dissolve)**:
   - 현재 [Island.qml:163-172](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml#L163-L172)은 `compactOpacity`, `expandedOpacity`, `compactScale` (`1 → 0.92`), `expandedScale` (`0.92 → 1`), `compactShift`/`expandedShift`까지 이미 구현했다!
   - **빠진 마지막 1%**: Apple은 아이콘/텍스트가 사라지거나 나타날 때 단순 `opacity` 변화만 쓰면 글자 획이 얇아 보이다가 사라지는 "고스팅(ghosting)" 현상이 생기는 것을 막기 위해 **경량 가우시안 블러 램프(`0px → 3.5px` 사라짐 / `4.0px → 0px` 등장)**를 `opacity`와 동시에 건다.
   - **타이밍 커브**:
     - 나가는 콘텐츠(Outgoing): `t ∈ [0.00, 0.42]`에서 빠르게 `opacity: 1 → 0`, `scale: 1.0 → 0.88`, `blur: 0 → 3.5px`.
     - 들어오는 콘텐츠(Incoming): `t ∈ [0.22, 1.00]`에서 `opacity: 0 → 1`, `scale: 0.90 → 1.0`, `blur: 4.0px → 0px`.
     - **0.22~0.42 구간 겹침(overlap)** 동안 컨테이너 폭/높이 스프링이 최대 속도에 도달하므로, 인간의 눈은 형태 변형(motion masking)에 집중하고 콘텐츠 교체를 "하나의 유기체가 변태(morph)한 것"으로 인지한다.

3. **음량/밝기 0% · 100% 끝단 스쿼시 탄성 (Boundary Squash & Stretch)**:
   - iOS/iPadOS Control Center 볼륨/밝기 필 또는 Dynamic Island 볼륨 HUD에서 사용자가 슬라이더를 `100%` 위로 더 밀거나 `0%` 아래로 더 내릴 때(또는 하드웨어 키로 0%/100% 끝단에 부딪힐 때):
   - 값이 멈추는 순간 바가 딱딱하게 "벽에 막히는" 대신, **초과 입력량을 러버밴드(`rubberBand`)로 변환하여 컨테이너 자체를 진행 방향으로 늘리고(Stretch) 직교 축은 면적 보존($s_{\perp} = 1 / \sqrt{s_{\parallel}}$)으로 살짝 얇게(Squash)** 만든 뒤 손/키를 떼면 스프링으로 원위치한다!
   - **구체적 수치 (Marshmallow [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml) & [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml) 적용)**:
     - 드래그 초과분 `overshootPx` 또는 0%/100% 도달 키 입력 시 충격 임펄스(`boundaryImpulse = ±1.0`):
     - 장축 스케일: $s_x = 1 + 0.045 \cdot u$ (최대 `4.5%` 신장), 단축 스케일: $s_y = 1 / \sqrt{s_x} \approx 1 - 0.022 \cdot u$, 앵커 피벗(origin)은 **반대쪽 끝단**(`0%` 충돌 시 우측 끝 피벗으로 좌측 압축/인장, `100%` 충돌 시 좌측 끝 피벗으로 우측 인장).
     - `Island.qml`의 볼륨 필에서는 0% 뮤트 진입 시 `s_x = 0.96, s_y = 1.04` 짧은 탭 스쿼시, 100% 돌파 시 `s_x = 1.05, s_y = 0.96` 확장 바운스로 즉각적인 촉각 피드백을 준다.

---

### 2.3 제스처 진행률(`0→1`)에 실시간 비례하는 배경 블러 · 딤 · 스케일 램프

Control Center, Notification Center, App Switcher에서 손가락을 내리거나 올릴 때 Apple은 화면 전체를 하나의 3D 광학 스택으로 취급한다.

현재 [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml#L740)에는 `pullProgress ∈ [0, 1]`이 이미 존재하지만, 배경 딤/블러/스케일은 `overlay.visible`이나 스냅된 상태에 의존하는 부분이 크다.

**Apple식 연속 램프 함수 ($p = \text{clamp}(\text{pullProgress}, 0, 1)$)**:
1. **배경 딤 스크림(Scrim Opacity)**:
   $$\alpha_{\text{dim}}(p) = \alpha_{\max} \cdot \text{smoothstep}(0.0, 0.85, p)$$
   (라이트 모드 $\alpha_{\max} = 0.18$, 다크 모드 $\alpha_{\max} = 0.42$ — 초기 85% 구간에서 완전히 차올라 시트가 착지하기 전에 대비가 확보됨)
2. **배경 블러 반경(Backdrop Blur Radius)**:
   $$r_{\text{blur}}(p) = R_{\max} \cdot p^{0.75}$$
   지수를 `0.75`(< 1)로 두는 이유: 손가락을 살짝만(10~20%) 당겼을 때도 유리가 바로 흐려지기 시작해야 "내가 지금 앞 레이어를 당기고 있다"는 즉각적인 반응성이 느껴진다 (선형 $p^1$보다 초반 체감 반응이 2배 좋음).
   *(성능 제약: Wayland 컴포지터 `BackgroundEffect.blurRegion`이 프레임당 블러 반경 변경을 재베이킹하느라 무거운 경우, 컴포지터 블러는 고정 반경 $R_{\max}$로 켜두되, 셸 내부 딤/틴트/미세 노이즈 레이어의 투명도를 $p^{0.75}$로 램프하거나, `surface-glass.frag`의 보간 강도 uniform `strength`만 갱신하면 비용 0으로 동일한 시각 효과를 얻는다.)*
3. **하위 레이어 깊이 후퇴(Background Depth Scale)**:
   $$s_{\text{bg}}(p) = 1.0 - 0.04 \cdot \text{smoothstep}(0, 1, p)$$
   열리는 시트/런처 뒤의 데스크톱 위젯/독/배경 레이어가 `1.00 → 0.96`으로 미세하게 물러나고 모서리 반지름이 `0px → 16px`로 커지면, z-축 공간감이 즉각 살아난다 (단, `reducedMotion` / `!motion.spatial` 시 $s_{\text{bg}} \equiv 1.0$).

---

## 3. 포인터 · 터치 · 메뉴 인체공학 디테일 (Pointer & Touch Micro-Ergonomics)

### 3.1 iPadOS 마그네틱 포인터 & 실시간 스페큘러 추적 (Marshmallow `PointerPull` 확장)

WWDC 2020 **Design for the iPadOS Pointer** (Session 10640)에서 Apple이 터치 UI에 마우스/트랙패드를 결합하며 발명한 3요소:
1. **Magnetism (자석 끌림)**: 커서가 컨트롤 히트 영역 안으로 들어오면(또는 일정 근접 반경 내), 컨트롤 자체와 포인터가 미세하게 서로를 향해 끌리며 중심에서 약한 탄성 저항을 가진다.
2. **Highlight vs Lift**:
   - 배경 없는 작은 아이콘/툴바 버튼 $\to$ **Highlight** (포인터 모양 자체가 버튼 둥근 사각형으로 모핑되며 배경 틴트로 감쌈).
   - 배경 있는 카드/버튼/독 아이콘 $\to$ **Lift** (버튼이 `1.02~1.04×` 떠오르고 그림자가 깊어지며, **포인터가 버튼 위에서 움직이는 동안 버튼은 포인터 이동량의 ~10~15%만 따라 움직인다**).
3. **Real-Time Specular Highlight (실시간 반사광 추적)**: Lift 상태일 때, 정적 그라데이션이 아니라 **커서의 현재 로컬 좌표 $(x_p, y_p)$를 점광원(point light)으로 삼아 버튼 표면에 부드러운 방사형 광택(radial specular sheen)이 실시간으로 따라다닌다.** 이는 커서 자체가 UI 표면 뒤에 가려져도 사용자가 커서 위치를 무의식적으로 정확히 인지하게 만드는 기능적 장치다.

#### Marshmallow [PointerPull.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PointerPull.qml) 진단 및 확장 스펙
현재 `PointerPull.qml`은 매우 훌륭한 기반을 가졌지만 **`pressed` 상태(`PointHandler { acceptedButtons: Qt.LeftButton }`)에서만 동작**하고 `hovered`에서는 전혀 작동하지 않는다!

**업그레이드 Blueprint (`PointerPull.qml` + `PressSurface.qml` + `surface-glass.frag`)**:
1. **`HoverHandler` 추가 (마우스/트랙패드 전용, 터치 합성 제외)**:
   - `acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad`
   - 호버 진입 시 컨트롤 중심으로부터 커서 오프셋 $(\Delta x, \Delta y) = (p_x - W/2,\; p_y - H/2)$ 에 대해 **비선형 포화 자석 끌림**:
     $$\text{hoverPull} = \text{hoverLimit} \cdot \frac{\Delta}{\sqrt{(W/2)^2 + (H/2)^2}}$$
     (`hoverLimit = Math.min(3.5, motion.follow * 0.55)` px — 눌렀을 때 `limit <= 6px`보다 절제된 미세 자석감).
2. **실시간 스페큘러 좌표 출력**:
   - `PointerPull`에 `readonly property point lightPosition: Qt.point(normX, normY)` (`[0, 1]` 정규화) 노출.
   - 호버 아웃 시에는 `(0.5, 0.15)`(기본 상단 광원)로 `release` 스프링 보간.
3. **경량 셰이더/그라데이션 연동**:
   - `PressSurface.qml` 및 `surface-glass.frag`에 `uniform vec2 pointerPos;` (`0..1`) 추가:
     ```glsl
     // Pointer-tracking subtle specular sheen during hover/lift
     float distToCursor = length((qt_TexCoord0 - ubuf.pointerPos) * vec2(aspect, 1.0));
     float cursorSheen = exp(-distToCursor * distToCursor * 6.5) * ubuf.hoverWeight * 0.14;
     ```
   - 이 `0.14` 강도의 부드러운 광택이 마시멜로 버튼/카드 위를 미끄러지면, 정적인 테마에서도 "살아 있는 말랑한 젤리/마시멜로 표면" 체감이 폭발적으로 증가한다.

---

### 3.2 슬라이더 정밀 스크러빙 (Fine Scrubbing) & 꾹 누름 중 상위 스크롤 완전 격리

#### (1) Fine Scrubbing (수직 거리 기반 감속 스크러빙)
Apple `AVPlayerViewController`, `MPVolumeView`, 음악 앱 스크러버의 전설적 디테일:
긴 타임라인(예: 1시간짜리 팟캐스트/영상)이나 0~100 정밀 슬라이더에서 손가락을 **수직(Y축)으로 트랙에서 멀리 떼면서 좌우(X축)로 드래그**하면 트래킹 배율이 계단식 또는 연속적으로 감속한다.

- **Apple iOS `UISlider` / `AVScrubber` 감속 구간**:
  - $|y - y_0| < 44\text{px}$: **Hi-Speed (1.0×)** — 일반 1:1 이동
  - $44\text{px} \le |y - y_0| < 96\text{px}$: **Half-Speed (0.5×)**
  - $96\text{px} \le |y - y_0| < 156\text{px}$: **Quarter-Speed (0.25×)**
  - $|y - y_0| \ge 156\text{px}$: **Fine Scrubbing (0.10×)**
- **절대값 점프 방지 수학 (필수 — 델타 누적 방식)**:
  초보적 구현처럼 `(currentX - startX) * multiplier`로 계산하면 **배율이 `1.0 → 0.5`로 바뀌는 순간 슬라이더 노브가 훅 뒤로 순간이동(jump)** 한다!
  반드시 **증분 누적(Incremental Delta Accumulation)** 을 써야 한다:
  $$V_{n} = \text{clamp}\!\left(V_{n-1} + \frac{x_n - x_{n-1}}{W_{\text{track}}} \cdot (V_{\max} - V_{\min}) \cdot m(|y_n - y_{\text{trackCenter}}|),\; V_{\min},\; V_{\max}\right)$$
  이 식은 수직 거리가 변해 $m$이 바뀌더라도 노브가 현재 위치에서 연속적으로 감속·가속할 뿐 단 1픽셀도 튀지 않는다.
- **Marshmallow 적용 대상**:
  - [MediaSeekBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MediaSeekBar.qml): 현재 기본 Qt `Slider` 사용 $\to$ Fine Scrubbing `MouseArea`/`DragHandler` + 상단 작은 배지 툴팁(`"1/2× 정밀"`, `"1/4× 미세"`, `"1/10× 프레임"`) 표시.
  - [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml): 현재 `onPositionChanged`에서 초기 수직 이동 시 `scrolling = true`로 포기하고, 일단 `dragging = true`가 되면 `mouse.y`를 무시함. 초기 `intent` 통과 후에는 수직 이탈 시 `0.5× / 0.25×` 정밀 음량/밝기 조절(1% 단위 미세 조정)로 전환하면 `stepSize: 5`의 거친 느낌과 정밀 조절을 동시에 만족한다.
  - [AdjustRow.qml](file:///home/choru/Projects/Marshmallow/companion-shell/AdjustRow.qml): `MotionSettings.qml`의 좁은 슬라이더(예: `overshoot 0.00~1.50`)에서 특히 극적인 효용 발휘.

#### (2) 꾹 누름 중 상위 스크롤 완전 격리
Marshmallow는 이미 [PointerPull.qml:37-46](file:///home/choru/Projects/Marshmallow/companion-shell/PointerPull.qml#L37-L46)에서 `acquireScrollLock()`으로 조상 `FocusScrollView`를 잠그는 뛰어난 메커니즘을 구현했다.
단, 보완할 엣지 케이스 2가지:
1. `Slider`는 `preventStealing: true`가 드래그 시작 후에야 확실히 동작하므로, 터치 다운(`onPressed`) 즉시 `acquireScrollLock()` + `WheelHandler` 차단까지 동시에 걸어야 트랙패드 두 손가락 스크롤 중 슬라이더와 시트가 동시에 움직이는 이중 스크롤을 막는다.
2. Fine Scrubbing 중 손가락이 `LevelBar`/`MediaSeekBar` 경계 바깥(`y < 0` 또는 `y > height`)으로 크게 벗어날 때 Qt `Flickable`이나 윈도우 엣지 스와이프가 이벤트를 가로채지 않도록 드래그 활성 중(`dragging === true`)에는 `preventStealing: true`를 강제 유지해야 한다.

---

### 3.3 비대칭 터치 슬롭 & 메뉴 안전 삼각형 (Safe Triangle)

#### (1) 비대칭 터치 슬롭 (Asymmetric Touch Slop)
현재 [gesture.js:5-13](file:///home/choru/Projects/Marshmallow/companion-shell/gesture.js#L5-L13)의 `intent(primary, cross, direction, threshold)`는 모든 상황에서 `across > along * 1.15` / `along < across * 1.25` 비율을 고정 적용한다.
인체공학적으로 인간 손가락은 엄지 아크(arc) 운동 특성상:
- **수직 스크롤 리스트 내부의 수평 스와이프/슬라이더**: 수직 스크롤이 오동작하는 것보다 수평 스와이프가 실수로 켜지는 것이 훨씬 성가시다. 따라서 주축이 수직(`scroll`)일 때 수평 의도 인정은 더 엄격한 비율($\Delta x > 1.5\,\Delta y$ & $\Delta x > 14\text{px}$)을, 반대로 스크롤/드래그 의도(`mouse`/`touchpad` vs `touch`)는 입력 장치별 슬롭을 분리해야 한다:
  - **마우스(`Mouse`)**: `slop = 4px` (즉각 반응)
  - **터치패드(`TouchPad`)**: `slop = 6px`
  - **터치스크린(`Touch`)**: 주축 `10px`, 직교(스크롤 간섭 방지) `14px` (비대칭 슬롭)

#### (2) 메뉴 안전 삼각형 (Safe Triangle — `NSMenu` / macOS Submenu Aiming)
컨텍스트 메뉴나 런처 카테고리/트레이 서브메뉴에서 부모 항목 $P$ 위에 커서를 올려 서브메뉴 박스 $S$가 열렸을 때, 사용자가 서브메뉴 안의 아래쪽 항목으로 **대각선 이동**을 하면 커서가 잠시 부모 항목 아래의 다른 형제 항목 $P_{\text{next}}$ 위를 지나간다.
안전 삼각형이 없으면 그 찰나에 $P_{\text{next}}$로 포커스가 넘어가 서브메뉴 $S$가 닫혀버린다("Menu Rage").

**정확한 기하학 & 시간 히스테리시스 알고리즘**:
- 현재 커서 위치 $A = (x_{\text{prev}}, y_{\text{prev}})$ 와 열린 서브메뉴 박스 $S = [x_s, x_s + w_s] \times [y_s, y_s + h_s]$ 의 **가장 가까운 두 꼭짓점** $B, C$를 선택한다:
  - 서브메뉴가 오른쪽에 열렸으면 $B = (x_s, y_s)$, $C = (x_s, y_s + h_s)$ (약간의 여유 $\pm 4\text{px}$ 패딩).
  - 서브메뉴가 왼쪽에 열렸으면 $B = (x_s + w_s, y_s)$, $C = (x_s + w_s, y_s + h_s)$.
- 매 `pointermove` 이벤트 좌표 $M = (x, y)$ 에 대해 외적(Cross Product) 부호 판정으로 **$M \in \triangle ABC$** 검사:
  $$\text{sign}(P_1, P_2, P_3) = (P_{1x} - P_{3x})(P_{2y} - P_{3y}) - (P_{2x} - P_{3x})(P_{1y} - P_{3y})$$
  세 변 $(M,A,B)$, $(M,B,C)$, $(M,C,A)$의 부호가 모두 같거나 0이면 $M$은 안전 삼각형 내부다!
- **보조 타이머(Safety Timeout)**: 커서가 삼각형 내부에서 **멈춰버린 경우**(실제로 아래 형제 항목을 선택하려고 직선으로 내려온 경우)를 위해 **300ms** 타임아웃을 둔다. $M \in \triangle ABC$ 동안에는 새 행 호버를 보류하되, 300ms 동안 서브메뉴 $S$로 들어가지 않고 정지해 있으면 보류했던 형제 행으로 전환한다.
- **Marshmallow 적용 대상**: [Launcher.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Launcher.qml) 앱 컨텍스트 메뉴, [TrayCollectionContent.qml](file:///home/choru/Projects/Marshmallow/companion-shell/TrayCollectionContent.qml) 트레이 팝업/서브메뉴, Dock 버블 메뉴([ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml)).

---

### 3.4 데드존 제로 (Zero Dead-Zone) & 화면 모서리 피츠의 법칙 (Fitts's Law)

1. **데드존 제로 (Padding inside Hitbox, Never Margin between Hitboxes)**:
   - 시각적으로는 버튼들 사이에 `8px` 또는 `12px`의 틈이 있어야 깔끔하다.
   - 하지만 `RowLayout { spacing: 8 }` 구조에서는 그 `8px` 틈을 클릭하면 **아무 일도 일어나지 않고**, 설상가상으로 뒤의 백드롭 탭 닫기가 발동해 팝오버/시트가 통째로 닫히는 치명적 UX 사고가 난다!
   - **원칙**: 인접 컨트롤의 **시각적 박스(`background`)는 `inset: spacing / 2`로 안쪽에 그려 여백을 유지**하되, **실제 입력 히트박스(`Button` / `MouseArea` / `TapHandler`)는 `spacing: 0`으로 서로 맞닿아 빈틈이 0px**이 되도록 설계한다.
   - 예시: [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml)의 `RoundButton` 나열, `Segmented.qml` 세그먼트 간 틈, `Controls.qml` 퀵 토글 타일 사이 틈, Dock 앱 아이콘 사이 틈(현재 Dock 아이콘 사이 틈 클릭 시 `dock` 닫힘 위험 방지).

2. **피츠의 법칙(Fitts's Law) 무한 가장자리 활용**:
   $$T = a + b \log_2\!\left(1 + \frac{D}{W}\right)$$
   화면의 네 모서리(0,0 등)와 네 가장자리($y=0$, $y=H-1$, $x=0$, $x=W-1$)는 커서가 물리적 화면 경계에 막혀 더 이상 지나칠(overshoot) 수 없으므로 유효 타깃 폭 $W \to \infty$, 이동 시간 $T$가 극단적으로 짧아진다.
   - **Marshmallow 적용 규칙**:
     - 상단 칩(`leadButton`, `status`), 상단 아일랜드 트리거, 하단 Dock 핫존/아이콘, 시트 상단 닫기 그립은 **시각적 여백(`topMargin: 6~8px`)이 있더라도 입력 히트 영역(`anchors.top: parent.top` / `bottom: parent.bottom`)은 반드시 물리적 화면 끝단 `0px`까지 뻗어야** 한다.
     - 마찬가지로 화면 모서리(`0,0`, `W,0`)에 위치한 창 닫기/런처/상태칩은 모서리 `1px`을 클릭했을 때 정확히 히트되어야 한다(둥근 창 모서리 클리핑으로 인해 `(0,0)` 코너 클릭이 빈 데스크톱으로 새지 않도록 주의!).

---

## 4. 피드백 · 청각/촉각 대용 · 상태 전환의 미세한 배려 및 마시멜로 정체성 번역

### 4.1 지연 스켈레톤/스피너 임계값 (Anti-Flicker Delay Threshold)

Jakob Nielsen의 응답 시간 3임계값(`100ms` 즉각 / `1s` 흐름 유지 / `10s` 이탈)과 Apple HIG Loading 원칙을 결합한 **비동기 피드백 상태 머신**:

| 경과 시간 | 상태 | 사용자 체감 & 렌더링 규칙 |
| :--- | :--- | :--- |
| **`0 ~ 200ms`** | `PendingSilent` | **스피너/스켈레톤 절대 노출 금지.** 캐시 히트·로컬 D-Bus/IPC·빠른 Rust 쿼리가 이 안에 끝나면 깜빡임(flicker) 없이 곧바로 결과 표시. |
| **`200ms ~ 500ms`** | `IndicatorShown` | `200ms` 경과 시 페이드인(`120ms`). **최소 체류 시간(Minimum Dwell `= 350ms`)** 보장: `210ms`에 스피너가 뜨고 `220ms`에 완료됐더라도 `560ms`까지 자연스럽게 유지 후 교차 페이드해야 1~2프레임 번쩍임(flash)을 막는다. |
| **`500ms ~`** | `SkeletonOrProgress` | 단순 회전 스피너 대신 최종 레이아웃 윤곽을 닮은 펄스 스켈레톤 또는 확정 진행률(`known progress`)로 전환. |

**Marshmallow 적용**: `WeatherWidget.qml`, `AppLab.qml`, `PairingPanel.qml`, `RemotePanel.qml`, `Launcher.qml` 검색/아이콘 로드 및 Rust `services.rs` 비동기 호출 래퍼(`DelayedBusy.qml` 공용 컴포넌트 1개 도입).

---

### 4.2 낙관적 UI + 조용한 롤백 & 포커스 복원 · 닫기 직후 유예 보호

1. **낙관적 UI + 조용한 롤백 (Optimistic UI + Quiet Rollback)**:
   - Marshmallow의 [LevelBar.qml:35-55](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml#L35-L55)는 이미 모범적인 구현을 보여준다: 드래그/조작 즉시 UI를 갱신하고 `unconfirmed` 큐와 `echoWait(2500ms)`로 백엔드 응답을 기다리며, 과거 쓰기의 지연 에코(late echo)가 현재 손을 뗀 값을 되돌리지 못하게 막는다.
   - 이를 Wi-Fi/Bluetooth 토글, 알림 차단, 미디어 재생/일시정지, 창 배치 등 셸 전반의 `OptimisticAction` 패턴으로 승격한다:
     - 클릭 즉시 토글/상태 전환 + 스프링 피드백.
     - 실패/타임아웃 시 에러 모달 팝업으로 작업을 끊지 않고 **원래 상태로 부드럽게 되감는(rollback) 애니메이션 + 미세한 좌우 흔들림(subtle horizontal shake `±4px`) + 아일랜드/토스트 1줄 설명**("연결할 수 없음 — 되돌림").

2. **포커스 복원 & 닫기 직후 유예 보호 (Focus-Return Grace)**:
   - **포커스 복원**: 런처(`Launcher.qml`), 제어 센터, 모달 다이얼로그, 컨텍스트 메뉴가 열릴 때 직전 포커스 ID(`focusReturnKey` + 셸 내부 컨트롤의 경우 `lastFocusedItem` 약한 참조)를 저장하고, 닫힐 때 원래 위치로 포커스를 되돌린다.
   - **닫기 직후 유예 보호 (Focus-Return Grace)**: 현재 [ScreenShell.qml:106, 246](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml#L106)과 [CaptureSurface.qml:14, 21](file:///home/choru/Projects/Marshmallow/companion-shell/CaptureSurface.qml#L14)에 `releaseHold` / `focusReturning` 가드가 이미 존재한다!
   - **확장해야 할 마이크로 디테일**: 사용자가 모달/시트를 Esc나 바깥 클릭으로 닫은 직후 `150ms ~ 250ms`의 **유예 보호 창(grace window)** 동안:
     1. 모달 닫힘 애니메이션 중에 하단 창이나 백드롭 요소로 잘못 전달되는 우발적 클릭/호버 툴팁을 억제(또는 닫기 클릭의 잔여 `MouseRelease` 전파 차단).
     2. Wayland 컴포지터(`niri.rs`, `kwin.rs`, `wayfire.rs`, `labwc.rs`)에서 셸 레이어가 키보드 포커스를 내려놓는 과도기 동안 상단 패널의 `activeAppId`나 창 상태 칩이 "빈 데스크톱 $\to$ 원래 앱"으로 1프레임 깜빡이는 현상(`focus flicker`)을 `releaseHold`로 완전 봉쇄한다.

3. **청각/촉각의 시각·물리적 대용 (Desktop Micro-Haptics)**:
   - 스마트폰 Taptic Engine이 없는 데스크톱/노트북 환경에서 Apple macOS의 Force Touch 감각과 동등한 손맛을 주려면:
     - **시각적 미세 틱(Visual Micro-Detent)**: 슬라이더가 `0%`, `50%`, `100%`나 `stepSize` 눈금을 통과할 때 그립 막대가 **20ms 동안 `1.0 → 1.08` 펄스 확대** + 눈금 점(tick mark) 점등.
     - **선택적 저음역 UI 사운드(Optional Soft Tactile Sound)**: 사용자 opt-in으로 극도로 짧은(`15~35ms`), 로우패스 필터링된 부드러운 "폭신한 탭(marshmallow thump)" / "유리 틱" 오디오 피드백(시스템 볼륨 비례 + 방해금지 모드 자동 음소거).

---

### 4.3 마시멜로만의 해석: Apple 정체성 번역표

Marshmallow OS의 핵심 정체성은 **"차갑고 금욕적인 알루미늄·유리(Apple)"를 맹목 복제하는 것이 아니라, Apple 수준의 광학·물리 정밀도를 "말랑하고 따뜻한 디저트 데스크톱 + 사용자 커스터마이징" 영혼에 녹여내는 것**이다.

| Apple 원형 디테일 | Apple의 감성/목적 | Marshmallow OS 번역 스펙 ("말랑한 디저트 + 커스텀") |
| :--- | :--- | :--- |
| **Continuous Squircle** (`1.52866483`) | 날카로움 없는 매끈한 산업디자인 알루미늄/유리 | `SquircleSurface`를 모든 카드/버튼 표준으로 승격. 단, 사용자 `theme.surfaceRoundness`에 따라 둥근 사탕(`radius=24`)부터 말랑한 알약(`pill`)까지 $G^2$ 곡률을 유지하며 가변 스케일링. |
| **Dynamic Island 단일 모핑** | 하드웨어 컷아웃을 가리는 차가운 블랙 캡슐 | **Mallow Island**: 단순 검은 막대가 아니라 테마에 맞춘 `marshmallow`/`pudding`/`glass` 질감 + 끝단 0%/100% 스쿼시 탄성. |
| **iPadOS Lift & Specular** | 유리/메탈 표면의 정밀 포인터 반사 | **포인터-트래킹 스페큘러 + 4종 촉감 프리셋 (`pressResponse`)**: `squish`(마시멜로처럼 옆으로 살짝 퍼지며 눌림), `lift`(유리처럼 떠오름), `tilt`(스티커처럼 기울어짐), `classic`. 여기에 호버 자석 끌림(`PointerPull`)을 더해 "커서만 올려도 말랑하게 반응하는 버튼" 구현. |
| **Liquid Glass & Vibrancy** | 투명 굴절·광학 렌징 | **디저트 텍스처 + 대비 안전 스페큘러**: `surface-glass.frag`의 상좌측 림 하이라이트에 따뜻하게 틴트된 림(`accent` 반대편 반사광)을 결합하고, `milk`/`pudding`/`sorbet`/`jelly` 등 사용자가 고른 재질 위에서도 1px 헤어라인과 4.5:1 본문 대비를 자동 보전. |
| **WWDC 23 `(duration, bounce)`** | 예측 가능한 단일 스프링 문법 | **`말랑함(Soft/Bouncy)` · `쫀득함(Chewy/Snappy)` · `잔잔함(Calm/Smooth)`** 3단 마스터 프리셋으로 단순화하고, 내부적으로 `perceptualDuration`과 `bounce`를 `motion.js` 물리 엔진에 매핑(하위 40개 키는 Pro/Theme Studio용으로 유지). |
| **Haptic Detent / Sound** | Taptic Engine 물리 클릭 | 시각적 미세 펄스(0/50/100% 눈금 틱) + 사용자 끄기/켜기가 자유로운 25ms 저역폭 소프트 파우더/젤리 사운드. |

---

## 5. 마시멜로 즉시 적용 우선순위 (Top 10 High-ROI Micro-Details)

구현 난이도(Effort) 대비 사용자 체감 품질 상승폭(Perceived Craft ROI)이 가장 높은 10가지 작업을 순위별로 정리한다.

| 순위 | 마이크로 디테일 | 체감 ROI | 난이도 | 핵심 수정 대상 파일 |
| :---: | :--- | :---: | :---: | :--- |
| **1** | **고정폭 숫자 (`tnum` + 셀 폴백)** | ★★★★★ | 매우 낮음 | [Format.js](file:///home/choru/Projects/Marshmallow/companion-shell/Format.js), [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml), [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml), [MediaSeekBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MediaSeekBar.qml), [AdjustRow.qml](file:///home/choru/Projects/Marshmallow/companion-shell/AdjustRow.qml) |
| **2** | **1px 스페큘러 내부 림 + 다크모드 외곽 헤어라인** | ★★★★★ | 낮음 | [MaterialSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialSurface.qml), [MaterialDecoration.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialDecoration.qml), [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag) |
| **3** | **인접 컨트롤 데드존 제로 & 화면 모서리 Fitts 연장** | ★★★★☆ | 낮음 | [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml), [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml), [Segmented.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Segmented.qml), `Controls.qml` |
| **4** | **동심원 모서리 수학 공용 헬퍼 (`R_inner = R_outer - p`)** | ★★★★☆ | 낮음 | `design.js`, [Surface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Surface.qml), `Group.qml`, [PressSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PressSurface.qml) |
| **5** | **슬라이더 수직 거리 감속 Fine Scrubbing (`0.5×/0.25×/0.1×`)** | ★★★★★ | 중간 | [MediaSeekBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MediaSeekBar.qml), [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml), [AdjustRow.qml](file:///home/choru/Projects/Marshmallow/companion-shell/AdjustRow.qml) |
| **6** | **호버 마그네틱 `PointerPull` + 커서 추적 스페큘러 광택** | ★★★★★ | 중간 | [PointerPull.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PointerPull.qml), [PressSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PressSurface.qml), [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag) |
| **7** | **아일랜드 음량/밝기 0%·100% 끝단 스쿼시 & 콘텐츠 블러 크로스페이드** | ★★★★★ | 중간 | [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml), [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml) |
| **8** | **실시간 `pullProgress` 비례 배경 딤·블러·깊이 스케일(`1.0→0.96`) 램프** | ★★★★☆ | 중간 | [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml), [Surface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Surface.qml) |
| **9** | **Apple `1.52866483` Squircle 전역 통합 + Squircle SDF 셰이더** | ★★★★☆ | 중상 | [SquircleSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/SquircleSurface.qml), [MaterialSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialSurface.qml), [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag), [glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/glass.frag) |
| **10** | **감속 착지 예측 `project(v, 0.99/0.998)` + 메뉴 Safe Triangle + 지연 스피너(200ms)** | ★★★★☆ | 중상 | [motion.js](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js), [gesture.js](file:///home/choru/Projects/Marshmallow/companion-shell/gesture.js), [Launcher.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Launcher.qml), [TrayCollectionContent.qml](file:///home/choru/Projects/Marshmallow/companion-shell/TrayCollectionContent.qml) |

---

### Top 10 상세 구현 스펙 (QML / GLSL / JS / Rust)

#### #1. 고정폭 숫자 (`TabularText.qml` + `font.features`)
- **스펙**:
  - 모든 시계·타이머·퍼센트·탐색 시간 `Text`에 `font.features: ({ "tnum": 1 })` 우선 적용.
  - 신규 경량 컴포넌트 `TabularText.qml` 작성: `FontMetrics`로 `"0"`~`"9"` 중 최대 폭 `digitWidth`를 테마 폰트 변경 시 1회 산출. 폰트가 `tnum` 미지원이면 문자열을 문자 배열로 split해 숫자 글자만 `width: digitWidth; horizontalAlignment: Text.AlignHCenter`로 렌더링(Static 텍스트나 1회성 문장에는 미사용하여 오버헤드 0).
  - **검증**: `00:00`~`59:59` 10개 샘플(`11:11` vs `88:88`)의 `paintedWidth` / 각 자릿수 `x` 좌표 오차 `0.0px` 테스트.

#### #2. 물리 1px 스페큘러 내부 림 + 다크모드 외곽 헤어라인
- **스펙**:
  - `MaterialSurface.qml`에 `property bool specularRim: true` 추가.
  - 셰이더 경로(`gpuGlassSurface === true`)에서는 [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag)의 `rim` 감쇠를 `1.0 / dpr` 물리 픽셀 기준으로 보정하고(`uniform float dpr;`), 다크모드(`uniform float isDark;`) 시 `sdf ∈ [-1.0/dpr, 0.0]` 외곽 경계에 `vec3(0.0)`(alpha `0.50 * isDark`) 어두운 헤어라인을 1px 혼합한다.
  - 비-셰이더 경로(`Rectangle` / `Canvas`)에서는 내부 1px 상단 하이라이트(`Gradient`: 상단 `#ffffff` @ `0.42` light / `0.18` dark $\to$ 중앙 `0.0` $\to$ 하단 `0.06`) + 다크모드 외곽 `border.width: 1 / Screen.devicePixelRatio`, `border.color: Qt.rgba(0, 0, 0, 0.52)` 적용.
  - **검증**: `100%`, `125%`, `150%`, `200%` DPR에서 헤어라인 두께가 정확히 1~2 device px로 번짐 없이 출력되는지 확인.

#### #3. 데드존 제로 & Fitts 가장자리 연장
- **스펙**:
  - `Segmented.qml`, `Island.qml`의 액션 버튼 Row, Dock 버튼 컨테이너에서 버튼 간 `spacing`을 `0`으로 두거나 버튼의 `Item` 래퍼를 맞닿게 두고, 내부 시각 배경(`ActionSurface`, `PressSurface`)에만 `anchors.margins: 3` 또는 `4`를 적용.
  - `ScreenShell.qml`의 상단 `leadButton`/`status` 및 하단 Dock 트리거 `MouseArea`는 화면 끝단(`y = 0` 또는 `y = height`)까지 `anchors` 확장(시각 칩은 `topMargin: 6` 유지).
  - **검증**: QML 테스트에서 두 인접 버튼 정확히 중간 좌표 `(btn1.right + btn2.left) / 2` 클릭 시 백드롭 닫힘이 발생하지 않고 가까운 버튼이 응답하는지 assert.

#### #4. 동심원 모서리 헬퍼 (`Design.concentricRadius`)
- **스펙**:
  - `companion-shell/design.js`에 순수 함수 추가:
    ```js
    function concentricRadius(outerRadius, padding, width, height, floorRadius) {
        var floor = Number.isFinite(floorRadius) ? Math.max(0, floorRadius) : 4;
        var w = Number.isFinite(width) ? Math.max(0, width) : 0;
        var h = Number.isFinite(height) ? Math.max(0, height) : 0;
        var maxR = Math.min(w, h) / 2;
        if (maxR <= 0) return 0;
        return Math.min(maxR, Math.max(floor, outerRadius - padding));
    }
    ```
  - [Surface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Surface.qml#L134)의 `panelRadius`를 `(theme.surfaceRoundness ?? theme.radius) + pad`로 통일하고, 내부 `Group` / `ListRow` / `TouchButton`이 부모 `concentricRadius`를 상속받도록 연결.

#### #5. 슬라이더 Fine Scrubbing (`MediaSeekBar`, `LevelBar`, `AdjustRow`)
- **스펙**:
  - 공용 JS 헬퍼 `gesture.js`에 `scrubScale(verticalDistancePx)` 추가:
    ```js
    function scrubScale(verticalDistance) {
        var d = Math.abs(Number.isFinite(verticalDistance) ? verticalDistance : 0);
        if (d >= 156) return 0.10;
        if (d >= 96)  return 0.25;
        if (d >= 44)  return 0.50;
        return 1.00;
    }
    ```
  - 트래킹 시 절대 좌표 대신 `lastX` 대비 `dx`를 `scrubScale(mouse.y - trackCenterY)`로 곱해 누적.
  - 배율이 `1.0` 미만으로 내려갈 때 얇은 필 배지(`"1/2× 정밀"`, `"1/4× 미세"`, `"1/10× 초정밀"`)를 슬라이더 상단에 150ms 페이드로 띄움.
  - 드래그가 시작(`dragging === true`)되면 조상 스크롤을 잠그고(`acquireScrollLock()`), 손가락이 트랙 밖으로 180px 벗어나도 드래그를 취소하지 않음(`preventStealing: true`).

#### #6. 호버 마그네틱 `PointerPull` + 커서 추적 스페큘러 광택
- **스펙**:
  - [PointerPull.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PointerPull.qml)에 `HoverHandler { acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad }` 추가.
  - `hovered && !pressed`일 때 컨트롤 중심 기준 커서 변위를 `hoverLimit = Math.min(3.5, motion.follow * 0.55)` 이내로 매끄럽게 추종하며, `hoverLight: Qt.point(lx, ly)` (`0..1`) 출력.
  - [PressSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/PressSurface.qml)에 호버 시에만 켜지는 경량 방사형 광택 오버레이(또는 `surface-glass.frag` `uniform vec2 pointerPos` + `uniform float hoverPresence`) 연결. GPU 부하 0에 가깝고 `graphicsQuality === "simple"`에서는 비활성.

#### #7. 아일랜드 0%·100% 끝단 스쿼시 & 콘텐츠 블러 크로스페이드
- **스펙**:
  - [Island.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Island.qml):
    - `compactRow`와 `expandedContent`에 `layer.enabled: island.morphing && (theme.effectiveGraphicsQuality !== "simple")` 조건부 레이어(모핑이 끝나면 즉시 `layer.enabled = false`로 VRAM 회수!)와 `MultiEffect { blurEnabled: true; blur: ... }` 적용: 나가는 콘텐츠 `0 → 0.35` 블러, 들어오는 콘텐츠 `0.40 → 0` 블러.
    - 볼륨/밝기(`primaryKind === "volume"`)가 `0` 또는 `100` 경계에 도달할 때 `boundarySquash` 스프링 펄스(`xScale: 1 ± 0.045`, `yScale: 1 / sqrt(xScale)`) 실행.
  - [LevelBar.qml](file:///home/choru/Projects/Marshmallow/companion-shell/LevelBar.qml): `0%`/`100%` 오버드래그 시 `Motion.dragResponse`로 트랙 전체를 최대 `±5px` 탄성 신장(트랙 반대쪽 끝을 `Scale.origin.x`로 고정).

#### #8. 실시간 `pullProgress` 비례 배경 딤 · 블러 · 깊이 스케일 램프
- **스펙**:
  - [ScreenShell.qml](file:///home/choru/Projects/Marshmallow/companion-shell/ScreenShell.qml)의 `overlay` 백드롭 스크림과 데스크톱 컨텐츠 래퍼(`desktopLayer`)에 `readonly property real sheetProgress: content.item ? Math.max(0, Math.min(1, 1 - Math.abs(content.item.motionOffset) / Math.max(1, content.item.topDrop || 100))) : 0` (또는 `pullActive ? pullProgress : ...`) 연동.
  - 백드롭 딤 알파: `(dark ? 0.42 : 0.18) * smoothstep(0, 0.85, sheetProgress)`.
  - 하위 데스크톱 위젯/독 레이어 스케일: `1 - 0.035 * sheetProgress` (단 `motion.spatial`일 때만; 컴포지터 외부 앱 창 스케일은 Wayland IPC 스팸을 피하기 위해 셸 내부 레이어에 한정하거나, Rust `kwin.rs`/`niri.rs`/`wayfire.rs` 백엔드에서 native overview 프로토콜이 지원될 때만 opt-in 연동).

#### #9. Apple `1.52866483` Squircle 전역 통합 + Squircle SDF 셰이더
- **스펙**:
  - [SquircleSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/SquircleSurface.qml)의 2-세그먼트 제어점을 Apple `1.52866483` G2 테이블로 정밀화.
  - [MaterialSurface.qml](file:///home/choru/Projects/Marshmallow/companion-shell/MaterialSurface.qml)에서 `squircleEnabled` 플래그 또는 둥근 카드(`radius >= 12`)에 대해 `Rectangle` 대신 `SquircleSurface`(또는 border-image 9-patch 캐시 / `surface-glass.frag` 내 `sdSquircleBox` SDF) 선택 경로 제공.
  - **성능 주의**: `QtQuick.Shapes`를 모든 작은 리스트 행마다 띄우면 CPU 테셀레이션 비용이 증가하므로, 정적/대형 패널·아일랜드·시트·독은 `SquircleSurface` 또는 GPU SDF 셰이더(`sdSquircleBox`)를 쓰고, 반복 스크롤 리스트 내부 소형 버튼은 9-slice 텍스처 캐시 또는 SDF 셰이더를 사용한다.
  - [surface-glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/surface-glass.frag)와 [glass.frag](file:///home/choru/Projects/Marshmallow/companion-shell/shaders/glass.frag)의 `sdf` 함수를 `sdSquircleBox(..., 4.1)`로 통일 후 `shaders/bake.sh`로 `.qsb` 재컴파일.

#### #10. 감속 착지 예측기 + 메뉴 Safe Triangle + 지연 스피너 + Rust Wayland 포커스 유예
- **스펙**:
  - **JS 물리 ([motion.js](file:///home/choru/Projects/Marshmallow/companion-shell/motion.js))**:
    ```js
    // WWDC 2018 Fluid Interfaces exponential deceleration projection
    function projectPosition(current, velocityPxPerSec, decelerationRate) {
        var d = Number.isFinite(decelerationRate) ? Math.max(0.5, Math.min(0.9995, decelerationRate)) : 0.998;
        var v = Number.isFinite(velocityPxPerSec) ? velocityPxPerSec : 0;
        return current + (v / 1000) * d / (1 - d);
    }
    ```
    시트 열기/닫기(`d = 0.99`), 데스크톱 위젯/PiP 투척(`d = 0.998`)에서 착지 좌표로 최단 스냅 포인트 선택.
  - **Safe Triangle ([gesture.js](file:///home/choru/Projects/Marshmallow/companion-shell/gesture.js) + [Launcher.qml](file:///home/choru/Projects/Marshmallow/companion-shell/Launcher.qml) / [TrayCollectionContent.qml](file:///home/choru/Projects/Marshmallow/companion-shell/TrayCollectionContent.qml))**:
    `inSafeTriangle(p, anchor, submenuRect)` 기하 함수 + `300ms` 히스테리시스 타이머 추가.
  - **지연 스피너 (`DelayedBusy.qml`)**: `showDelayMs: 220`, `minDwellMs: 340` 계약으로 200ms 미만 작업 무깜빡임 보장.
  - **Rust 컴포지터 연동 ([companion-shell/standalone/rust/src/lib.rs](file:///home/choru/Projects/Marshmallow/companion-shell/standalone/rust/src/lib.rs), [ext_toplevel.rs](file:///home/choru/Projects/Marshmallow/companion-shell/standalone/rust/src/ext_toplevel.rs))**:
    셸 팝업/시트가 키보드 그랩을 반납할 때(`releaseHold`), 150ms 포커스 천이 구간 동안 Wayland `activated` 일시 공백(`None`)을 즉시 방출하지 않고 짧은 디바운스 후 직전 앱/새 앱이 확정되면 1회 방출하도록(단, 사용자가 명시적으로 바탕화면을 클릭한 경우는 즉시 반영) `ShellFocusGrace` 상태 가드를 보강한다.

---

### 부록: 주요 1차 참고 원전 (WWDC & 공식 문서)
1. **WWDC 2018 — *Designing Fluid Interfaces***: Interruptible animations, `project(v, decelerationRate)` (`0.998` / `0.99`), `rubberBand(offset, dimension, 0.55)`.
2. **WWDC 2020 — *Design for the iPadOS Pointer*** (Session 10640): Pointer Magnetism, Highlight vs. Lift Effects, Cursor-tracking Specular Highlight.
3. **WWDC 2023 — *Animate with Springs***: Perceptual `duration` & `bounce ∈ [-1, 1]` parameterization, `.smooth` / `.snappy` / `.bouncy`, velocity continuity across retargeting.
4. **WWDC 2025 — *Meet Liquid Glass* / *Build a SwiftUI app with the new design***: Concentricity (`R_outer = R_inner + padding`), Optical Lensing & Refraction, Dynamic Specular Highlights, Vibrancy contrast adaptation, Dynamic Island morph continuity.
5. **Apple Human Interface Guidelines (HIG)**: Optical Alignment, SF Pro Tabular Numerals (`tnum`), Progress Indicators & Skeletons, Dark Mode Hairlines & Depth Separation.
