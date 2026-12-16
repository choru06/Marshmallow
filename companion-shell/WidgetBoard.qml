pragma ComponentBehavior: Bound
import QtQuick
import "ThemeCatalog.js" as Catalog
import QtQuick.Layouts
import "WidgetLayout.js" as WidgetLayout
import "motion.js" as Motion
import "Format.js" as Format
import "icons/Fluent.js" as Fluent

// The board also works off screen, independently of the Wayland window around it.
FocusScope {
    id: board
    required property var shell
    property var media: null
    readonly property var theme: shell.theme
    readonly property var timer: shell.shellTimer
    // The space the board may use. Without it (0), the board is one column of
    // its own width that grows downwards, as inside a scrolling page.
    property real fitWidth: 0
    property real fitHeight: 0
    property bool fitToAvailableSpace: false
    // Columns hang from the bottom edge when the board sits at the bottom.
    property bool alignBottom: false
    property bool alignRight: false
    readonly property bool mirrorColumns: fitting && alignRight && theme.widgetFlow === "edge"
    // A covered desktop keeps its layout and live card state. Suspend the
    // per-second paint updates without pausing the shell's shared timer.
    property bool presentationActive: true
    readonly property bool timerPresented: presentationActive && visible
        && (shownIds.includes("clock") || shownIds.includes("timer"))
    property int pausedReadout: 0
    property real pausedProgress: 0
    onTimerPresentedChanged: if (!timerPresented) {
        pausedReadout = timer.remaining;
        pausedProgress = timer.progress;
    }
    readonly property string timerText: clock(timerPresented ? timer.remaining : pausedReadout)
    readonly property real displayedProgress: timerPresented ? timer.progress : pausedProgress
    readonly property bool fitting: fitToAvailableSpace || (fitWidth > 0 && fitHeight > 0)
    readonly property real heightLimit: fitWidth > 0 ? fitHeight : 0
    readonly property bool userCompact: theme.widgetSize === "compact"
    // Cards compact themselves when the chosen size cannot hold every card.
    property bool autoCompact: false
    readonly property bool compact: userCompact || autoCompact
    readonly property var widgetIds: theme.widgetOrder.filter(id => theme.widgetEnabled.includes(id))
    readonly property var comfortableGeometry: WidgetLayout.columnGeometry(fitWidth, false, theme.widgetWidth,
        theme.widgetSpacing, theme.widgetColumnLimit)
    readonly property var compactGeometry: WidgetLayout.columnGeometry(fitWidth, true, theme.widgetWidth,
        theme.widgetSpacing, theme.widgetColumnLimit)
    readonly property var columnGeometry: compact ? compactGeometry : comfortableGeometry
    readonly property int gap: fitting ? columnGeometry.gap : 12
    readonly property real columnWidth: fitting ? columnGeometry.width : 0
    // A cached comfortable measurement belongs to a particular width, font
    // and set of cards. Re-probe even when the board is currently compact.
    readonly property string comfortableMeasureKey: JSON.stringify([comfortableGeometry.width,
        theme.fontFamily, theme.typeScale, theme.widgetClockFormat, theme.widgetShowMascot, widgetIds.slice().sort()])
    readonly property var cardComponents: ({
        clock: clockCard, timer: timerCard, memo: memoCard, media: mediaCard,
        calendar: calendarCard, tasks: tasksCard, weather: weatherCard,
        system: systemCard, shortcuts: shortcutsCard, dday: ddayCard, habit: habitCard
    })
    property int columnCount: 1
    // Enabled cards that are drawn, and those left out because they cannot fit whole.
    property var shownIds: widgetIds
    property var omittedIds: []
    property var placements: ({})
    property real boardHeight: 0
    property bool layoutPending: false
    property bool layoutReady: false
    property var layoutReport: null
    property string layoutReportKey: ""
    // Last measured heights per card in each size; a compacted board decides
    // with the comfortable heights so it cannot flip back and forth.
    property var comfortableHeights: ({})
    property var compactHeights: ({})
    property var comfortableFirstHeights: ({})
    property var compactFirstHeights: ({})
    property string compactMeasurementKey: ""
    implicitWidth: fitting ? columnCount * columnWidth + (columnCount - 1) * gap : 0
    implicitHeight: boardHeight

    MotionStyle {
        id: widgetMotion
        theme: board.theme
        channel: "ambient"
        onSignatureChanged: board.settleCards()
    }
    readonly property bool canReflow: presentationActive && visible && widgetMotion.spatial && widgetMotion.resolved.widgetReflow > 0
    readonly property bool canEnter: presentationActive && visible && (canReflow || widgetMotion.fade)
    onCanReflowChanged: if (!canReflow) settleCards()
    onCanEnterChanged: if (!canEnter) settleCards()
    ListModel { id: cardModel }
    // A keyed model preserves live card instances and their local state while
    // user order changes. Only disabled widgets are actually destroyed.
    function syncCards() {
        if (!cardModel || !cards || !layoutTurn) return;
        const ids = widgetIds;
        for (let i = cardModel.count - 1; i >= 0; --i)
            if (!ids.includes(cardModel.get(i).widgetKey)) cardModel.remove(i);
        for (let i = 0; i < ids.length; ++i) {
            let found = -1;
            for (let j = i; j < cardModel.count; ++j)
                if (cardModel.get(j).widgetKey === ids[i]) { found = j; break; }
            if (found < 0) cardModel.insert(i, {widgetKey: ids[i]});
            else if (found !== i) cardModel.move(found, i, 1);
        }
        scheduleLayout();
    }
    // Repeater.itemAt() itself is not reactive. Invalidate lookup when a
    // delegate is created or removed, without recreating live card instances.
    property int inputRevision: 0
    function inputItem(key) {
        if (inputRevision < 0 || !cards || !visible || !presentationActive
                || !widgetIds.includes(key)) return null;
        for (let i = 0; i < cards.count; ++i) {
            const card = cards.itemAt(i);
            if (card && card.modelData === key)
                return card.visible && card.item ? card : null;
        }
        return null;
    }
    function settleCards() {
        if (!cards) return;
        for (let i = 0; i < cards.count; ++i) {
            const card = cards.itemAt(i);
            if (card) card.settle();
        }
    }
    function scheduleLayout() {
        if (layoutPending || !layoutTurn) return;
        layoutPending = true;
        layoutTurn.restart();
    }
    Timer { id: layoutTurn; interval: 0; onTriggered: board.relayout() }
    function measuredHeights() {
        const heights = {}, first = {};
        for (let index = 0; index < cards.count; index++) {
            const card = cards.itemAt(index);
            if (card && card.item) {
                heights[card.modelData] = card.item.heightWithoutSettings;
                first[card.modelData] = card.item.heightWithSettings;
            }
        }
        return {base: heights, first: first};
    }
    function relayout() {
        layoutPending = false;
        const ids = widgetIds;
        const before = {};
        for (let i = 0; i < cards.count; ++i) {
            const card = cards.itemAt(i);
            if (card && card.place && card.item)
                before[card.modelData] = {x: card.x + card.offsetX, y: card.y + card.offsetY,
                    targetX: card.x, targetY: card.y, scale: card.scale, velocity: card.currentVelocity()};
        }
        const measurement = measuredHeights(), measured = measurement.base;
        const measuredCompact = compact;
        const cache = Object.assign({}, measuredCompact ? compactHeights : comfortableHeights, measured);
        const firstCache = Object.assign({}, measuredCompact ? compactFirstHeights : comfortableFirstHeights, measurement.first);
        if (measuredCompact) { compactHeights = cache; compactFirstHeights = firstCache; }
        else { comfortableHeights = cache; comfortableFirstHeights = firstCache; }
        // Compact content can change while its comfortable measurement is
        // cached. A changed *measured* compact shape requests one fresh
        // comfortable probe, never a re-probe from the first compact frame.
        if (fitting && autoCompact && !userCompact) {
            const key = WidgetLayout.measurementKey(ids,measured,measurement.first);
            if (compactMeasurementKey && key !== compactMeasurementKey) {
                compactMeasurementKey = "";
                autoCompact = false;
                scheduleLayout();
                return;
            }
            compactMeasurementKey = key;
        } else compactMeasurementKey = "";
        if (fitting && !userCompact) {
            const full = {}, fullFirst = {};
            for (const id of ids) {
                full[id] = comfortableHeights[id] !== undefined ? comfortableHeights[id] : (measured[id] || 0);
                fullFirst[id] = comfortableFirstHeights[id] !== undefined
                    ? comfortableFirstHeights[id] : (measurement.first[id] || 0);
            }
            const roomy = WidgetLayout.fit(ids, full, heightLimit,
                comfortableGeometry.columns, comfortableGeometry.gap, fullFirst);
            const needed = roomy.omitted.length > 0;
            if (needed !== autoCompact) {
                autoCompact = needed;
                // Never publish geometry using measurements taken at a
                // different density. The next turn measures the new shape.
                compactMeasurementKey = "";
                scheduleLayout();
                return;
            }
        } else if (autoCompact) {
            autoCompact = false;
            compactMeasurementKey = "";
            scheduleLayout();
            return;
        }
        const result = fitting
            ? WidgetLayout.fit(ids, measured, heightLimit, columnGeometry.columns, gap, measurement.first)
            : WidgetLayout.fit(ids, measured, Infinity, 1, gap, measurement.first);
        placements = WidgetLayout.physicalPositions(result, columnWidth, gap, mirrorColumns, alignBottom);
        columnCount = result.columns;
        boardHeight = result.height;
        if (shownIds.join() !== result.shown.join()) shownIds = result.shown;
        if (omittedIds.join() !== result.omitted.join()) omittedIds = result.omitted;
        const extentWidth = fitting ? implicitWidth : width;
        for (let i = 0; i < cards.count; ++i) {
            const card = cards.itemAt(i);
            if (!card || !card.item) continue;
            if (!card.place) { card.settle(); continue; }
            const old = before[card.modelData];
            if (old) {
                if (canReflow) card.relocate(old, extentWidth, boardHeight);
                else card.settleReflow();
            } else {
                card.settle();
                // The first layout belongs to StartupReveal. Only newly
                // shown cards after it get an independent entry.
                if (layoutReady && canEnter) card.enter();
            }
        }
        layoutReady = true;
        // Report only the settled logical layout, not transient motion poses.
        // A two-pass density change will publish after its next measurement.
        if (!layoutPending) {
            const report = fitting ? WidgetLayout.screenReport(result,placements,columnWidth,gap,fitWidth,fitHeight,
                alignRight,alignBottom,compact,autoCompact) : null;
            const key = JSON.stringify(report);
            if (key !== layoutReportKey) {
                layoutReportKey = key;
                layoutReport = report;
            }
        }
    }
    onWidgetIdsChanged: syncCards()
    onFittingChanged: scheduleLayout()
    onFitWidthChanged: scheduleLayout()
    onFitHeightChanged: {
        // On a larger or rotated output, remeasure instead of using a stale
        // comfortable height from the old content / aspect ratio.
        if (autoCompact && !userCompact) {
            autoCompact = false;
            compactMeasurementKey = "";
        }
        scheduleLayout();
    }
    onAlignBottomChanged: scheduleLayout()
    onAlignRightChanged: scheduleLayout()
    onMirrorColumnsChanged: scheduleLayout()
    onGapChanged: scheduleLayout()
    onColumnGeometryChanged: scheduleLayout()
    onComfortableMeasureKeyChanged: {
        comfortableHeights = ({});
        comfortableFirstHeights = ({});
        compactMeasurementKey = "";
        if (!userCompact) autoCompact = false;
        scheduleLayout();
    }
    onColumnWidthChanged: scheduleLayout()
    onUserCompactChanged: scheduleLayout()
    Component.onCompleted: syncCards()

    function clock(seconds) { return Format.countdown(seconds); }
    function open(page) { return shell.openPage(page) !== false; }
    function openWidgetSettings(focusTarget) {
        if (typeof shell.openCustomization === "function") shell.openCustomization("widgets", focusTarget);
        else open("appearance");
    }
    function openCalendar() {
        if (typeof shell.openCalendar === "function") shell.openCalendar();
        else if (open("controls")) shell.calendarOpen = true;
    }

    component Label: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: board.theme.ink
        font.family: board.theme.fontFamily
        font.variableAxes: board.theme.fontAxes(Font.Normal)
        font.pixelSize: board.theme.typeScale.body
        elide: Text.ElideRight
    }
    // Match the control centre and island: a gesture belongs to the
    // track/player it began on, even when MPRIS changes underneath it.
    component WidgetTransportButton: TouchButton {
        id: transport
        curve: 12
        required property string transportCommand
        MediaActionGuard {
            control: transport
            media: board.media
            transportCommand: transport.transportCommand
        }
    }

    component Frame: MaterialSurface {
        id: frame
        theme: board.theme
        surfaceRole: "widget"
        property string title: ""
        property string symbol: ""
        property string widgetId: ""
        // One settings entry for the whole board, on its first card, instead
        // of the same gear repeated on every card.
        readonly property bool showSettings: board.shownIds.length > 0 && board.shownIds[0] === widgetId
        default property alias contents: body.data
        readonly property int inset: 16
        implicitHeight: body.implicitHeight + 2 * inset
        // Measure both header variants independently of which card currently
        // owns the settings action. The planner must not feed back on itself.
        readonly property real heightWithoutSettings: implicitHeight - header.implicitHeight + headerTitle.implicitHeight
        readonly property real heightWithSettings: implicitHeight - header.implicitHeight
            + Math.max(headerTitle.implicitHeight, settingsButton.implicitHeight)
        radius: Catalog.roleRadius(board.theme,"widget",16)
        readonly property color milk: typeof board.theme.surfaceColor === "function"
            ? board.theme.surfaceColor(false, "widget") : board.theme.card
        color: Qt.rgba(milk.r, milk.g, milk.b,
            board.theme.reduceTransparency === true || board.theme.highContrast === true ? 1 : board.theme.isDark ? 0.78 : 0.82)
        border.color: board.theme.highContrast === true ? board.theme.ink
            : Qt.rgba(board.theme.ink.r, board.theme.ink.g, board.theme.ink.b, 0.10)
        border.width: board.theme.highContrast === true ? 2 : 1
        // Scene-graph hairline: no extra blur pass or animated raster.
        Rectangle {
            parent: frame
            anchors.top: parent.top
            anchors.topMargin: 1
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.leftMargin: frame.radius
            anchors.rightMargin: frame.radius
            height: 1
            color: Qt.rgba(1, 1, 1, board.theme.isDark ? 0.16 : 0.64)
            visible: board.theme.highContrast !== true && board.theme.reduceTransparency !== true
            Accessible.ignored: true
        }
        ColumnLayout {
            id: body
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: frame.inset
            spacing: 8
            RowLayout {
                id: header
                Layout.fillWidth: true
                spacing: 8
                Label {
                    id: headerTitle
                    objectName: frame.widgetId === "clock" ? "widgetClockDate" : ""
                    text: frame.title
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: board.theme.typeScale.caption
                    font.weight: Font.Bold
                    font.variableAxes: board.theme.fontAxes(Font.Bold)
                    font.pixelSize: board.theme.typeScale.control
                    color: calendarShortcut.active ? board.theme.berry : board.theme.secondary
                    Accessible.role: Accessible.Heading
                    Accessible.ignored: calendarShortcut.active
                    // Adding the week row after a failed fit would change the
                    // next measurement. Make the existing date actionable instead.
                    Loader {
                        id: calendarShortcut
                        active: frame.widgetId === "clock" && board.widgetIds.includes("calendar")
                            && board.omittedIds.includes("calendar")
                        z: -1 // Keep the date above the hover and press fills.
                        width: headerTitle.width
                        height: 48
                        y: Math.max(-frame.inset, (headerTitle.height - height) / 2)
                        sourceComponent: TouchButton {
                            objectName: "widgetClockCalendarShortcut"
                            theme: board.theme
                            plain: true
                            label: frame.title + ", 달력 열기"
                            onClicked: board.openCalendar()
                        }
                    }
                }
                TouchButton {
                    id: settingsButton
                    theme: board.theme
                    objectName: "widgetSettings"
                    visible: frame.showSettings
                    Layout.preferredWidth: 48
                    baseHeight: 48
                    plain: true
                    curve: 12
                    symbol: "configure"
                    label: "위젯 설정"
                    contentItem: Item {
                        transform: Translate {
                            x: settingsButton.background.contentOffsetX
                            y: settingsButton.background.contentOffset
                        }
                        ShellGlyph {
                            anchors.centerIn: parent
                            width: 20
                            height: 20
                            theme: board.theme
                            source: Fluent.urlFor("configure")
                            tone: board.theme.muted || board.theme.secondary
                            opacity: settingsButton.hovered || settingsButton.visualFocus || board.theme.highContrast === true ? 1 : 0.52
                        }
                    }
                    onClicked: board.openWidgetSettings("")
                }
            }
        }
    }

    Item {
        id: stack
        width: board.fitting ? board.implicitWidth : parent.width
        height: board.boardHeight
        Repeater {
            id: cards
            model: cardModel
            onItemAdded: board.inputRevision += 1
            onItemRemoved: board.inputRevision += 1
            Loader {
                id: card
                required property string widgetKey
                readonly property string modelData: widgetKey
                property real offsetX: 0
                property real offsetY: 0
                readonly property bool reflowing: reflow.running
                property real scaleStart: 1
                property real scaleDepth: 0
                property real reflowScale: 1
                // Paint and input share the transform, not a detached ghost.
                // Clamp combined entry/reflow translation inside the native
                // board, including when the output changes size mid-entry.
                readonly property bool entering: arrival.running
                readonly property real entryOffsetY: board.canReflow
                    ? Math.max(-y - offsetY, Math.min(Math.max(0, board.boardHeight - height) - y - offsetY, arrival.poseY)) : 0
                scale: widgetMotion.spatial ? Math.max(0.94, Math.min(1, reflowScale * arrival.poseScale)) : 1
                opacity: widgetMotion.fade ? Math.max(0, Math.min(1, arrival.fadeAmount)) : 1
                readonly property real inputTranslationX: cardTranslation.x
                readonly property real inputTranslationY: cardTranslation.y
                transform: Translate {
                    id: cardTranslation
                    x: card.offsetX
                    y: card.offsetY + card.entryOffsetY
                }
                function currentVelocity() { return reflow.currentVelocities(); }
                function enter() { if (arrival.initialized) arrival.replayContinuous(); }
                function settle() {
                    if (arrival) arrival.settle();
                    settleReflow();
                }
                function settleReflow() {
                    reflow.stop();
                    offsetX = 0;
                    offsetY = 0;
                    reflowScale = 1;
                }
                function relocate(old, extentWidth, extentHeight) {
                    const sameTarget = Math.abs(old.targetX - x) < 0.01 && Math.abs(old.targetY - y) < 0.01;
                    // An unrelated height notification cannot attenuate or
                    // restart an existing curve. Re-clamp only if its current
                    // pose would be outside the new native bounds.
                    if (sameTarget && old.x >= 0 && old.y >= 0
                            && old.x + width <= extentWidth + 0.01
                            && old.y + item.implicitHeight <= extentHeight + 0.01) return;
                    const strength = sameTarget ? 1 : widgetMotion.resolved.widgetReflow;
                    const dx = Motion.reflowOffset(old.x, x, width, extentWidth, strength);
                    const dy = Motion.reflowOffset(old.y, y, item.implicitHeight, extentHeight, strength);
                    const time = widgetMotion.duration("settle");
                    if (Math.abs(dx) + Math.abs(dy) < 0.01 || time <= 0) { settleReflow(); return; }
                    const maxX = Math.max(0, extentWidth - width) - x;
                    const maxY = Math.max(0, extentHeight - item.implicitHeight) - y;
                    // Retarget from the visible pose; a clamped axis loses only
                    // its outward tangent. Both paths stay inside the new board.
                    const vx = Math.abs(old.x - x - dx) < 0.01
                        ? Motion.boundedPoseVelocity(dx, old.velocity[0] || 0, -x, maxX) : 0;
                    const vy = Math.abs(old.y - y - dy) < 0.01
                        ? Motion.boundedPoseVelocity(dy, old.velocity[1] || 0, -y, maxY) : 0;
                    const recipe = Object.assign({}, widgetMotion.resolved, {gestureMomentum: 1});
                    scaleStart = old.scale / Math.max(0.94, Math.min(1, arrival.poseScale));
                    scaleDepth = 0.025 * Math.min(1, Math.hypot(dx, dy) / 48);
                    reflow.start([
                        Motion.limitKineticPlan(Motion.kineticPlan(Motion.axisRecipe(recipe, "x"), dx, 0, vx, time, "settle"), -x, maxX, 1),
                        Motion.limitKineticPlan(Motion.kineticPlan(Motion.axisRecipe(recipe, "y"), dy, 0, vy, time, "settle"), -y, maxY, 1)
                    ]);
                }
                KineticDriver {
                    id: reflow
                    onSampled: values => {
                        card.offsetX = values[0]; card.offsetY = values[1];
                        const p = Math.max(0, Math.min(1, reflow.phase));
                        card.reflowScale = p >= 1 ? 1 : Math.max(0.94, Math.min(1,
                            1 + (card.scaleStart - 1) * (1 - p) - card.scaleDepth * Math.sin(Math.PI * p)));
                    }
                }
                MotionTransition {
                    id: arrival
                    objectName: "widgetEntry-" + card.modelData
                    visible: false
                    style: widgetMotion
                    presentationActive: board.canEnter && card.place !== null
                    animateOnCompleted: false
                    entryX: 0
                    // Pick an inward direction when the preferred anchor
                    // has no room; an exactly fitting single card may only scale.
                    readonly property real roomAbove: Math.max(0, card.y)
                    readonly property real roomBelow: Math.max(0, board.boardHeight - card.y - card.height)
                    readonly property real distance: Math.min(8, widgetMotion.travel)
                    entryY: !board.canReflow ? 0
                        : board.alignBottom
                            ? (roomAbove > 0 ? -Math.min(distance, roomAbove) : Math.min(distance, roomBelow))
                            : (roomBelow > 0 ? Math.min(distance, roomBelow) : -Math.min(distance, roomAbove))
                    entryScale: board.canReflow ? 0.96 : 1
                }
                readonly property var place: board.placements[modelData] || null
                // A card that cannot fit whole is left out, never drawn cut off.
                visible: place !== null
                x: place ? place.x : 0
                y: place ? place.y : 0
                width: board.fitting ? board.columnWidth : stack.width
                objectName: "widget-" + modelData
                onLoaded: board.scheduleLayout()
                Connections {
                    target: card.item
                    function onImplicitHeightChanged() { board.scheduleLayout(); }
                    function onHeightWithoutSettingsChanged() { board.scheduleLayout(); }
                    function onHeightWithSettingsChanged() { board.scheduleLayout(); }
                }
                sourceComponent: board.cardComponents[modelData] || null
            }
        }
    }

    Component {
        id: systemCard
        Frame {
            id: systemFrame
            title: "기기 상태"
            widgetId: "system"
            // Read here, so the card shows the same numbers in every session
            // type and refreshes every few seconds, only while it is on screen.
            SystemMetrics {
                id: liveMetrics
                objectName: "widgetSystemMetrics"
                active: board.presentationActive && systemFrame.visible
                onSampled: (reading, timestamp) => {
                    if (systemWidget) systemWidget.recordSample(reading, timestamp);
                }
                onActiveChanged: if (!active && systemWidget) systemWidget.resetHistory()
            }
            SystemWidget {
                id: systemWidget
                Layout.fillWidth: true
                theme: board.theme
                metrics: liveMetrics.value ?? board.shell.deviceState?.systemMetrics ?? board.shell.device?.systemMetrics ?? null
                battery: board.shell.batteryState || null
                powerProfile: board.shell.device?.powerProfile || ""
                onControlsRequested: board.open("controls")
            }
        }
    }
    Component {
        id: shortcutsCard
        Frame {
            title: "빠른 앱"
            widgetId: "shortcuts"
            ShortcutsWidget {
                Layout.fillWidth: true
                theme: board.theme
                presentationActive: board.presentationActive
                compact: board.compact
                onAppsRequested: board.open("apps")
                onNewWindowRequested: entry => board.shell.launchNewWindow(entry)
                onLaunchRequested: (entry, source) => {
                    const row = board.shell.pinnedEntries?.find(app => app.entry.id === entry.id);
                    board.shell.launchPinned(row || {entry: entry, pinned: true, running: ""}, source);
                }
            }
        }
    }
    Component {
        id: ddayCard
        Frame {
            title: "디데이"
            widgetId: "dday"
            DdayWidget {
                Layout.fillWidth: true
                theme: board.theme
                today: board.shell.clock.date
                onConfigureRequested: board.openWidgetSettings("widgetDdayDate")
            }
        }
    }
    Component {
        id: habitCard
        Frame {
            title: "습관"
            widgetId: "habit"
            HabitWidget {
                Layout.fillWidth: true
                presentationActive: board.presentationActive
                theme: board.theme
                onResetRequested: board.openWidgetSettings("widgetHabitReset")
            }
        }
    }
    Component {
        id: weatherCard
        Frame {
            title: "날씨"
            widgetId: "weather"
            WeatherWidget {
                Layout.fillWidth: true
                theme: board.theme
                weather: board.shell.weather || null
                compact: board.compact
                onConfigureRequested: board.open("weather")
            }
        }
    }
    Component {
        id: calendarCard
        Frame {
            title: "달력"
            widgetId: "calendar"
            CalendarWidget {
                Layout.fillWidth: true
                theme: board.theme
                today: board.shell.clock.date
                // A compact column (300px) still shows the whole week.
                minimumCell: board.compact ? 38 : 44
            }
        }
    }
    Component {
        id: tasksCard
        Frame {
            title: "할 일"
            widgetId: "tasks"
            TasksWidget {
                Layout.fillWidth: true
                theme: board.theme
                // On the desktop the card keeps a bounded height; the page lists all.
                rowLimit: board.fitting ? (board.compact ? 3 : 5) : 0
                onShowAllRequested: board.open("tasks")
            }
        }
    }

    Component {
        id: clockCard
        Frame {
            id: clockFace
            readonly property var korean: Qt.locale("ko_KR")
            readonly property date now: board.shell.clock.date
            // A minute tick must not rebuild the seven local calendar dates.
            readonly property date today: new Date(now.getFullYear(), now.getMonth(), now.getDate(), 12)
            readonly property bool twelveHour: board.theme.widgetClockFormat === "12h"
            readonly property string timeText: korean.toString(now, twelveHour ? "AP h:mm" : "HH:mm")
            title: korean.toString(today, "M월 d일 dddd")
            widgetId: "clock"
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Label {
                    objectName: "widgetClockPeriod"
                    Layout.fillWidth: false
                    Layout.alignment: Qt.AlignBaseline
                    visible: clockFace.twelveHour
                    text: clockFace.twelveHour ? clockFace.timeText.split(" ")[0] : ""
                    color: board.theme.secondary
                    font.pixelSize: board.theme.typeScale.control
                    font.weight: Font.DemiBold
                    font.variableAxes: board.theme.fontAxes(Font.DemiBold)
                    Accessible.ignored: true
                }
                Label {
                    objectName: "widgetTime"
                    Layout.alignment: Qt.AlignBaseline
                    Layout.minimumWidth: 0
                    text: clockFace.timeText.slice(clockFace.timeText.indexOf(" ") + 1)
                    font.pixelSize: Math.round(board.theme.typeScale.section * (board.compact ? 2 : 2.5))
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: board.theme.typeScale.control
                    font.features: ({"tnum": 1})
                    font.weight: Font.Bold
                    font.variableAxes: board.theme.fontAxes(Font.Bold)
                    Accessible.name: clockFace.timeText
                }
                Loader {
                    active: board.theme.widgetShowMascot
                    visible: active
                    Layout.alignment: Qt.AlignVCenter
                    sourceComponent: Mascot {
                        objectName: "boardMascot"
                        interactive: true
                        presentationActive: board.presentationActive
                        theme: board.theme
                        mood: board.shell.mood
                    }
                }
            }
            TouchButton {
                id: weekButton
                objectName: "widgetOpenCalendar"
                // One broad shortcut, not seven smaller touch targets.
                visible: !board.widgetIds.includes("calendar")
                theme: board.theme
                Layout.fillWidth: true
                baseHeight: Math.max(52, Math.ceil((theme.typeScale.caption + theme.typeScale.control) * 1.5) + 10)
                curve: 12
                plain: true
                leftPadding: 0
                rightPadding: 0
                text: "달력"
                label: clockFace.title + ", 달력 열기"
                readonly property int firstDay: theme.calendarWeekStart === "monday" ? 1
                    : theme.calendarWeekStart === "sunday" ? 0 : Qt.locale().firstDayOfWeek % 7
                readonly property int todayIndex: (clockFace.today.getDay() - firstDay + 7) % 7
                contentItem: Row {
                    transform: Translate {
                        x: weekButton.background.contentOffsetX
                        y: weekButton.background.contentOffset
                    }
                    Repeater {
                        model: weekButton.visible ? 7 : 0
                        Column {
                            id: weekDay
                            required property int index
                            readonly property bool current: index === weekButton.todayIndex
                            readonly property date date: new Date(clockFace.today.getFullYear(), clockFace.today.getMonth(),
                                clockFace.today.getDate() + index - weekButton.todayIndex, 12)
                            width: weekButton.availableWidth / 7
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 2
                            Text {
                                width: parent.width
                                horizontalAlignment: Text.AlignHCenter
                                text: clockFace.korean.toString(weekDay.date, "ddd")
                                color: weekDay.current ? board.theme.berry : board.theme.secondary
                                font.family: board.theme.fontFamily
                                font.pixelSize: board.theme.typeScale.caption
                                Accessible.ignored: true
                            }
                            Text {
                                objectName: "widgetWeekDate_" + weekDay.index
                                width: parent.width
                                horizontalAlignment: Text.AlignHCenter
                                text: weekDay.date.getDate()
                                color: weekDay.current ? board.theme.berry : board.theme.ink
                                font.family: board.theme.fontFamily
                                font.pixelSize: board.theme.typeScale.control
                                font.features: ({"tnum": 1})
                                font.weight: weekDay.current ? Font.Bold : Font.Normal
                                font.variableAxes: board.theme.fontAxes(font.weight)
                                Accessible.ignored: true
                                Rectangle {
                                    visible: weekDay.current
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    anchors.top: parent.bottom
                                    anchors.topMargin: 1
                                    width: 14
                                    height: 3
                                    radius: 1.5
                                    color: board.theme.berry
                                    Accessible.ignored: true
                                }
                            }
                        }
                    }
                }
                onClicked: board.openCalendar()
            }
            Label {
                objectName: "widgetClockMemo"
                visible: text !== "" && !board.theme.widgetEnabled.includes("memo")
                text: board.theme.memo.trim().split("\n")[0]
                color: board.theme.berry
                font.pixelSize: board.theme.typeScale.control
                font.weight: Font.Bold
                font.variableAxes: board.theme.fontAxes(Font.Bold)
            }
            Label {
                objectName: "widgetClockStatus"
                visible: text !== ""
                text: board.timer.finished ? (board.timer.lastWasFocus ? "집중 끝" : board.timer.lastWasRest === true ? "휴식 끝" : "타이머 끝")
                    : board.timer.active ? (board.timer.focus ? "집중 · " : board.timer.rest === true ? "휴식 · " : "타이머 · ") + board.timerText + (board.timer.paused ? " · 일시 정지" : "")
                    : board.shell.quiet ? "방해 금지"
                    : board.shell.noteCount > 0 ? "새 알림 " + board.shell.noteCount + "개" : ""
                color: board.theme.secondary
                font.pixelSize: board.theme.typeScale.caption + 1
                font.features: ({"tnum": 1})
            }
        }
    }
    Component {
        id: timerCard
        Frame {
            title: board.timer.focus ? "집중" : board.timer.rest === true ? "휴식"
                : board.timer.finished && board.timer.lastWasFocus ? "집중 완료"
                : board.timer.finished && board.timer.lastWasRest === true ? "휴식 완료" : "타이머"
            widgetId: "timer"
            RowLayout {
                Layout.fillWidth: true
                Label {
                    objectName: "widgetTimerReadout"
                    visible: board.timer.active || board.timer.finished
                    text: board.timer.finished
                        ? (board.timer.canRepeat === true ? board.clock(board.timer.total) + " 완료" : "끝났습니다")
                        : board.timer.active ? board.timerText : ""
                    font.pixelSize: board.timer.active ? 38 : 21
                    font.features: ({"tnum": 1})
                    font.weight: Font.Bold
                    font.variableAxes: board.theme.fontAxes(Font.Bold)
                }
                Label {
                    visible: board.timer.paused
                    Layout.fillWidth: false
                    text: "일시 정지"
                    color: board.theme.secondary
                    font.pixelSize: board.theme.typeScale.caption
                }
            }
            Rectangle {
                visible: board.timer.active || board.timer.finished
                Layout.fillWidth: true
                implicitHeight: 6
                radius: 3
                color: board.theme.tint
                Rectangle {
                    width: parent.width * board.displayedProgress
                    height: parent.height
                    radius: 3
                    color: board.theme.berry
                }
                Accessible.role: Accessible.ProgressBar
                Accessible.name: "타이머 진행률 " + Math.round(board.displayedProgress * 100) + "%"
            }
            GridLayout {
                visible: board.timer.active
                Layout.fillWidth: true
                columns: width >= 320 ? 4 : 2
                columnSpacing: 8
                rowSpacing: 8
                TouchButton {
                    id: widgetPause
                    objectName: "widgetTimerPause"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    strong: true
                    symbol: board.timer.paused ? "play" : "pause"
                    text: board.timer.paused ? "계속" : "일시 정지"
                    label: board.timer.paused ? "타이머 계속" : "타이머 일시 정지"
                    onClicked: board.timer.togglePause()
                }
                TouchButton {
                    objectName: "widgetTimerSubtractMinute"
                    theme: board.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 66
                    baseHeight: 48
                    curve: 12
                    plain: true
                    text: "−1분"
                    label: "타이머 1분 빼기"
                    disabledReason: "남은 시간이 1분 이하면 줄일 수 없습니다."
                    enabled: board.timer.canSubtractMinute === true
                    onClicked: board.timer.subtractMinute()
                }
                TouchButton {
                    objectName: "widgetTimerAddMinute"
                    theme: board.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 66
                    baseHeight: 48
                    curve: 12
                    plain: true
                    text: "+1분"
                    label: "타이머 1분 더하기"
                    enabled: board.timer.total < 180 * 60
                    onClicked: board.timer.add(1)
                }
                TouchButton {
                    theme: board.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 48
                    baseHeight: 48
                    curve: 12
                    plain: true
                    symbol: "window-close"
                    label: "타이머 취소"
                    onClicked: board.timer.cancel()
                }
            }
            RowLayout {
                visible: board.timer.finished
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "widgetTimerRepeat"
                    theme: board.theme
                    visible: board.timer.finished && board.timer.canRepeat === true
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    strong: true
                    text: "다시"
                    label: visible ? board.clock(board.timer.total) + " 타이머 다시 시작" : text
                    onClicked: {
                        const restoreFocus = activeFocus;
                        if (board.timer.repeatCompleted() && restoreFocus)
                            Qt.callLater(() => {
                                if (widgetPause.visible && widgetPause.enabled)
                                    widgetPause.forceActiveFocus(Qt.TabFocusReason);
                            });
                    }
                }
                TouchButton {
                    objectName: "widgetTimerBreak"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    strong: board.timer.canRepeat !== true
                    plain: board.timer.canRepeat === true
                    text: "휴식 " + board.theme.breakMinutes + "분"
                    onClicked: board.timer.startBreak()
                }
                TouchButton {
                    theme: board.theme
                    Layout.preferredWidth: board.timer.canRepeat === true ? 48 : 72
                    baseHeight: 48
                    curve: 12
                    plain: true
                    text: "확인"
                    label: "타이머 완료 확인"
                    onClicked: board.timer.cancel()
                }
            }
            RowLayout {
                visible: !board.timer.active && !board.timer.finished
                Layout.fillWidth: true
                spacing: 8
                Repeater {
                    model: [5, 10]
                    TouchButton {
                        required property int modelData
                        theme: board.theme
                        Layout.preferredWidth: 58
                        baseHeight: 48
                        curve: 12
                        plain: true
                        text: modelData + "분"
                        label: modelData + "분 타이머 시작"
                        onClicked: board.timer.start(modelData)
                    }
                }
                TouchButton {
                    objectName: "widgetTimerFocus"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    strong: true
                    text: "집중 " + board.theme.focusMinutes + "분"
                    label: board.theme.focusMinutes + "분 집중 시작"
                    onClicked: board.timer.startFocus()
                }
            }
        }
    }
    Component {
        id: memoCard
        Frame {
            title: "메모"
            widgetId: "memo"
            Label {
                objectName: "widgetMemoPreview"
                visible: text !== ""
                text: board.theme.memo.trim()
                wrapMode: Text.Wrap
                maximumLineCount: board.compact ? 3 : 5
            }
            TouchButton {
                objectName: "widgetMemoEdit"
                theme: board.theme
                Layout.fillWidth: true
                baseHeight: 48
                curve: 12
                plain: true
                symbol: "edit"
                text: board.theme.memo.trim() ? "편집" : "메모 쓰기"
                label: board.theme.memo.trim() ? "메모 편집" : "메모 쓰기"
                onClicked: board.open("memo")
            }
        }
    }
    Component {
        id: mediaCard
        Frame {
            title: "미디어"
            widgetId: "media"
            Label {
                text: board.media && board.media.present ? board.media.title : "재생 중인 미디어 없음"
                color: board.media && board.media.present ? board.theme.ink : board.theme.secondary
                font.weight: Font.Bold
                font.variableAxes: board.theme.fontAxes(Font.Bold)
            }
            Label {
                visible: !!board.media && board.media.present
                text: board.media && board.media.present ? (board.media.artist || (board.media.playing ? "재생 중" : "일시 정지")) : ""
                wrapMode: Text.Wrap
                maximumLineCount: 2
                color: board.theme.secondary
                font.pixelSize: board.theme.typeScale.caption + 1
            }
            RowLayout {
                visible: !!board.media && board.media.present
                Layout.fillWidth: true
                spacing: 8
                WidgetTransportButton {
                    transportCommand: "previous"
                    objectName: "widgetMediaPrevious"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    plain: true
                    symbol: "skip-back"
                    label: "이전 곡"
                    enabled: !!board.media && board.media.canPrevious
                }
                WidgetTransportButton {
                    transportCommand: "toggle"
                    objectName: "widgetMediaToggle"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    strong: true
                    symbol: board.media && board.media.playing ? "pause" : "play"
                    label: board.media && board.media.playing ? "일시 정지" : "재생"
                    enabled: !!board.media && board.media.canToggle
                }
                WidgetTransportButton {
                    transportCommand: "next"
                    objectName: "widgetMediaNext"
                    theme: board.theme
                    Layout.fillWidth: true
                    baseHeight: 48
                    curve: 12
                    plain: true
                    symbol: "skip-next"
                    label: "다음 곡"
                    enabled: !!board.media && board.media.canNext
                }
            }
        }
    }
}
