pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import "app-icons" as Artwork
import "icons/Fluent.js" as Fluent
import "app-launch" as AppLaunch
import "LauncherLogic.js" as Logic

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
    readonly property var searchIndex: Logic.buildIndex(Array.from(DesktopEntries.applications.values))
    readonly property var entries: Logic.matches(searchIndex, search.text, category)
    readonly property string categoryName: (categories.find(option => option[0] === category) || categories[0])[1]
    AppLaunch.AppLauncher { id: appLauncher; dark: library.theme.isDark === true }
    // The last few apps opened from here, newest first.
    readonly property var recents: {
        const lookup = Object.create(null);
        for (const record of searchIndex) lookup[record.entry.id] = record.entry;
        return (theme.recentApps || []).map(id => lookup[id]).filter(Boolean);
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
    readonly property string answer: Logic.calculate(search.text)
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
        else return;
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
            placeholderText: "앱, 키워드 또는 빠른 동작 검색"
            maximumLength: 120
            Accessible.name: "앱 검색"
            Accessible.description: "앱 이름이나 키워드를 입력하세요. 아래 방향키로 검색 결과에 이동합니다."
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
            Keys.onDownPressed: event => {
                if (inputMethodComposing) { event.accepted = false; return; }
                if (library.entries.length) library.focusEntry(0);
                else if (actionRepeater.count) actionRepeater.itemAt(0).forceActiveFocus(Qt.TabFocusReason);
                else if (sum.visible) sum.forceActiveFocus(Qt.TabFocusReason);
            }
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
                model: library.categories
                TouchButton {
                    required property var modelData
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
                    onClicked: library.category = modelData[0]
                }
            }
        }
    }
    Button {
        id: sum
        objectName: "calculatorResult"
        visible: library.answer !== ""
        Layout.fillWidth: true
        implicitHeight: 76
        leftPadding: 24
        rightPadding: 24
        focusPolicy: Qt.StrongFocus
        Accessible.name: "계산 결과 " + library.answer + ", 누르면 복사"
        onClicked: {
            Quickshell.clipboardText = library.answer;
            copied.restart();
        }
        Keys.onReturnPressed: sum.clicked()
        Keys.onEnterPressed: sum.clicked()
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
            id: actionRepeater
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
                Keys.onReturnPressed: modelData.run()
                Keys.onEnterPressed: modelData.run()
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
                id: recentStrip
                anchors.fill: parent
                anchors.margins: 8
                contentWidth: recentRow.implicitWidth
                contentHeight: height
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                ScrollIndicator.horizontal: ScrollIndicator {}
                Row {
                    id: recentRow
                    height: recentStrip.height
                    spacing: 4
                    Repeater {
                        model: library.recents
                        Button {
                            id: recent
                            required property var modelData
                            width: Math.max(76, Math.min(148, Math.floor((recentStrip.width
                                - Math.max(0, library.recents.length - 1) * recentRow.spacing) / Math.max(1, library.recents.length))))
                            height: parent.height
                            padding: 4
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData.name
                            onClicked: library.launch(modelData)
                            Keys.onReturnPressed: library.launch(modelData)
                            Keys.onEnterPressed: library.launch(modelData)
                            onActiveFocusChanged: if (activeFocus) {
                                if (x < recentStrip.contentX) recentStrip.contentX = x;
                                else if (x + width > recentStrip.contentX + recentStrip.width)
                                    recentStrip.contentX = x + width - recentStrip.width;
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
                                    asynchronous: true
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
    RowLayout {
        Layout.fillWidth: true
        spacing: 8
        Text {
            Layout.fillWidth: true
            text: library.categoryName + " · " + library.entries.length + "개 앱"
            color: library.theme.secondary
            font.family: library.theme.fontFamily
            font.variableAxes: library.theme.fontAxes(Font.Normal)
            font.pixelSize: library.theme.typeScale.caption + 1
            Accessible.role: Accessible.Heading
        }
        TouchButton {
            theme: library.theme
            visible: library.category !== "" && library.entries.length === 0
            text: "전체에서 찾기"
            plain: true
            onClicked: { library.category = ""; search.forceActiveFocus(Qt.OtherFocusReason); }
        }
    }
    Item {
        id: gridFrame
        Layout.fillWidth: true
        Layout.fillHeight: true
        GridView {
            id: grid
            objectName: "appGrid"
            x: -4
            width: gridFrame.width + 8
            height: gridFrame.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            readonly property int columns: Math.max(1, Math.floor(gridFrame.width / 148))
            cellWidth: Math.floor(width / columns)
            readonly property int remainder: Math.round(width - columns * cellWidth)
            cellHeight: 136
            model: library.entries
            onModelChanged: {
                currentIndex = count > 0 ? 0 : -1;
                positionViewAtBeginning();
            }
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
                    Keys.onReturnPressed: library.launch(cell.modelData)
                    Keys.onEnterPressed: library.launch(cell.modelData)
                    onPressAndHold: library.togglePin(cell.modelData)
                    Keys.onMenuPressed: library.togglePin(cell.modelData)
                    Accessible.description: library.isPinned(cell.modelData) ? "독에 고정됨" : ""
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
                            x: Math.round((parent.width - width) / 2)
                            y: 8
                            width: 56
                            height: 56
                            sourceSize: Qt.size(64, 64)
                            asynchronous: true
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
        wrapMode: Text.Wrap
        text: "앱을 길게 누르면 독에 고정하거나 뺍니다. 검색창에 \"타이머 10\", \"어둡게\", \"메모\"처럼 써도 됩니다."
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.Normal)
        font.pixelSize: library.theme.typeScale.caption
    }
}
