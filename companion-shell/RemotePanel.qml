// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "icons/Fluent.js" as Fluent

Item {
    id: panel
    required property var theme
    required property var remoteState

    readonly property int cardRadius: Math.min(theme.surfaceRoundness !== undefined ? theme.surfaceRoundness : theme.radius, 24)
    readonly property bool twoColumns: width >= 620
    readonly property bool available: !!remoteState && remoteState.available === true
    readonly property bool active: !!remoteState && remoteState.active === true
    readonly property bool clientRunning: !!remoteState && remoteState.clientRunning === true
    readonly property string presentationPhase: active ? (remoteState.phase || "connecting") : "idle"
    onPresentationPhaseChanged: if (heroPose && heroPose.initialized) heroPose.replayContinuous()
    MotionStyle { id: heroMotion; theme: panel.theme; channel: "controls" }
    MotionTransition {
        id: heroPose
        objectName: "remoteHeroTransition"
        visible: false
        style: heroMotion
        animateOnCompleted: false
        entryX: 0
        entryY: heroMotion.spatial ? Math.min(8, heroMotion.travel) : 0
        entryScale: heroMotion.spatial ? 0.96 : 1
    }
    DisclosureMotion {
        id: shortcutPose
        objectName: "remoteShortcutTransition"
        style: heroMotion
        shown: panel.active
    }
    readonly property var monitors: remoteState && Array.isArray(remoteState.monitors) ? remoteState.monitors : []
    readonly property var profiles: remoteState && Array.isArray(remoteState.profiles) ? remoteState.profiles : []

    property string selectedProfileId: ""
    property string profileName: ""
    property string serverText: ""
    property string usernameText: ""
    property string passwordText: ""
    property bool showPassword: false
    property bool savePassword: true
    property string selectedMonitor: ""
    property bool fullscreen: true
    property int dpiScale: 0 // 0 = auto
    property string codec: "rfx" // rfx | avc444 | bpp32
    property bool hdrCompensate: true
    property int hdrBrightness: 65
    property bool multitouch: true
    property bool grabKeyboard: true
    property bool clipboard: true
    property bool audio: true
    property bool initializedFromProfile: false
    property bool savePending: false
    property string pendingDelete: ""
    property bool followError: false
    readonly property Item errorTarget: errorBanner.visible ? errorBanner : probeBanner.visible ? probeBanner : null
    onErrorTargetChanged: scheduleErrorReveal()

    implicitHeight: Math.min(640, content.implicitHeight)

    readonly property var currentProfile: {
        for (let i = 0; i < profiles.length; ++i)
            if (profiles[i].id === selectedProfileId) return profiles[i];
        return null;
    }
    readonly property bool profileMatchesServer: !!currentProfile && currentProfile.server === serverText.trim()
    readonly property bool sharedProfileServer: !!currentProfile
        && profiles.some(p => p.id !== selectedProfileId && p.server === currentProfile.server)
    readonly property string deleteProfileWarning: sharedProfileServer
        ? "같은 서버의 다른 프로필이 있어 저장된 비밀번호는 유지해요."
        : "저장된 비밀번호도 함께 지워요."
    onSharedProfileServerChanged: if (pendingDelete === "profile") pendingDelete = ""
    readonly property bool hasStoredSecret: profileMatchesServer
        && (currentProfile.hasStoredSecret === true || currentProfile.hasSecret === true)
    readonly property bool hasSavedSecret: profileMatchesServer && currentProfile.hasSecret === true
        && currentProfile.username === usernameText.trim() && usernameText.trim() !== ""

    readonly property var targetMonitorObj: {
        if (selectedMonitor) {
            for (let i = 0; i < monitors.length; ++i)
                if (monitors[i].output === selectedMonitor) return monitors[i];
        }
        for (let i = 0; i < monitors.length; ++i)
            if (monitors[i].primary) return monitors[i];
        return monitors.length > 0 ? monitors[0] : null;
    }

    readonly property int resolvedDpi: dpiScale > 0 ? dpiScale : (targetMonitorObj ? (targetMonitorObj.recommendedDpi || 100) : 100)

    function loadProfile(item) {
        if (!item) return;
        pendingDelete = "";
        selectedProfileId = item.id || "";
        profileName = item.name || "";
        serverText = item.server || "";
        usernameText = item.username || "";
        passwordText = "";
        selectedMonitor = item.monitor || "";
        fullscreen = item.fullscreen !== false;
        dpiScale = typeof item.dpiScale === "number" ? item.dpiScale : 0;
        codec = item.codec || "rfx";
        hdrCompensate = item.hdrCompensate !== false;
        hdrBrightness = typeof item.hdrBrightness === "number" ? item.hdrBrightness : 65;
        multitouch = item.multitouch !== false;
        grabKeyboard = item.grabKeyboard !== false;
        clipboard = item.clipboard !== false;
        audio = item.audio !== false;
        initializedFromProfile = true;
    }

    function startNewProfile() {
        pendingDelete = "";
        initializedFromProfile = true;
        selectedProfileId = "";
        profileName = "";
        serverText = "";
        usernameText = "";
        passwordText = "";
        selectedMonitor = targetMonitorObj ? targetMonitorObj.output : "";
        fullscreen = true;
        dpiScale = 0;
        codec = "rfx";
        hdrCompensate = true;
        hdrBrightness = 65;
        multitouch = true;
        grabKeyboard = true;
        clipboard = true;
        audio = true;
    }

    function buildPayload() {
        return {
            id: profileMatchesServer ? selectedProfileId : "",
            name: profileName.trim(),
            server: serverText.trim(),
            username: usernameText.trim(),
            monitor: selectedMonitor,
            fullscreen: fullscreen,
            dpiScale: dpiScale,
            codec: codec,
            hdrCompensate: hdrCompensate,
            hdrBrightness: hdrBrightness,
            multitouch: multitouch,
            grabKeyboard: grabKeyboard,
            clipboard: clipboard,
            audio: audio
        };
    }

    function submitConnect() {
        if (!available || active || remoteState.saving) return;
        const payload = buildPayload();
        if (!payload.server) {
            showValidationError("원격 PC의 서버 주소를 입력하세요.");
            return;
        }
        if (!payload.username) {
            showValidationError("Windows 사용자 이름을 입력하세요.");
            return;
        }
        if (!passwordText && !hasSavedSecret) {
            showValidationError("Windows 비밀번호를 입력하세요.");
            return;
        }
        save(payload);
        remoteState.connect(payload, passwordText, shouldSavePassword);
    }

    function submitSave() {
        if (!remoteState || active || remoteState.saving) return;
        const payload = buildPayload();
        if (!payload.server) {
            showValidationError("저장할 서버 주소를 먼저 입력하세요.");
            return;
        }
        save(payload);
    }

    readonly property bool shouldSavePassword: !!remoteState && remoteState.keyringAvailable
        && savePassword && passwordText !== ""

    function save(payload) {
        pendingDelete = "";
        if (remoteState.saveProfile(payload, passwordText, shouldSavePassword)) {
            initializedFromProfile = true;
            savePending = true;
        }
    }

    function requestDelete(action) {
        if (!profileMatchesServer || active || remoteState.saving) return;
        if (pendingDelete !== action) {
            pendingDelete = action;
            deleteTimeout.restart();
            return;
        }
        pendingDelete = "";
        deleteTimeout.stop();
        if (action === "profile") remoteState.deleteProfile(selectedProfileId);
        else if (action === "password" && hasStoredSecret) remoteState.clearSecret(currentProfile.server);
    }

    function showValidationError(message) {
        remoteState.errorMessage = message;
        followNewError();
    }

    function followNewError() {
        if (!visible) return;
        followError = true;
        scheduleErrorReveal();
    }

    function scheduleErrorReveal() {
        // The text can become visible before ColumnLayout gives it a position.
        // Coalesce later geometry changes until the user moves the viewport.
        if (followError && errorReveal) errorReveal.restart();
    }

    function stopFollowingError() {
        followError = false;
        if (errorReveal) errorReveal.stop();
    }

    function monitorSummary(mon) {
        if (!mon) return "연결된 화면을 감지하지 못했습니다";
        const pct = Math.round((mon.scale || 1) * 100);
        const hdrTag = mon.hdr === "enabled" ? "HDR" : "SDR";
        return (mon.label || mon.output) + " · " + mon.width + "×" + mon.height + " · " + pct + "% · " + hdrTag;
    }

    function codecHint() {
        if (codec === "rfx") return "HDR·선명한 글자";
        if (codec === "avc444") return "부드러운 영상";
        return "구형 서버 호환";
    }
    function codecDescription() {
        if (codec === "rfx") return "RGB 기반 RemoteFX — HDR 호스트의 하얀 들뜸을 줄이고 글자를 선명하게 유지합니다.";
        if (codec === "avc444") return "H.264 4:4:4 — 영상·스크롤이 부드럽고 색 번짐이 적습니다.";
        return "32비트 트루 컬러 — 구버전 원격 서버 호환용 기본 모드입니다.";
    }

    Component.onCompleted: {
        if (remoteState) {
            if (!remoteState.probedOnce) remoteState.refresh();
            if (!remoteState.saving && profiles.length > 0 && !initializedFromProfile) loadProfile(profiles[0]);
            else if (monitors.length > 0 && !selectedMonitor) selectedMonitor = targetMonitorObj.output;
        }
        followNewError();
    }

    onServerTextChanged: pendingDelete = ""
    onUsernameTextChanged: pendingDelete = ""
    onVisibleChanged: {
        if (visible) followNewError();
        else {
            pendingDelete = "";
            stopFollowingError();
        }
    }
    onProfilesChanged: {
        if (savePending || (!initializedFromProfile && remoteState && remoteState.saving)) return;
        if (profiles.length > 0 && !initializedFromProfile) {
            loadProfile(profiles[0]);
        } else if (selectedProfileId && !profiles.some(p => p.id === selectedProfileId)) {
            if (profiles.length > 0) loadProfile(profiles[0]);
            else startNewProfile();
        }
    }
    Timer { id: deleteTimeout; interval: 4000; onTriggered: panel.pendingDelete = "" }
    Timer {
        id: errorReveal
        interval: 0
        onTriggered: {
            if (panel.errorTarget) scroller.reveal(panel.errorTarget);
            else panel.stopFollowingError();
        }
    }
    Connections {
        target: panel.followError ? panel.errorTarget : null
        function onYChanged() { panel.scheduleErrorReveal(); }
        function onHeightChanged() { panel.scheduleErrorReveal(); }
    }

    Connections {
        target: panel.remoteState
        function onProfileSaved(savedId) {
            if (!panel.savePending && panel.initializedFromProfile) return;
            const saved = panel.remoteState.profiles.find(p => p.id === savedId);
            if (saved) panel.loadProfile(saved);
            else panel.passwordText = "";
        }
        function onSavingChanged() {
            if (panel.remoteState.saving) return;
            panel.savePending = false;
            if (!panel.initializedFromProfile && panel.profiles.length > 0) panel.loadProfile(panel.profiles[0]);
        }
        function onErrorMessageChanged() {
            if (panel.remoteState.errorMessage) panel.followNewError();
        }
        function onProbeErrorChanged() {
            if (panel.remoteState.probeError) panel.followNewError();
        }
        function onMonitorsChanged() {
            if (!panel.selectedMonitor && panel.targetMonitorObj)
                panel.selectedMonitor = panel.targetMonitorObj.output;
        }
    }

    component Caption: Text {
        Layout.fillWidth: true
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
        color: panel.theme.secondary
        font.family: panel.theme.fontFamily
        font.variableAxes: panel.theme.fontAxes(Font.Normal)
        font.pixelSize: panel.theme.typeScale.caption + 1
    }

    // Caveats stay folded; assistive technology still gets them from the button.
    component Details: InlineDetails { theme: panel.theme }

    component SectionTitle: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: panel.theme.ink
        font.family: panel.theme.fontFamily
        font.variableAxes: panel.theme.fontAxes(Font.Bold)
        font.pixelSize: panel.theme.typeScale.body
        font.weight: Font.Bold
        Accessible.role: Accessible.Heading
    }

    component FieldLabel: Text {
        Layout.fillWidth: true
        textFormat: Text.PlainText
        color: panel.theme.secondary
        font.family: panel.theme.fontFamily
        font.variableAxes: panel.theme.fontAxes(Font.Medium)
        font.pixelSize: panel.theme.typeScale.caption + 1
    }

    component CardBox: Rectangle {
        default property alias body: inner.data
        Layout.fillWidth: true
        implicitHeight: inner.implicitHeight + 32
        radius: panel.cardRadius
        color: panel.theme.card
        ColumnLayout {
            id: inner
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.margins: 16
            spacing: 10
        }
    }

    Flickable {
        id: scroller
        objectName: "remoteScroller"
        anchors.fill: parent
        contentWidth: width
        contentHeight: content.implicitHeight
        onContentHeightChanged: panel.scheduleErrorReveal()
        onHeightChanged: panel.scheduleErrorReveal()
        onMovementStarted: panel.stopFollowingError()
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollIndicator.vertical: ScrollIndicator {}

        function reveal(item) {
            const y = item.mapToItem(content, 0, 0).y;
            if (y < contentY)
                contentY = Math.max(0, y - 8);
            else if (y + item.height > contentY + height)
                contentY = Math.min(Math.max(0, contentHeight - height), y + item.height - height + 8);
        }

        Connections {
            target: panel.Window.window
            function onActiveFocusItemChanged() {
                const focused = panel.Window.window.activeFocusItem;
                if (!focused) return;
                let ancestor = focused;
                while (ancestor && ancestor !== content) ancestor = ancestor.parent;
                if (!ancestor) return;
                panel.stopFollowingError();
                scroller.reveal(focused);
            }
        }

        ColumnLayout {
            id: content
            width: scroller.width
            spacing: 12

            // Hero status & quick monitor overview
            Rectangle {
                id: heroCard
                Layout.fillWidth: true
                implicitHeight: heroLayout.implicitHeight + 28
                radius: panel.cardRadius
                color: panel.active ? panel.theme.tint : panel.theme.card
                border.width: panel.active ? 1 : 0
                border.color: panel.theme.berry

                ColumnLayout {
                    id: heroLayout
                    anchors.left: parent.left
                    anchors.right: parent.right
                    anchors.top: parent.top
                    anchors.margins: 14
                    spacing: 10

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 12

                        Rectangle {
                            Layout.preferredWidth: 42
                            Layout.preferredHeight: 42
                            radius: 21
                            color: panel.active ? panel.theme.berry : panel.theme.tint
                            ShellGlyph {
                                anchors.centerIn: parent
                                width: 22
                                height: 22
                                theme: panel.theme
                                tone: panel.active ? panel.theme.paper : panel.theme.berry
                                source: Fluent.urlFor("display")
                            }
                        }

                        ColumnLayout {
                            objectName: "remoteHeroStatus"
                            Layout.fillWidth: true
                            spacing: 2
                            // Keep the actual connect/cancel targets stationary.
                            transformOrigin: Item.Top
                            scale: heroMotion.spatial ? heroPose.poseScale : 1
                            transform: Translate { y: heroMotion.spatial ? heroPose.poseY : 0 }
                            Text {
                                Layout.fillWidth: true
                                objectName: "remoteHeroTitle"
                                text: panel.active && panel.remoteState.phase === "disconnecting" ? "원격 연결을 종료하고 있습니다…"
                                    : panel.clientRunning ? "원격 클라이언트 실행 중 · " + panel.remoteState.activeServer
                                    : panel.active ? "원격 PC에 연결하고 있습니다…"
                                    : (panel.profileName.trim() || panel.serverText.trim() || "Windows 원격 데스크톱")
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: panel.theme.ink
                                font.family: panel.theme.fontFamily
                                font.variableAxes: panel.theme.fontAxes(Font.Bold)
                                font.pixelSize: panel.theme.typeScale.body + 1
                                font.weight: Font.Bold
                            }
                            Text {
                                Layout.fillWidth: true
                                objectName: "remoteHeroSubtitle"
                                text: panel.active
                                    ? ((panel.remoteState.activeMonitor || "주 화면") + " · DPI " + (panel.remoteState.activeDpi || panel.resolvedDpi) + "%"
                                       + (panel.remoteState.activeBrightness >= 0 ? " · HDR 보정 " + panel.remoteState.activeBrightness + "%" : ""))
                                    : panel.monitorSummary(panel.targetMonitorObj)
                                textFormat: Text.PlainText
                                elide: Text.ElideRight
                                color: panel.active ? panel.theme.berry : panel.theme.secondary
                                font.family: panel.theme.fontFamily
                                font.variableAxes: panel.theme.fontAxes(Font.Normal)
                                font.pixelSize: panel.theme.typeScale.caption + 1
                            }
                        }

                        TouchButton {
                            objectName: "remoteRefresh"
                            theme: panel.theme
                            visible: !panel.active
                            plain: true
                            curve: 22
                            baseHeight: 48
                            Layout.preferredWidth: 48
                            symbol: "restore"
                            label: "모니터와 프로필 새로고침"
                            enabled: !!panel.remoteState && !panel.remoteState.loading
                            onClicked: panel.remoteState.refresh()
                        }

                        TouchButton {
                            objectName: "remoteHeroDisconnect"
                            theme: panel.theme
                            visible: panel.active
                            strong: true
                            curve: 22
                            baseHeight: 48
                            text: panel.remoteState && panel.remoteState.phase === "disconnecting" ? "종료 중…"
                                : panel.clientRunning ? "클라이언트 종료" : "연결 취소"
                            label: text
                            enabled: !!panel.remoteState && panel.remoteState.phase !== "disconnecting"
                            onClicked: panel.remoteState.disconnect()
                        }
                    }

                    Caption {
                        objectName: "remoteReadinessNotice"
                        visible: panel.clientRunning
                        text: "로그인·연결 상태는 원격 창에서 확인하세요."
                    }
                    // Only the informational strip is retained on exit;
                    // remote actions remain tied to the actual protocol phase.
                    Item {
                        id: shortcutClip
                        objectName: "remoteShortcutReveal"
                        readonly property real progress: shortcutPose.progress
                        Layout.fillWidth: true
                        implicitHeight: shortcutFlow.implicitHeight * progress
                        visible: shortcutPose.paintVisible
                        enabled: panel.active
                        Accessible.ignored: !panel.active
                        clip: progress < 1
                        Flow {
                            id: shortcutFlow
                            width: shortcutClip.width
                            opacity: shortcutPose.paintOpacity
                            transformOrigin: Item.Top
                            scale: shortcutPose.paintScale
                            transform: Translate { y: shortcutPose.paintY }
                            spacing: 6
                            Repeater {
                                model: [
                                    "오른쪽 Shift + Enter · 전체화면",
                                    "오른쪽 Shift + G · 단축키 해제",
                                    "오른쪽 Shift + M · 최소화",
                                    "오른쪽 Shift + D · 종료"
                                ]
                                Rectangle {
                                    required property string modelData
                                    radius: 10
                                    color: panel.theme.card
                                    implicitHeight: 26
                                    implicitWidth: chipLabel.implicitWidth + 16
                                    Text {
                                        id: chipLabel
                                        anchors.centerIn: parent
                                        text: parent.modelData
                                        textFormat: Text.PlainText
                                        color: panel.theme.secondary
                                        font.family: panel.theme.fontFamily
                                        font.pixelSize: panel.theme.typeScale.caption
                                    }
                                }
                            }
                        }
                    }
                }
            }

            // Missing FreeRDP notice
            Caption {
                objectName: "remoteUnavailable"
                visible: !!panel.remoteState && panel.remoteState.probedOnce && !panel.available && !probeBanner.visible
                text: "FreeRDP 3 필요 · freerdp 설치 후 새로고침"
                color: panel.theme.berry
            }

            CardBox {
                id: probeBanner
                visible: probeMessage.text !== ""
                Caption {
                    id: probeMessage
                    text: panel.remoteState ? panel.remoteState.probeError : ""
                    color: panel.theme.berry
                    Accessible.role: Accessible.AlertMessage
                    Accessible.name: text
                }
                TouchButton {
                    objectName: "remoteRetryProbe"
                    theme: panel.theme
                    enabled: !!panel.remoteState && !panel.remoteState.loading
                    text: enabled ? "다시 시도" : "확인 중…"
                    label: "원격 데스크톱 상태 확인 다시 시도"
                    onClicked: panel.remoteState.refresh()
                }
            }

            // Saved profiles quick strip
            Flow {
                objectName: "remoteProfilesStrip"
                Layout.fillWidth: true
                spacing: 6
                visible: panel.profiles.length > 0
                enabled: !!panel.remoteState && !panel.remoteState.saving

                Repeater {
                    model: panel.profiles
                    TouchButton {
                        required property var modelData
                        objectName: "remoteProfile_" + modelData.id
                        theme: panel.theme
                        baseHeight: 42
                        curve: 21
                        plain: panel.selectedProfileId !== modelData.id
                        accent: panel.selectedProfileId === modelData.id
                        text: (modelData.hasSecret ? "🔑 " : "") + (modelData.name || modelData.server)
                        label: (modelData.name || modelData.server) + " 프로필 불러오기"
                        enabled: !panel.active
                        onClicked: panel.loadProfile(modelData)
                    }
                }

                TouchButton {
                    objectName: "remoteNewProfile"
                    theme: panel.theme
                    baseHeight: 42
                    curve: 21
                    plain: true
                    text: "+ 새 PC"
                    label: "새 원격 PC 입력"
                    enabled: !panel.active
                    onClicked: panel.startNewProfile()
                }
            }

            // Main responsive grid: Left = Connection, Right = Display & HDR
            GridLayout {
                Layout.fillWidth: true
                enabled: !!panel.remoteState && !panel.remoteState.saving
                columns: panel.twoColumns ? 2 : 1
                columnSpacing: 12
                rowSpacing: 12

                // Card 1: Host & Login
                CardBox {
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 1

                    RowLayout {
                        Layout.fillWidth: true
                        SectionTitle { text: "연결 대상" }
                        TouchButton {
                            objectName: "remoteDeleteProfile"
                            visible: panel.profileMatchesServer
                            theme: panel.theme
                            plain: !strong
                            strong: panel.pendingDelete === "profile"
                            baseHeight: 34
                            curve: 17
                            text: strong ? "삭제 확인" : "삭제"
                            label: strong ? "프로필 삭제 확인. " + panel.deleteProfileWarning : "선택한 프로필 삭제"
                            enabled: !panel.active
                            onClicked: panel.requestDelete("profile")
                        }
                    }
                    Caption {
                        objectName: "remoteDeleteProfileWarning"
                        visible: panel.pendingDelete === "profile"
                        text: panel.deleteProfileWarning
                        color: panel.theme.berry
                        Accessible.role: Accessible.AlertMessage
                        Accessible.name: text
                    }

                    FieldLabel { text: "표시 이름 (선택)" }
                    ToolField {
                        objectName: "remoteNameField"
                        theme: panel.theme
                        label: "프로필 표시 이름"
                        placeholderText: "예: 메인 윈도우 PC"
                        text: panel.profileName
                        enabled: !panel.active
                        onTextEdited: panel.profileName = text
                    }

                    FieldLabel { text: "서버 주소" }
                    ToolField {
                        objectName: "remoteServerField"
                        theme: panel.theme
                        label: "원격 서버 주소"
                        placeholderText: "예: 192.168.0.10:3389"
                        text: panel.serverText
                        maximumLength: 128
                        enabled: !panel.active
                        onTextEdited: panel.serverText = text
                        Keys.onReturnPressed: panel.submitConnect()
                    }

                    FieldLabel { text: "Windows 사용자 이름" }
                    ToolField {
                        objectName: "remoteUserField"
                        theme: panel.theme
                        label: "Windows 사용자 이름"
                        placeholderText: "사용자 이름 또는 이메일"
                        text: panel.usernameText
                        maximumLength: 128
                        enabled: !panel.active
                        onTextEdited: panel.usernameText = text
                        Keys.onReturnPressed: panel.submitConnect()
                    }

                    FieldLabel {
                        text: panel.hasSavedSecret ? "비밀번호 · 저장됨" : "비밀번호"
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        TextField {
                            id: passwordField
                            objectName: "remotePasswordField"
                            Layout.fillWidth: true
                            implicitHeight: 50
                            padding: 14
                            maximumLength: 128
                            selectByMouse: true
                            echoMode: panel.showPassword ? TextInput.Normal : TextInput.Password
                            placeholderText: panel.hasSavedSecret ? "변경할 때만 입력" : "Windows 비밀번호"
                            text: panel.passwordText
                            enabled: !panel.active
                            color: panel.theme.ink
                            placeholderTextColor: panel.theme.secondary
                            selectionColor: panel.theme.berry
                            selectedTextColor: panel.theme.paper
                            font.family: panel.theme.fontFamily
                            font.variableAxes: panel.theme.fontAxes(Font.Normal)
                            font.pixelSize: panel.theme.typeScale.body
                            Accessible.name: "Windows 비밀번호"
                            onTextEdited: panel.passwordText = text
                            Keys.onReturnPressed: panel.submitConnect()
                            background: Rectangle {
                                radius: 14
                                color: panel.theme.card
                                border.color: passwordField.activeFocus ? panel.theme.berry : panel.theme.stroke
                                border.width: passwordField.activeFocus ? 2 : 1
                            }
                        }
                        TouchButton {
                            objectName: "remoteTogglePassword"
                            theme: panel.theme
                            plain: true
                            baseHeight: 50
                            curve: 14
                            text: panel.showPassword ? "숨김" : "보기"
                            label: panel.showPassword ? "비밀번호 숨기기" : "비밀번호 보기"
                            enabled: !panel.active
                            onClicked: panel.showPassword = !panel.showPassword
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        visible: !!panel.remoteState && panel.remoteState.keyringAvailable
                        TouchButton {
                            objectName: "remoteSavePassword"
                            theme: panel.theme
                            Layout.fillWidth: true
                            baseHeight: 44
                            plain: !panel.savePassword
                            accent: panel.savePassword
                            text: panel.savePassword ? "✓ 비밀번호 저장" : "비밀번호 저장"
                            label: "시스템 키링에 비밀번호 저장"
                            enabled: !panel.active
                            Accessible.role: Accessible.CheckBox
                            Accessible.checkable: true
                            Accessible.checked: panel.savePassword
                            onClicked: panel.savePassword = !panel.savePassword
                        }
                        TouchButton {
                            objectName: "remoteClearSecret"
                            visible: panel.hasStoredSecret
                            theme: panel.theme
                            baseHeight: 44
                            plain: !strong
                            strong: panel.pendingDelete === "password"
                            text: strong ? "암호 삭제 확인" : "암호 삭제"
                            label: strong ? "저장된 비밀번호 삭제 확인" : "저장된 비밀번호 삭제"
                            enabled: !panel.active
                            onClicked: panel.requestDelete("password")
                        }
                    }
                }

                // Card 2: Display, Scaling & HDR Glare Compensation
                CardBox {
                    Layout.alignment: Qt.AlignTop
                    Layout.preferredWidth: 1

                    SectionTitle { text: "화면" }

                    FieldLabel { text: "표시할 화면" }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 6
                        Repeater {
                            model: panel.monitors
                            TouchButton {
                                required property var modelData
                                objectName: "remoteMonitor_" + modelData.output
                                theme: panel.theme
                                Layout.fillWidth: true
                                baseHeight: 48
                                plain: (panel.targetMonitorObj ? panel.targetMonitorObj.output : "") !== modelData.output
                                accent: (panel.targetMonitorObj ? panel.targetMonitorObj.output : "") === modelData.output
                                text: panel.monitorSummary(modelData)
                                label: modelData.label + " 화면 선택"
                                enabled: !panel.active
                                onClicked: panel.selectedMonitor = modelData.output
                            }
                        }
                    }

                    FieldLabel { text: "창 방식" }
                    Segmented {
                        objectName: "remoteWindowMode"
                        theme: panel.theme
                        Layout.fillWidth: true
                        label: "창 방식 선택"
                        options: [[true, "전체 화면"], [false, "창 모드"]]
                        current: panel.fullscreen
                        enabled: !panel.active
                        onChosen: value => panel.fullscreen = value
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        FieldLabel { text: "배율" }
                        Text {
                            text: panel.dpiScale === 0 ? "자동 · " + panel.resolvedDpi + "%" : panel.dpiScale + "%"
                            textFormat: Text.PlainText
                            color: panel.theme.berry
                            font.family: panel.theme.fontFamily
                            font.pixelSize: panel.theme.typeScale.caption + 1
                            font.weight: Font.Bold
                        }
                    }
                    Segmented {
                        objectName: "remoteDpiScale"
                        theme: panel.theme
                        Layout.fillWidth: true
                        label: "Windows DPI 배율 선택"
                        options: [[0, "자동"], [100, "100%"], [125, "125%"], [150, "150%"]]
                        current: panel.dpiScale
                        enabled: !panel.active
                        onChosen: value => panel.dpiScale = value
                    }

                    FieldLabel { text: "화질" }
                    Segmented {
                        objectName: "remoteCodec"
                        theme: panel.theme
                        Layout.fillWidth: true
                        label: "원격 그래픽 코덱 선택"
                        options: [["rfx", "RFX · HDR"], ["avc444", "AVC444"], ["bpp32", "32bpp"]]
                        current: panel.codec
                        enabled: !panel.active
                        onChosen: value => panel.codec = value
                    }
                    Caption {
                        objectName: "remoteCodecHint"
                        text: panel.codecHint()
                        Accessible.description: panel.codecDescription()
                    }

                    // HDR Host Glare Compensation sub-panel
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: hdrBox.implicitHeight + 24
                        radius: Math.max(12, panel.cardRadius - 6)
                        color: panel.hdrCompensate ? panel.theme.tint : panel.theme.paper
                        border.width: 1
                        border.color: panel.hdrCompensate ? panel.theme.berry : panel.theme.stroke

                        ColumnLayout {
                            id: hdrBox
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: 12
                            spacing: 8

                            TouchButton {
                                objectName: "remoteHdrToggle"
                                theme: panel.theme
                                Layout.fillWidth: true
                                baseHeight: 44
                                plain: !panel.hdrCompensate
                                accent: panel.hdrCompensate
                                text: panel.hdrCompensate ? "✓ HDR 눈부심 보정" : "HDR 눈부심 보정"
                                label: "HDR 호스트 눈부심 보정"
                                enabled: !panel.active && (!panel.remoteState || panel.remoteState.brightnessAvailable)
                                Accessible.role: Accessible.CheckBox
                                Accessible.checkable: true
                                Accessible.checked: panel.hdrCompensate
                                onClicked: panel.hdrCompensate = !panel.hdrCompensate
                            }

                            Caption {
                                text: {
                                    const monitor = panel.targetMonitorObj;
                                    if (!monitor) return "연결할 화면 확인 후 보정";
                                    if (monitor.hdr === "enabled") return "HDR 화면은 보정하지 않음";
                                    if (!monitor.outputIdentity || typeof monitor.brightness !== "number")
                                        return "화면 밝기를 확인할 수 없어 보정하지 않음";
                                    if (monitor.brightness <= panel.hdrBrightness) return "현재 밝기 유지";
                                    return "밝기 " + monitor.brightness + "% → " + panel.hdrBrightness + "% · 변경 없으면 복원";
                                }
                                Accessible.description: "HDR 원격 화면의 밝기를 낮춥니다. 종료 시 같은 화면에서 밝기가 변경되지 않았을 때만 복원합니다."
                            }

                            RowLayout {
                                visible: panel.hdrCompensate
                                Layout.fillWidth: true
                                spacing: 6
                                TouchButton {
                                    objectName: "remoteBrightnessDown"
                                    theme: panel.theme
                                    baseHeight: 40
                                    Layout.preferredWidth: 44
                                    text: "−"
                                    label: "보정 밝기 낮추기"
                                    enabled: !panel.active && panel.hdrBrightness > 25
                                    onClicked: panel.hdrBrightness = Math.max(25, panel.hdrBrightness - 5)
                                }
                                Repeater {
                                    model: [50, 65, 80]
                                    TouchButton {
                                        required property int modelData
                                        objectName: "remoteBrightness_" + modelData
                                        theme: panel.theme
                                        Layout.fillWidth: true
                                        Layout.preferredWidth: 1
                                        baseHeight: 40
                                        plain: panel.hdrBrightness !== modelData
                                        accent: panel.hdrBrightness === modelData
                                        text: modelData + "%"
                                        label: "보정 밝기 " + modelData + "%"
                                        enabled: !panel.active
                                        onClicked: panel.hdrBrightness = modelData
                                    }
                                }
                                TouchButton {
                                    objectName: "remoteBrightnessUp"
                                    theme: panel.theme
                                    baseHeight: 40
                                    Layout.preferredWidth: 44
                                    text: "+"
                                    label: "보정 밝기 높이기"
                                    enabled: !panel.active && panel.hdrBrightness < 95
                                    onClicked: panel.hdrBrightness = Math.min(95, panel.hdrBrightness + 5)
                                }
                            }
                        }
                    }
                }
            }

            // Card 3: Input & Convenience
            CardBox {
                SectionTitle { text: "입력·공유" }
                Flow {
                    Layout.fillWidth: true
                    spacing: 8
                    TouchButton {
                        objectName: "remoteMultitouch"
                        theme: panel.theme
                        baseHeight: 44
                        plain: !panel.multitouch
                        accent: panel.multitouch
                        text: panel.multitouch ? "✓ 터치·펜" : "터치·펜"
                        label: "네이티브 멀티터치와 펜 입력 전달"
                        enabled: !panel.active
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: panel.multitouch
                        onClicked: panel.multitouch = !panel.multitouch
                    }
                    TouchButton {
                        objectName: "remoteGrabKeyboard"
                        theme: panel.theme
                        baseHeight: 44
                        plain: !panel.grabKeyboard
                        accent: panel.grabKeyboard
                        text: panel.grabKeyboard ? "✓ 단축키 전달" : "단축키 전달"
                        label: "원격 화면으로 단축키 모두 전달"
                        Accessible.description: "Alt+Tab·Win·한/영 키를 포함합니다."
                        enabled: !panel.active
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: panel.grabKeyboard
                        onClicked: panel.grabKeyboard = !panel.grabKeyboard
                    }
                    TouchButton {
                        objectName: "remoteClipboard"
                        theme: panel.theme
                        baseHeight: 44
                        plain: !panel.clipboard
                        accent: panel.clipboard
                        text: panel.clipboard ? "✓ 클립보드 공유" : "클립보드 공유"
                        label: "클립보드 공유"
                        enabled: !panel.active
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: panel.clipboard
                        onClicked: panel.clipboard = !panel.clipboard
                    }
                    TouchButton {
                        objectName: "remoteAudio"
                        theme: panel.theme
                        baseHeight: 44
                        plain: !panel.audio
                        accent: panel.audio
                        text: panel.audio ? "✓ 오디오 전달" : "오디오 전달"
                        label: "원격 오디오 전달"
                        enabled: !panel.active
                        Accessible.role: Accessible.CheckBox
                        Accessible.checkable: true
                        Accessible.checked: panel.audio
                        onClicked: panel.audio = !panel.audio
                    }
                }
                Details {
                    name: "remoteShortcutDetails"
                    about: "원격 입력"
                    body: "단축키 전달에는 Alt+Tab·Win·한/영이 포함됩니다.\n전체화면 제어: 오른쪽 Shift + Enter(창 전환) · G(단축키 일시 해제) · M(최소화) · D(연결 종료)"
                }
            }

            // Primary action bar
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                TouchButton {
                    objectName: "remoteConnectButton"
                    theme: panel.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 2
                    baseHeight: 54
                    symbol: "display"
                    strong: true
                    text: panel.active && panel.remoteState.phase === "disconnecting" ? "종료 중…"
                        : panel.clientRunning ? "클라이언트 종료"
                        : panel.active ? "연결 취소"
                        : "원격 연결"
                    label: panel.active ? text : "Windows 원격 데스크톱 연결"
                    enabled: panel.active ? panel.remoteState.phase !== "disconnecting"
                        : panel.available && !panel.remoteState.saving
                    onClicked: panel.active ? panel.remoteState.disconnect() : panel.submitConnect()
                }
                TouchButton {
                    objectName: "remoteSaveButton"
                    theme: panel.theme
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    baseHeight: 54
                    text: panel.remoteState && panel.remoteState.saving ? "저장 중…" : "프로필 저장"
                    label: "현재 원격 설정 프로필 저장"
                    enabled: !panel.active && !!panel.remoteState && !panel.remoteState.saving
                    onClicked: panel.submitSave()
                }
            }

            Caption {
                objectName: "remoteStatus"
                visible: text !== ""
                text: panel.remoteState ? panel.remoteState.statusText : ""
                Accessible.role: Accessible.StaticText
                Accessible.name: text
            }
            Caption {
                id: errorBanner
                objectName: "remoteError"
                visible: text !== ""
                text: panel.remoteState ? panel.remoteState.errorMessage : ""
                color: panel.theme.berry
                Accessible.role: Accessible.AlertMessage
                Accessible.name: text
            }
        }
    }
}
