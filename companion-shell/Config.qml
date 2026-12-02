pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "design.js" as Design
import "motion.js" as Motion

Scope {
    id: config
    property string flavour: "Strawberry"
    property string appearanceMode: "system"
    property string material: "milk"
    property int opacityPercent: 90
    property bool styleApps: false
    property bool dockAutoHide: true
    property bool touchGesturesEnabled: true
    property var pinnedApps: defaultPinned
    property var recentApps: []
    // The shell draws notifications itself instead of handing them to Plasma.
    property bool shellNotifications: false
    property bool doNotDisturb: false
    // A small card on the desktop with the time and the marshmallow.
    property bool desktopWidget: true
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
    property int motionSchema: 1
    property string motionBase: "house"
    property string motionDessert: "marshmallow"
    property var motionOverrides: ({})
    property var motionRecipes: []
    readonly property bool motionCustomized: Motion.customized(config)
    readonly property bool savingSettings: pendingOptions !== null || queuedOptions !== null || writeScheduled || recoveringStore
    readonly property bool canUndoMotion: !savingSettings && undoMotionStack.length > 0
    readonly property bool canRedoMotion: !savingSettings && redoMotionStack.length > 0
    signal settingsCommitted()
    signal settingsSaveFailed()
    property bool roundedEdges: true
    property int edgeRadius: Design.displayRadius
    property color edgeColor: "#100e10"
    property string settingsMessage: ""

    // Reduced motion keeps fades and shadow changes but removes every positional movement.
    readonly property bool motionEnabled: animationsEnabled
    readonly property real travel: motionEnabled && !reducedMotion ? Math.max(0, Math.min(48, motionDistance)) : 0
    readonly property int radius: Design.radius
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
    // "evening" follows the clock: dark from seven in the evening until seven in the morning.
    SystemClock { id: hourClock; precision: SystemClock.Hours }
    readonly property bool evening: hourClock.date.getHours() >= 19 || hourClock.date.getHours() < 7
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
    readonly property color tint: palette.tint
    readonly property color berry: material === "translucent" ? Qt.tint(palette.berry, Qt.rgba(ink.r, ink.g, ink.b, 0.57)) : palette.berry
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
        path: config.settingsPath
        preload: true
        blockLoading: true
        blockWrites: false
        atomicWrites: true
        printErrors: false
        onLoadFailed: error => {
            if (config.recoveringStore) config.finishStoreRecovery();
            else if (error !== FileViewError.FileNotFound)
                config.settingsMessage = "설정 파일을 읽을 수 없습니다.";
        }
        onLoaded: if (config.recoveringStore) config.finishStoreRecovery()
        onSaveFailed: {
            // FileView caches the attempted text even when the disk write
            // fails. Reload before retrying, or an identical retry is silently
            // ignored by native FileView::setText().
            config.recoveringStore = true;
            config.pendingOptions = null;
            config.pendingHistoryAction = "change";
            config.pendingText = "";
            config.settingsMessage = "설정을 저장하지 못했습니다. 설정 폴더의 쓰기 권한을 확인하세요.";
            config.settingsSaveFailed();
            Qt.callLater(config.reloadStoreAfterFailure);
        }
        onSaved: config.finishSettingsWrite()
    }

    property var pendingOptions: null
    property var queuedOptions: null
    property string pendingText: ""
    property string storeCacheText: ""
    property string pendingHistoryAction: "change"
    property string queuedHistoryAction: "change"
    property bool writeScheduled: false
    property bool recoveringStore: false
    property var undoMotionStack: []
    property var redoMotionStack: []
    function bounded(value, fallback, low, high) {
        return typeof value === "number" && Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : fallback;
    }
    function flag(value, fallback) {
        return typeof value === "boolean" ? value : fallback;
    }
    function normalized(data) {
        data = Motion.record(data) ? data : {};
        // Earlier Config.qml used duration scale, where zero disabled animation.
        const scale = bounded(data.animationScale, 1, 0, 2);
        const motion = Motion.normalize(data);
        const font = ["rounded", "suit", "system"].includes(data.fontChoice) ? data.fontChoice
                   : typeof data.useSystemFont === "boolean" ? (data.useSystemFont ? "system" : "suit") : "rounded";
        return {
            flavour: flavours.includes(data.flavour) ? data.flavour : "Strawberry",
            appearanceMode: ["system", "light", "dark", "evening"].includes(data.appearanceMode) ? data.appearanceMode : "system",
            material: ["milk", "wallpaper", "translucent"].includes(data.material) ? data.material : "milk",
            opacityPercent: Math.round(bounded(data.opacityPercent, 90, 82, 96)),
            styleApps: flag(data.styleApps, false),
            dockAutoHide: flag(data.dockAutoHide, true),
            touchGesturesEnabled: flag(data.touchGesturesEnabled, true),
            shellNotifications: flag(data.shellNotifications, false),
            doNotDisturb: flag(data.doNotDisturb, false),
            desktopWidget: flag(data.desktopWidget, true),
            memo: typeof data.memo === "string" ? data.memo.slice(0, 2000) : "",
            tipsSeen: flag(data.tipsSeen, false),
            pinnedApps: Array.isArray(data.pinnedApps)
                ? data.pinnedApps.filter(id => typeof id === "string" && /^[\w.-]{1,120}$/.test(id)).slice(0, 8)
                : defaultPinned,
            recentApps: Array.isArray(data.recentApps)
                ? data.recentApps.filter(id => typeof id === "string" && /^[\w.-]{1,120}$/.test(id)).slice(0, 7)
                : [],
            fontChoice: font,
            useSystemFont: font === "system",
            animationsEnabled: flag(data.animationsEnabled, scale > 0),
            reducedMotion: flag(data.reducedMotion, false),
            motionStrength: bounded(data.motionStrength, 1, 0, 2),
            speed: bounded(data.speed, scale > 0 ? Math.min(2, 1 / scale) : 1, 0.5, 2),
            motionDistance: Math.round(bounded(data.motionDistance, Design.travel, 0, 48)),
            motionSchema: motion.motionSchema,
            motionBase: motion.motionBase,
            motionDessert: motion.motionDessert,
            motionOverrides: motion.motionOverrides,
            motionRecipes: motion.motionRecipes,
            edgeRadius: Math.round(bounded(data.edgeRadius, Design.displayRadius, 0, 48)),
            roundedEdges: flag(data.roundedEdges, true),
            fades: flag(data.fades, true)
        };
    }
    function applyOptions(values) {
        if (values) {
            for (const key of Object.keys(values))
                config[key] = values[key];
        }
    }
    function currentOptions() {
        const options = {};
        const latest = queuedOptions || pendingOptions || config;
        for (const name of Object.keys(normalized({})))
            options[name] = latest[name];
        return options;
    }
    function scheduleSettingsWrite() {
        if (writeScheduled || pendingOptions || recoveringStore || !queuedOptions) return;
        writeScheduled = true;
        // Native FileView clears its current operation after emitting saved /
        // loadFailed. Starting another operation inside that callback can lose
        // its completion signal. Always begin work on the next event turn.
        Qt.callLater(config.flushSettingsWrite);
    }

    function flushSettingsWrite() {
        writeScheduled = false;
        if (pendingOptions || recoveringStore || !queuedOptions) return;
        pendingOptions = queuedOptions;
        pendingHistoryAction = queuedHistoryAction;
        pendingText = JSON.stringify(pendingOptions, null, 2) + "\n";
        queuedOptions = null;
        queuedHistoryAction = "change";
        // Native FileView emits NO completion signal for identical text. The
        // cached text here is updated only after a successful save or reload.
        if (pendingText === storeCacheText) finishSettingsWrite();
        else store.setText(pendingText);
    }

    function finishSettingsWrite() {
        if (!pendingOptions) return;
        const saved = pendingOptions;
        const before = Motion.snapshot(config);
        const after = Motion.snapshot(saved);
        if (JSON.stringify(before) !== JSON.stringify(after)) {
            if (pendingHistoryAction === "undo") {
                undoMotionStack = undoMotionStack.slice(0, -1);
                redoMotionStack = redoMotionStack.concat([before]).slice(-20);
            } else if (pendingHistoryAction === "redo") {
                redoMotionStack = redoMotionStack.slice(0, -1);
                undoMotionStack = undoMotionStack.concat([before]).slice(-20);
            } else {
                undoMotionStack = undoMotionStack.concat([before]).slice(-20);
                redoMotionStack = [];
            }
        }
        storeCacheText = pendingText;
        // Keep pendingOptions available while bindings react to the commit, so
        // a new request composes over the complete snapshot rather than a
        // partially applied set of properties.
        applyOptions(saved);
        pendingOptions = null;
        pendingText = "";
        pendingHistoryAction = "change";
        settingsMessage = "";
        scheduleSettingsWrite();
        settingsCommitted();
    }

    function reloadStoreAfterFailure() {
        if (recoveringStore) store.reload();
    }

    function finishStoreRecovery() {
        storeCacheText = store.text();
        recoveringStore = false;
        scheduleSettingsWrite();
    }

    // At most one asynchronous write is active. Same-turn requests coalesce;
    // later edits preserve every field in the latest requested snapshot.
    function requestOptions(patch, historyAction) {
        if (!Motion.record(patch)) return false;
        const options = currentOptions();
        const inheritedAction = queuedOptions ? queuedHistoryAction : pendingOptions ? pendingHistoryAction : "change";
        const previousMotion = Motion.snapshot(options);
        let changed = false;
        for (const key of Object.keys(patch)) {
            if (!Object.prototype.hasOwnProperty.call(options, key)) continue;
            options[key] = patch[key];
            changed = true;
        }
        if (!changed) return false;
        if (Object.prototype.hasOwnProperty.call(patch, "useSystemFont"))
            options.fontChoice = patch.useSystemFont === true ? "system" : "suit";
        const next = normalized(options);
        const action = historyAction || (JSON.stringify(previousMotion) === JSON.stringify(Motion.snapshot(next))
                ? inheritedAction : "change");
        if (pendingOptions && JSON.stringify(next) === JSON.stringify(pendingOptions)) {
            // A later request can intentionally return to the in-flight state.
            // Its successful completion already acknowledges this request.
            queuedOptions = null;
            queuedHistoryAction = "change";
        } else {
            queuedOptions = next;
            queuedHistoryAction = action;
            scheduleSettingsWrite();
        }
        return true;
    }
    function setOptions(patch) {
        return requestOptions(patch, "");
    }
    function setOption(key, value) {
        const patch = {};
        patch[key] = value;
        return setOptions(patch);
    }
    function motionValue(key) {
        return Motion.value(config, key);
    }
    function applyStyle(id) {
        if (!Motion.bases.some(item => item.id === id)) return false;
        return setOption("motionBase", id);
    }
    function applyDessert(id) {
        if (!Motion.desserts.some(item => item.id === id)) return false;
        return setOption("motionDessert", id);
    }
    function setMotionOption(key, value) {
        const definition = Motion.definition(key);
        if (definition) {
            if (typeof value !== "number" || !Number.isFinite(value)) return false;
            value = bounded(value, definition.defaultValue, definition.min, definition.max);
            if (["speed", "motionStrength", "motionDistance"].includes(key))
                return setOption(key, value);
        } else if (key === "ambientEnabled") {
            if (typeof value !== "boolean") return false;
        } else {
            const choice = Motion.choices.find(item => item.key === key);
            if (!choice || !choice.options.some(item => item.id === value)) return false;
        }
        const overrides = Object.assign({}, currentOptions().motionOverrides);
        overrides[key] = value;
        return setOption("motionOverrides", Motion.normalizeOverrides(overrides));
    }
    function resetMotionOverrides() {
        return setOptions({speed: 1, motionStrength: 1, motionDistance: Design.travel, motionOverrides: {}});
    }
    function resetMotion() {
        return setOptions({motionBase: "house", motionDessert: "marshmallow", speed: 1,
                          motionStrength: 1, motionDistance: Design.travel, motionOverrides: {}});
    }
    function saveMotionRecipe(name) {
        const options = currentOptions();
        const recipe = Motion.recipe(options, name);
        if (!recipe.name) {
            settingsMessage = "조합 이름을 입력해 주세요.";
            return false;
        }
        const recipes = options.motionRecipes.slice();
        const existing = recipes.findIndex(item => item.name === recipe.name);
        if (existing >= 0) recipes[existing] = recipe;
        else if (recipes.length < 4) recipes.push(recipe);
        else {
            settingsMessage = "조합은 4개까지 저장할 수 있습니다. 같은 이름으로 덮어쓰거나 기존 조합을 지워 주세요.";
            return false;
        }
        return setOption("motionRecipes", recipes);
    }
    function applyMotionRecipe(index) {
        const recipes = currentOptions().motionRecipes;
        if (!Number.isInteger(index) || index < 0 || index >= recipes.length) return false;
        const recipe = recipes[index];
        return setOptions({motionBase: recipe.motionBase, motionDessert: recipe.motionDessert,
                          motionOverrides: recipe.motionOverrides, speed: recipe.speed,
                          motionStrength: recipe.motionStrength, motionDistance: recipe.motionDistance});
    }
    function removeMotionRecipe(index) {
        const recipes = currentOptions().motionRecipes.slice();
        if (!Number.isInteger(index) || index < 0 || index >= recipes.length) return false;
        recipes.splice(index, 1);
        return setOption("motionRecipes", recipes);
    }
    function undoMotion() {
        if (!canUndoMotion) return false;
        return requestOptions(undoMotionStack[undoMotionStack.length - 1], "undo");
    }
    function redoMotion() {
        if (!canRedoMotion) return false;
        return requestOptions(redoMotionStack[redoMotionStack.length - 1], "redo");
    }
    Component.onCompleted: {
        const raw = store.text();
        storeCacheText = raw;
        if (raw) {
            try {
                const data = JSON.parse(raw);
                if (data === null || typeof data !== "object" || Array.isArray(data))
                    throw new Error("Invalid settings");
                applyOptions(normalized(data));
            } catch (err) {
                settingsMessage = "설정 파일을 읽을 수 없어 기본값을 사용합니다.";
            }
        }
    }
}
