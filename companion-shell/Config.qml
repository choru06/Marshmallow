pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "design.js" as Design
import "SettingsSchema.js" as SettingsSchema
import "AppearanceColors.js" as AppearanceColors

Scope {
    id: config
    property string flavour: "Strawberry"
    property string appearanceMode: "system"
    property int nightStartHour: 19
    property int nightEndHour: 7
    property string material: "milk"
    property int opacityPercent: 90
    property string accentMode: "palette"
    property string customAccent: "#934358"
    property int surfaceRadius: 16
    property bool styleApps: false
    property bool dockAutoHide: true
    property var pinnedApps: defaultPinned
    property var recentApps: []
    // The shell draws notifications itself instead of handing them to Plasma.
    property bool shellNotifications: false
    property bool doNotDisturb: false
    // Shared by the widget board, control center, and dynamic island.
    property bool desktopWidget: true
    property var widgetOrder: ["clock", "timer", "memo", "media", "calendar", "tasks", "weather"]
    property var widgetEnabled: ["clock", "timer"]
    property string widgetPosition: "top-left"
    property string widgetSize: "comfortable"
    property string widgetClockFormat: "24h"
    property bool widgetShowMascot: true
    property string calendarWeekStart: "system"
    property bool tasksShowCompleted: true
    // Personal task text never belongs to an exported appearance profile.
    property var tasks: []
    property string mediaArtworkMode: "local"
    property int mediaSeekStep: 10
    property bool weatherEnabled: false
    property string weatherLocationName: ""
    property real weatherLatitude: 0
    property real weatherLongitude: 0
    property string weatherUnits: "celsius"
    property string weatherSceneMode: "live"
    property bool weatherAnimations: true
    property int weatherIntensity: 60
    property int focusMinutes: 25
    property int breakMinutes: 5
    property bool islandEnabled: true
    property bool islandShowMedia: true
    property bool islandShowTimer: true
    property bool islandShowVolume: true
    property bool islandShowNotices: true
    property int islandAutoCollapseSeconds: 6
    property int islandWidth: 360
    property int schemaVersion: 4
    property var customProfiles: []
    property string memo: ""
    property bool tipsSeen: false
    readonly property var defaultPinned: ["org.kde.dolphin", "firefox", "org.kde.konsole", "org.kde.kate", "systemsettings"]
    property string fontChoice: "rounded"
    property bool useSystemFont: false
    property bool animationsEnabled: true
    property bool reducedMotion: false
    property real motionStrength: 1
    property real speed: 1
    property real animationScale: 1 / speed
    property bool fades: true
    property real motionDistance: Design.travel
    property bool roundedEdges: true
    property int edgeRadius: Design.displayRadius
    property color edgeColor: "#100e10"
    property string settingsMessage: ""
    signal optionsSaved(var snapshot)
    signal optionsSaveFailed()

    // Reduced motion keeps fades and shadow changes but removes every positional movement.
    readonly property bool motionEnabled: animationsEnabled
    readonly property real travel: motionEnabled && !reducedMotion ? Math.max(0, Math.min(24, motionDistance)) : 0
    readonly property int radius: surfaceRadius
    readonly property int touchTarget: Design.touchTarget
    readonly property int pressMs: Design.pressMs
    readonly property int releaseMs: Design.releaseMs
    readonly property int openMs: Design.openMs
    readonly property int closeMs: Design.closeMs
    readonly property real overshoot: Design.overshoot
    readonly property var elevation: Design.elevation
    readonly property var typeScale: Design.typeScale
    readonly property bool roundedFontReady: roundedRegular.status === FontLoader.Ready && roundedBold.status === FontLoader.Ready
    readonly property string fontFamily: useSystemFont ? Application.font.family : fontChoice === "rounded" && roundedFontReady ? roundedRegular.name : suit.status === FontLoader.Ready ? suit.name : Application.font.family
    function fontAxes(weight) {
        return !useSystemFont && suit.status === FontLoader.Ready && fontFamily === suit.name ? { wght: weight } : {};
    }
    function duration(ms) {
        return motionEnabled ? Math.round(Math.max(0, ms) * Math.max(0, Math.min(2, animationScale))) : 0;
    }

    readonly property var flavours: ["Strawberry", "Cream", "Lavender", "Mint"]
    readonly property var lightPalettes: ({
        Strawberry: {name: "딸기우유", wallpaper: "#F5C6CD", paper: "#FFF8F8", card: "#FFF0F0", tint: "#F5D1D8", berry: "#934358", ink: "#493239", secondary: "#7B5D66"},
        Cream: {name: "크림", wallpaper: "#F6D69E", paper: "#FFFBF3", card: "#FFF7E8", tint: "#F5DAAD", berry: "#86522C", ink: "#49372E", secondary: "#776456"},
        Lavender: {name: "라벤더", wallpaper: "#D5CBEA", paper: "#FBF8FF", card: "#F5F0FF", tint: "#E1D7F3", berry: "#66518B", ink: "#3F364C", secondary: "#70637D"},
        Mint: {name: "민트", wallpaper: "#C7E1CE", paper: "#F7FCF8", card: "#EEF8F1", tint: "#CDE8D8", berry: "#376D5A", ink: "#30473C", secondary: "#576F61"}
    })
    FileView {
        id: darkSource
        path: Quickshell.shellPath("../source/dark-palettes.json")
        preload: false
        blockLoading: true
        printErrors: false
    }
    function loadDarkPalettes() {
        try {
            const source = JSON.parse(darkSource.text());
            const result = {};
            for (const name of flavours) {
                const p = source[name];
                if (!p || !["window", "view", "card", "tint", "accent", "ink", "muted"].every(k => /^#[0-9a-f]{6}$/i.test(p[k])))
                    return null;
                result[name] = {name: lightPalettes[name].name, wallpaper: p.window, paper: p.view,
                                card: p.card, tint: p.tint, berry: p.accent, ink: p.ink, secondary: p.muted};
            }
            return result;
        } catch (_) {
            return null;
        }
    }
    readonly property var darkPalettes: loadDarkPalettes()
    // Equal start/end hours deliberately disable the scheduled dark interval.
    SystemClock { id: hourClock; precision: SystemClock.Hours }
    readonly property bool evening: SettingsSchema.isNightHour(hourClock.date.getHours(), nightStartHour, nightEndHour)
    readonly property bool requestedDark: appearanceMode === "dark" || (appearanceMode === "evening" && evening)
                                          || (appearanceMode === "system" && Application.styleHints.colorScheme === Qt.ColorScheme.Dark)
    readonly property bool isDark: requestedDark && darkPalettes !== null
    readonly property var palettes: isDark ? darkPalettes : lightPalettes
    readonly property var palette: palettes[flavour] || palettes.Strawberry
    readonly property color paper: palette.paper
    readonly property color wallpaper: palette.wallpaper
    // Day uses the wallpaper’s middle foreground band, night uses the native dark window tone.
    readonly property color wallpaperTint: Qt.tint(paper, Qt.rgba(wallpaper.r, wallpaper.g, wallpaper.b, 0.32))
    readonly property real translucentOpacity: opacityPercent / 100
    function surfaceColor(blurAvailable) {
        if (material === "milk") return paper;
        if (material === "translucent" && blurAvailable)
            return Qt.rgba(wallpaperTint.r, wallpaperTint.g, wallpaperTint.b, translucentOpacity);
        return wallpaperTint;
    }
    readonly property color card: palette.card
    readonly property color ink: palette.ink
    readonly property color secondary: material === "translucent" ? Qt.tint(palette.secondary, Qt.rgba(ink.r, ink.g, ink.b, 0.65)) : palette.secondary
    readonly property var customColors: AppearanceColors.paletteAccent(customAccent, palette)
    readonly property color tint: accentMode === "custom" ? customColors.tint : palette.tint
    // Custom accents are adjusted against the opaque palette surfaces. Retain
    // that result instead of tinting it again when translucent material is used.
    readonly property color berry: accentMode === "custom" ? customColors.accent
        : material === "translucent" ? Qt.tint(palette.berry, Qt.rgba(ink.r, ink.g, ink.b, 0.57)) : palette.berry
    readonly property color stroke: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
    readonly property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
    readonly property color pressed: Qt.tint(tint, Qt.rgba(berry.r, berry.g, berry.b, 0.15))

    function fontFile(relativePath) {
        return "file://" + Quickshell.shellPath("../typography/" + relativePath).split("/").map(encodeURIComponent).join("/");
    }
    FontLoader { id: roundedRegular; source: config.fontFile("rounded/NanumSquareRoundR.ttf") }
    FontLoader { id: roundedBold; source: config.fontFile("rounded/NanumSquareRoundB.ttf") }
    FontLoader {
        id: suit
        source: config.fontFile("SUIT-Variable.ttf")
    }

    readonly property string settingsPath: {
        const xdg = Quickshell.env("XDG_CONFIG_HOME") || "";
        const home = Quickshell.env("HOME");
        return (xdg.startsWith("/") ? xdg : home + "/.config") + "/marshmallow-touch.json";
    }
    FileView {
        id: store
        objectName: "settingsStore"
        path: config.settingsPath
        preload: false
        blockLoading: true
        blockWrites: true
        atomicWrites: true
        printErrors: false
        onLoadFailed: error => {
            if (error !== FileViewError.FileNotFound)
                config.settingsMessage = "설정 파일을 읽을 수 없습니다.";
        }
        onSaveFailed: {
            config.pendingOptions = null;
            config.queuedOptions = null;
            config.settingsMessage = "설정을 저장하지 못했습니다. 설정 폴더의 쓰기 권한을 확인하세요.";
            config.optionsSaveFailed();
        }
        onSaved: {
            // Commit precisely the snapshot that finished, never a newer pending edit.
            const saved = config.pendingOptions;
            config.applyOptions(saved);
            // Keep the pending snapshot until committed values are installed.
            // Clearing it first briefly rolls optimistic models back to the
            // old task list and destroys their focused delegates on every save.
            config.pendingOptions = null;
            config.settingsMessage = config.pendingMessage;
            config.optionsSaved(saved);
            if (config.queuedOptions) Qt.callLater(config.flushOptions);
        }
    }

    property var pendingOptions: null
    property var queuedOptions: null
    property string pendingMessage: ""
    property string queuedMessage: ""
    property bool settingsWritable: true
    readonly property bool optionsSaving: pendingOptions !== null || queuedOptions !== null
    // Controls show the newest requested choices while surfaces keep the last
    // successfully saved appearance. This also lets a quick edit be reversed.
    readonly property var editingOptions: currentOptions()
    readonly property var widgetCatalog: [
        {key: "clock", name: "시계와 오늘", note: "시각·날짜와 마시멜로"},
        {key: "timer", name: "타이머와 집중", note: "시작·일시 정지·쉬는 시간"},
        {key: "memo", name: "메모", note: "저장한 메모의 첫 줄"},
        {key: "media", name: "음악", note: "재생 중이거나 멈춘 미디어"},
        {key: "calendar", name: "월간 달력", note: "월 이동·오늘·날짜 선택"},
        {key: "tasks", name: "할 일", note: "추가·완료·목록 정리"},
        {key: "weather", name: "날씨", note: "지역 날씨·체감 온도·비와 눈"}
    ]
    function normalized(data) {
        return SettingsSchema.normalize(data, {travel: Design.travel, displayRadius: Design.displayRadius});
    }
    function applyOptions(values) {
        if (values) {
            for (const key of Object.keys(values)) config[key] = values[key];
        }
    }
    function currentOptions() {
        const source = queuedOptions || pendingOptions;
        if (source) return Object.assign({}, source);
        const options = {};
        for (const name of Object.keys(normalized({}))) options[name] = config[name];
        return options;
    }
    function flushOptions() {
        if (pendingOptions || !queuedOptions) return;
        pendingOptions = queuedOptions;
        pendingMessage = queuedMessage;
        queuedOptions = null;
        queuedMessage = "";
        store.setText(JSON.stringify(pendingOptions, null, 2) + "\n");
    }
    function setOptions(values, message) {
        if (!settingsWritable) {
            settingsMessage = "더 새로운 버전의 설정 파일입니다. 해당 버전의 셸에서 변경해 주세요.";
            return false;
        }
        if (!SettingsSchema.isObject(values)) return false;
        const options = currentOptions();
        let recognized = false;
        for (const key of Object.keys(values)) {
            if (Object.prototype.hasOwnProperty.call(options, key) && key !== "schemaVersion") {
                options[key] = values[key];
                recognized = true;
            }
        }
        if (!recognized) return false;
        if (Object.prototype.hasOwnProperty.call(values, "useSystemFont") && !Object.prototype.hasOwnProperty.call(values, "fontChoice"))
            options.fontChoice = values.useSystemFont === true ? "system" : "suit";
        queuedOptions = normalized(options);
        queuedMessage = message || "";
        flushOptions();
        return true;
    }
    function setOption(key, value) {
        const values = {};
        values[key] = value;
        return setOptions(values);
    }
    function toggleOption(key) {
        const value = currentOptions()[key];
        return typeof value === "boolean" ? setOption(key, !value) : false;
    }
    function applyPreset(id) {
        const values = SettingsSchema.preset(id);
        return values ? setOptions(values, "프리셋을 적용했습니다.") : false;
    }
    function saveProfile(name) {
        name = typeof name === "string" ? name.trim().slice(0, 32) : "";
        if (!name) { settingsMessage = "프리셋 이름을 입력해 주세요."; return false; }
        const options = currentOptions();
        const profiles = options.customProfiles.slice();
        if (profiles.some(p => p.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
            settingsMessage = "같은 이름의 프리셋이 있습니다. 다른 이름을 입력해 주세요.";
            return false;
        }
        if (profiles.length >= 8) { settingsMessage = "프리셋은 8개까지 저장할 수 있습니다."; return false; }
        profiles.push({name: name, settings: SettingsSchema.profile(options)});
        return setOptions({customProfiles: profiles}, "프리셋을 저장했습니다.");
    }
    function applyProfile(name) {
        const found = currentOptions().customProfiles.find(p => p.name === name);
        return found ? setOptions(found.settings, "프리셋을 적용했습니다.") : false;
    }
    function removeProfile(name) {
        return setOptions({customProfiles: currentOptions().customProfiles.filter(p => p.name !== name)}, "프리셋을 삭제했습니다.");
    }
    function exportCustomization() { return SettingsSchema.exportProfile(currentOptions()); }
    function importCustomization(text) {
        try {
            const values = SettingsSchema.importProfile(text, {travel: Design.travel, displayRadius: Design.displayRadius});
            return setOptions(values, "가져온 설정을 적용했습니다.");
        } catch (error) {
            settingsMessage = error.message;
            return false;
        }
    }
    function resetCustomization() {
        return setOptions(SettingsSchema.profile(normalized({})), "모양·위젯·아일랜드를 기본값으로 되돌렸습니다.");
    }
    function widgetName(key) {
        const found = widgetCatalog.find(item => item.key === key);
        return found ? found.name : key;
    }
    function toggleWidget(key) {
        if (SettingsSchema.widgetIds.indexOf(key) < 0) return;
        const enabled = currentOptions().widgetEnabled;
        setOption("widgetEnabled", enabled.indexOf(key) >= 0 ? enabled.filter(id => id !== key) : enabled.concat([key]));
    }
    function moveWidget(key, offset) {
        const order = currentOptions().widgetOrder.slice();
        const from = order.indexOf(key);
        const to = from + offset;
        if (from < 0 || to < 0 || to >= order.length) return;
        order.splice(from, 1);
        order.splice(to, 0, key);
        setOption("widgetOrder", order);
    }
    Component.onCompleted: {
        const raw = store.text();
        if (raw) {
            try {
                const data = JSON.parse(raw);
                if (data === null || typeof data !== "object" || Array.isArray(data))
                    throw new Error("Invalid settings");
                if (typeof data.schemaVersion === "number" && data.schemaVersion > SettingsSchema.schemaVersion) {
                    settingsWritable = false;
                    settingsMessage = "더 새로운 버전의 설정 파일입니다. 기본 모양으로 실행합니다.";
                } else {
                    applyOptions(normalized(data));
                }
            } catch (err) {
                settingsMessage = "설정 파일을 읽을 수 없어 기본값을 사용합니다.";
            }
        }
    }
}
