pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "app-icons" as Artwork
import "icons/Fluent.js" as Fluent
import "app-launch" as AppLaunch

ColumnLayout {
    id: library
    required property var stateModel
    readonly property var theme: stateModel.theme
    property string category: ""
    readonly property var categories: [
        ["", "전체"], ["Office", "사무"], ["Graphics", "그래픽"],
        ["AudioVideo", "미디어"], ["Network", "인터넷"], ["Development", "개발"],
        ["Game", "게임"], ["Utility", "도구"], ["Settings", "설정"]
    ]
    readonly property int categoryIndex: Math.max(0, categories.findIndex(item => item[0] === category))
    property var menuEntry: null
    property var menuSource: null
    property bool menuByKeyboard: false
    // A context menu anchored to the previous orientation must not cover a new tile.
    onWidthChanged: if (appMenu) appMenu.close()
    onHeightChanged: if (appMenu) appMenu.close()

    function chooseCategory(index, direction) {
        if (index < 0 || index >= categories.length || index === categoryIndex) return;
        appMenu.close();
        categoryEnter.stop();
        category = categories[index][0];
        gridFrame.settleOffset = theme.travel > 0 ? direction * Math.min(18, theme.travel) : 0;
        categoryEnter.restart();
        Qt.callLater(() => {
            const chip = categoryButtons.itemAt(index);
            if (!chip) return;
            filterStrip.contentX = Math.max(0, Math.min(filterStrip.contentWidth - filterStrip.width,
                chip.x < filterStrip.contentX ? chip.x : chip.x + chip.width > filterStrip.contentX + filterStrip.width
                ? chip.x + chip.width - filterStrip.width : filterStrip.contentX));
        });
    }
    function openAppMenu(entry, source, keyboard) {
        if (!entry) return;
        menuEntry = entry;
        menuSource = source;
        menuByKeyboard = keyboard === true;
        const point = source.mapToItem(library, source.width / 2, source.height);
        appMenu.x = Math.max(0, Math.min(width - appMenu.width, point.x - appMenu.width / 2));
        appMenu.y = Math.max(0, Math.min(height - appMenu.height, point.y + 8));
        appMenu.open();
        if (menuByKeyboard) Qt.callLater(() => appMenu.currentIndex = 1);
    }
    readonly property var entries: {
        const query = search.text.trim().toLocaleLowerCase();
        return Array.from(DesktopEntries.applications.values).filter(entry => {
            if (!entry || entry.noDisplay || (category && !entry.categories.includes(category))) return false;
            return !query || [entry.name, entry.genericName, entry.id, ...entry.keywords]
                .join(" ").toLocaleLowerCase().includes(query);
        }).sort((a, b) => a.name.localeCompare(b.name));
    }
    AppLaunch.AppLauncher { id: appLauncher; dark: library.theme.isDark === true }
    // The last few apps opened from here, newest first.
    readonly property var recents: {
        const apps = Array.from(DesktopEntries.applications.values);
        return (theme.recentApps || []).map(id => apps.find(entry => entry && entry.id === id && !entry.noDisplay)).filter(Boolean);
    }
    readonly property bool browsing: category === "" && search.text.trim() === ""
    // The search field also runs the shell's own actions: "타이머 10", "어둡게", "메모", "캡처".
    readonly property var actions: {
        const typed = search.text.trim().toLocaleLowerCase();
        if (typed.length === 0) return [];
        const s = stateModel;
        const found = [];
        const offer = (words, label, hint, symbol, run) => {
            if (found.length < 3 && words.some(word => word.startsWith(typed) || typed.startsWith(word)))
                found.push({label: label, hint: hint, symbol: symbol, run: run});
        };
        const minutes = /^(?:타이머\s*)?(\d{1,3})\s*분?$/.exec(typed);
        if (minutes && Number(minutes[1]) > 0 && Number(minutes[1]) <= 180)
            found.push({label: minutes[1] + "분 타이머 시작", hint: "타이머", symbol: "timer",
                        run: () => { s.shellTimer.start(Number(minutes[1])); s.page = ""; }});
        if (!minutes) offer(["타이머", "timer"], "5분 타이머 시작", "타이머", "timer", () => { s.shellTimer.start(5); s.page = ""; });
        offer(["집중", "focus"], "25분 집중 시작", "알림 팝업을 숨깁니다", "moon", () => { s.shellTimer.startFocus(25); s.page = ""; });
        offer(["메모", "memo", "note"], "메모 열기", "", "edit", () => s.openPage("memo"));
        offer(["제어", "설정", "control"], "제어 센터 열기", "", "configure", () => s.openPage("controls"));
        offer(["모양", "테마", "색", "theme"], "모양과 움직임 열기", "", "preferences-desktop-color", () => s.openPage("appearance"));
        offer(["달력", "calendar"], "달력 보기", "", "configure", () => { s.openPage("controls"); s.calendarOpen = true; });
        offer(["열린", "창", "window"], "열린 창 보기", "", "preferences-system-windows", () => s.openPage("windows"));
        if (s.notify) offer(["알림", "notification"], "알림 보기", "", "notifications", () => s.openPage("notifications"));
        if (s.captureReady) offer(["캡처", "스크린샷", "화면", "capture", "screenshot"], "화면 캡처", "사진 폴더에 저장", "camera", () => s.captureScreen());
        offer(["어둡게", "다크", "dark"], "어둡게 표시", "화면 모드", "moon", () => { theme.setOption("appearanceMode", "dark"); s.page = ""; });
        offer(["밝게", "라이트", "light"], "밝게 표시", "화면 모드", "video-display-brightness", () => { theme.setOption("appearanceMode", "light"); s.page = ""; });
        for (const name of theme.flavours) {
            const korean = theme.lightPalettes[name].name;
            offer([korean, name.toLocaleLowerCase()], korean + " 색으로 바꾸기", "색상", "preferences-desktop-color",
                  () => { theme.setOption("flavour", name); s.page = ""; });
        }
        return found;
    }
    // Plain arithmetic typed into the search field is answered in place.
    readonly property string answer: {
        const typed = search.text.trim().replace(/×/g, "*").replace(/÷/g, "/").replace(/,/g, "");
        // Digits, spaces and operators only, so nothing but arithmetic can reach the evaluator.
        if (!/^[\d\s.+\-*/()%^]{3,60}$/.test(typed) || !/\d\s*[+\-*/%^]\s*[\d(]/.test(typed)) return "";
        try {
            const value = Function("\"use strict\"; return (" + typed.replace(/\^/g, "**") + ");")();
            if (typeof value !== "number" || !Number.isFinite(value)) return "";
            return String(Math.round(value * 1e10) / 1e10);
        } catch (_) {
            return "";
        }
    }
    function launch(entry) {
        if (!entry) return;
        appLauncher.launch(entry, theme.styleApps, theme.flavour);
        if (/^[\w.-]{1,120}$/.test(entry.id)) {
            const recent = (theme.recentApps || []).filter(id => id !== entry.id);
            recent.unshift(entry.id);
            theme.setOption("recentApps", recent.slice(0, 7));
        }
        stateModel.page = "";
    }
    function isPinned(entry) {
        return !!entry && (theme.pinnedApps || []).includes(entry.id);
    }
    function togglePin(entry) {
        if (!entry) return;
        const pins = (theme.pinnedApps || []).slice();
        const at = pins.indexOf(entry.id);
        if (at >= 0) pins.splice(at, 1);
        else if (pins.length < 8) pins.push(entry.id);
        else {
            stateModel.actionMessage = "독에는 앱을 여덟 개까지 고정할 수 있습니다.";
            return;
        }
        theme.setOption("pinnedApps", pins);
    }
    function focusEntry(index) {
        if (grid.count === 0) return;
        const next = Math.min(grid.count - 1, Math.max(0, index));
        grid.currentIndex = next;
        grid.positionViewAtIndex(next, GridView.Contain);
        Qt.callLater(() => {
            const item = grid.itemAtIndex(next);
            if (item) item.focusButton();
        });
    }
    spacing: 16

    ParallelAnimation {
        id: categoryEnter
        NumberAnimation {
            target: gridFrame
            property: "settleOffset"
            to: 0
            duration: library.theme.duration(200)
            easing.type: Easing.OutCubic
        }
        NumberAnimation {
            target: gridFrame
            property: "opacity"
            from: library.theme.fades ? 0.72 : 1
            to: 1
            duration: library.theme.duration(160)
            easing.type: Easing.OutCubic
        }
    }
    Connections {
        target: library.theme
        function onTravelChanged() {
            if (library.theme.travel === 0) {
                // Grouped animations must be stopped through their owner.
                categoryEnter.stop();
                gridFrame.settleOffset = 0;
                gridFrame.opacity = 1;
            }
        }
        function onMotionEnabledChanged() {
            if (!library.theme.motionEnabled) {
                categoryEnter.stop();
                gridFrame.settleOffset = 0;
                gridFrame.opacity = 1;
            }
        }
    }

    component AppMenuItem: MenuItem {
        id: actionItem
        implicitHeight: 52
        leftPadding: 16
        rightPadding: 16
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.Normal)
        font.pixelSize: library.theme.typeScale.control
        background: Rectangle {
            radius: 12
            color: actionItem.down || actionItem.highlighted ? library.theme.pressed : "transparent"
        }
        contentItem: Text {
            text: actionItem.text
            textFormat: Text.PlainText
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
            font: actionItem.font
            color: actionItem.enabled ? library.theme.ink : library.theme.secondary
        }
    }
    Menu {
        id: appMenu
        objectName: "appContextMenu"
        parent: library
        popupType: Popup.Item
        width: Math.min(280, library.width)
        padding: 8
        modal: true
        dim: false
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            radius: 20
            color: library.theme.paper
            border.width: 1
            border.color: library.theme.stroke
            SurfaceShadow { anchors.fill: parent; z: -1; dark: library.theme.isDark; cornerRadius: 20 }
        }
        enter: Transition {
            NumberAnimation {
                property: "opacity"
                from: library.theme.fades ? 0 : 1
                to: 1
                duration: library.theme.duration(140)
                easing.type: Easing.OutCubic
            }
        }
        exit: Transition {
            NumberAnimation { property: "opacity"; to: library.theme.fades ? 0 : 1; duration: library.theme.duration(100) }
        }
        onClosed: {
            if (library.menuByKeyboard && library.menuSource)
                library.menuSource.forceActiveFocus(Qt.PopupFocusReason);
            library.menuSource = null;
        }
        AppMenuItem {
            enabled: false
            text: library.menuEntry ? library.menuEntry.name : ""
            Accessible.role: Accessible.Heading
        }
        AppMenuItem {
            objectName: "openAppAction"
            text: "앱 열기"
            onTriggered: library.launch(library.menuEntry)
        }
        AppMenuItem {
            objectName: "pinAppAction"
            text: library.isPinned(library.menuEntry) ? "독에서 빼기"
                : (library.theme.pinnedApps || []).length >= 8 ? "독이 가득 찼습니다 (8/8)" : "독에 고정"
            enabled: library.isPinned(library.menuEntry) || (library.theme.pinnedApps || []).length < 8
            onTriggered: library.togglePin(library.menuEntry)
        }
    }

    Shortcut {
        sequences: [StandardKey.Find]
        onActivated: search.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        TextField {
            id: search
            objectName: "appSearch"
            Layout.fillWidth: true
            Layout.preferredHeight: 56
            leftPadding: 54
            rightPadding: 20
            placeholderText: "앱 검색"
            Accessible.name: "앱 검색"
            Accessible.description: "앱 이름이나 키워드를 입력하세요."
            font.family: library.theme.fontFamily
            font.variableAxes: library.theme.fontAxes(Font.Normal)
            font.pixelSize: library.theme.typeScale.body
            color: library.theme.ink
            placeholderTextColor: library.theme.secondary
            selectByMouse: true
            background: PressSurface {
                theme: library.theme
                keyboardFocus: search.activeFocus && (search.focusReason === Qt.TabFocusReason
                    || search.focusReason === Qt.BacktabFocusReason || search.focusReason === Qt.ShortcutFocusReason)
                hovered: search.hovered
                curve: height / 2
            }
            ShellGlyph {
                theme: library.theme
                x: 20
                tone: library.theme.berry
                anchors.verticalCenter: parent.verticalCenter
                width: 22
                height: 22
                source: Qt.resolvedUrl("icons/search.svg")
            }
            Component.onCompleted: {
                forceActiveFocus(Qt.OtherFocusReason);
                if (library.stateModel.initialQuery) {
                    text = library.stateModel.initialQuery;
                    library.stateModel.initialQuery = "";
                }
            }
            Keys.onDownPressed: library.focusEntry(0)
            onTextChanged: appMenu.close()
            onAccepted: {
                if (inputMethodComposing) return;
                // An app that matches comes first. With none, Enter runs the first shell action.
                if (library.entries.length) library.launch(library.entries[0]);
                else if (library.actions.length) library.actions[0].run();
            }
        }
        TouchButton {
            theme: library.theme
            visible: search.text.length > 0
            text: "지우기"
            label: "검색어 지우기"
            onClicked: { search.clear(); search.forceActiveFocus(Qt.OtherFocusReason); }
        }
        TouchButton {
            theme: library.theme
            Layout.preferredWidth: 56
            Layout.preferredHeight: 56
            curve: 28
            symbol: "window-close"
            label: "앱 보관함 닫기"
            onClicked: library.stateModel.page = ""
        }
    }
    Flickable {
        id: filterStrip
        objectName: "categoryStrip"
        Layout.fillWidth: true
        Layout.preferredHeight: 58
        contentWidth: filters.implicitWidth
        contentHeight: height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        Row {
            id: filters
            y: 2
            spacing: 4
            Repeater {
                id: categoryButtons
                model: library.categories
                TouchButton {
                    required property var modelData
                    required property int index
                    objectName: "category-" + index
                    theme: library.theme
                    text: modelData[1]
                    accent: modelData[0] === library.category
                    Accessible.checkable: true
                    Accessible.checked: accent
                    plain: true
                    curve: height / 2
                    onActiveFocusChanged: if (activeFocus) {
                        if (x < filterStrip.contentX) filterStrip.contentX = x;
                        else if (x + width > filterStrip.contentX + filterStrip.width)
                            filterStrip.contentX = x + width - filterStrip.width;
                    }
                    onClicked: library.chooseCategory(index, index > library.categoryIndex ? 1 : -1)
                }
            }
        }
    }
    Button {
        id: sum
        visible: library.answer !== ""
        Layout.fillWidth: true
        implicitHeight: 76
        leftPadding: 24
        rightPadding: 24
        focusPolicy: Qt.StrongFocus
        Accessible.name: "계산 결과 " + library.answer + ", 누르면 복사"
        onClicked: {
            Quickshell.execDetached(["wl-copy", library.answer]);
            copied.restart();
        }
        Timer { id: copied; interval: 1600 }
        background: PressSurface {
            id: sumFace
            theme: library.theme
            pressed: sum.down
            hovered: sum.hovered
            keyboardFocus: sum.visualFocus
            curve: 24
        }
        contentItem: RowLayout {
            spacing: 12
            Text {
                text: "="
                color: library.theme.berry
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 28
            }
            Text {
                Layout.fillWidth: true
                text: library.answer
                elide: Text.ElideRight
                color: sumFace.foreground
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: 28
            }
            Text {
                text: copied.running ? "복사했습니다" : "누르면 복사"
                color: library.theme.secondary
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Normal)
                font.pixelSize: library.theme.typeScale.caption + 1
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: library.actions.length > 0
        spacing: 6
        Repeater {
            model: library.actions
            Button {
                id: act
                required property var modelData
                Layout.fillWidth: true
                implicitHeight: 60
                leftPadding: 20
                rightPadding: 20
                focusPolicy: Qt.StrongFocus
                Accessible.name: modelData.label
                Accessible.description: modelData.hint
                onClicked: modelData.run()
                background: PressSurface {
                    id: actFace
                    theme: library.theme
                    pressed: act.down
                    hovered: act.hovered
                    keyboardFocus: act.visualFocus
                    curve: 20
                }
                contentItem: RowLayout {
                    spacing: 14
                    ShellGlyph {
                        theme: library.theme
                        tone: library.theme.berry
                        source: Fluent.urlFor(act.modelData.symbol)
                        Layout.preferredWidth: 22
                        Layout.preferredHeight: 22
                    }
                    Text {
                        Layout.fillWidth: true
                        text: act.modelData.label
                        elide: Text.ElideRight
                        color: actFace.foreground
                        font.family: library.theme.fontFamily
                        font.variableAxes: library.theme.fontAxes(Font.Bold)
                        font.weight: Font.Bold
                        font.pixelSize: library.theme.typeScale.body
                    }
                    Text {
                        visible: text !== ""
                        text: act.modelData.hint
                        color: library.theme.secondary
                        font.family: library.theme.fontFamily
                        font.variableAxes: library.theme.fontAxes(Font.Normal)
                        font.pixelSize: library.theme.typeScale.caption + 1
                    }
                }
            }
        }
    }
    ColumnLayout {
        Layout.fillWidth: true
        visible: library.browsing && library.recents.length > 0
        spacing: 8
        Text {
            Layout.leftMargin: 4
            text: "최근"
            color: library.theme.secondary
            font.family: library.theme.fontFamily
            font.variableAxes: library.theme.fontAxes(Font.Normal)
            font.pixelSize: library.theme.typeScale.caption + 1
            Accessible.role: Accessible.Heading
        }
        Rectangle {
            Layout.fillWidth: true
            implicitHeight: 104
            radius: 24
            color: library.theme.card
            Flickable {
                id: recentScroll
                objectName: "recentAppsScroll"
                anchors.fill: parent
                anchors.margins: 8
                contentWidth: recentRow.implicitWidth
                contentHeight: height
                flickableDirection: Flickable.HorizontalFlick
                boundsBehavior: Flickable.StopAtBounds
                clip: true
                ScrollIndicator.horizontal: ScrollIndicator {}
                Row {
                    id: recentRow
                    height: recentScroll.height
                    Repeater {
                        model: library.recents
                        Button {
                            id: recent
                            required property var modelData
                            required property int index
                            objectName: "recentApp-" + index
                            width: Math.max(88, Math.min(148, Math.floor(recentScroll.width / Math.max(1, library.recents.length))))
                            height: parent.height
                            padding: 4
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData.name
                            Accessible.description: "길게 누르면 앱 메뉴를 엽니다."
                            onClicked: library.launch(modelData)
                            onPressAndHold: library.openAppMenu(modelData, recent, false)
                            Keys.onMenuPressed: library.openAppMenu(modelData, recent, true)
                            Keys.onPressed: event => {
                                if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
                                    library.openAppMenu(modelData, recent, true);
                                    event.accepted = true;
                                }
                            }
                            onActiveFocusChanged: if (activeFocus) {
                                if (x < recentScroll.contentX) recentScroll.contentX = x;
                                else if (x + width > recentScroll.contentX + recentScroll.width)
                                    recentScroll.contentX = x + width - recentScroll.width;
                            }
                            background: PressSurface {
                                id: recentFace
                                theme: library.theme
                                pressed: recent.down
                                hovered: recent.hovered
                                keyboardFocus: recent.visualFocus
                                baseColor: "transparent"
                                curve: 16
                            }
                            contentItem: Item {
                                transform: Translate { x: recentFace.contentOffsetX; y: recentFace.contentOffset }
                                Image {
                                    id: recentIcon
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    y: 4
                                    width: 44
                                    height: 44
                                    sourceSize: Qt.size(64, 64)
                                    fillMode: Image.PreserveAspectFit
                                    source: Artwork.AppIcons.source(recent.modelData, "", "application-x-executable")
                                }
                                Text {
                                    anchors.left: parent.left
                                    anchors.right: parent.right
                                    anchors.top: recentIcon.bottom
                                    anchors.topMargin: 6
                                    horizontalAlignment: Text.AlignHCenter
                                    text: recent.modelData.name
                                    textFormat: Text.PlainText
                                    elide: Text.ElideRight
                                    color: recentFace.foreground
                                    font.family: library.theme.fontFamily
                                    font.variableAxes: library.theme.fontAxes(Font.Normal)
                                    font.pixelSize: library.theme.typeScale.caption + 1
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    Item {
        id: gridFrame
        objectName: "appGridFrame"
        Layout.fillWidth: true
        Layout.fillHeight: true
        property real settleOffset: 0
        SwipeGesture {
            id: categorySwipe
            objectName: "categorySwipe"
            anchors.fill: parent
            z: 1
            axis: Qt.Horizontal
            enabled: library.theme.touchGesturesEnabled !== false && !appMenu.visible
            commitDistance: Math.min(120, Math.max(64, width * 0.16))
            onCommitted: direction => library.chooseCategory(library.categoryIndex + (direction < 0 ? 1 : -1), direction < 0 ? 1 : -1)
        }
        GridView {
            id: grid
            objectName: "appGrid"
            x: -4
            width: gridFrame.width + 8
            height: gridFrame.height
            clip: true
            transform: [
                Translate { x: library.theme.travel > 0 ? gridFrame.settleOffset : 0 },
                Translate {
                    x: library.theme.travel > 0 ? Math.max(-28, Math.min(28, categorySwipe.translation * 0.25)) : 0
                    Behavior on x {
                        enabled: !categorySwipe.active && library.theme.motionEnabled && library.theme.travel > 0
                        NumberAnimation { duration: library.theme.duration(180); easing.type: Easing.OutCubic }
                    }
                }
            ]
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            readonly property int columns: Math.max(1, Math.floor(gridFrame.width / 148))
            cellWidth: Math.floor(width / columns)
            readonly property int remainder: Math.round(width - columns * cellWidth)
            cellHeight: 136
            model: library.entries
            onModelChanged: positionViewAtBeginning()
            ScrollBar.vertical: ScrollBar {
                parent: gridFrame
                x: gridFrame.width + 8
                height: gridFrame.height
                width: 6
                interactive: false
            }
            delegate: Item {
                id: cell
                required property int index
                required property var modelData
                readonly property int column: index % grid.columns
                readonly property int leftAdjust: Math.floor(column * grid.remainder / grid.columns)
                readonly property int rightAdjust: Math.floor((column + 1) * grid.remainder / grid.columns)
                width: grid.cellWidth + rightAdjust
                height: grid.cellHeight
                function focusButton() { tile.forceActiveFocus(Qt.TabFocusReason); }
                Button {
                    id: tile
                    objectName: "appTile-" + cell.index
                    anchors.fill: parent
                    anchors.margins: 4
                    anchors.leftMargin: 4 + cell.leftAdjust
                    padding: 8
                    focusPolicy: Qt.StrongFocus
                    activeFocusOnTab: cell.GridView.isCurrentItem
                    Accessible.name: cell.modelData ? cell.modelData.name : ""
                    Keys.onLeftPressed: library.focusEntry(cell.index - 1)
                    Keys.onRightPressed: library.focusEntry(cell.index + 1)
                    Keys.onUpPressed: {
                        if (cell.index < grid.columns) search.forceActiveFocus(Qt.TabFocusReason);
                        else library.focusEntry(cell.index - grid.columns);
                    }
                    Keys.onDownPressed: library.focusEntry(cell.index + grid.columns)
                    onClicked: library.launch(cell.modelData)
                    onPressAndHold: library.openAppMenu(cell.modelData, tile, false)
                    Keys.onMenuPressed: library.openAppMenu(cell.modelData, tile, true)
                    Keys.onPressed: event => {
                        if (event.key === Qt.Key_F10 && (event.modifiers & Qt.ShiftModifier)) {
                            library.openAppMenu(cell.modelData, tile, true);
                            event.accepted = true;
                        }
                    }
                    Accessible.description: (library.isPinned(cell.modelData) ? "독에 고정됨. " : "") + "길게 누르거나 메뉴 버튼을 눌러 앱 메뉴를 엽니다."
                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: library.openAppMenu(cell.modelData, tile, false)
                    }
                    background: PressSurface {
                        id: tileSurface
                        theme: library.theme
                        pressed: tile.down
                        hovered: tile.hovered
                        keyboardFocus: tile.visualFocus
                        baseColor: "transparent"
                        curve: 20
                    }
                    contentItem: Item {
                        transform: Translate { x: tileSurface.contentOffsetX; y: tileSurface.contentOffset }
                        Rectangle {
                            visible: library.isPinned(cell.modelData)
                            x: appIcon.x + appIcon.width - 10
                            y: appIcon.y - 6
                            z: 1
                            width: 22
                            height: 22
                            radius: 11
                            color: library.theme.berry
                            ShellGlyph {
                                anchors.centerIn: parent
                                width: 14
                                height: 14
                                theme: library.theme
                                tone: library.theme.paper
                                source: Qt.resolvedUrl("icons/pin.svg")
                            }
                        }
                        Image {
                            id: appIcon
                            x: Math.round((parent.width - width) / 2) - 8
                            y: 8
                            width: 56
                            height: 56
                            sourceSize: Qt.size(64, 64)
                            source: cell.modelData ? Artwork.AppIcons.source(cell.modelData, "", "application-x-executable") : ""
                            fillMode: Image.PreserveAspectFit
                        }
                        Text {
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: appIcon.bottom
                            anchors.topMargin: 10
                            horizontalAlignment: Text.AlignHCenter
                            text: cell.modelData ? cell.modelData.name : ""
                            textFormat: Text.PlainText
                            color: tileSurface.foreground
                            font.family: library.theme.fontFamily
                            font.variableAxes: library.theme.fontAxes(Font.Medium)
                            font.pixelSize: library.theme.typeScale.control
                            font.weight: Font.Medium
                            elide: Text.ElideRight
                            maximumLineCount: 2
                            wrapMode: Text.Wrap
                        }
                    }
                    Button {
                        id: options
                        objectName: "appOptions-" + cell.index
                        anchors.right: parent.right
                        anchors.top: parent.top
                        width: 48
                        height: 48
                        focusPolicy: Qt.StrongFocus
                        activeFocusOnTab: cell.GridView.isCurrentItem
                        Accessible.name: (cell.modelData ? cell.modelData.name : "앱") + " 메뉴"
                        onClicked: library.openAppMenu(cell.modelData, options, options.visualFocus)
                        background: PressSurface {
                            theme: library.theme
                            pressed: options.down
                            hovered: options.hovered
                            keyboardFocus: options.visualFocus
                            baseColor: "transparent"
                            curve: 24
                        }
                        contentItem: Text {
                            text: "⋯"
                            color: library.theme.secondary
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            font.family: library.theme.fontFamily
                            font.pixelSize: 24
                            Accessible.ignored: true
                        }
                    }
                }
            }
            Mascot {
                visible: grid.count === 0 && library.answer === "" && library.actions.length === 0
                anchors.horizontalCenter: parent.horizontalCenter
                y: Math.max(0, parent.height / 2 - height - 22)
                theme: library.theme
            }
            Text {
                anchors.horizontalCenter: parent.horizontalCenter
                y: parent.height / 2 + 2
                width: parent.width
                horizontalAlignment: Text.AlignHCenter
                visible: grid.count === 0 && library.answer === "" && library.actions.length === 0
                text: search.text.trim() ? "검색 결과가 없습니다." : "이 분류에 표시할 앱이 없습니다."
                textFormat: Text.PlainText
                wrapMode: Text.Wrap
                color: library.theme.secondary
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Normal)
                font.pixelSize: library.theme.typeScale.body
            }
        }
    }
    Text {
        Layout.fillWidth: true
        Layout.bottomMargin: 12
        horizontalAlignment: Text.AlignHCenter
        text: (library.theme.touchGesturesEnabled === false ? "위의 분류 버튼으로 앱을 찾습니다. " : "앱 목록을 좌우로 밀어 분류를 바꿉니다. ")
            + "앱을 길게 누르거나 ⋯를 누르면 메뉴가 열립니다."
        wrapMode: Text.Wrap
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.Normal)
        font.pixelSize: library.theme.typeScale.caption
    }
}
