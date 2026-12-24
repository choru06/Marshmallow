pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io
import "design.js" as Design
import "SettingsSchema.js" as SettingsSchema
import "ThemeCatalog.js" as ThemeCatalog
import "ThemeDraft.js" as ThemeDraft
import "WidgetLayout.js" as WidgetLayout
import "motion.js" as Motion

Scope {
    id: config
    property string flavour: "Strawberry"
    property string appearanceMode: "system"
    property int nightStartHour: 19
    property int nightEndHour: 7
    property string material: "milk"
    property int opacityPercent: 90
    property string decoration: "none"
    property int surfaceRoundness: 24
    property int surfaceRadius: 24
    property int glossStrength: 60
    property int textureStrength: 45
    property int decorationStrength: 40
    property int shadowStrength: 55
    // Runtime-only A/B switch; never persisted as an appearance option.
    readonly property bool sceneGraphShadows: Quickshell.env("MARSHMALLOW_GPU_SHADOWS") === "1"
    property string colorMode: "palette"
    property string accentMode: "palette"
    property bool customColorsEnabled: false
    property string customAccent: "#A34F70"
    property string pressColorMode: "auto"
    property string customPressColor: ""
    property bool highContrast: false
    property bool reduceTransparency: false
    property string customTint: "#F5CEDB"
    property var effectLayers: []
    property int effectStrength: 55
    property string graphicsQuality: "balanced"
    property bool graphicsOnBattery: false
    // Runtime power state is shared by every output and never written to disk.
    property bool onBatteryPower: false
    readonly property string effectiveGraphicsQuality: graphicsOnBattery && onBatteryPower ? "simple" : graphicsQuality
    property var surfaceOptics: SettingsSchema.normalizeSurfaceOptics({})
    property var surfaceRadii: SettingsSchema.normalizeSurfaceRadii({})
    property var surfaceMaterials: ({panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"})
    property var favoriteThemes: []
    // Private local paths, excluded from appearance profiles.
    property var favoriteFolders: []
    property bool styleApps: false
    property string appIconMode: "custom"
    property string appIconTheme: ""
    property bool appIconOverlay: false
    // Runtime catalogue, never serialized or included in shared profiles.
    property var iconThemeChoices: []
    property string iconPackState: "idle"
    signal refreshIconThemes()
    property bool dockAutoHide: true
    property bool touchGesturesEnabled: true
    // 화면 자판 for apps (standalone/TouchKeyboardHost.qml), a device choice:
    // "auto" (on while there is a touch screen), "on" or "off".
    property string touchKeyboardMode: "auto"
    // Open it when a text field is tapped and close it again afterwards.
    property bool touchKeyboardAutoShow: true
    // The switch from before there was a mode, kept in step: true only for "on".
    property bool touchKeyboardEnabled: false
    property string reachHand: "off"
    property var pinnedApps: defaultPinned
    property var recentApps: []
    property bool recentAppsRecording: true
    // The shell draws notifications itself instead of handing them to Plasma.
    property bool shellNotifications: false
    property bool doNotDisturb: false
    // Display names whose ordinary popups the user turned off (NotifyCenter).
    // Changed only by an explicit choice; never part of an appearance profile.
    property var notificationMutedApps: []
    // Notification history retention in minutes (0 = this session only) and
    // lock-screen privacy (only the app name while locked). Private choices.
    property int notificationRetentionMinutes: 0
    property bool notificationLockPrivacy: true
    // Shared by the widget board, control center, and dynamic island.
    property bool desktopWidget: true
    property var controlCenterShortcuts: SettingsSchema.defaultShortcuts.slice()
    property var controlCenterHidden: []
    property var widgetOrder: SettingsSchema.widgetIds.slice()
    property var widgetEnabled: ["clock", "timer"]
    property string widgetPosition: "top-left"
    property string widgetSize: "comfortable"
    property string widgetWidth: "standard"
    property string widgetSpacing: "normal"
    property int widgetColumnLimit: 0
    property string widgetFlow: "reading"
    property string widgetClockFormat: "24h"
    property bool widgetShowMascot: true
    property string calendarWeekStart: "system"
    property bool tasksShowCompleted: true
    // Personal task text is saved locally, never in an appearance profile.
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
    // Standalone sessions draw their own wallpaper (standalone/NativeWallpaper.qml).
    property string wallpaperMode: "theme"
    property string wallpaperScene: "hills"
    property string wallpaperMascot: "right"
    property bool wallpaperDrift: true
    property string wallpaperMediaPath: ""
    // Night light (standalone/NightLightState.qml); minutes of the local day.
    property bool nightLightEnabled: false
    property string nightLightSchedule: "off"
    property int nightLightTemperature: 4000
    property int nightLightStartMinute: 1260
    property int nightLightEndMinute: 420
    // Standalone lock provider: "swaylock" (default) or the opt-in Marshmallow
    // lock (standalone/LockScreen.qml), which falls back to swaylock when
    // unavailable. A device choice, never part of an appearance profile.
    property string lockProvider: "swaylock"
    property int focusMinutes: 25
    property int breakMinutes: 5
    property bool timerCompletionSound: false
    property bool autoPowerMode: false
    property bool rotationLock: false
    property int autoLockMinutes: 0
    property bool islandEnabled: true
    property bool islandShowMedia: true
    property bool islandShowTimer: true
    property bool islandShowVolume: true
    property bool islandShowNotices: true
    property int islandAutoCollapseSeconds: 6
    property string ddayTitle: "목표일"
    property string ddayDate: ""
    property string habitTitle: "물 마시기"
    property int habitCount: 0
    property int habitGoal: 8
    property string islandSize: "standard"
    property string islandTopMargin: "standard"
    property int islandWidth: 360
    property int schemaVersion: 5
    property var customProfiles: []
    property string memo: ""
    property bool tipsSeen: false
    property bool startHintShown: false
    // A running countdown (TimerState), so a restart resumes it. Private.
    property var timerSession: null
    // Runtime only, never saved: newest committed input not yet durable (Memo.qml).
    property var memoDraft: null
    // Runtime only: one full task-page draft per output, never serialized.
    // A new editor claims its key so a retiring editor cannot overwrite it.
    property var taskEditorDrafts: ({})
    property int taskEditorSequence: 0
    function claimTaskEditor(key) {
        if (typeof key !== "string" || !key || key.length > 160) return null;
        const slot = "task-page:" + key;
        const previous = taskEditorDrafts[slot];
        const next = Object.assign({}, taskEditorDrafts);
        const record = {owner: ++taskEditorSequence, draft: previous ? previous.draft : null};
        next[slot] = record;
        taskEditorDrafts = next;
        return record;
    }
    function checkpointTaskEditor(key, owner, draft) {
        const slot = "task-page:" + key;
        const record = taskEditorDrafts[slot];
        if (!record || record.owner !== owner) return false;
        const next = Object.assign({}, taskEditorDrafts);
        next[slot] = {owner: owner, draft: draft};
        taskEditorDrafts = next;
        return true;
    }
    // One runtime-only snapshot for the geometry and omitted-card notice.
    // Neither the reports nor their owner watermarks are settings/profile keys.
    property var widgetReportState: WidgetLayout.emptyReportState()
    readonly property var widgetOverflow: widgetReportState.overflow
    readonly property var widgetLayouts: widgetReportState.layouts
    property double nextWidgetLayoutOwner: 0
    readonly property var defaultPinned: ["org.kde.dolphin", "firefox", "org.kde.konsole", "org.kde.kate", "systemsettings"]
    property string fontChoice: "rounded"
    property real textScale: 1.0
    property bool useSystemFont: false
    property bool animationsEnabled: true
    property bool reducedMotion: false
    property string pressResponse: "classic"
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

    // Every button, sheet, widget and output uses the same committed theme.
    // Share a read-only recipe per channel instead of resolving it for every
    // MotionStyle. These bindings retain dependencies on all motion settings.
    readonly property var motionControlsProfile: Motion.resolve(config, "controls")
    readonly property var motionDockProfile: Motion.resolve(config, "dock")
    readonly property var motionSheetProfile: Motion.resolve(config, "sheet")
    readonly property var motionLauncherProfile: Motion.resolve(config, "launcher")
    readonly property var motionNotificationsProfile: Motion.resolve(config, "notifications")
    readonly property var motionAmbientProfile: Motion.resolve(config, "ambient")
    readonly property var controlsPlayback: Motion.playback(config, motionControlsProfile)
    readonly property var dockPlayback: Motion.playback(config, motionDockProfile)
    readonly property var sheetPlayback: Motion.playback(config, motionSheetProfile)
    readonly property var launcherPlayback: Motion.playback(config, motionLauncherProfile)
    readonly property var notificationsPlayback: Motion.playback(config, motionNotificationsProfile)
    readonly property var ambientPlayback: Motion.playback(config, motionAmbientProfile)
    function resolveMotionPlayback(channel) {
        switch (Motion.normalizeChannel(channel)) {
        case "dock": return dockPlayback;
        case "sheet": return sheetPlayback;
        case "launcher": return launcherPlayback;
        case "notifications": return notificationsPlayback;
        case "ambient": return ambientPlayback;
        default: return controlsPlayback;
        }
    }
    function resolveMotionProfile(channel) { return resolveMotionPlayback(channel).profile; }
    // Includes the brief store reload after a failed write; optionsSaving
    // below keeps its original meaning of "a snapshot awaits the disk".
    readonly property bool savingSettings: pendingOptions !== null || queuedOptions !== null || recoveringStore
    readonly property bool canUndoMotion: settingsWritable && !savingSettings && undoMotionStack.length > 0
    readonly property bool canRedoMotion: settingsWritable && !savingSettings && redoMotionStack.length > 0
    signal settingsCommitted()
    signal settingsSaveFailed()
    property bool roundedEdges: true
    property int edgeRadius: Design.displayRadius
    property color edgeColor: "#100e10"
    property string settingsMessage: ""
    // Errors about the settings file stay until they are resolved. Results
    // of one action are cleared once the sheet that showed them closes.
    property bool messageSticky: false
    function warn(text) { messageSticky = true; settingsMessage = text; }
    function showMessage(text) { messageSticky = false; settingsMessage = text; }
    function dismissNotice() { if (!messageSticky) settingsMessage = ""; }
    signal optionsSaved(var snapshot)
    signal optionsSaveFailed()

    // Reduced motion keeps fades and shadow changes but removes every positional movement.
    readonly property bool motionEnabled: animationsEnabled
    readonly property real travel: motionEnabled && !reducedMotion ? Math.max(0, Math.min(48, motionDistance)) : 0
    readonly property int radius: surfaceRoundness
    readonly property int touchTarget: Design.touchTarget
    readonly property real overshoot: Design.overshoot
    readonly property var typeScale: {
        const scaled = {};
        for (const key of Object.keys(Design.typeScale))
            scaled[key] = typeof Design.typeScale[key] === "number" ? Math.round(Design.typeScale[key] * textScale) : Design.typeScale[key];
        return scaled;
    }
    // Wait for the committed setting before loading any bundled font. The
    // default rounded face needs two weights, not the unrelated SUIT file.
    readonly property bool roundedFontRequested: settingsLoaded && !useSystemFont && fontChoice === "rounded"
    readonly property bool roundedFontReady: roundedFontRequested
        && roundedRegular.status === FontLoader.Ready && roundedBold.status === FontLoader.Ready
    readonly property bool suitFontRequested: settingsLoaded && !useSystemFont && (fontChoice !== "rounded"
        || (roundedFontRequested && (roundedRegular.status === FontLoader.Error || roundedBold.status === FontLoader.Error)))
    readonly property bool suitFontReady: suitFontRequested && suit.status === FontLoader.Ready
    readonly property string fontFamily: useSystemFont ? Application.font.family
        : roundedFontReady ? roundedRegular.name : suitFontReady ? suit.name : Application.font.family
    function fontAxes(weight) {
        return !useSystemFont && !roundedFontReady && suitFontReady && fontFamily === suit.name ? { wght: weight } : {};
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
    // Dark asked for but its colours could not be read: say so, never silently light.
    readonly property string darkUnavailableMessage: "어두운 색 파일을 읽을 수 없어 밝은 색으로 표시합니다."
    function checkDarkPalettes() {
        if (requestedDark && darkPalettes === null) {
            // A settings-file problem is more important and stays shown.
            if (!messageSticky) warn(darkUnavailableMessage);
        } else if (settingsMessage === darkUnavailableMessage) {
            showMessage("");
        }
    }
    // After the save that changed it has shown its own result.
    onRequestedDarkChanged: Qt.callLater(checkDarkPalettes)
    readonly property var palettes: isDark ? darkPalettes : lightPalettes
    readonly property var palette: ThemeCatalog.resolvePalette(palettes[flavour] || palettes.Strawberry,
        {colorMode: colorMode, accentMode: accentMode, customColorsEnabled: customColorsEnabled, customAccent: customAccent, customTint: customTint,
         pressColorMode: pressColorMode, customPressColor: customPressColor, highContrast: highContrast, reduceTransparency: reduceTransparency,
         material: material, opacityPercent: opacityPercent, surfaceMaterials: surfaceMaterials}, isDark)
    readonly property color paper: palette.paper
    readonly property color wallpaper: palette.wallpaper
    readonly property real translucentOpacity: reduceTransparency ? 1 : opacityPercent / 100
    readonly property var materialOptions: ({material: material, surfaceMaterials: surfaceMaterials})
    // Only panel and dock own native blur regions. Their overrides can enable
    // the compositor monitor even when the overall theme uses an opaque material.
    readonly property bool usesBackdropBlur: !reduceTransparency && (ThemeCatalog.isTranslucent(ThemeCatalog.effectiveMaterial(materialOptions, "panel"))
        || ThemeCatalog.isTranslucent(ThemeCatalog.effectiveMaterial(materialOptions, "dock")))
    readonly property bool glassInk: [undefined].concat(ThemeCatalog.surfaceRoles).some(role => ThemeCatalog.isTranslucent(ThemeCatalog.effectiveMaterial(materialOptions, role)))
    function surfaceColor(blurAvailable, role) {
        const selected = ThemeCatalog.effectiveMaterial(materialOptions, role);
        const body = ThemeCatalog.rgb(ThemeCatalog.surfaceTone(palette, selected));
        return Qt.rgba(body[0] / 255, body[1] / 255, body[2] / 255,
            ThemeCatalog.surfaceAlpha(selected, {opacityPercent: opacityPercent, reduceTransparency: reduceTransparency}, blurAvailable));
    }
    // Preserve surfaceColor's stored-opacity contract for existing consumers.
    // Only native blur hosts use the lighter acrylic fill; fallback RGB/alpha
    // remain exactly the same as the legacy opaque material.
    function backdropColor(blurAvailable, role) {
        const fallback = surfaceColor(false, role);
        if (!blurAvailable) return fallback;
        const selected = ThemeCatalog.effectiveMaterial(materialOptions, role);
        return Qt.rgba(fallback.r, fallback.g, fallback.b, ThemeCatalog.backdropOpacity(
            {opacityPercent: opacityPercent, reduceTransparency: reduceTransparency, highContrast: highContrast}, selected));
    }
    readonly property color card: palette.card
    readonly property color ink: palette.ink
    readonly property color secondary: palette.secondary
    readonly property color tint: palette.tint
    readonly property color berry: palette.berry
    readonly property color stroke: highContrast ? berry : Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.24))
    readonly property color hover: Qt.tint(paper, Qt.rgba(berry.r, berry.g, berry.b, 0.08))
    readonly property color pressed: palette.pressed
    readonly property color pressedStrong: palette.pressedStrong
    readonly property color pressRippleColor: palette.pressRippleColor

    function fontFile(relativePath) {
        return "file://" + Quickshell.shellPath("../typography/" + relativePath).split("/").map(encodeURIComponent).join("/");
    }
    FontLoader {
        id: roundedRegular
        objectName: "roundedRegularFont"
        Binding on source {
            when: config.roundedFontRequested
            value: config.fontFile("rounded/NanumSquareRoundR.ttf")
            restoreMode: Binding.RestoreNone
        }
    }
    FontLoader {
        id: roundedBold
        objectName: "roundedBoldFont"
        Binding on source {
            when: config.roundedFontRequested
            value: config.fontFile("rounded/NanumSquareRoundB.ttf")
            restoreMode: Binding.RestoreNone
        }
    }
    FontLoader {
        id: suit
        objectName: "suitFont"
        Binding on source {
            when: config.suitFontRequested
            value: config.fontFile("SUIT-Variable.ttf")
            restoreMode: Binding.RestoreNone
        }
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
        preload: true
        blockLoading: true
        blockWrites: true
        atomicWrites: true
        printErrors: false
        onLoadFailed: error => {
            if (!config.settingsLoaded) config.storeLoadState = error === FileViewError.FileNotFound ? "missing" : "error";
            // Never inside FileView's own callback: loading may write (a timer it resumes).
            else if (config.reloadingRestored) { const state = error === FileViewError.FileNotFound ? "missing" : "error"; Qt.callLater(() => config.finishRestoredReload(state)); }
            else if (config.recoveringStore) config.finishStoreRecovery();
            else if (error !== FileViewError.FileNotFound)
                config.warn("설정 파일을 읽을 수 없습니다.");
        }
        onLoaded: {
            if (!config.settingsLoaded) config.storeLoadState = "loaded";
            else if (config.reloadingRestored) Qt.callLater(() => config.finishRestoredReload("loaded"));
            else if (config.recoveringStore) config.finishStoreRecovery();
        }
        onSaveFailed: config.failSettingsWrite()
        onSaved: config.finishSettingsWrite()
    }

    // ---- Last weather reading ----------------------------------------------
    // The weather provider's cache (shell.qml passes it as WeatherProvider.cache):
    // one small file in the cache folder, never in the settings file or a profile.
    readonly property string weatherCachePath: {
        const xdg = Quickshell.env("XDG_CACHE_HOME") || "";
        return (xdg.startsWith("/") ? xdg : Quickshell.env("HOME") + "/.cache") + "/marshmallow-touch-weather.json";
    }
    FileView {
        id: weatherCacheFile
        objectName: "weatherCacheFile"
        path: config.weatherCachePath
        preload: true
        blockLoading: true
        atomicWrites: true
        printErrors: false
    }
    readonly property var weatherCache: ({
        load: function (key) {
            if (typeof key !== "string" || key === "") return null;
            try {
                const saved = JSON.parse(weatherCacheFile.text());
                return SettingsSchema.isObject(saved) && saved.version === 1 && saved.location === key ? saved.reading : null;
            } catch (_) {
                return null;
            }
        },
        save: function (key, reading) {
            const forget = typeof key !== "string" || key === "" || !SettingsSchema.isObject(reading);
            // Nothing to forget: no file is created just to say so.
            if (forget && weatherCacheFile.text() === "") return;
            const text = forget ? "{}\n" : JSON.stringify({version: 1, location: key, reading: reading}) + "\n";
            if (text !== weatherCacheFile.text()) weatherCacheFile.setText(text);
        }
    })

    // ---- Keeping the settings file safe -------------------------------------
    // A file that could not be read, parsed or validated (or is from a newer
    // shell) is never written over: settingsWritable stays false and the file
    // stays exactly as it is until the user picks a way forward. Moving it
    // aside, restoring the last good copy and refreshing that copy are done by
    // SettingsSchema.rescueHelper (Python), which keeps every write atomic and private.
    // "", "unreadable", "empty", "invalid", "version" or "newer".
    property string settingsProblem: ""
    readonly property bool settingsQuarantined: settingsProblem !== ""
    property bool settingsLoaded: false
    property string storeLoadState: ""
    property bool reloadingRestored: false
    property bool lastGoodAvailable: false
    property string lastGoodSavedAt: ""
    // Distinguish a failed probe from a completed probe with no usable backup.
    property string rescueStatus: "unknown"
    readonly property string rescueProgress: reloadingRestored ? qsTr("복원한 설정을 읽는 중…")
        : rescueAction === "status" ? qsTr("백업 확인 중…")
        : rescueAction === "restore" ? qsTr("백업 복원 중…")
        : rescueAction === "quarantine" ? qsTr("원래 파일 보관 중…") : ""
    property string brokenCopyPath: ""
    property string rescueAction: ""
    readonly property bool rescueBusy: rescueAction !== "" || rescue.running || reloadingRestored
    readonly property string lastGoodPath: settingsPath + ".last-good"
    // Manual checkpoint uses the same private, atomic recovery helper as
    // automatic backups. It does not export data or flush an editor's draft.
    property string manualBackupState: ""
    readonly property bool canCreateRecoveryBackup: settingsLoaded && settingsWritable
        && !settingsQuarantined && !savingSettings && !rescueBusy && saveStatus !== "failed"
        && memoDraft === null
    function createRecoveryBackup() {
        if (!canCreateRecoveryBackup) return false;
        manualBackupState = "running";
        if (runRescue(backupAction)) return true;
        manualBackupState = "failed";
        return false;
    }
    // Where this session's values came from: "loaded" (a readable file with the
    // user's own settings, or a restored backup) or "fresh" (no file, a file
    // holding only defaults, or a fresh start). Only a loaded session that has
    // saved successfully may replace the last-good copy; a fresh one may only
    // create it when none exists, so defaults never replace a good backup.
    property string settingsOrigin: "fresh"
    function problemMessage(problem) {
        const reason = {
            unreadable: "설정 파일을 열 수 없습니다.",
            empty: "설정 파일이 비어 있습니다. 저장 중에 전원이 꺼졌을 수 있습니다.",
            invalid: "설정 파일의 내용이 손상되어 읽을 수 없습니다.",
            version: "설정 파일의 버전 정보를 확인할 수 없습니다.",
            newer: "더 새로운 버전의 셸이 만든 설정 파일입니다."
        }[problem] || "설정 파일을 저장할 수 없는 상태입니다.";
        return reason + " 원래 파일은 그대로 두었고, 해결할 때까지 바꾼 설정·메모·할 일을 저장하지 않습니다."
            + " 모양 설정 맨 위의 ‘설정 파일 복구’에서 백업을 되살리거나 새로 시작할 수 있습니다.";
    }
    function quarantineSettings(problem) {
        settingsProblem = problem;
        settingsWritable = false;
        warn(problemMessage(problem));
        runRescue("status");
    }
    function runRescue(action) {
        if (rescueBusy || ["status", "backup", "seed", "quarantine", "restore"].indexOf(action) < 0) return false;
        rescueAction = action;
        if (action === "status") {
            rescueStatus = "checking";
            lastGoodAvailable = false;
            lastGoodSavedAt = "";
        }
        rescue.ticket++;
        rescue.reply = "";
        rescue.outputDone = false;
        rescue.exitDone = false;
        rescue.exitCode = -1;
        rescue.command = ["python3", "-B", "-c", SettingsSchema.rescueHelper, action, settingsPath, String(SettingsSchema.schemaVersion)];
        rescueDeadline.restart();
        rescueLaunch.restart();
        rescue.running = true;
        return true;
    }
    function finishRescue() {
        if (rescueAction === "") return;
        const action = rescueAction;
        rescueAction = "";
        rescueDeadline.stop();
        rescueLaunch.stop();
        rescueDrain.stop();
        let result = null;
        try { result = JSON.parse(rescue.reply.trim().split("\n").pop()); } catch (_) { result = null; }
        const ok = rescue.exitCode === 0 && SettingsSchema.isObject(result) && result.ok === true;
        if (action === "status") {
            const observed = ok && typeof result.lastGood === "boolean";
            lastGoodAvailable = observed && result.lastGood === true;
            lastGoodSavedAt = lastGoodAvailable && typeof result.savedAt === "string" ? result.savedAt : "";
            rescueStatus = !observed ? "failed" : lastGoodAvailable ? "available" : "unavailable";
        } else if (action === "backup" || action === "seed") {
            if (ok && result.kept !== true) { lastGoodAvailable = true; lastGoodSavedAt = Qt.formatDateTime(new Date(), "yyyy-MM-dd HH:mm"); }
            if (manualBackupState === "running") {
                // A seed may deliberately preserve an older good backup.
                // Do not claim that the newest work was copied in that case.
                manualBackupState = !ok ? "failed" : result.kept === true ? "kept" : "saved";
            }
        } else if (!ok) {
            // A timeout or an interrupted helper cannot prove the operation
            // never reached the filesystem. Keep writes blocked and recheck.
            lastGoodAvailable = false;
            lastGoodSavedAt = "";
            rescueStatus = "failed";
            warn((action === "restore" ? "백업 복원을 확인하지 못했습니다." : "원래 파일 보관을 확인하지 못했습니다.")
                 + " 설정 저장은 계속 중단됩니다. 백업 상태를 다시 확인하거나 설정 폴더와 저장 공간을 확인하세요.");
        } else if (action === "quarantine") {
            brokenCopyPath = typeof result.path === "string" ? result.path : "";
            settingsOrigin = "fresh";
            lastGoodAvailable = false;
            lastGoodSavedAt = "";
            rescueStatus = "unknown";
            applyOptions(normalized({}));
            settingsWritable = true;
            settingsProblem = "";
            const keptBackup = typeof result.lastGood === "string" ? result.lastGood : "";
            showMessage("기본값으로 새로 시작했습니다." + (brokenCopyPath ? " 읽을 수 없던 파일은 " + brokenCopyPath + "에 보관했습니다." : "")
                        + (keptBackup ? " 이전 백업은 " + keptBackup + "에 그대로 있습니다." : ""));
        } else {
            brokenCopyPath = typeof result.path === "string" ? result.path : "";
            reloadingRestored = true;
            store.reload();
        }
    }
    function finishRestoredReload(state) {
        if (!reloadingRestored) return;
        reloadingRestored = false;
        // A normal first launch permits a missing file; an acknowledged
        // restore does not. Do not unlock writes until valid bytes are read.
        if (state !== "loaded" || !SettingsSchema.inspectStoreText(store.text(), state).data) {
            settingsWritable = false;
            settingsProblem = "unreadable";
            lastGoodAvailable = false;
            lastGoodSavedAt = "";
            rescueStatus = "failed";
            warn("복원한 설정 파일을 다시 읽지 못했습니다. 설정 저장은 계속 중단됩니다. 백업 상태를 다시 확인하세요.");
            return;
        }
        if (!loadSettings(store.text(), state)) return;
        showMessage("마지막으로 정상 저장된 설정을 되살렸습니다." + (brokenCopyPath ? " 문제가 있던 파일은 " + brokenCopyPath + "에 보관했습니다." : ""));
    }
    // Explicit user actions only. Each moves the problem file aside first.
    function refreshRescueStatus() { return settingsQuarantined && runRescue("status"); }
    function startFresh() { return settingsQuarantined && runRescue("quarantine"); }
    function restoreLastGood() { return settingsQuarantined && lastGoodAvailable && runRescue("restore"); }
    // Called after a successful save only: the copy is always of a file this
    // shell has just written from values it loaded or the user made.
    function scheduleBackup() {
        if (!settingsQuarantined && !backupTimer.running) backupTimer.start();
    }
    readonly property string backupAction: settingsOrigin === "loaded" ? "backup" : "seed"
    Timer {
        id: backupTimer
        objectName: "settingsBackupTimer"
        // At most one refresh of the last-good copy per half minute of saving.
        interval: 30000
        onTriggered: if (config.settingsQuarantined || !config.runRescue(config.backupAction)) { if (!config.settingsQuarantined) restart(); }
    }
    Process {
        id: rescue
        objectName: "settingsRescue"
        property int ticket: 0
        property string reply: ""
        property bool outputDone: false
        property bool exitDone: false
        property int exitCode: -1
        stdout: StdioCollector {
            onStreamFinished: {
                if (config.rescueAction === "" || rescue.outputDone) return;
                rescue.reply = text;
                rescue.outputDone = true;
                if (rescue.exitDone) config.finishRescue();
            }
        }
        onExited: (exitCode, exitStatus) => {
            if (config.rescueAction === "" || rescue.exitDone) return;
            rescue.exitCode = exitStatus === 0 ? exitCode : -1;
            rescue.exitDone = true;
            rescueDeadline.stop();
            rescueLaunch.stop();
            const ticket = rescue.ticket;
            if (rescue.outputDone) Qt.callLater(() => {
                if (rescue.ticket === ticket) config.finishRescue();
            });
            else rescueDrain.restart();
        }
    }
    // The last output can arrive after the exit; wait for it a little.
    Timer { id: rescueDrain; interval: 2000; onTriggered: if (rescue.exitDone) config.finishRescue() }
    Timer {
        id: rescueLaunch
        interval: 2000
        onTriggered: if (config.rescueBusy && !rescue.running && !rescue.exitDone) config.finishRescue()
    }
    Timer {
        id: rescueDeadline
        objectName: "settingsRescueDeadline"
        interval: 15000
        onTriggered: {
            if (config.rescueAction === "" || rescue.exitDone) return;
            // Even a success line received just before the deadline is not
            // a confirmed operation until normal process exit.
            rescue.exitCode = -1;
            if (rescue.running) rescue.signal(9);
            config.finishRescue();
        }
    }
    function loadSettings(raw, state) {
        const verdict = SettingsSchema.inspectStoreText(raw, state);
        if (verdict.problem) {
            quarantineSettings(verdict.problem);
            return false;
        }
        const wasQuarantined = settingsQuarantined;
        if (verdict.data) {
            const values = normalized(verdict.data);
            applyOptions(values);
            // A file holding nothing but defaults is not worth a backup over a real one.
            settingsOrigin = SettingsSchema.sameValue(values, normalized({})) ? "fresh" : "loaded";
        } else {
            settingsOrigin = "fresh";
        }
        settingsWritable = true;
        // Last: readers of settingsQuarantined (TimerState) see the loaded values.
        settingsProblem = "";
        if (wasQuarantined && messageSticky) showMessage("");
        return true;
    }

    // Non-notifying ownership gate: QML property assignments emit signals
    // synchronously. Only a complete queue handoff may dispatch FileView,
    // and only one terminal callback may retire the in-flight write.
    readonly property var writeGate: ({composing:false,transferring:false,completing:false,failing:false})
    property var pendingOptions: null
    property var queuedOptions: null
    property string pendingMessage: ""
    property string queuedMessage: ""
    property bool settingsWritable: true
    property string pendingText: ""
    property string pendingHistoryAction: "change"
    property string queuedHistoryAction: "change"
    property bool recoveringStore: false
    property string failedText: ""
    // Motion undo/redo history lives only in this shell process (20 steps).
    property var undoMotionStack: []
    property var redoMotionStack: []
    property string saveStatus: ""
    Timer { id: saveStatusTimer; interval: 2200; onTriggered: config.saveStatus = "" }
    readonly property string themeUndoLabel: themeUndoRecord ? themeUndoRecord.label : "직전 설정"
    property string coalescedThemeKey: ""
    Timer { id: themeEditTimer; interval: 700; onTriggered: config.coalescedThemeKey = "" }
    // Keep a history record attached to each write, not just the latest
    // requested snapshot. Only an acknowledged write advances durable history.
    // Shared across settings views and outputs, never serialized.
    property var themeComposition: ThemeDraft.emptySession()
    property var themeUndoRecord: null
    property var durableThemeUndoRecord: null
    property var pendingThemeUndoRecord: null
    property var queuedThemeUndoRecord: null
    readonly property var themeUndoOptions: themeUndoRecord ? themeUndoRecord.before : null
    property int themeUndoGeneration: 0
    // A nonzero marker consumes that generation after a successful undo or
    // replacement. Failed writes retain the snapshot and become retryable.
    property int pendingUndoGeneration: 0
    property int queuedUndoGeneration: 0
    readonly property bool optionsSaving: pendingOptions !== null || queuedOptions !== null
    readonly property bool canUndoTheme: settingsWritable && themeUndoRecord !== null
        && (!pendingOptions || pendingUndoGeneration !== themeUndoRecord.generation)
        && (!queuedOptions || queuedUndoGeneration !== themeUndoRecord.generation)
        && Object.keys(ThemeCatalog.themeUndoPatch(themeUndoRecord,editingOptions)).length > 0
    // Controls show the newest requested choices while surfaces keep the last
    // successfully saved appearance. This also lets a quick edit be reversed.
    // A snapshot to read, never to modify: the queued or in-flight request, or
    // the saved values themselves. No copy is made, so reading it is cheap.
    // After a save it stays the very snapshot that was written, so readers see
    // one change per save (the request), not a second one when it lands.
    // Publish snapshots explicitly rather than updating a binding during
    // dependent focus, field and layout callbacks.
    property var editingOptions: normalized({})
    property bool publishingEditingOptions: false
    property bool applyingOptions: false
    readonly property var optionKeys: Object.keys(normalized({}))
    readonly property var savedSnapshot: ({value: null})
    // A computed object with an onChanged handler can be evaluated lazily by
    // a reader during its own binding evaluation. Publishing from that handler
    // re-enters the reader. Observe the actual persisted property signals
    // instead; batched writes still publish one coherent snapshot.
    function committedOptionChanged() {
        if (settingsLoaded && !applyingOptions && !queuedOptions && !pendingOptions)
            publishEditingOptions();
    }
    function connectCommittedOptions() {
        for (const name of optionKeys)
            config[name + "Changed"].connect(config.committedOptionChanged);
    }
    onQueuedOptionsChanged: publishEditingOptions()
    onPendingOptionsChanged: publishEditingOptions()
    function publishEditingOptions() {
        if (!settingsLoaded || applyingOptions) return;
        if (publishingEditingOptions) {
            Qt.callLater(publishEditingOptions);
            return;
        }
        const pending = queuedOptions || pendingOptions;
        const next = pending || savedOptions();
        if (!next || editingOptions === next
                || (!pending && SettingsSchema.sameValue(editingOptions, next))) return;
        publishingEditingOptions = true;
        try {
            editingOptions = next;
        } finally {
            publishingEditingOptions = false;
        }
    }
    readonly property var themeRecipes: ThemeCatalog.recipes
    readonly property var materialCatalog: ThemeCatalog.materials
    readonly property var decorationCatalog: ThemeCatalog.decorations
    readonly property var effectCatalog: ThemeCatalog.effects
    readonly property var categoryCatalog: ThemeCatalog.categories
    readonly property string activeThemeRecipe: ThemeCatalog.matchRecipe(editingOptions)
    readonly property var widgetCatalog: [
        {key: "clock", name: "시계와 오늘", note: "시각·날짜와 마시멜로"},
        {key: "timer", name: "타이머와 집중", note: "시작·일시 정지·쉬는 시간"},
        {key: "memo", name: "메모", note: "저장한 메모의 첫 줄"},
        {key: "media", name: "음악", note: "재생 중이거나 멈춘 미디어"},
        {key: "calendar", name: "월간 달력", note: "월 이동·오늘·날짜 선택"},
        {key: "tasks", name: "할 일", note: "추가·완료·목록 정리"},
        {key: "weather", name: "날씨", note: "지역 날씨·체감 온도·비와 눈"},
        {key: "system", name: "시스템", note: "시스템 상태"},
        {key: "shortcuts", name: "바로가기", note: "자주 쓰는 기능"},
        {key: "dday", name: "디데이", note: "목표일까지 남은 날"},
        {key: "habit", name: "습관", note: "실천 횟수와 목표"}
    ]
    function normalized(data) {
        const options = SettingsSchema.normalize(data, {travel: Design.travel, displayRadius: Design.displayRadius});
        if (options.widgetOrder.length < SettingsSchema.widgetIds.length)
            options.widgetOrder = SettingsSchema.completeWidgetOrder(options.widgetOrder, SettingsSchema.widgetIds);
        return options;
    }
    function applyOptions(values) {
        if (!values) return;
        // Only changed values are assigned: an unrelated save (memo, a recent
        // app) must not hand every array and object a new identity and wake
        // every binding, repaint and MotionStyle that reads them.
        const wasApplying = applyingOptions;
        applyingOptions = true;
        try {
            for (const key of Object.keys(values)) {
                if (key === "tasks") {
                    // Task delegates follow the identity of the queued list.
                    if (config.tasks !== values.tasks) config.tasks = values.tasks;
                } else if (!SettingsSchema.sameValue(config[key], values[key])) {
                    config[key] = SettingsSchema.clone(values[key]);
                }
            }
        } finally {
            applyingOptions = wasApplying;
        }
        if (!wasApplying) publishEditingOptions();
    }
    function propertyOptions() {
        const options = {};
        for (const name of optionKeys) options[name] = config[name];
        return options;
    }
    // Reuse the committed snapshot when equal; keep binding evaluation read-only.
    function savedOptions() {
        const fresh = propertyOptions();
        const last = savedSnapshot.value;
        if (last && optionKeys.every(key => last[key] === fresh[key] || SettingsSchema.sameValue(last[key], fresh[key])))
            return last;
        return fresh;
    }
    function copyOptions(values) {
        // TasksState replaces the list when editing; readers keep its model
        // identity through queued writes and successful save completion.
        return SettingsSchema.copyOptions(values);
    }
    // A private copy of the newest requested options, safe to modify.
    function currentOptions() {
        return copyOptions(queuedOptions || pendingOptions || propertyOptions());
    }
    function flushOptions() {
        if (writeGate.composing || writeGate.transferring || writeGate.completing || writeGate.failing
                || pendingOptions || !queuedOptions) return;
        // Capture the entire queue entry before publishing any notifying
        // property. An observer may enqueue a newer entry during handoff.
        const entry = {options:queuedOptions, message:queuedMessage, undo:queuedUndoGeneration,
            themeUndo:queuedThemeUndoRecord, history:queuedHistoryAction};
        const text = JSON.stringify(entry.options, null, 2) + "\n";
        // Until the reload after a failed write finishes, FileView still
        // caches the failed text. Only an identical retry must wait.
        if (recoveringStore && text === failedText) return;
        writeGate.transferring = true;
        try {
            pendingMessage = entry.message;
            pendingUndoGeneration = entry.undo;
            pendingThemeUndoRecord = entry.themeUndo;
            pendingHistoryAction = entry.history;
            pendingText = text;
            pendingOptions = entry.options;
            // Never erase a successor submitted by a notification above.
            // Metadata belongs to queuedOptions only while it is non-null.
            if (queuedOptions === entry.options) queuedOptions = null;
            // Native FileView emits no completion for an unchanged cache.
            if (!recoveringStore && text === store.text()) finishSettingsWrite();
            else store.setText(text);
        } catch (error) {
            if (pendingOptions === entry.options) failSettingsWrite();
            else throw error;
        } finally {
            writeGate.transferring = false;
            if (!pendingOptions && queuedOptions) Qt.callLater(flushOptions);
        }
    }
    function finishSettingsWrite() {
        if (!pendingOptions || writeGate.completing || writeGate.failing) return;
        // Capture the retiring write before emitting any property changes.
        const saved = pendingOptions;
        const undoGeneration = pendingUndoGeneration;
        const message = pendingMessage;
        const history = pendingHistoryAction;
        const undoRecord = pendingThemeUndoRecord;
        writeGate.completing = true;
        try {
            saveStatus = "applied";
            saveStatusTimer.restart();
            durableThemeUndoRecord = undoRecord;
            pendingThemeUndoRecord = null;
            // A successful write also refreshes FileView's cache from the disk.
            recoveringStore = false;
            failedText = "";
            const before = Motion.snapshot(config);
            const after = Motion.snapshot(saved);
            if (JSON.stringify(before) !== JSON.stringify(after)) {
                if (history === "undo") {
                    undoMotionStack = undoMotionStack.slice(0, -1);
                    redoMotionStack = redoMotionStack.concat([before]).slice(-20);
                } else if (history === "redo") {
                    redoMotionStack = redoMotionStack.slice(0, -1);
                    undoMotionStack = undoMotionStack.concat([before]).slice(-20);
                } else {
                    undoMotionStack = undoMotionStack.concat([before]).slice(-20);
                    redoMotionStack = [];
                }
            }
            // Keep optimistic task models alive until their saved snapshot is installed.
            applyOptions(saved);
            savedSnapshot.value = saved;
            // Clearing pendingOptions publishes the durable/new queued view.
            // Keep its metadata until the next handoff; a nested setter must
            // never have its in-flight metadata reset by the retiring callback.
            pendingOptions = null;
            // An undo or full customization replacement consumes only the
            // history attached to that successful write. Older completions must
            // not clear the history of a newer recipe still in the queue.
            if (themeUndoRecord && undoGeneration > 0 && undoGeneration === themeUndoRecord.generation)
                themeUndoRecord = null;
            if (memoDraft !== null && saved.memo === memoDraft
                    && (!queuedOptions || queuedOptions.memo === memoDraft)) memoDraft = null;
            showMessage(message);
            scheduleBackup();
            themeComposition = ThemeDraft.settleSession(themeComposition,saved);
            optionsSaved(saved);
            settingsCommitted();
        } finally {
            writeGate.completing = false;
            // Never start another FileView operation inside its callback.
            if (queuedOptions) Qt.callLater(flushOptions);
        }
    }
    function failSettingsWrite() {
        if (!pendingOptions || writeGate.completing || writeGate.failing) return;
        writeGate.failing = true;
        writeGate.completing = true;
        try {
            // FileView caches the attempted text even when the disk write
            // fails. Reload before retrying, or an identical retry is silently
            // ignored by native FileView::setText().
            config.saveStatus = "failed";
            saveStatusTimer.stop();
            config.recoveringStore = true;
            config.failedText = config.pendingText;
            // A memo written as its sheet closed has no page left to keep it:
            // keep the newest unsaved text here, so reopening shows and saves it.
            const attempted = config.queuedOptions || config.pendingOptions;
            // The editor may already have typed a newer value that has not
            // reached the settings queue. Only recover the attempted value
            // when no newer draft is available (an empty string is a draft).
            if (config.memoDraft === null && attempted && typeof attempted.memo === "string" && attempted.memo !== config.memo)
                config.memoDraft = attempted.memo;
            config.pendingOptions = null;
            config.queuedOptions = null;
            // A failed optimistic recipe must not replace the last durable
            // undo target, including when several edits were queued.
            config.themeUndoRecord = config.durableThemeUndoRecord;
            config.pendingThemeUndoRecord = null;
            config.queuedThemeUndoRecord = null;
            config.coalescedThemeKey = "";
            themeEditTimer.stop();
            config.pendingUndoGeneration = 0;
            config.queuedUndoGeneration = 0;
            config.pendingMessage = "";
            config.queuedMessage = "";
            config.pendingHistoryAction = "change";
            config.queuedHistoryAction = "change";
            config.pendingText = "";
            config.warn("설정을 저장하지 못했습니다. 바꾼 내용은 저장되지 않았고 원래 파일은 그대로입니다. 저장 공간과 설정 폴더의 쓰기 권한을 확인하세요.");
            config.themeComposition = ThemeDraft.settleSession(config.themeComposition,null);
            // Only after both failed snapshots and their history are retired
            // may an explicit retry from a terminal observer be accepted.
            writeGate.failing = false;
            config.optionsSaveFailed();
            config.settingsSaveFailed();
        } finally {
            writeGate.failing = false;
            writeGate.completing = false;
            Qt.callLater(config.reloadStoreAfterFailure);
            if (queuedOptions) Qt.callLater(flushOptions);
        }
    }
    function reloadStoreAfterFailure() {
        // FileView caches the attempted text even when the disk write fails.
        // Reload before the next write, or an identical retry is silently
        // ignored by native FileView::setText().
        if (recoveringStore && !pendingOptions) store.reload();
    }
    function finishStoreRecovery() {
        recoveringStore = false;
        failedText = "";
        if (queuedOptions) Qt.callLater(flushOptions);
    }
    function setOptions(values, message, undoGeneration, historyAction, explicitTheme) {
        // During rollback there is no valid optimistic base. A nested
        // caller receives false, never an acknowledgement of a lost patch.
        if (writeGate.composing || writeGate.failing) return false;
        writeGate.composing = true;
        try {
            if (!settingsWritable) {
                warn(problemMessage(settingsProblem));
                return false;
            }
            if (!SettingsSchema.isObject(values)) return false;
            const inheritedUndo = queuedOptions ? queuedUndoGeneration : pendingOptions ? pendingUndoGeneration : 0;
            const inheritedAction = queuedOptions ? queuedHistoryAction : pendingOptions ? pendingHistoryAction : "change";
            const previous = currentOptions();
            // Patch only top-level options; normalized() constructs new task
            // rows. Keep the same read-only task snapshot until normalization.
            const options = copyOptions(previous);
            values = SettingsSchema.quietOwnershipPatch(previous, SettingsSchema.normalizePatch(values));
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
            const requested = normalized(options);
            // Unrelated appearance writes must not rebuild focused task delegates.
            if (SettingsSchema.sameValue(previous.tasks, requested.tasks)) requested.tasks = previous.tasks;
            if (!savingSettings && SettingsSchema.sameValue(previous, requested)) {
                if (themeUndoRecord && undoGeneration > 0 && undoGeneration === themeUndoRecord.generation) {
                    themeUndoRecord = null;
                    durableThemeUndoRecord = null;
                }
                showMessage(message || "");
                return true;
            }
            if ((explicitTheme || typeof undoGeneration !== "number")
                    && !SettingsSchema.sameValue(ThemeCatalog.appearance(previous), ThemeCatalog.appearance(requested))) {
                const changed = ThemeCatalog.appearanceKeys.filter(key => !SettingsSchema.sameValue(previous[key], requested[key]));
                const sliders = ["opacityPercent", "surfaceRadius", "surfaceRoundness", "glossStrength", "textureStrength", "decorationStrength", "shadowStrength", "effectStrength"];
                const sliderKey = !explicitTheme && changed.every(key => sliders.indexOf(key) >= 0)
                    ? changed.filter(key => key !== "surfaceRadius").join(",") || changed.join(",") : "";
                if (!sliderKey || sliderKey !== coalescedThemeKey || !themeEditTimer.running || !themeUndoRecord
                        || !SettingsSchema.sameValue(themeUndoRecord.after, ThemeCatalog.appearance(previous)))
                    captureThemeUndo(previous,requested);
                else themeUndoRecord = Object.assign({},themeUndoRecord,{after:ThemeCatalog.appearance(requested)});
                coalescedThemeKey = sliderKey;
                if (sliderKey) themeEditTimer.restart(); else themeEditTimer.stop();
            }
            // A request that leaves the motion snapshot alone keeps the history
            // intent (undo/redo) of the write it is composed over.
            const action = historyAction || (JSON.stringify(Motion.snapshot(previous)) === JSON.stringify(Motion.snapshot(requested))
                    ? inheritedAction : "change");
            queuedMessage = message || "";
            queuedUndoGeneration = typeof undoGeneration === "number" ? undoGeneration : inheritedUndo;
            queuedThemeUndoRecord = themeUndoRecord && queuedUndoGeneration !== themeUndoRecord.generation ? themeUndoRecord : null;
            queuedHistoryAction = action;
            // The entry's metadata is complete. Reentrant observers of this
            // publication may compose another patch on top of this snapshot.
            writeGate.composing = false;
            queuedOptions = requested;
            flushOptions();
            return true;
        } finally {
            writeGate.composing = false;
        }
    }
    function setOption(key, value) {
        const values = {};
        values[key] = value;
        return setOptions(values);
    }
    function toggleOption(key) {
        const value = editingOptions[key];
        return typeof value === "boolean" ? setOption(key, !value) : false;
    }
    function applyPreset(id) {
        // Presets carry no accessibility/behaviour keys (SettingsSchema.behaviourKeys).
        const values = SettingsSchema.preset(id);
        return values ? replaceCustomization(values, "프리셋을 적용했습니다.") : false;
    }
    function applyThemeRecipe(id, scope, role) {
        const previous = currentOptions();
        const values = ThemeCatalog.recipePatch(id, scope, previous, role);
        if (!values) return false;
        const partial = scope !== undefined && scope !== "all";
        // A matching ingredient must not replace the previous undo target.
        if (partial && settingsWritable && ThemeCatalog.scopeMatches(previous, id, scope, role)) return true;
        return changeTheme(values, partial ? "선택한 요소를 적용했습니다." : "테마를 적용했습니다.");
    }
    function setComposition(next) {
        if (!next) return false;
        if (themeComposition !== next) themeComposition = next;
        return true;
    }
    function beginThemeComposition() {
        return setComposition(ThemeDraft.beginSession(themeComposition,currentOptions()));
    }
    function recordThemeComposition(next) {
        return setComposition(ThemeDraft.recordSession(themeComposition,next,currentOptions()));
    }
    function stepThemeComposition(redo) {
        return setComposition(ThemeDraft.stepSession(themeComposition,redo));
    }
    function resolveThemeComposition(keepStaged) {
        return setComposition(ThemeDraft.resolveSession(themeComposition,currentOptions(),keepStaged));
    }
    function discardThemeComposition() {
        return setComposition(ThemeDraft.discardSession(themeComposition));
    }
    function commitThemeComposition() {
        if (!settingsWritable || savingSettings) return false;
        const next = ThemeDraft.prepareSession(themeComposition,currentOptions());
        if (!next) return false;
        themeComposition = next;
        if (!applyThemeDraft(next.draft)) {
            themeComposition = ThemeDraft.settleSession(themeComposition,null);
            return false;
        }
        if (!savingSettings) themeComposition = ThemeDraft.settleSession(themeComposition,currentOptions());
        return true;
    }
    function applyThemeDraft(draft) {
        if (!settingsWritable || savingSettings) return false;
        const plan = ThemeCatalog.draftPlan(draft, currentOptions());
        if (!plan.valid || plan.conflicts.length || !plan.count) return false;
        // Normalize and publish the entire composition through one settings write.
        return changeTheme(plan.patch, "조합판의 테마를 적용했습니다.");
    }
    function captureThemeUndo(before, after) {
        const id = ThemeCatalog.matchRecipe(before);
        const match = themeRecipes.find(recipe => recipe.id === id);
        themeUndoRecord = {before:ThemeCatalog.appearance(before),after:ThemeCatalog.appearance(after),
            label:match ? match.name : "직전 설정",generation:++themeUndoGeneration};
    }
    function changeTheme(values, message) {
        if (!settingsWritable) return setOptions(values, message);
        coalescedThemeKey = "";
        themeEditTimer.stop();
        return setOptions(values, message, 0, undefined, true);
    }
    function shuffleTheme(keepColors) {
        const values = ThemeCatalog.surprise(currentOptions(), Math.floor(Math.random() * 4294967296), keepColors === true);
        return changeTheme(values, keepColors ? "재질과 장식을 바꿨습니다. 색상은 그대로입니다." : "새 조합을 골랐습니다.");
    }
    function undoThemeChange() {
        if (!canUndoTheme) return false;
        coalescedThemeKey = "";
        themeEditTimer.stop();
        const patch = ThemeCatalog.themeUndoPatch(themeUndoRecord,currentOptions());
        return Object.keys(patch).length > 0
            && setOptions(patch, "이전 테마 조합으로 돌아왔습니다.", themeUndoRecord.generation);
    }
    function clearThemeUndo() {
        themeUndoGeneration += 1;
        themeUndoRecord = null;
        durableThemeUndoRecord = null;
        pendingThemeUndoRecord = null;
        queuedThemeUndoRecord = null;
    }
    function replaceCustomization(values, message) {
        // A replacement that changes appearance consumes the old undo only
        // when durable. A scoped icon, motion or layout transfer must not.
        const previous = currentOptions();
        const requested = normalized(Object.assign({}, previous, SettingsSchema.normalizePatch(values)));
        const changed = !SettingsSchema.sameValue(ThemeCatalog.appearance(previous),ThemeCatalog.appearance(requested));
        return changed ? setOptions(values,message,themeUndoRecord ? themeUndoRecord.generation : 0)
            : setOptions(values,message);
    }
    function setSurfaceMaterial(role, id) {
        if (SettingsSchema.surfaceRoles.indexOf(role) < 0 || (id !== "inherit" && SettingsSchema.materialIds.indexOf(id) < 0)) return false;
        const overrides = SettingsSchema.clone(currentOptions().surfaceMaterials);
        overrides[role] = id;
        return setOptions({surfaceMaterials: overrides});
    }
    function toggleFavoriteTheme(id) {
        if (!ThemeCatalog.recipe(id)) return false;
        const favorites = currentOptions().favoriteThemes;
        const exists = favorites.indexOf(id) >= 0;
        if (!exists && favorites.length >= 32) {
            showMessage("즐겨찾기는 32개까지 담을 수 있습니다.");
            return false;
        }
        return setOptions({favoriteThemes: exists ? favorites.filter(value => value !== id) : favorites.concat([id])});
    }
    function saveProfile(name, fromDraft) {
        name = typeof name === "string" ? name.trim().slice(0, 32) : "";
        if (!name) { showMessage("프리셋 이름을 입력해 주세요."); return false; }
        const options = currentOptions();
        // Never snapshot an in-flight or conflicting composition. Re-read the
        // authoritative session here, not a potentially stale view snapshot.
        if (fromDraft === true && (!settingsWritable || savingSettings)) return false;
        const settings = fromDraft === true ? ThemeDraft.profileSnapshot(themeComposition,options)
            : SettingsSchema.profile(options);
        if (!settings) { showMessage("조합판의 변경과 충돌을 먼저 확인해 주세요."); return false; }
        const profiles = options.customProfiles.slice();
        if (profiles.some(p => p.name.toLocaleLowerCase() === name.toLocaleLowerCase())) {
            showMessage("같은 이름의 프리셋이 있습니다. 다른 이름을 입력해 주세요.");
            return false;
        }
        if (profiles.length >= 8) { showMessage("프리셋은 8개까지 저장할 수 있습니다."); return false; }
        profiles.push({name: name, settings: settings});
        return setOptions({customProfiles: profiles}, "프리셋을 저장했습니다.");
    }
    function applyProfile(name, scope) {
        const found = currentOptions().customProfiles.find(p => p.name === name);
        const values = found ? SettingsSchema.scopedProfile(found.settings, scope, false) : null;
        return values && Object.keys(values).length ? replaceCustomization(values, "프리셋을 적용했습니다.") : false;
    }
    function exportNamedProfile(name, scope) {
        const found = currentOptions().customProfiles.find(p => p.name === name);
        return found ? SettingsSchema.exportProfile(found.settings, true, scope) : "";
    }
    function removeProfile(name) {
        return setOptions({customProfiles: currentOptions().customProfiles.filter(p => p.name !== name)}, "프리셋을 삭제했습니다.");
    }
    // look === true leaves out reduced motion, gestures, dock auto-hide and
    // units, so undoing a preset never switches them back.
    function exportCustomization(look, scope) { return SettingsSchema.exportProfile(editingOptions, look === true, scope); }
    function importCustomization(text, message, scope) {
        try {
            // Validate the entire untrusted document before selecting a group.
            const imported = SettingsSchema.importProfile(text, {travel: Design.travel, displayRadius: Design.displayRadius});
            const values = SettingsSchema.scopedProfile(imported, scope, true);
            if (!values || !Object.keys(values).length) throw new Error("선택한 범위에 가져올 설정이 없습니다.");
            return replaceCustomization(values, message || "가져온 설정을 적용했습니다.");
        } catch (error) {
            showMessage(error.message);
            return false;
        }
    }
    // Undo of a preset, reset or import: puts back the exported snapshot.
    function restoreCustomization(text) {
        return importCustomization(text, "이전 설정으로 되돌렸습니다.");
    }
    // Look, font, motion style, widgets (with timer lengths) and island only.
    // Reduced motion, animations, gestures, dock auto-hide and units stay as
    // the user set them; memo, tasks, pins and saved presets are not touched.
    function resetCustomization() {
        return replaceCustomization(SettingsSchema.lookOnly(SettingsSchema.profile(normalized({}))),
            "모양·글꼴·움직임 스타일·위젯·아일랜드를 기본값으로 되돌렸습니다. 움직임 줄이기·애니메이션·제스처·독 자동 숨기기·날씨 단위와 메모·할 일은 그대로입니다.");
    }
    function allocateWidgetLayoutOwner() { return ++nextWidgetLayoutOwner; }
    function reportWidgetLayout(screen, report, owner) {
        const next = WidgetLayout.updateReport(widgetReportState,screen,report,owner);
        if (!SettingsSchema.sameValue(widgetReportState,next)) widgetReportState = next;
    }
    function releaseWidgetLayout(screen, owner) {
        const next = WidgetLayout.updateReport(widgetReportState,screen,null,owner,true);
        if (!SettingsSchema.sameValue(widgetReportState,next)) widgetReportState = next;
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
            value = SettingsSchema.bounded(value, definition.defaultValue, definition.min, definition.max);
            if (["speed", "motionStrength", "motionDistance"].includes(key))
                return setOption(key, value);
            if (key === "curveX1") value = Math.min(value, Motion.value(currentOptions(), "curveX2"));
            if (key === "curveX2") value = Math.max(value, Motion.value(currentOptions(), "curveX1"));
            if (/^timeline(?:X|Y|Scale|Rotation|Opacity)?Count$/.test(key)) value = Math.round(value);
            const opacityMatch=/^timelineOpacityValue([1-6])$/.exec(key);
            if(opacityMatch){
                const points=Motion.timelineTrackHandles(currentOptions(),"opacity");
                const i=(Number(opacityMatch[1])-1)*2;
                if(i<points.length){
                    const low=i>0?points[i-1]:0, high=i+2<points.length?points[i+3]:1;
                    value=Motion.bounded(value,points[i+1],low,high);
                }
            }
            const match = /^timeline(X|Y|Scale|Rotation|Opacity)?Time([1-6])$/.exec(key);
            if (match) {
                const axis=match[1] ? match[1].toLowerCase() : "master";
                const handles = Motion.timelineTrackHandles(currentOptions(),axis);
                const i = (Number(match[2])-1)*2;
                if (i < handles.length) {
                    const low = i > 0 ? handles[i-2]+0.04 : 0.04;
                    const high = i+2 < handles.length ? handles[i+2]-0.04 : 0.96;
                    value = Motion.bounded(value, handles[i], low, high);
                }
            }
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
    function setMotionKeyframes(points) {
        if (!Array.isArray(points) || points.length !== 4 || !points.every(Number.isFinite)) return false;
        const overrides = Object.assign({}, currentOptions().motionOverrides, {
            keyframeTime1: Motion.bounded(points[0], 0.25, 0.1, 0.45),
            keyframeValue1: Motion.bounded(points[1], 0.45, -0.3, 1.3),
            keyframeTime2: Motion.bounded(points[2], 0.7, 0.55, 0.9),
            keyframeValue2: Motion.bounded(points[3], 1.05, -0.3, 1.3)
        });
        return setOption("motionOverrides", Motion.normalizeOverrides(overrides));
    }
    function setMotionTimeline(points, axis, operation, index) {
        if (!Array.isArray(points) || points.length < 2 || points.length > 12
                || points.length % 2 !== 0 || !points.every(Number.isFinite)) return false;
        if (axis !== undefined && axis !== "master" && !Motion.timelineAxisKey(axis)) return false;
        const overrides = Motion.timelineEdit(currentOptions(), points, axis || "master", operation, index);
        return overrides !== null && setOption("motionOverrides", overrides);
    }
    function setMotionTimelineTiming(axis,detach) {
        const next=Motion.timelineRetiming(currentOptions(),axis,detach===true);
        return next!==null && setOption("motionOverrides",next);
    }
    function linkMotionTimeline(axis) {
        const key = Motion.timelineAxisKey(axis);
        return !!key && setMotionOption("timeline"+key+"Mode", "auto");
    }
    function setCustomBezier(points) {
        if (!Array.isArray(points) || points.length !== 4 || !points.every(Number.isFinite)) return false;
        const x1 = Motion.bounded(points[0], 0.22, 0, 1);
        const x2 = Motion.bounded(points[2], 0.28, 0, 1);
        const overrides = Object.assign({}, currentOptions().motionOverrides, {
            curveX1: Math.min(x1, x2), curveY1: Motion.bounded(points[1], 0.7, -0.3, 1.3),
            curveX2: Math.max(x1, x2), curveY2: Motion.bounded(points[3], 1, -0.3, 1.3)
        });
        return setOption("motionOverrides", Motion.normalizeOverrides(overrides));
    }
    function resetMotionOption(key) {
        const defaultValue = Motion.defaultValue(key);
        if (key === "curveX1" || key === "curveX2") {
            const points = Motion.customBezier(currentOptions()).slice(0, 4);
            if (key === "curveX1") {
                points[0] = defaultValue;
                points[2] = Math.max(points[2], defaultValue);
            } else {
                points[2] = defaultValue;
                points[0] = Math.min(points[0], defaultValue);
            }
            return setCustomBezier(points);
        }
        return defaultValue !== undefined && setMotionOption(key, defaultValue);
    }
    function exportMotionRecipe(name) { return Motion.exportRecipe(currentOptions(), name); }
    function importMotionRecipe(text) {
        let recipe;
        try { recipe = Motion.importRecipe(text); }
        catch (error) { showMessage(error.message); return false; }
        const recipes = currentOptions().motionRecipes.slice();
        if (recipes.some(item => item.name === recipe.name)) {
            showMessage("같은 이름의 조합이 있습니다. JSON 이름을 바꾼 뒤 다시 가져오세요.");
            return false;
        }
        if (recipes.length >= 4) {
            showMessage("조합은 4개까지 저장됩니다. 기존 조합을 정리한 뒤 가져오세요.");
            return false;
        }
        return setOptions({motionRecipes: recipes.concat([recipe])}, "조합을 저장했습니다. 불러오기를 누르면 적용됩니다.");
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
            showMessage("조합 이름을 입력해 주세요.");
            return false;
        }
        const recipes = options.motionRecipes.slice();
        const existing = recipes.findIndex(item => item.name === recipe.name);
        if (existing >= 0) recipes[existing] = recipe;
        else if (recipes.length < 4) recipes.push(recipe);
        else {
            showMessage("조합은 4개까지 저장할 수 있습니다. 같은 이름으로 덮어쓰거나 기존 조합을 지워 주세요.");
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
    function undoMotion() {
        if (!canUndoMotion) return false;
        return setOptions(undoMotionStack[undoMotionStack.length - 1], "", undefined, "undo");
    }
    function redoMotion() {
        if (!canRedoMotion) return false;
        return setOptions(redoMotionStack[redoMotionStack.length - 1], "", undefined, "redo");
    }
    function removeMotionRecipe(index) {
        const recipes = currentOptions().motionRecipes.slice();
        if (!Number.isInteger(index) || index < 0 || index >= recipes.length) return false;
        recipes.splice(index, 1);
        return setOption("motionRecipes", recipes);
    }
    Component.onCompleted: {
        connectCommittedOptions();
        // The blocking read reports loaded/loadFailed before text() returns.
        const raw = store.text();
        loadSettings(raw, storeLoadState);
        settingsLoaded = true;
        publishEditingOptions();
        checkDarkPalettes();
    }
}
