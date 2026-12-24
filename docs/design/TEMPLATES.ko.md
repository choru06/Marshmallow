# 화면 조립 템플릿 (Templates & Screen Assembly Cookbook)

> **Marshmallow Human Interface Guidelines — 구현 부록**
> 상위 문서: [마시멜로 HIG 포털](../DESIGN.ko.md) · 규범: [기초](FOUNDATIONS.ko.md) · [모션](MOTION.ko.md) · [부품](COMPONENTS.ko.md) · [패턴·접근성](PATTERNS-AND-A11Y.ko.md) · [문구](UX-WRITING.ko.md) · 눌러 보기: [디자인 샌드박스](../스타일-가이드.html)

규범은 HIG 각 장에 있습니다. 이 문서는 **그 규범을 이미 지키고 있는 조각을 붙여 새 화면을 빨리 만드는 법**만 다룹니다. 규범과 이 문서가 어긋나면 규범이 맞습니다.

템플릿은 색을 하나도 갖고 있지 않습니다. 팔레트, 사용자 지정 강조·바탕색, 낮/밤, 모서리 둥글기, 글자 배율, 모션 레시피는 전부 `theme`에서 옵니다. 기본값(딸기우유)은 수많은 조합 가운데 하나일 뿐이므로, **기본값에서만 예쁜 화면은 미완성**입니다.

---

## 1. 템플릿 한눈에

위치: [`companion-shell/templates/`](../../companion-shell/templates)

| 템플릿 | 쓰는 자리 | 꼭 넣을 것 | 움직임 (Scale + Translate) |
| --- | --- | --- | --- |
| `MarshmallowSection` | 컨트롤 한 묶음을 담는 카드 | `title` (1~3어절) | 등장: `0.96 → 1` + 아래에서 `travel`만큼 오름, `order`로 순차 |
| `DisclosureSection` | 자세히·고급·진단처럼 접어 둘 내용 | `title`, 본문 | 펼침: `0.96 → 1` + 머리글 아래에서 내려옴 + 높이 |
| `InlineConfirmBar` | 초기화·삭제·로그아웃 전 제자리 확인 | `message`, `confirmText`, 평소 동작 줄 | 교체: 평소 줄은 줄며 가라앉고, 확인 줄은 `0.95 → 1`로 올라옴 |
| `StatusChip` | 저장 중 / 적용됨 / 저장 실패 | `status` | 등장: `0.9 → 1` + 위에서 내려옴, 상태가 바뀌면 글자가 한 번 튐 |
| `EmptyStateCard` | 목록·검색 결과가 비었을 때 | `message` (해요체 1줄), `actionText` | 마스코트가 먼저 내려앉고 문장·버튼이 뒤따라 오름 |
| `ScreenPageTemplate` | 새 화면 전체의 뼈대 | `title`, 본문 섹션 | 본문 ↔ 빈 상태 교체: `0.96` + `travel`, 바닥글 확인 내장 |

모든 템플릿 공통:

- **색·반경·글자·시간은 `theme`에서만** 가져옵니다. HEX, 고정 px 반경, 고정 ms를 새로 쓰지 않습니다.
- **누르는 곳은 `48×48` 이상**, `Enter`/`Return`/`Space`로 실행, `Esc`는 한 겹만 닫습니다.
- **투명도만 바뀌는 전환이 없습니다.** `움직임 줄이기`에서는 이동·크기 없이 `120ms` 이하 페이드, 애니메이션 끄기에서는 즉시 바뀝니다. 직접 분기할 필요가 없습니다.

---

## 2. 화면 청사진

### 2.1 화면 전체 — `ScreenPageTemplate`

```
╭──────────────────────────────────────────────╮
│ [←]  제목 (1~3어절)              ( 적용됨 ✓ ) │  머리글 · 48px · StatusChip
│                                              │
│ ╭─ MarshmallowSection ─────────────────────╮ │
│ │ ◉ 소리                            ( 35% ) │ │  제목 + 아이콘 + 배지
│ │ [ 조절 슬라이더 · 목록 행 · 버튼 … ]      │ │  본문: 컨트롤만
│ ╰──────────────────────────────────────────╯ │
│ ╭─ DisclosureSection ──────────────────────╮ │  ▲
│ │ 자세히                           3개   ›  │ │  │ 스크롤 본문
│ ╰──────────────────────────────────────────╯ │  ▼
│                                              │
│──────────────────────────────────────────────│
│ [            초기화             ]             │  바닥글 고정 · InlineConfirmBar
╰──────────────────────────────────────────────╯
```

비었을 때는 본문 자리가 통째로 바뀝니다.

```
│                  ( • ᴗ • )                   │  마스코트
│              아직 메모가 없어요               │  해요체 1줄
│               [  새 메모  ]                  │  복구 버튼 1개
```

### 2.2 접힘 → 펼침 — `DisclosureSection`

```
╭──────────────────────────────╮      ╭──────────────────────────────╮
│ 자세히              3개   ›  │  →   │ 자세히              3개   ⌄  │
╰──────────────────────────────╯      │ ┌ 0.96→1 · ↓slide · 높이 ──┐ │
                                      │ │ 목록 행 / 읽기값          │ │
                                      │ └──────────────────────────┘ │
                                      ╰──────────────────────────────╯
```

### 2.3 제자리 확인 — `InlineConfirmBar`

```
[ 평소 동작 줄 ]                       ╭──────────────────────────────╮
[      초기화      ]   ── 누름 ──▶     │ 모양을 처음으로 되돌립니다.  │
   ↓ 줄며 가라앉음                     │ 메모와 할 일은 그대로입니다. │
                                       │ [ 취소 ◀초점 ]   [ 초기화 ] │
                                       ╰──────────────────────────────╯
                                          ↑ 0.95→1 로 올라옴
```

### 2.4 상태 칩 — `StatusChip`

```
( ··· 저장 중… )   →   ( ✓ 적용됨 )  2.4초 뒤 스스로 물러남
                   ↘   ( ! 저장 실패 )  남아 있음 · 경고로 읽힘
```

---

## 3. 붙여 넣는 시작 코드

### 3.1 새 화면 (가장 빠른 길)

`companion-shell/` 안의 새 파일에 그대로 붙여 넣고 이름만 바꿉니다.

```qml
import QtQuick
import QtQuick.Layouts
import "templates"

ScreenPageTemplate {
    id: page
    required property var stateModel
    theme: stateModel.theme

    title: "메모"                       // 1~3어절. 시트가 이미 제목을 보여 주면 비웁니다.
    showBack: true
    onBackRequested: stateModel.openPage("controls")

    status: saveState                   // "", "saving", "applied", "failed"
    property string saveState: ""

    empty: notes.count === 0
    emptyMessage: "아직 메모가 없어요"   // 해요체 1줄
    emptyActionText: "새 메모"
    onEmptyAction: newNote()

    MarshmallowSection {
        theme: page.theme
        title: "오늘"
        badge: String(notes.count)
        order: 0
        // ListRow, AdjustRow, Segmented, TouchButton …
    }
    DisclosureSection {
        theme: page.theme
        title: "자세히"
        // 예외·고급 설정·읽기값은 여기로
    }

    confirmMessage: "메모를 모두 지웁니다. 되돌릴 수 없습니다."   // 무슨 일 + 영향 범위
    confirmText: "모두 지우기"                                    // 동작 이름. "확인" 금지
    onConfirmed: clearAll()
    footer: TouchButton {
        theme: page.theme
        Layout.fillWidth: true
        text: "모두 지우기"
        onClicked: page.askConfirm(this)   // this = 닫힌 뒤 초점이 돌아올 버튼
    }
}
```

시트에 올릴 때는 다른 화면처럼 `Surface.qml`의 페이지 목록에 등록합니다. 시트가 열리고 닫히는 움직임은 시트가 맡으므로 화면 안에서 다시 만들지 않습니다.

### 3.2 조각만 쓸 때

```qml
// 묶음 카드
MarshmallowSection { theme: t; title: "연결"; symbol: "wifi"; badge: "켜짐"; /* 컨트롤 */ }

// 접어 두는 영역
DisclosureSection { theme: t; title: "기기 정보"; summary: "정상"; /* 읽기값 */ }

// 저장 상태 (무음 저장 금지)
StatusChip { theme: t; status: saving ? "saving" : failed ? "failed" : done ? "applied" : "" }

// 빈 상태
EmptyStateCard { theme: t; message: "찾는 앱이 없어요"; actionText: "검색어 지우기"; onAction: clear() }

// 제자리 확인
InlineConfirmBar {
    id: ask
    theme: t
    message: "로그아웃하면 열린 창이 모두 닫힙니다."
    confirmText: "로그아웃"
    timeoutMs: 15000                     // 답이 없으면 스스로 취소
    onConfirmed: logout()
    TouchButton { theme: t; text: "로그아웃"; onClicked: ask.ask(this) }
}
```

### 3.3 저장 흐름 한 벌

```qml
function save() {
    page.saveState = "saving";
    theme.setOption(key, value);
}
Connections {
    target: page.theme
    function onOptionsSaved() { page.saveState = "applied"; }
    function onOptionsSaveFailed() {
        page.saveState = "failed";       // 칩은 남고, 경고로 읽힙니다
        control.value = appliedValue;    // 컨트롤을 실제 적용 값으로 되돌립니다
    }
}
```

칩은 **상태**만 말합니다. 실패했을 때의 `무슨 일 + 다음 행동` 문장과 `다시 시도` 버튼은 칩 옆이나 바로 아래에 따로 둡니다.

---

## 4. 토큰 치트시트

| 필요한 것 | 쓰는 토큰 | 쓰지 않는 것 |
| --- | --- | --- |
| 시트·화면 바탕 | `theme.paper` | `"#FFF8F8"` 같은 HEX |
| 카드·쉬는 버튼 면 | `theme.card` | 흰색·회색 직접 지정 |
| 선택·켜짐·배지 면 | `theme.tint` (글자는 `theme.ink`) | 강조색을 옅게 직접 섞기 |
| 1차 동작·초점·실패 칩 | `theme.berry` (글자는 `theme.paper`) | 화면에 강조 버튼 2개 이상 |
| 본문 / 보조 글자 | `theme.ink` / `theme.secondary` | 투명도로 글자 흐리기 |
| 구분선 | `theme.stroke` | 카드 외곽 테두리 |
| 모서리 | `theme.surfaceRoundness`, 알약은 `height / 2` | `radius: 16` 고정 |
| 글자 크기 | `theme.typeScale.caption / control / body / section` | `font.pixelSize: 15` 고정 |
| 서체 | `theme.fontFamily` + `theme.fontAxes(weight)` | 서체 이름 직접 지정 |
| 간격 | `Design.spacing[0…6]` = `4 8 12 16 24 32 48` | 7, 13 같은 임의 값 |
| 터치 최소 | `Design.touchTarget` (`48`) | 시각 크기에 맞춘 작은 입력 영역 |
| 시간·곡선 | `MotionStyle { channel: "controls" }`의 `duration(role)`, `bezierCurve(role)` | `duration: 200`, `Easing.OutCubic` 고정 |

안쪽 반경은 `바깥 반경 − 여백`을 따릅니다. 템플릿 안에 넣은 `TouchButton`은 기본 반경을 그대로 두면 됩니다.

---

## 5. 직접 만들 때의 움직임 레시피

템플릿으로 안 되는 전환을 직접 짤 때는 이 한 벌을 그대로 씁니다. 하나의 `reveal`(0→1)이 크기·위치·높이·투명도를 함께 끕니다.

```qml
MotionStyle { id: motion; theme: root.theme; channel: "controls" }

property real reveal: open ? 1 : 0
readonly property real shown: Math.max(0, Math.min(1, reveal))   // 높이·투명도는 넘치지 않게
Behavior on reveal {
    enabled: motion.duration("enter") > 0
    NumberAnimation {
        duration: motion.duration(root.open ? "enter" : "exit")
        easing.type: motion.easing(root.open ? "enter" : "exit")
        easing.bezierCurve: motion.bezierCurve(root.open ? "enter" : "exit")
    }
}

// 그리는 쪽
opacity: motion.fade ? shown : 1
transform: [
    Scale { origin.y: 0; xScale: motion.spatial ? 0.96 + 0.04 * reveal : 1; yScale: xScale },
    Translate { y: motion.spatial ? (1 - reveal) * Math.min(12, motion.travel) : 0 }
]
```

| 설정 | `motion.spatial` | `motion.duration("enter")` | 결과 |
| --- | --- | --- | --- |
| 일반 | `true` | 레시피 값 | 크기 + 위치 + 보조 페이드 |
| 움직임 줄이기 | `false` | `≤ 120` | 페이드만 |
| 애니메이션 끄기 | `false` | `0` | 즉시 |

- 기준점은 **나온 곳**입니다. 머리글 아래에서 펼치면 `origin.y: 0`, 바닥글에서 올라오면 `origin.y: height`.
- 바뀌는 것은 **그리는 면**뿐입니다. 입력 영역과 레이아웃 크기를 줄이지 않습니다(높이 펼침 제외).
- 닫기는 열기보다 짧습니다(`"exit"`).

---

## 6. 문구 예산

| 자리 | 예산 | 예 |
| --- | --- | --- |
| 화면·섹션·접힘 제목 | 1~3어절 | `소리`, `기기 정보` |
| 버튼·타일 | 1~3어절, 동작 이름 | `새 메모`, `모두 지우기` |
| 배지·요약 | 값 하나 | `35%`, `3개`, `켜짐` |
| 목록 행 보조 설명 | 없거나 1줄 | — |
| 빈 상태 | 해요체 1줄 + 버튼 1개 | `아직 메모가 없어요` |
| 상태 칩 | 2어절 이내 | `저장 중…`, `적용됨`, `저장 실패` |
| 확인 문장 | 합니다체 1~2문장: 무슨 일 + 영향 범위 | `모양을 처음으로 되돌립니다. 메모와 할 일은 그대로입니다.` |
| 오류 | 합니다체: 무슨 일 + 다음 행동 | `저장하지 못했습니다. 다시 시도하세요.` |

- 설명 문단이 필요해 보이면 먼저 **미리보기·스와치·아이콘·실시간 값**으로 바꿀 수 있는지 봅니다.
- 그래도 남는 예외·주의는 `DisclosureSection { title: "자세히" }` 안으로 보냅니다.
- `MarshmallowSection`과 `DisclosureSection`의 `withinCopyBudget`이 `false`면 제목이 3어절을 넘은 것입니다.

---

## 7. 키보드·화면 읽기 도구 계약

| 템플릿 | 키보드 | 읽히는 내용 |
| --- | --- | --- |
| `MarshmallowSection` | (안쪽 컨트롤이 받음) | 묶음, 이름 = 제목 |
| `DisclosureSection` | 머리글: `Enter`/`Return`/`Space` 여닫기 · 본문 안 `Esc`: 접고 머리글로 초점 | `제목, 요약, 펼치기/접기` |
| `InlineConfirmBar` | 열리면 초점 = `취소` · `Esc` 취소 · 닫히면 부른 버튼으로 초점 | 경고, 이름 = 확인 문장 |
| `StatusChip` | 없음 (버튼 아님) | 실패는 경고, 그 밖은 일반 글 |
| `EmptyStateCard` | 버튼: `Enter`/`Return`/`Space` | 묶음, 이름 = 문장 |
| `ScreenPageTemplate` | `Esc`: 확인 닫기 → `backRequested` → (없으면 시트로 넘김) | 제목 = 머리글 |

`Esc`는 처리할 것이 없으면 이벤트를 넘기므로, 시트의 `하위 페이지 뒤로 → 시트 닫기` 순서가 그대로 이어집니다.

---

## 8. 자주 쓰는 조립

| 만들 화면 | 조립 |
| --- | --- |
| 설정 화면 | `ScreenPageTemplate` + `MarshmallowSection` 2~4개 + 맨 아래 `DisclosureSection("자세히")` + 머리글 `status` + 바닥글 `초기화` |
| 목록 화면 (메모·할 일) | `ScreenPageTemplate` + `empty` + `MarshmallowSection` 안에 `ListRow` + 바닥글 `모두 지우기` |
| 기기 상태 | `MarshmallowSection`(실시간 값은 `badge`) + `DisclosureSection("기기 정보와 문제 해결")` 기본 접힘 |
| 꾸미기 | `MarshmallowSection` 안에 스와치·미리보기 먼저, HEX 입력은 `DisclosureSection` 안, 저장은 `StatusChip` |
| 세션·전원 | 바닥글 `InlineConfirmBar` + `timeoutMs` |

---

## 9. 병합 전 체크리스트

| ✓ | 확인 | 게이트 |
| --- | --- | --- |
| ☐ | HEX·고정 반경·고정 글자 크기·고정 ms가 새로 생기지 않았다 | G10 · G12 |
| ☐ | 다른 팔레트, 사용자 지정 강조·바탕색, 밤, 둥글기 최소·최대에서 봤다 | G12 |
| ☐ | 글자 배율 최대에서 잘림·겹침이 없다 | G5 |
| ☐ | 누르는 곳이 모두 `48×48` 이상이다 | G5 |
| ☐ | 마우스 없이 `Tab` · `Enter` · `Space` · `Esc`만으로 끝까지 쓸 수 있다 | G6 |
| ☐ | 확인이 열리면 초점이 `취소`에, 닫히면 부른 버튼에 있다 | G6 |
| ☐ | 투명도만 바뀌는 전환이 없고, 움직임 줄이기에서는 움직이지 않는다 | G3 |
| ☐ | 저장마다 `저장 중 → 적용됨 / 저장 실패`가 보이고 실패 시 값이 되돌아간다 | G7 |
| ☐ | 제목·버튼이 1~3어절이고 상시 노출된 설명 문단이 없다 | G11 |
| ☐ | 기능·오류는 합니다체, 빈 상태만 해요체다. 금지 기술 용어가 없다 | G8 |
| ☐ | 마스코트가 오류·확인 자리에 없다 | [기초 §1.6.2](FOUNDATIONS.ko.md#162-마스코트-문법) |

### 빠른 확인 방법

- **브라우저**: [디자인 샌드박스](../스타일-가이드.html)에서 팔레트·사용자 색·낮/밤·둥글기·글자 배율·움직임 줄이기를 바꿔 가며 같은 조각을 눌러 봅니다. 대비 배지가 `AA`를 벗어나면 그 색 조합에서 글자가 흐린 것입니다.
- **실제 부품**: `python3 tests/shell_components.py`로 기존 부품 검사를 돌리고, 새 화면은 `tests/qml/`의 다른 묶음처럼 `TestTheme`으로 올려 경고 0건인지 봅니다.
