// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "RandomPick.js" as RandomPick

ToolPage {
    id: tool
    objectName: "randomTool"
    required property var theme
    signal copyRequested(string text)
    // A function returning [0, 1). Tests replace it to replay exact draws.
    property var rng: Math.random
    property string mode: "numbers"
    property string itemAction: "pick"
    property string chance: "dice"
    property int sides: 6
    property bool allowRepeats: false
    property bool deduplicateItems: false
    // The last draw. Inputs do not redraw on their own: a result only changes
    // when the person asks for a new one.
    property var result: null
    property int draws: 0
    readonly property bool counting: !(mode === "items" && itemAction === "order")
    readonly property var preparedItems: RandomPick.prepareItems(itemsField.text, deduplicateItems)
    readonly property int itemCount: preparedItems.items.length
    readonly property string actionText: mode === "items" ? (itemAction === "order" ? "순서 섞기" : itemAction === "groups" ? qsTr("팀 나누기") : "뽑기")
        : mode === "chance" ? (chance === "coin" ? "던지기" : "굴리기") : "뽑기"
    readonly property string announcement: !result ? ""
        : result.ok ? "뽑기 결과 " + result.text.replace(/\n/g, ", ") + (result.detail ? ", " + result.detail : "")
        : result.error
    onModeChanged: result = null
    onItemActionChanged: result = null
    onChanceChanged: result = null
    onDeduplicateItemsChanged: result = null
    readonly property bool composing: (mode === "numbers" && (minField.inputMethodComposing || maxField.inputMethodComposing))
        || (mode === "items" && itemsField.inputMethodComposing) || (counting && countField.inputMethodComposing)

    function invalidateTeams() {
        if (mode === "items" && itemAction === "groups") result = null;
    }
    // Never retain a copyable result when the active roster is known incomplete.
    onPreparedItemsChanged: if (mode === "items" && preparedItems.truncated) result = null;
    readonly property bool drawAvailable: visible && enabled && !composing
        && Window.visibility !== Window.Hidden && Window.visibility !== Window.Minimized
    // Only fields used by the active recipe belong to the draw. The same
    // value returning after a change must not resurrect an old contact.
    readonly property var drawInputs: drawAvailable ? {
        mode: mode,
        itemAction: mode === "items" ? itemAction : "",
        chance: mode === "chance" ? chance : "",
        min: mode === "numbers" ? minField.text : "",
        max: mode === "numbers" ? maxField.text : "",
        count: counting ? countField.text : "",
        items: mode === "items" ? itemsField.text : "",
        repeats: mode === "numbers" && allowRepeats,
        deduplicate: mode === "items" && deduplicateItems,
        sides: mode === "chance" && chance === "dice" ? sides : 0,
        rng: rng
    } : null
    property double drawGeneration: 0
    property bool drawing: false
    onDrawInputsChanged: drawGeneration += 1
    function drawIntent() { return drawGeneration; }
    function draw(expected) {
        if (drawing || !drawInputs || (expected !== undefined && expected !== drawGeneration)) return false;
        const observed = drawGeneration;
        const input = drawInputs;
        drawing = true;
        try {
            const next = input.mode === "numbers"
                ? RandomPick.pickNumbers(input.min, input.max, input.count, input.repeats, input.rng)
                : input.mode === "items"
                    ? (input.itemAction === "order" ? RandomPick.shuffleItems(input.items, input.rng, input.deduplicate)
                        : input.itemAction === "groups" ? RandomPick.groupItems(input.items, input.count, input.rng, input.deduplicate)
                        : RandomPick.pickItems(input.items, input.count, input.rng, input.deduplicate))
                    : input.chance === "coin" ? RandomPick.flipCoins(input.count, input.rng)
                        : RandomPick.rollDice(input.count, input.sides, input.rng);
            if (observed !== drawGeneration || !drawInputs) return false;
            result = next;
            draws++;
            if (next.ok) resultEntry.replay();
            // Announce every accepted draw, including the same number.
            Accessible.announce(announcement);
            return true;
        } finally {
            drawing = false;
        }
    }

    MotionStyle { id: resultMotion; theme: tool.theme; channel: "controls" }
    MotionTransition {
        id: resultEntry
        objectName: "randomResultTransition"
        visible: false
        style: resultMotion
        animateOnCompleted: false
        presentationActive: tool.visible && resultCard.visible
        entryScale: resultMotion.spatial ? 0.94 : 1
        entryX: 0
        entryY: Math.min(10, resultMotion.travel)
    }

    ToolChoice {
        objectName: "randomMode"
        theme: tool.theme
        label: "뽑기 방식"
        model: [{id: "numbers", label: "숫자"}, {id: "items", label: "항목 · 제비뽑기"}, {id: "chance", label: "주사위 · 동전"}]
        currentIndex: ["numbers", "items", "chance"].indexOf(tool.mode)
        onActivated: index => tool.mode = ["numbers", "items", "chance"][index]
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: tool.mode === "numbers"
        spacing: 8
        ToolLabel { theme: tool.theme; text: "범위 (양 끝 포함)" }
        RowLayout {
            Layout.fillWidth: true
            spacing: 8
            ToolField { id: minField; objectName: "randomMin"; theme: tool.theme; label: "최솟값"; text: "1"; maximumLength: 16; inputMethodHints: Qt.ImhFormattedNumbersOnly }
            Text { text: "~"; color: tool.theme.secondary; font.family: tool.theme.fontFamily; font.pixelSize: 20; Accessible.ignored: true }
            ToolField { id: maxField; objectName: "randomMax"; theme: tool.theme; label: "최댓값"; text: "100"; maximumLength: 16; inputMethodHints: Qt.ImhFormattedNumbersOnly }
        }
        TouchButton {
            objectName: "randomAllowRepeats"
            theme: tool.theme
            Layout.fillWidth: true
            text: tool.allowRepeats ? "✓ 중복 허용" : "중복 허용"
            plain: !tool.allowRepeats
            accent: tool.allowRepeats
            Accessible.role: Accessible.CheckBox
            Accessible.checkable: true
            Accessible.checked: tool.allowRepeats
            onClicked: tool.allowRepeats = !tool.allowRepeats
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: tool.mode === "items"
        spacing: 8
        TextArea {
            id: itemsField
            objectName: "randomItems"
            onTextChanged: tool.invalidateTeams()
            onInputMethodComposingChanged: if (inputMethodComposing) tool.invalidateTeams()
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(120, implicitHeight)
            padding: 14
            wrapMode: TextEdit.Wrap
            selectByMouse: true
            // Tab moves to the next control; Enter starts a new entry.
            KeyNavigation.priority: KeyNavigation.BeforeItem
            Keys.onTabPressed: event => { nextItemInFocusChain(true).forceActiveFocus(Qt.TabFocusReason); event.accepted = true; }
            Keys.onBacktabPressed: event => { nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason); event.accepted = true; }
            placeholderText: "한 줄에 하나씩, 또는 쉼표로 나눠 입력하세요"
            color: tool.theme.ink
            placeholderTextColor: tool.theme.secondary
            selectionColor: tool.theme.berry
            selectedTextColor: tool.theme.paper
            font.family: tool.theme.fontFamily
            font.variableAxes: tool.theme.fontAxes(Font.Normal)
            font.pixelSize: tool.theme.typeScale.body
            Accessible.name: "뽑을 항목"
            Accessible.description: "줄바꿈이나 쉼표로 나눕니다. 빈 항목은 뺍니다."
            background: Rectangle {
                radius: 14
                color: tool.theme.card
                border.color: itemsField.activeFocus ? tool.theme.berry : tool.theme.stroke
                border.width: itemsField.activeFocus ? 2 : 1
            }
        }
        ToolLabel {
            objectName: "randomItemCount"
            theme: tool.theme
            text: tool.preparedItems.truncated
                ? qsTr("최대 %1개 초과 · 전체 명단을 줄여야 추첨할 수 있습니다.").arg(RandomPick.MAX_ITEMS)
                : "항목 " + tool.itemCount + "개"
        }
        TouchButton {
            objectName: "randomDeduplicate"
            theme: tool.theme
            Layout.fillWidth: true
            text: tool.deduplicateItems ? qsTr("✓ 동일 항목 제외") : qsTr("동일 항목 제외")
            accent: tool.deduplicateItems
            plain: !tool.deduplicateItems
            Accessible.role: Accessible.CheckBox
            Accessible.checkable: true
            Accessible.checked: tool.deduplicateItems
            onClicked: tool.deduplicateItems = !tool.deduplicateItems
        }
        ToolLabel {
            theme: tool.theme
            visible: tool.preparedItems.duplicates > 0 || tool.itemAction === "groups"
            text: tool.preparedItems.duplicates > 0
                ? qsTr("동일 항목 %1개 · %2").arg(tool.preparedItems.duplicates)
                    .arg(tool.deduplicateItems ? qsTr("제외됨") : tool.itemAction === "groups" ? qsTr("팀 나누기 전에 확인 필요") : qsTr("각각 별도 추첨권"))
                : qsTr("모든 항목을 무작위로 섞어 팀별 인원 차이를 최대 1명으로 맞춥니다.")
        }
        ToolChoice {
            objectName: "randomItemAction"
            theme: tool.theme
            label: "항목으로 할 일"
            model: [{id: "pick", label: "몇 개 뽑기"}, {id: "order", label: "순서 섞기 · 순번 정하기"}, {id: "groups", label: qsTr("팀 나누기")}]
            currentIndex: ["pick", "order", "groups"].indexOf(tool.itemAction)
            onActivated: index => tool.itemAction = ["pick", "order", "groups"][index]
        }
    }

    RowLayout {
        Layout.fillWidth: true
        visible: tool.mode === "chance"
        spacing: 8
        ToolChoice {
            objectName: "randomChance"
            theme: tool.theme
            label: "주사위 또는 동전"
            model: [{id: "dice", label: "주사위"}, {id: "coin", label: "동전"}]
            currentIndex: ["dice", "coin"].indexOf(tool.chance)
            onActivated: index => tool.chance = ["dice", "coin"][index]
        }
        ToolChoice {
            objectName: "randomSides"
            theme: tool.theme
            visible: tool.chance === "dice"
            label: "주사위 면 수"
            model: RandomPick.DICE_SIDES.map(n => ({id: n, label: n + "면"}))
            currentIndex: RandomPick.DICE_SIDES.indexOf(tool.sides)
            onActivated: index => tool.sides = RandomPick.DICE_SIDES[index]
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        visible: tool.counting
        spacing: 8
        ToolLabel {
            theme: tool.theme
            text: tool.mode === "items" && tool.itemAction === "groups" ? qsTr("팀 수 (2~100)") : tool.mode === "chance" ? (tool.chance === "coin" ? "동전 개수" : "주사위 개수") : "뽑을 개수"
        }
        ToolField {
            id: countField
            objectName: "randomCount"
            onTextChanged: tool.invalidateTeams()
            onInputMethodComposingChanged: if (inputMethodComposing) tool.invalidateTeams()
            theme: tool.theme
            label: tool.mode === "items" && tool.itemAction === "groups" ? qsTr("팀 수") : tool.mode === "chance" ? (tool.chance === "coin" ? "던질 동전 개수" : "굴릴 주사위 개수") : "뽑을 개수"
            text: "1"
            maximumLength: 4
            inputMethodHints: Qt.ImhDigitsOnly
        }
    }

    TouchButton {
        objectName: "randomDraw"
        theme: tool.theme
        Layout.fillWidth: true
        strong: true
        enabled: tool.drawAvailable
        text: tool.actionText
        label: tool.actionText + (tool.result ? ", 다시" : "")
        property var pressedIntent: undefined
        onPressed: pressedIntent = tool.drawIntent()
        onCanceled: pressedIntent = undefined
        onClicked: {
            const expected = pressedIntent === undefined ? tool.drawIntent() : pressedIntent;
            pressedIntent = undefined;
            tool.draw(expected);
        }
    }

    ToolResult {
        id: resultCard
        objectName: "randomResult"
        theme: tool.theme
        visible: tool.result !== null
        valid: !!tool.result && tool.result.ok
        value: valid ? tool.result.text : ""
        detail: valid ? tool.result.detail : ""
        error: tool.result && !tool.result.ok ? tool.result.error : ""
        // A shuffled order copies as the numbered list shown.
        copyValue: value
        transformOrigin: Item.Top
        scale: resultMotion.spatial ? resultEntry.poseScale : 1
        opacity: resultEntry.fadeAmount
        transform: Translate { y: resultMotion.spatial ? resultEntry.poseY : 0 }
        onCopyRequested: text => { if (tool.visible && tool.enabled && valid) tool.copyRequested(text); }
    }
}
