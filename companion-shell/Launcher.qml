pragma ComponentBehavior: Bound
import QtQuick
import QtQuick.Controls
import QtQuick.Templates as T
import QtQuick.Layouts
import Quickshell
import "app-icons" as Artwork
import "icons/Fluent.js" as Fluent
import "app-launch" as AppLaunch
import "LauncherLogic.js" as Logic
import "mallow-kit/SemanticKeys.js" as SemanticKeys
import "LauncherShelf.js" as Shelf
import "DockEntries.js" as DockIdentity
import "launcher-catalog" as Catalog
import "ThemeCatalog.js" as ThemeCatalog
import "motion.js" as Motion
import "FavoriteFolderLogic.js" as Folders
import "ScopedFileSearch.js" as Scoped
import "RecentFileView.js" as FileView
import "RecentOpenLogic.js" as RecentOpen
import "design.js" as Design
import "templates" as Templates

ColumnLayout {
    id: library
    required property var stateModel
    readonly property var theme: stateModel.theme
    readonly property real controlCurve: ThemeCatalog.controlRadius(theme)
    property bool motionReady: false
    readonly property bool enteringSpatial: launcherMotion.spatial
        && (launcherMotion.entryX !== 0 || launcherMotion.entryY !== 0 || launcherMotion.entryScale !== 1)
    signal settleAppearances()
    // A settings result opened its page and names the control to focus there.
    signal settingActivated(string page, string section, string focusTarget)
    onSettleAppearances: appearanceTurn.stop()
    Timer { id: appearanceTurn; interval: 0; onTriggered: library.beginAppearance() }
    Timer {
        id: categoryReleaseTurn
        interval: 0
        onTriggered: if (!categorySwipe.pressed && !categorySwipe.active) library.returnCategoryDrag()
    }
    MotionStyle {
        id: launcherMotion
        theme: library.theme
        channel: "launcher"
        onSignatureChanged: if (library.motionReady) {
            categorySwipe.cancel();
            library.finishMotion();
        }
    }
    Component.onCompleted: {
        motionReady = true;
        readCapabilities();
        resetRecentSearch();
        resetScopedSearch();
        queueAppearance();
    }
    function queueAppearance() {
        appearanceTurn.restart();
    }
    function finishMotion(preserveCategory) {
        categoryReleaseTurn.stop();
        if (!preserveCategory) {
            categoryPose.settle();
            categoryKinetic.stop();
            gridFrame.categoryGestureOffset = 0;
        }
        gestureRebound.stop();
        emptyEnter.stop();
        emptyFade.stop();
        emptyArrival = 1;
        emptyEffect = 1;
        gridFrame.restingDrag = 0;
        appMenu.rest();
        settleAppearances();
    }
    function beginAppearance() {
        settleAppearances();
        if ((!enteringSpatial && !launcherMotion.fade) || grid.moving || categorySwipe.pressed || appMenu.visible) return;
        grid.forceLayout();
        // Only items already visible take part; scrolling never queues animations.
        const first = Math.max(0, Math.floor(grid.contentY / grid.cellHeight) * grid.columns);
        const limit = Math.min(grid.count, first + Math.ceil(grid.height / grid.cellHeight) * grid.columns);
        for (let index = first; index < limit && index < first + 12; ++index) {
            const item = grid.itemAtIndex(index);
            if (item && item.y + item.height > grid.contentY && item.y < grid.contentY + grid.height)
                item.appear(index - first);
        }
    }
    function returnCategoryDrag(velocity) {
        categoryReleaseTurn.stop();
        if (gestureRebound.running) return;
        if (launcherMotion.spatial) {
            gestureRebound.start([launcherMotion.boundedGesturePlan(gridFrame.restingDrag, 0, velocity || 0, "settle",
                Math.min(-28, gridFrame.restingDrag), Math.max(28, gridFrame.restingDrag))]);
        } else gridFrame.restingDrag = 0;
    }
    property string category: ""
    // Menus and empty states arrive by growing from popScale while sliding a
    // short way; without spatial motion they keep their place and at most fade.
    readonly property bool popping: launcherMotion.spatial
    readonly property real popScale: popping ? 0.94 : 1
    readonly property real popTravel: popping ? Math.min(8, launcherMotion.travel) : 0
    readonly property bool categoryEmpty: category !== "" && !searching && entries.length === 0
    readonly property bool emptyShown: noResults || categoryEmpty
    property real emptyArrival: 1
    property real emptyEffect: 1
    readonly property real emptyScale: popping ? 0.94 + 0.06 * emptyArrival : 1
    readonly property real emptyLift: popping ? popTravel * (1 - emptyArrival) : 0
    readonly property real emptyOpacity: launcherMotion.fade
        ? launcherMotion.entryOpacity + (1 - launcherMotion.entryOpacity) * emptyEffect : 1
    onEmptyShownChanged: {
        emptyEnter.stop();
        emptyFade.stop();
        emptyArrival = 1;
        emptyEffect = 1;
        if (!motionReady || !emptyShown) return;
        if (popping) {
            emptyArrival = 0;
            emptyEnter.restart();
        }
        if (launcherMotion.fade) {
            emptyEffect = 0;
            emptyFade.restart();
        }
    }
    NumberAnimation {
        id: emptyEnter
        target: library
        property: "emptyArrival"
        to: 1
        duration: launcherMotion.duration("enter")
        easing.bezierCurve: launcherMotion.bezierCurve("enter")
    }
    NumberAnimation {
        id: emptyFade
        target: library
        property: "emptyEffect"
        to: 1
        duration: launcherMotion.duration("fade")
        easing.bezierCurve: launcherMotion.fadeCurve(true)
    }
    readonly property var categories: [
        ["", "전체"], ["Office", "사무"], ["Graphics", "그래픽"],
        ["AudioVideo", "미디어"], ["Network", "인터넷"], ["Development", "개발"],
        ["Game", "게임"], ["Utility", "도구"], ["Settings", "설정"]
    ]
    readonly property var searchIndex: Catalog.LauncherCatalog.index
    property string searchScope: ""
    readonly property bool filePlacesAvailable: typeof stateModel.openFilePlace === "function"
    readonly property bool favoritesAvailable: typeof stateModel.openFavoriteFolder === "function"
    readonly property var searchContext: {
        if (searchScope !== "") return {scope: searchScope, query: searchScope === "folder" ? search.text : search.text.trim()};
        if (!search.text.length) return {scope: "", query: ""};
        // Typed prefixes and commands from other shell surfaces remain valid.
        const candidates = [
            ["settings", Logic.settingQuery(search.text)],
            ["scoped-files", favoritesAvailable ? Scoped.query(search.text) : null],
            ["files", filePlacesAvailable ? Logic.fileQuery(search.text) : null],
            ["folder", filePlacesAvailable ? Logic.folderQuery(search.text) : null],
            ["favorites", favoritesAvailable ? Folders.favoriteQuery(search.text) : null],
            ["recent", stateModel.standaloneMode === true ? Logic.recentFileQuery(search.text) : null],
            ["windows", Logic.windowQuery(search.text)]
        ];
        const match = candidates.find(candidate => candidate[1] !== null);
        return match ? {scope: match[0], query: match[1]} : {scope: "", query: search.text};
    }
    readonly property string activeScope: searchContext.scope
    readonly property var searchScopes: [
        {id: "", label: "전체", icon: "apps", hint: "앱 이름을 입력하세요", available: true},
        {id: "settings", label: "설정", icon: "settings", hint: "설정 이름을 입력하세요", available: true},
        {id: "windows", label: "열린 창", icon: "windows", hint: "창 제목이나 앱 이름을 입력하세요", available: windowSearchReady},
        {id: "recent", label: "최근 파일", icon: "memo", hint: "파일 이름을 입력하세요", available: stateModel.standaloneMode === true},
        {id: "favorites", label: "즐겨찾는 폴더", icon: "heart", hint: "폴더 이름을 입력하세요", available: favoritesAvailable},
        {id: "scoped-files", label: "즐겨찾기 내부 파일", icon: "search", hint: "예: 모델 ext:blend", available: favoritesAvailable},
        {id: "files", label: "파일 위치", icon: "home", hint: "위치 이름을 입력하세요", available: filePlacesAvailable},
        {id: "folder", label: "폴더 경로", icon: "home", hint: "~/문서/프로젝트", available: filePlacesAvailable}
    ]
    readonly property var selectedScope: searchScopes.find(scope => scope.id === activeScope)
    readonly property bool searching: activeScope !== "" || search.text.trim() !== ""
    readonly property var settingQuery: activeScope === "settings" ? searchContext.query : null
    readonly property bool settingsSearching: settingQuery !== null
    // A bare command navigates; a colon or the Settings scope still browses the index.
    readonly property bool settingsCommand: stateModel.standaloneMode === true && activeScope === ""
        && ["설정", "settings"].includes(Logic.normalized(search.text))
    readonly property var fileQuery: activeScope === "files" ? searchContext.query : null
    readonly property var folderQuery: activeScope === "folder" ? searchContext.query : null
    readonly property var favoriteQuery: activeScope === "favorites" ? searchContext.query : null
    readonly property bool favoriteSearching: favoriteQuery !== null
    readonly property var favoritePaths: favoriteSearching && theme.settingsLoaded === true
        ? Folders.favoriteMatches(theme.favoriteFolders, favoriteQuery) : []
    readonly property bool fileSearching: fileQuery !== null || folderQuery !== null || favoriteSearching
    function openFavoritePath(path, query) {
        if (!favoriteSearching || favoriteQuery !== query || search.inputMethodComposing
                || !favoritePaths.includes(path) || stateModel.filePlaceBusy === true
                || stateModel.page !== "apps") return false;
        return stateModel.openFavoriteFolder(path);
    }
    function openFolderPath(path) {
        if (folderQuery !== path || search.length >= search.maximumLength || !Logic.validFolderPath(path)
                || stateModel.filePlaceBusy === true) return false;
        return stateModel.openFilePlace("folder:" + path);
    }
    readonly property var recentQuery: activeScope === "recent" ? searchContext.query : null
    readonly property bool recentSearching: recentQuery !== null
    readonly property var windowQuery: activeScope === "windows" ? searchContext.query : null
    readonly property bool windowSearching: windowQuery !== null
    readonly property var windowMonitor: stateModel.standaloneMonitor === true ? stateModel.taskMonitor : null
    readonly property bool windowSearchReady: !!windowMonitor && windowMonitor.ready === true && windowMonitor.canActivate === true
    readonly property bool windowSearchBusy: windowSearching && windowSearchReady && windowMonitor.actionBusy === true
    readonly property var scopedQuery: activeScope === "scoped-files" ? searchContext.query : null
    readonly property bool scopedSearching: scopedQuery !== null
    readonly property var scopedRoots: theme.settingsLoaded === true && favoritesAvailable
        ? Folders.normalizeFolders(theme.favoriteFolders) : []
    onScopedQueryChanged: if (motionReady) resetScopedSearch()
    onScopedRootsChanged: if (motionReady) resetScopedSearch()
    readonly property bool navigationSearching: settingsSearching || fileSearching || recentSearching || windowSearching || scopedSearching
    onRecentQueryChanged: if (motionReady) resetRecentSearch()
    readonly property var appResults: navigationSearching ? null
        : Catalog.LauncherCatalog.ranker.view(searching ? search.text : "", searching ? "" : category)
    readonly property var ranking: appResults ? appResults.ranking : []
    readonly property var entries: appResults ? appResults.entries : []
    // The best app is named exactly or by its beginning ("li" → LibreOffice).
    readonly property bool strongApp: searching && ranking.length > 0 && ranking[0].tier <= 1
    readonly property string categoryName: (categories.find(option => option[0] === category) || categories[0])[1]
    readonly property int categoryIndex: Math.max(0, categories.findIndex(item => item[0] === category))
    property var menuEntry: null
    property var menuRecentTarget: null
    property bool menuFocusSearch: false
    property bool menuRecentInvalidated: false
    property var menuSource: null
    property bool menuByKeyboard: false
    // A context menu anchored to the previous orientation must not cover a new tile.
    onWidthChanged: if (appMenu) appMenu.close()
    onHeightChanged: if (appMenu) appMenu.close()

    function chooseCategory(index, direction, velocity) {
        if (index < 0 || index >= categories.length || index === categoryIndex) {
            returnCategoryDrag(velocity);
            return;
        }
        const gesture = Number.isFinite(velocity);
        const carry = gesture ? gridFrame.dragOffset : 0;
        const continuing = !gesture && (categoryPose.running || categoryKinetic.running);
        appMenu.close();
        finishMotion(continuing);
        searchScope = "";
        category = categories[index][0];
        if (gesture) {
            // A committed swipe owns horizontal position and velocity.
            // Its bounded release remains independent of the entry recipe.
            categoryPose.gestureEntry = true;
            if (launcherMotion.spatial) {
                gridFrame.categoryGestureOffset = carry;
                categoryKinetic.start([launcherMotion.boundedGesturePlan(carry, 0, velocity, "settle",
                    Math.min(-28, carry), Math.max(28, carry))]);
            }
            if (launcherMotion.fade) categoryPose.replay();
        } else {
            categoryPose.gestureEntry = false;
            categoryPose.direction = direction < 0 ? -1 : 1;
            // A chip selected during a swipe release keeps that release's
            // bounded trajectory; otherwise retarget the current vector pose.
            if (!categoryKinetic.running) categoryPose.replayContinuous();
        }
        queueAppearance();
        Qt.callLater(() => {
            const chip = categoryButtons.itemAt(index);
            if (chip && index === library.categoryIndex) filterStrip.reveal(chip);
        });
    }
    function openAppMenu(entry, source, keyboard) {
        if (!entry) return;
        menuEntry = entry;
        menuRecentTarget = recentRecording && recentIds.includes(entry.id)
            ? {id:entry.id, ids:recentIds.slice()} : null;
        menuFocusSearch = false;
        menuRecentInvalidated = false;
        menuSource = source;
        menuByKeyboard = keyboard === true;
        const point = source.mapToItem(library, source.width / 2, source.height);
        appMenu.x = Math.max(0, Math.min(width - appMenu.width, point.x - appMenu.width / 2));
        appMenu.restY = Math.max(0, Math.min(height - appMenu.height, point.y + 8));
        appMenu.open();
        if (menuByKeyboard) Qt.callLater(() => appMenu.currentIndex = 1);
    }
    // The scene keeps one launcher alive while sheets come and go, so closing
    // this page right after a tap never cuts off a launch still being set up
    // (App Lab profiles take a moment). Standalone, the page keeps its own.
    readonly property var appLauncher: (stateModel && stateModel.appLauncher) || localLauncher
    AppLaunch.AppLauncher {
        id: localLauncher
        dark: library.theme.isDark === true
        onLaunchFailed: (appId, appName, message) => {
            if (typeof library.stateModel.showNotice === "function")
                library.stateModel.showNotice("‘" + (appName || appId) + "’: " + message);
        }
        onLaunchOutcomeUnknown: (appId, appName) => {
            if (typeof library.stateModel.showNotice === "function")
                library.stateModel.showNotice("‘" + (appName || appId) + "’: 실행 여부를 확인하지 못했습니다. 열린 창을 확인해 주세요.");
        }
    }
    // The last few apps opened from here, newest first.
    readonly property bool recentRecording: Logic.recentRecordingAllowed(theme.recentAppsRecording,
        theme.editingOptions ? theme.editingOptions.recentAppsRecording : undefined)
    readonly property var recentIds: savedList("recentApps")
    readonly property bool recentHistoryWritable: theme.settingsWritable !== false
        && theme.settingsLoaded !== false && theme.savingSettings !== true
    property var recentClearTarget: null
    property bool recentDisableRequested: false
    onRecentIdsChanged: {
        if (recentClearTarget && !Logic.sameRecentApps(recentClearTarget,recentIds))
            recentConfirm.cancelConfirmation();
        if (menuRecentTarget && !Logic.sameRecentApps(menuRecentTarget.ids,recentIds))
            menuRecentInvalidated = true;
    }
    onRecentRecordingChanged: {
        if (recentClearTarget) recentConfirm.cancelConfirmation();
        if (menuRecentTarget) menuRecentInvalidated = true;
    }
    onRecentHistoryWritableChanged: {
        if (!recentHistoryWritable && recentClearTarget) recentConfirm.cancelConfirmation();
        if (!recentHistoryWritable && menuRecentTarget) menuRecentInvalidated = true;
    }
    onBrowsingChanged: if (!browsing && recentClearTarget) recentConfirm.cancelConfirmation()
    function requestRecentClear(disable, source) {
        if (!recentHistoryWritable || !recentRecording || (!disable && !recentIds.length)) return;
        recentClearTarget = recentIds.slice();
        recentDisableRequested = disable;
        recentConfirm.ask(source);
    }
    function applyRecentClear() {
        const target = recentClearTarget;
        const disable = recentDisableRequested;
        recentClearTarget = null;
        if (!recentHistoryWritable || !recentRecording || !Logic.sameRecentApps(target,recentIds)) return false;
        const accepted = disable ? theme.setOption("recentAppsRecording", false) : theme.setOption("recentApps", []);
        if (accepted !== false) Logic.cancelRecentApps(theme);
        search.forceActiveFocus(Qt.TabFocusReason);
        return accepted !== false;
    }
    readonly property bool canForgetRecent: recentHistoryWritable && recentRecording
        && !menuRecentInvalidated && !!menuRecentTarget && !!menuEntry && menuRecentTarget.id === menuEntry.id
        && Logic.forgetRecentApp(recentIds, menuRecentTarget.ids, menuRecentTarget.id) !== recentIds
    function forgetRecent(target) {
        if (!recentHistoryWritable || !recentRecording || !target) return false;
        const ids = savedList("recentApps");
        const next = Logic.forgetRecentApp(ids, target.ids, target.id);
        if (next === ids) return false;
        // The source may be the recent delegate destroyed by this write.
        // Return focus to the search field when the popup finishes closing.
        menuSource = null;
        menuFocusSearch = true;
        const accepted = theme.setOption("recentApps", next);
        if (accepted === false) return false;
        Logic.cancelRecentApps(theme, target.id);
        return true;
    }
    readonly property var recents: recentRecording ? Catalog.LauncherCatalog.ranker.recents(recentIds) : []
    // Recents and pins are edited from the newest requested list (Config's
    // editingOptions), so two quick launches or pins never drop the first one.
    function savedList(key) {
        const options = theme.editingOptions && typeof theme.editingOptions === "object" ? theme.editingOptions : theme;
        return Array.isArray(options[key]) ? options[key] : [];
    }
    readonly property bool browsing: category === "" && !searching
    readonly property bool showingRecents: browsing && recents.length > 0
    readonly property bool shortView: height < 520
    // Reserve two lines even when Hangul comes from a taller fallback face.
    FontMetrics {
        id: nameMetrics
        font.family: library.theme.fontFamily
        font.pixelSize: library.theme.typeScale.control
        font.weight: Font.Medium
        font.variableAxes: library.theme.fontAxes(Font.Medium)
    }
    readonly property int nameHeight: Math.ceil(Math.max(nameMetrics.height, theme.typeScale.control * 1.5)) * 2
    readonly property bool hasBrightness: !!stateModel.device && typeof stateModel.device.brightness === "number"
        && Number.isFinite(stateModel.device.brightness)
    // Match the existing control center's live/fallback availability; never
    // start a provider or write a preference just to expose a search result.
    readonly property var settingAudio: stateModel.audioState || stateModel.liveVolume || null
    readonly property var settingLiveVolume: stateModel.liveVolume || null
    readonly property var settingSound: settingLiveVolume ? {value:settingLiveVolume.percent} : stateModel.device?.sound
    readonly property bool settingHasOutput: (!!settingAudio && settingAudio.outputSelectionAvailable === true
        ? Array.isArray(settingAudio.outputNodes) && settingAudio.outputNodes.length > 0
        : (!!settingLiveVolume && Array.isArray(settingLiveVolume.outputs) && settingLiveVolume.outputs.length > 0)
            || (Array.isArray(stateModel.device?.sinks) && stateModel.device.sinks.length > 0))
        || (!!settingSound && settingSound.value >= 0) || !!settingAudio?.sinkSelectionMessage
    readonly property bool settingHasInput: stateModel.standaloneMode === true && !!settingAudio
        && Array.isArray(settingAudio.sourceNodes) && settingAudio.sourceNodes.length > 0
    readonly property var settingFeatures: ({captureReady: stateModel.captureReady === true, brightness: hasBrightness,
        recording: stateModel.standaloneMode === true && !!stateModel.recordingTool,
        clipboard: !!stateModel.sessionExtras, timer: !!stateModel.shellTimer,
        audioOutput: settingHasOutput, audioInput: settingHasInput,
        audioDevices: settingHasOutput || settingAudio?.sourceReady === true || stateModel.device?.mic?.available === true,
        keepAwake: (stateModel.standaloneMode === true && !!stateModel.idleInhibit) || !!stateModel.sessionExtras,
        doNotDisturb: !!stateModel.notify || (!!stateModel.device && !!stateModel.device.dnd),
        autoLock: stateModel.standaloneMode === true && !!stateModel.autoLockState,
        idleScreen: stateModel.standaloneMode === true,
        startupApps: stateModel.startupAppsAvailable === true,
        nightLight: stateModel.standaloneMode === true && !!stateModel.nightLight && stateModel.nightLight.hidden === false,
        standalone: stateModel.standaloneMode === true,
        pointerSettings: stateModel.standaloneMode === true && stateModel.profileBackend === "marshmallow",
        magnifier: stateModel.magnifierAvailable === true,
        autoPower: stateModel.standaloneMode === true && !!stateModel.powerPolicy
            && (stateModel.powerPolicy.available === true || stateModel.theme.autoPowerMode === true),
        modules: stateModel.standaloneMode === true || !Array.isArray(stateModel.modules) ? [] : stateModel.modules})
    // The scene reads devices only while a page showing them is open, so the
    // first search asks once whether there is a brightness control at all.
    function readCapabilities() {
        if (!searching || (stateModel.device && stateModel.device.brightness !== undefined)) return;
        if (stateModel.deviceState && typeof stateModel.deviceState.refresh === "function")
            stateModel.deviceState.refresh(true);
    }
    onSearchingChanged: readCapabilities()
    // Opening a settings result only navigates; it never changes a setting.
    function openSetting(entry) {
        // A result can outlive its capability until the next model update.
        if (!Logic.settingAllowed(entry, settingFeatures)) return;
        const scene = stateModel;
        const target = Logic.settingFocusTarget(entry);
        const customize = !!entry.section && typeof scene.openCustomization === "function";
        // openCustomization may take the target; openPage's second argument
        // means something else, so pages are told through focusSetting.
        const opened = customize ? scene.openCustomization(entry.section, target) : scene.openPage(entry.page);
        if (opened === false || target === "") return;
        if (!customize && typeof scene.focusSetting === "function") scene.focusSetting(target);
        library.settingActivated(entry.page, entry.section || "", target);
    }
    function settingAction(match) {
        // Keep the catalog's destination for deduplication. The standalone
        // shell hosts these controls in Settings, not in its quick sheet.
        const detailed = settingFeatures.standalone && match.page === "controls";
        const entry = detailed ? Object.assign({}, match, {
            page: "settings", hint: match.hint.replace(/^제어 센터/, qsTr("설정")),
            focusTarget: match.id === "display" ? "displaySettingsHeading" : match.focusTarget
        }) : match;
        const scope = activeScope;
        const query = search.text;
        return {label: entry.name, hint: entry.hint, symbol: "configure", exact: true, run: () => {
                if (stateModel.page !== "apps" || activeScope !== scope || search.text !== query
                        || (detailed && !settingFeatures.standalone)
                        || !Logic.settingAllowed(entry, settingFeatures)) return false;
                library.openSetting(entry);
            },
            catalogDestination: Logic.destinationKey(match.page, match.section, Logic.settingFocusTarget(match)),
            destination: Logic.destinationKey(entry.page, entry.section, Logic.settingFocusTarget(entry))};
    }
    // Up to two settings listed below the apps for a search without a prefix.
    readonly property var settingRows: !searching || navigationSearching || settingsCommand || answer !== "" ? []
        : Logic.settingSuggestions(search.text, settingFeatures, actions.map(action => action.catalogDestination || action.destination || ""))
            .map(settingAction)
    readonly property bool noResults: searching && entries.length === 0 && answer === ""
        && actions.length === 0 && settingRows.length === 0
        && (!recentSearching || (recentLoaded && !recentFailed)) && !scopedSearching
    // The search field also runs the shell's own actions: "타이머 10분", "어둡게", "메모", "캡처".
    // Two kinds, matched differently so a short app prefix ("da", "li", "co")
    // never changes the theme or starts a timer:
    // - "change" actions alter state (mode, colour, timers, focus): only a whole
    //   keyword, or explicit timer syntax ("10분", "10m", "타이머 10").
    // - "open" actions only navigate: a whole keyword, a keyword followed by more
    //   words ("날씨 정보"), or a prefix of three characters or more ("cal").
    // A one-syllable keyword ("비", "눈", "창", "색") counts only as the whole word:
    // "비디오" or "창원" are not about the weather or windows.
    function activateWindowResult(target, monitor, epoch, query) {
        // Do not activate an old result after a query, session or title change.
        if (!windowSearching || windowQuery !== query || stateModel.page !== "apps"
                || !windowSearchReady || windowSearchBusy || windowMonitor !== monitor
                || monitor.observedEpoch !== epoch) return false;
        const current = Logic.resolveWindowTarget(target, Array.from(monitor.windows || []));
        if (!current) return false;
        if (!monitor.windowAction("activate", current.id, stateModel)) {
            if (typeof stateModel.showNotice === "function")
                stateModel.showNotice("창 전환을 시작할 수 없습니다. 다시 시도하세요.");
            return false;
        }
        stateModel.page = "";
        return true;
    }
    readonly property var actions: {
        if (windowSearching) {
            if (!windowSearchReady) return [];
            const monitor = windowMonitor;
            const epoch = monitor.observedEpoch;
            const query = windowQuery;
            return Logic.windowMatches(monitor.windows, query).map(row => {
                const target = Logic.captureWindowTarget(row);
                return {
                    label: target.title || target.appId || qsTr("제목 없는 창"),
                    hint: target.appId || "",
                    symbol: "preferences-system-windows", exact: true, windowResult: true,
                    run: () => library.activateWindowResult(target, monitor, epoch, query)
                };
            });
        }
        if (settingsSearching) return Logic.settingMatches(settingQuery, settingFeatures).map(settingAction);
        if (settingsCommand) return [settingAction({page: "settings", feature: "standalone",
            name: qsTr("설정 열기"), hint: qsTr("일반 · 연결 · 기기 · 도구")})];
        if (folderQuery !== null) {
            // A paste may have been truncated by TextField. Never open its prefix.
            if (search.length >= search.maximumLength || !Logic.validFolderPath(folderQuery)) return [];
            const path = folderQuery;
            return [{label: qsTr("폴더 열기"), hint: qsTr("기본 파일 관리자"), symbol: "home", exact: true,
                run: () => library.openFolderPath(path)}];
        }
        if (favoriteSearching) {
            const query = favoriteQuery;
            return favoritePaths.map(path => ({
                label: path === "/" ? "/" : path.split("/").pop(), hint: path,
                symbol: "home", exact: true, folderResult: true,
                run: () => library.openFavoritePath(path, query)
            }));
        }
        if (scopedSearching) {
            const generation = scopedGeneration;
            const query = scopedQuery;
            if (scopedRows.length) return scopedRows.map(row => ({
                label: row.path.split("/").pop(),
                hint: (row.kind === "file" ? "포함 폴더 열기 · " : "폴더 열기 · ") + row.path,
                symbol: row.kind === "folder" ? "home" : "memo", exact: true, folderResult: true,
                scopedRow: row, scopedGeneration: generation, scopedQuery: query,
                run: () => library.selectScoped(row, generation, query)
            }));
            if (!Scoped.validQuery(query) || !scopedRoots.length) return [];
            return [{label: scopedAttempted ? "다시 검색" : "등록한 폴더에서 검색",
                hint: scopedRoots.length + "개 폴더 · 이름 검색", symbol: "search", exact: true, folderResult: true,
                run: () => library.startScopedSearch(generation, query)}];
        }
        if (fileSearching) return Logic.filePlaceMatches(fileQuery).map(place => ({
            label: place.name, hint: qsTr("기본 파일 관리자에서 열기"), symbol: "home", exact: true,
            run: () => stateModel.openFilePlace(place.id)
        }));
        if (recentSearching) {
            const generation = recentGeneration;
            return recentRows.map(row => ({
                label: row.name, hint: (row.canOpen ? "" : "폴더 열기 · ") + row.folder,
                symbol: row.canOpen ? "memo" : "home", exact: true, recentFile: true,
                run: () => library.selectRecent(row, generation)
            }));
        }
        const typed = search.text.trim().toLocaleLowerCase();
        if (typed.length === 0) return [];
        const wallpaper = Logic.wallpaperNavigation(typed, settingFeatures);
        if (wallpaper) return [settingAction(wallpaper)];
        const quietSetting = Logic.doNotDisturbNavigation(typed, settingFeatures);
        if (quietSetting) return [settingAction(quietSetting)];
        if (stateModel.standaloneMode === true && ["최근 파일", "recent files", "recent file"].includes(Logic.normalized(typed)))
            return [{label: "최근 파일 찾기", hint: "파일 이름으로 검색", symbol: "search", exact: true,
                run: () => library.setSearchScope("recent", "")}];
        const s = stateModel;
        const found = [];
        const accessibility = Logic.accessibilityNavigation(typed);
        if (accessibility) found.push(settingAction(accessibility));
        const add = (exact, label, hint, symbol, run, destination) =>
            found.push({label: label, hint: hint, symbol: symbol, run: run, exact: exact, destination: destination || ""});
        // `place` is [page, section] for an action that only navigates, so the
        // same destination is not listed again among the settings.
        const offer = (words, label, hint, symbol, run, place) => {
            const exact = words.some(word => typed === word || typed.startsWith(word + " "));
            if (exact || words.some(word => (word.length >= 2 && typed.startsWith(word))
                    || (typed.length >= 3 && word.startsWith(typed))))
                add(exact, label, hint, symbol, run, place ? Logic.destinationKey(place[0], place[1]) : "");
        };
        const change = (words, label, hint, symbol, run) => {
            if (words.includes(typed)) add(true, label, hint, symbol, run);
        };
        if (Logic.isTrashQuery(typed))
            add(true, qsTr("휴지통 열기"), qsTr("파일 관리자에서 삭제한 파일 복구"), "restore",
                () => library.openTrash());
        const minutes = /^(?:(?:타이머|timer)\s*(\d{1,3})\s*(?:분|m|min|minutes?)?|(\d{1,3})\s*(?:분|m|min|minutes?))$/.exec(typed);
        const amount = minutes ? Number(minutes[1] || minutes[2]) : 0;
        const timerAction = (label, hint, symbol, start) => {
            const action = Logic.timerSearchAction(s, label, hint, symbol, start);
            if (action) found.push(action);
        };
        if (amount > 0 && amount <= 180)
            timerAction(amount + "분 타이머 시작", "타이머", "timer", timer => timer.start(amount));
        else if (["타이머", "timer"].includes(typed))
            timerAction("5분 타이머 시작", "타이머", "timer", timer => timer.start(5));
        if (["집중", "focus"].includes(typed))
            timerAction(theme.focusMinutes + "분 집중 시작",
                theme.shellNotifications ? "알림 팝업을 숨깁니다" : "설정한 집중 시간", "moon", timer => timer.startFocus());
        if (["휴식", "break"].includes(typed))
            timerAction(theme.breakMinutes + "분 휴식 시작", "", "timer", timer => timer.startBreak());
        offer(["바탕 화면 카드", "위젯", "widget"], "바탕 화면 카드 꾸미기", "종류·순서·위치", "configure", () => s.openCustomization("widgets"), ["appearance", "widgets"]);
        offer(["진행 중인 일", "아일랜드", "island"], "진행 중인 일 설정", "표시할 활동과 자동 접기", "timer", () => s.openCustomization("island"), ["appearance", "island"]);
        offer(["저장한 꾸밈", "프리셋", "preset"], "저장한 꾸밈 열기", "저장·가져오기·내보내기", "preferences-desktop-color", () => s.openCustomization("profiles"), ["appearance", "profiles"]);
        offer(["실험실", "아이콘", "앱 꾸미기", "lab", "icon"], "앱 꾸미기 실험실", "아이콘 생성 · 앱별 테마", "preferences-desktop-color", () => s.openPage("app-lab"), ["app-lab"]);
        offer(["날씨", "배경", "눈", "비", "weather", "wallpaper"], "날씨와 배경", "날씨 카드 · 움직이는 배경", "video-display-brightness", () => s.openPage("weather"), ["weather"]);
        offer(["메모", "memo", "note"], "메모 열기", "", "edit", () => s.openPage("memo"));
        offer(["할 일", "할일", "todo", "task"], "할 일 열기", "추가·완료·목록 정리", "edit", () => s.openPage("tasks"));
        offer(["제어", "설정", "control"], "제어 센터 열기", "", "configure", () => s.openPage("controls"), ["controls"]);
        if (typeof s.openSessionExtras === "function")
            offer(["클립보드", "복사 기록", "전원", "절전", "clipboard", "power"], "세션 편의 도구 열기",
                "클립보드 기록 · 전원 프로필 · 화면 꺼짐 방지", "power", () => s.openSessionExtras());
        offer(["모양", "테마", "색", "theme"], "모양 열기", "", "preferences-desktop-color", () => s.openPage("appearance"), ["appearance"]);
        if (!accessibility)
            offer(["모션", "움직임", "디저트", "motion"], "디저트 모션 열기", "눌림과 움직임을 조절합니다", "preferences-desktop-color", () => s.openPage("motion"), ["motion"]);
        offer(["달력", "calendar"], "달력 보기", "", "configure", () => {
            // Only when the page really opened (a busy pairing can refuse it).
            if (typeof s.openCalendar === "function") s.openCalendar();
            else if (s.openPage("controls") !== false) s.calendarOpen = true;
        });
        offer(["열린", "창", "window"], "열린 창 보기", "", "preferences-system-windows", () => s.openPage("windows"));
        if (s.notify) offer(["알림", "notification"], "알림 보기", "", "notifications", () => s.openPage("notifications"));
        if (s.captureReady) offer(["캡처", "스크린샷", "화면", "capture", "screenshot"], "캡처 도구 열기", "영역·창·지연 촬영", "camera", () => s.openPage("capture"), ["capture"]);
        if (s.remoteTool) offer(["원격", "원격 데스크톱", "rdp", "windows", "윈도우", "remote"], "원격 데스크톱", "고선명 Windows RDP · HDR 보정", "display", () => s.openPage("remote"));
        offer(["도구", "tools", "단위", "변환", "unit", "convert"], "단위 변환", "길이·각도·질량·온도·용량", "configure", () => s.openTools("units"));
        offer(["비율", "크기", "퍼센트", "백분율", "ratio", "resize", "percent"], "비율과 백분율 계산", "크기를 비율대로 바꿉니다", "configure", () => s.openTools("ratio"));
        offer(["색상코드", "색상 코드", "대비", "hex", "rgb", "color"], "색상 코드와 대비", "HEX·RGB·HSL", "preferences-desktop-color", () => s.openTools("color"));
        offer(["날짜", "디데이", "평일", "date", "d-day", "weekday"], "날짜 계산", "날짜 차이·평일 수·며칠 뒤 날짜", "configure", () => s.openTools("date"));
        change(["어둡게", "다크", "다크 모드", "dark", "dark mode"], "어둡게 표시", "화면 모드", "moon", () => { theme.setOption("appearanceMode", "dark"); s.page = ""; });
        change(["밝게", "라이트", "라이트 모드", "light", "light mode"], "밝게 표시", "화면 모드", "video-display-brightness", () => { theme.setOption("appearanceMode", "light"); s.page = ""; });
        for (const name of theme.flavours) {
            const korean = theme.lightPalettes[name].name;
            change([korean.toLocaleLowerCase(), name.toLocaleLowerCase()], korean + " 색으로 바꾸기", "색상", "preferences-desktop-color",
                   () => { theme.setOptions({flavour: name, accentMode: "palette"}); s.page = ""; });
        }
        // A whole command is listed before a guess; at most three rows.
        return found.filter(action => action.exact).concat(found.filter(action => !action.exact)).slice(0, 3);
    }
    // Read existing XBEL history only in the explicit recent-file namespace.
    // Generation guards both search results and opening a file after a stale reply.
    property var recentRows: []
    property string recentMessage: ""
    property int recentGeneration: 0
    property bool recentLoaded: false
    property bool recentFailed: false
    property var recentOperation: null
    readonly property var recentGate: ({launching:false,resetting:0})
    readonly property bool recentSearchBusy: recentDelay.running || recentRequest.running || recentOperation !== null
    property var openRecentUri: uri => Qt.openUrlExternally(uri)

    function resetRecentSearch() {
        recentGate.resetting++;
        const generation = recentGeneration + 1;
        try {
            recentGeneration = generation;
            if (recentGeneration !== generation) return;
            recentDelay.stop();
            if (recentGeneration !== generation) return;
            recentRows = [];
            if (recentGeneration !== generation) return;
            recentLoaded = false;
            if (recentGeneration !== generation) return;
            recentFailed = false;
            if (recentGeneration !== generation) return;
            recentMessage = "";
            if (recentGeneration !== generation) return;
            // Read the authoritative query: its dependent bindings may lag.
            if (recentQuery === null || stateModel.page !== "apps") return;
            if (!recentQuery) {
                recentMessage = "최근 파일 기록에서 파일 이름이나 폴더를 찾습니다.";
                return;
            }
            if (search.inputMethodComposing) return;
            recentMessage = "최근 파일을 찾는 중…";
            if (recentGeneration === generation && !recentRequest.running && !recentOperation) recentDelay.restart();
        } finally {
            recentGate.resetting--;
        }
    }
    function startRecentSearch() {
        if (!recentQuery || stateModel.page !== "apps" || search.inputMethodComposing
                || recentRequest.running || recentOperation || recentGate.launching || recentGate.resetting) return false;
        return startRecentOperation({kind:"search",generation:recentGeneration,query:recentQuery, intent:null},
            ["search",recentQuery]);
    }
    function selectRecent(row, generation) {
        if (!recentSearching || stateModel.page !== "apps" || generation !== recentGeneration
                || recentSearchBusy || search.inputMethodComposing || !recentRows.includes(row)) return false;
        const kind = row.canOpen ? "file" : "folder";
        const path = kind === "file" ? FileView.copyValue(row,"path") : row.folder;
        const intent = RecentOpen.snapshot(row,kind,recentGeneration,recentQuery,path);
        if (!intent) return false;
        return startRecentOperation({kind:"resolve",generation:recentGeneration,query:recentQuery,intent},
            ["resolve-search",intent.id,intent.kind,intent.query]);
    }
    function recentOperationCurrent(op) {
        return !!op && recentOperation === op && !!recentQuery && stateModel.page === "apps" && !search.inputMethodComposing
            && op.generation === recentGeneration && op.query === recentQuery
            && (!op.intent || RecentOpen.current(op.intent,recentRows,recentGeneration,recentQuery));
    }
    function publishRecentFailure(op,message) {
        if (!recentOperationCurrent(op)) return;
        recentFailed = true;
        if (recentOperationCurrent(op)) recentMessage = message;
    }
    function releaseRecentOperation(op) {
        if (recentOperation !== op) return;
        // Finish publishing before releasing. Reset may have been called from
        // any of those notifications while the operation was still busy.
        recentOperation = null;
        // A release observer may already have started/completed the new query.
        // Restart only if that query still needs a search, not another retry.
        if (!recentOperation && !recentRequest.running && !recentGate.launching && !recentGate.resetting
                && !recentLoaded && !recentFailed && !recentDelay.running && recentQuery
                && stateModel.page === "apps" && !search.inputMethodComposing
                && (op.generation !== recentGeneration || op.query !== recentQuery)) recentDelay.restart();
    }
    function startRecentOperation(op,args) {
        if (recentOperation || recentRequest.running || recentGate.launching || recentGate.resetting) return false;
        recentGate.launching = true;
        let accepted = false;
        op.dispatched = false;
        op.finishing = false;
        op.finished = false;
        try {
            recentOperation = op;
            if (!recentOperationCurrent(op)) return false;
            recentDelay.stop();
            if (!recentOperationCurrent(op)) return false;
            recentFailed = false;
            if (!recentOperationCurrent(op)) return false;
            if (op.intent) recentMessage = "파일 위치를 확인하는 중…";
            if (!recentOperationCurrent(op)) return false;
            op.dispatched = true;
            accepted = recentRequest.start(["python3","-B",Quickshell.shellPath("recent_files.py")].concat(args));
            if (!accepted && !op.finished)
                publishRecentFailure(op,op.intent ? "열기 요청을 시작하지 못했습니다. 다시 검색하세요."
                    : "검색을 시작하지 못했습니다. 다시 검색하세요.");
            return accepted;
        } finally {
            recentGate.launching = false;
            if (!accepted || op.finished) releaseRecentOperation(op);
        }
    }
    Timer {
        id: recentDelay
        interval: 350
        onTriggered: library.startRecentSearch()
    }
    BridgeProcess {
        id: recentRequest
        objectName: "launcherRecentRequest"
        timeoutMs: 5000
        onFinished: result => library.finishRecentOperation(result)
    }
    function finishRecentOperation(result) {
        const op = recentOperation;
        if (!op || !op.dispatched || op.finishing) return;
        op.finishing = true;
        try {
            if (!recentOperationCurrent(op)) return;
            if (!result.ok || !result.value) {
                publishRecentFailure(op,result.message || "최근 파일을 확인하지 못했습니다. 다시 검색하세요.");
                return;
            }
            if (op.kind === "search") {
                if (!Logic.validRecentRows(result.value.rows)) {
                    publishRecentFailure(op,"최근 파일 기록을 확인하지 못했습니다. 다시 검색하세요.");
                    return;
                }
                const rows = result.value.rows;
                const message = rows.length === 20 ? "최근 파일 · 최대 20개 표시"
                    : "최근 파일 · " + rows.length + "개";
                recentRows = rows;
                if (!recentOperationCurrent(op)) return;
                recentLoaded = true;
                if (recentOperationCurrent(op)) recentMessage = message;
            } else if (op.kind === "resolve") {
                if (!RecentOpen.matches(op.intent.path,result.value.uri)
                        || !recentOperationCurrent(op) || !openRecentUri(result.value.uri)) {
                    publishRecentFailure(op,"파일을 열지 못했습니다. 다시 검색하세요.");
                    return;
                }
                if (recentOperationCurrent(op)) stateModel.page = "";
            }
        } finally {
            op.finished = true;
            if (!recentGate.launching) releaseRecentOperation(op);
        }
    }
    // The scoped search is never started by a binding or typing timer.
    property var scopedRows: []
    property int scopedGeneration: 0
    property bool scopedAttempted: false
    property string scopedMessage: ""
    property var scopedActionRow: null
    property int scopedActionEpoch: 0
    property var scopedPreview: null
    property string scopedQuickMessage: ""
    // The helper can stop before its terminal response is delivered. Keep
    // one request owner across startup, dispatch and terminal publication.
    property var scopedOperation: null
    readonly property var scopedGate: ({launching:false})
    readonly property bool scopedBusy: scopedOperation !== null || scopedRequest.running
    property var openScopedUri: uri => Qt.openUrlExternally(uri)

    function closeScopedActions() {
        scopedActionEpoch++;
        scopedActionRow = null;
        scopedPreview = null;
        scopedQuickMessage = "";
    }
    function scopedPreviewKind(row) {
        return Scoped.canOpen(row)
            ? FileView.previewKind({name:row.path.split("/").pop(),canOpen:true}) : "";
    }
    function scopedRowFor(result) {
        return scopedRows.find(row => Scoped.sameTarget(row, result));
    }
    function toggleScopedActions(result,generation,query) {
        const row = scopedRowFor(result);
        if (!scopedSearching || generation !== scopedGeneration || query !== scopedQuery
                || stateModel.page !== "apps" || search.inputMethodComposing
                || !Scoped.currentTarget(row,scopedRows,scopedRoots)
                || !Folders.validSearchResult(row,row.root)) return false;
        const same = Scoped.sameTarget(scopedActionRow, row);
        closeScopedActions();
        if (!same) scopedActionRow = row;
        return true;
    }
    function runScopedQuick(kind,result,epoch) {
        const row = scopedRowFor(result);
        if (scopedBusy || scopedOperation || !scopedSearching || stateModel.page !== "apps" || search.inputMethodComposing
                || !Scoped.actionCurrent(row,epoch,scopedRowFor(scopedActionRow),scopedActionEpoch,scopedRows,scopedRoots)
                || !Folders.validSearchResult(row,row.root)
                || !(kind === "copy" || (kind === "preview" && scopedPreviewKind(row))
                    || (kind === "open" && Scoped.canOpen(row)))) return false;
        const op = scopedIntent(kind,row,epoch);
        if (kind === "preview" && scopedPreview) {
            scopedPreview = null;
            if (!scopedBusy && scopedCurrent(op.ticket) && scopedTargetCurrent(op)) scopedQuickMessage = "";
            return true;
        }
        const command = ["python3","-B",Quickshell.shellPath("favorite_folders.py"),
            kind === "copy" ? "copy-result" : kind === "open" ? "open-result" : "preview-result",row.root,row.path];
        if (kind === "copy") command.push(row.kind);
        if (kind === "open" || kind === "preview") command.push(row.openToken);
        return startScopedOperation(op, command, () => {
            scopedQuickMessage = kind === "preview" ? "미리보는 중…"
                : kind === "open" ? "파일 형식을 확인하는 중…" : "경로를 다시 확인하는 중…";
            return true;
        }, "요청을 시작하지 못했습니다. 다시 시도하세요.");
    }
    function resetScopedSearch() {
        scopedGeneration++;
        closeScopedActions();
        scopedRows = [];
        scopedAttempted = false;
        scopedMessage = "";
    }
    function scopedCurrent(ticket) {
        return Scoped.current(ticket, scopedGeneration, scopedQuery, scopedRoots,
            stateModel.page, search.inputMethodComposing);
    }
    function scopedIntent(kind,row,epoch) {
        return {kind, row, epoch, target:row ? {root:row.root,path:row.path,kind:row.kind,openToken:row.openToken} : null,
            ticket:Scoped.ticket(scopedGeneration,scopedQuery,scopedRoots),
            dispatched:false, finishing:false, finished:false};
    }
    function scopedTargetCurrent(op) {
        if (op.kind === "search") return true;
        const row = op.row;
        if (!Scoped.sameTarget(row,op.target) || !Scoped.currentTarget(row,scopedRows,scopedRoots)
                || !Folders.validSearchResult(row,row.root)) return false;
        return op.kind === "resolve" || Scoped.actionCurrent(row,op.epoch,scopedRowFor(scopedActionRow),
            scopedActionEpoch,scopedRows,scopedRoots);
    }
    function scopedOperationCurrent(op) {
        return scopedOperation === op && scopedCurrent(op.ticket) && scopedTargetCurrent(op);
    }
    function startScopedOperation(op,command,prepare,error) {
        if (scopedBusy || scopedOperation || scopedGate.launching) return false;
        scopedGate.launching = true;
        let accepted = false;
        try {
            scopedOperation = op;
            if (!scopedOperationCurrent(op) || !prepare() || !scopedOperationCurrent(op)) return false;
            op.dispatched = true;
            accepted = scopedRequest.start(command);
            if (!accepted && scopedOperationCurrent(op)) {
                if (op.kind === "search" || op.kind === "resolve") scopedMessage = error;
                else scopedQuickMessage = error;
            }
            return accepted;
        } finally {
            scopedGate.launching = false;
            if ((!accepted || op.finished) && scopedOperation === op) scopedOperation = null;
        }
    }
    function startScopedSearch(generation, query) {
        if (!scopedSearching || !Scoped.validQuery(query) || scopedBusy || scopedOperation || !scopedRoots.length
                || generation !== scopedGeneration || query !== scopedQuery
                || stateModel.page !== "apps" || search.inputMethodComposing) return false;
        const op = scopedIntent("search",null,-1);
        const command = ["python3", "-B", Quickshell.shellPath("favorite_folders.py"),
            "search-all-open", query].concat(op.ticket.roots);
        return startScopedOperation(op, command, () => {
            op.ticket = Scoped.ticket(generation + 1, query, op.ticket.roots);
            scopedGeneration++;
            if (!scopedOperationCurrent(op)) return false;
            closeScopedActions();
            if (!scopedOperationCurrent(op)) return false;
            scopedRows = [];
            if (!scopedOperationCurrent(op)) return false;
            scopedAttempted = true;
            if (!scopedOperationCurrent(op)) return false;
            scopedMessage = "즐겨찾기 내부를 찾는 중…";
            return true;
        }, "검색을 시작하지 못했습니다. 다시 검색하세요.");
    }
    function selectScoped(row, generation, query) {
        if (scopedBusy || scopedOperation || !scopedSearching || generation !== scopedGeneration || query !== scopedQuery
                || stateModel.page !== "apps" || search.inputMethodComposing
                || !Scoped.currentTarget(row, scopedRows, scopedRoots)
                || !Folders.validSearchResult(row, row.root)) return false;
        const op = scopedIntent("resolve",row,-1);
        return startScopedOperation(op, ["python3", "-B", Quickshell.shellPath("favorite_folders.py"),
            "resolve-result", row.root, row.path, row.kind], () => {
            scopedMessage = "파일 위치를 다시 확인하는 중…";
            return true;
        }, "폴더 열기를 시작하지 못했습니다. 다시 시도하세요.");
    }
    function finishScopedOperation(result) {
        const op = scopedOperation;
        if (!op || !op.dispatched || op.finishing) return;
        op.finishing = true;
        try {
            if (!scopedOperationCurrent(op)) return;
            const kind = op.kind, row = op.row;
            if (kind === "copy" || kind === "preview" || kind === "open") {
                if (!result.ok || !result.value) {
                    scopedQuickMessage = result.message || "파일을 확인하지 못했습니다.";
                    return;
                }
                if (kind === "copy") {
                    const path = Scoped.copyResult(result.value,row);
                    if (path !== null) {
                        Quickshell.clipboardText = path;
                        if (scopedOperationCurrent(op)) scopedQuickMessage = "경로를 복사했습니다.";
                        return;
                    }
                } else if (kind === "open") {
                    if (Scoped.openReply(result.value,row) && Folders.acceptedUri(result.value.uri,row.path)
                            && openScopedUri(result.value.uri)) {
                        if (scopedOperationCurrent(op)) stateModel.page = "";
                        return;
                    }
                    if (scopedOperationCurrent(op)) scopedQuickMessage = "기본 앱으로 열지 못했습니다. 파일 관리자에서 확인하세요.";
                    return;
                } else if (Scoped.previewReply(result.value,row)
                        && FileView.validPreviewContent(result.value,scopedPreviewKind(row))) {
                    scopedPreview = result.value;
                    if (scopedOperationCurrent(op)) scopedQuickMessage = "";
                    return;
                }
                scopedQuickMessage = "결과를 확인하지 못했습니다. 다시 검색하세요.";
                return;
            }
            if (!result.ok || !result.value) {
                scopedMessage = result.message || "파일 검색 결과를 확인하지 못했습니다. 다시 시도하세요.";
                return;
            }
            if (kind === "search") {
                if (!Folders.validAllSearchReply(result.value, op.ticket.roots)) {
                    scopedMessage = "검색 결과를 확인하지 못했습니다. 다시 검색하세요.";
                    return;
                }
                const rows = result.value.rows;
                let message = rows.length ? qsTr("검색 결과 %1개").arg(rows.length)
                    : qsTr("일치하는 파일이나 폴더를 찾지 못했습니다.");
                if (result.value.limited) message += qsTr(" · 탐색 또는 표시 한도 도달");
                if (result.value.failedRoots) message += qsTr(" · 접근하지 못한 폴더 %1개").arg(result.value.failedRoots);
                if (result.value.skipped) message += qsTr(" · 확인하지 못한 항목 %1개").arg(result.value.skipped);
                scopedRows = rows;
                if (scopedOperationCurrent(op)) scopedMessage = message;
            } else if (kind === "resolve") {
                if (!Folders.acceptedUri(result.value.uri, Folders.resultFolder(row)) || !openScopedUri(result.value.uri)) {
                    if (scopedOperationCurrent(op)) scopedMessage = "폴더를 열지 못했습니다. 다시 검색하세요.";
                    return;
                }
                if (scopedOperationCurrent(op)) stateModel.page = "";
            }
        } finally {
            op.finished = true;
            if (!scopedGate.launching && scopedOperation === op) scopedOperation = null;
        }
    }
    BridgeProcess {
        id: scopedRequest
        objectName: "launcherScopedRequest"
        timeoutMs: 5000
        onFinished: result => {
            library.finishScopedOperation(result);
        }
    }
    property bool trashPending: false
    property string trashMessage: ""
    readonly property bool trashQuery: !settingsSearching && Logic.isTrashQuery(search.text)
    Connections {
        target: search
        function onTextChanged() {
            library.trashPending = false;
            library.trashMessage = "";
        }
    }
    Connections {
        target: library.stateModel
        function onPageChanged() {
            library.trashPending = false;
            library.trashMessage = "";
            if (library.motionReady) { library.resetRecentSearch(); library.resetScopedSearch(); }
        }
    }
    function openTrash() {
        if (!trashQuery || trashRequest.running || stateModel.page !== "apps") return false;
        trashPending = true;
        trashMessage = qsTr("휴지통을 여는 중입니다.");
        if (!trashRequest.start(["python3","-B",Quickshell.shellPath("bridge.py"),"open-trash"])) {
            trashPending = false;
            trashMessage = qsTr("휴지통 열기 요청에 실패했습니다. 다시 시도하세요.");
            return false;
        }
        return true;
    }
    BridgeProcess {
        id: trashRequest
        objectName: "trashRequest"
        timeoutMs: 8000
        onFinished: result => {
            if (!library.trashPending || !library.trashQuery || library.stateModel.page !== "apps") return;
            library.trashPending = false;
            if (result.ok && result.value && result.value.requested === true) {
                library.stateModel.page = "";
            } else {
                library.trashMessage = qsTr("휴지통을 열지 못했습니다. 파일 관리자에서 확인하거나 다시 시도하세요.");
            }
        }
    }
    // What Enter in the search field does, shown on that row or tile:
    // the calculator answer; the standalone Settings command; else an app named exactly or by its beginning;
    // else a whole shell command; else the best app; else the best guess at an action;
    // else the first setting.
    readonly property string enterTarget: !searching ? ""
        : answer !== "" ? "answer"
        : settingsCommand ? "action"
        : strongApp ? "app"
        : actions.length > 0 && actions[0].exact ? "action"
        : entries.length > 0 ? "app"
        : actions.length > 0 ? "action"
        : settingRows.length > 0 ? "setting" : ""
    // The hint is drawn only while Enter would reach it: from the search field.
    readonly property bool showEnterTarget: search.activeFocus && enterTarget !== ""
    function runEnterTarget() {
        if (enterTarget === "answer") sum.clicked();
        else if (enterTarget === "action" && (!fileSearching || stateModel.filePlaceBusy !== true)
                 && (!recentSearching || !recentSearchBusy) && (!scopedSearching || !scopedBusy) && !windowSearchBusy) actions[0].run();
        else if (enterTarget === "app") launch(entries[0]);
        else if (enterTarget === "setting") settingRows[0].run();
    }
    // Plain arithmetic typed into the search field is answered in place.
    readonly property string answer: navigationSearching ? "" : Logic.calculate(search.text)
    // The id under which the app already has a window, or "". Matched as the dock does.
    // Shared by the visible app tiles and launch/menu actions. Rebuild only
    // when the observed running IDs or the icon identity catalog changes.
    readonly property var runningCatalog: Artwork.AppIcons.entries || {}
    readonly property var runningSnapshot: Shelf.runningIndex(stateModel.runningIds || [], runningCatalog,
        stateModel.exactAppIds === true ? Artwork.AppIcons.exactEntries : null)
    function runningId(entry) {
        return Shelf.runningId(entry, runningCatalog, runningSnapshot);
    }
    // Brings a running app's window forward. Unlike a dock tap it never minimizes
    // or cycles. Native focus can still be pending after successful dispatch.
    function activateRunning(entry, running, receipt) {
        const scene = stateModel;
        const monitor = scene.taskMonitor;
        if (scene.standaloneMonitor === true) {
            const output = scene.targetScreen ? String(scene.targetScreen.name) : "";
            const rows = Array.from(monitor.windows || []).filter(row => row.appId === running);
            const local = rows.filter(row => row.output === output);
            const choices = local.length > 0 ? local : rows;
            const row = choices.find(window => window.active) || choices[0];
            if (row && receipt && typeof monitor.windowActionWithResult === "function") {
                if (monitor.windowActionWithResult("activate", row.id, scene, receipt)) return "pending";
            } else if (row && monitor.windowAction("activate", row.id, scene)) return "shown";
            const message = "창 전환을 시작할 수 없습니다. 새 창은 앱의 ⋯ 메뉴에서 열 수 있습니다.";
            if (typeof scene.showNotice === "function") scene.showNotice(message);
            else scene.actionMessage = message;
            return "refused";
        }
        if (monitor && typeof monitor.windowCards === "function" && typeof monitor.requestWindow === "function") {
            const cards = monitor.windowCards(running, scene.outputRect);
            if (cards.length > 0 && monitor.requestWindow(running, cards[0].key, false)) return "shown";
        }
        if (monitor && typeof monitor.activateApp === "function")
            return monitor.activateApp(running, scene.outputRect) ? "shown" : "gone";
        // Without a shared monitor only the scene can reach the window.
        if (typeof scene.launchPinned === "function") {
            scene.launchPinned({entry: entry, pinned: false, running: running}, null);
            return "shown";
        }
        return "gone";
    }
    function startApp(entry, receipt) {
        const scene = stateModel;
        if (typeof scene.trackLaunch === "function") {
            // The retry outlives this page, so it only goes through the scene.
            const retry = typeof scene.launchPinned === "function"
                ? () => scene.launchPinned({entry: entry, pinned: false, running: "", menuRetry: true}, null) : entry;
            scene.trackLaunch(entry.id, entry.name, retry);
        }
        if (typeof appLauncher.launchWithResult === "function")
            appLauncher.launchWithResult(entry, theme.styleApps, theme.flavour, receipt);
        else {
            appLauncher.launch(entry, theme.styleApps, theme.flavour);
            if (receipt) receipt("dispatched");
        }
    }
    // Opens an app, or shows its window when it has one unless a new one is asked for.
    function launch(entry, newWindow) {
        if (!entry) return;
        const running = newWindow === true ? "" : runningId(entry);
        // A quick second tap may come from another surface. Do not restart
        // feedback or reserve a history entry for a suppressed request.
        if (newWindow !== true && !running && typeof appLauncher.hasRecentDispatch === "function"
                && appLauncher.hasRecentDispatch(entry.id)) {
            stateModel.page = "";
            return;
        }
        const receipt = Logic.recentAppReceipt(theme, entry.id);
        const shown = running === "" ? "gone" : activateRunning(entry, running, receipt);
        if (shown === "refused") {
            if (receipt) receipt(false);
            return;
        }
        if (shown === "gone") startApp(entry, receipt);
        else if (shown === "shown" && receipt) receipt("dispatched");
        stateModel.page = "";
    }
    // Use the same exact-first identity as the dock and running shelf.
    function pinIndex(pins, entry) {
        return DockIdentity.pinIndex(pins,entry,runningCatalog,Artwork.AppIcons.exactEntries);
    }
    function isPinned(entry) {
        return !!entry && pinIndex(savedList("pinnedApps"), entry) >= 0;
    }
    function togglePin(entry) {
        if (!entry) return;
        // One way to pin for the dock and the library, where the scene has it.
        if (typeof stateModel.togglePinned === "function") {
            stateModel.togglePinned(entry);
            return;
        }
        const pins = savedList("pinnedApps").slice();
        const at = pinIndex(pins, entry);
        if (at >= 0) pins.splice(at, 1);
        else if (pins.length < 8) pins.push(entry.id);
        else {
            stateModel.actionMessage = "앱 바에는 앱을 여덟 개까지 고정할 수 있습니다.";
            return;
        }
        theme.setOption("pinnedApps", pins);
    }
    // Keyboard order of the result rows above the grid: [sum?, action 0, action 1, …].
    function resultRows() {
        const rows = [];
        if (sum.visible) rows.push(sum);
        for (let index = 0; index < actionRepeater.count; index++) {
            const item = actionRepeater.itemAt(index);
            if (item) rows.push(item.primary);
        }
        return rows;
    }
    // Focus result row `index`; past the last row, the first app (or without apps,
    // the first setting or recovery button); before the first, the search field.
    function focusResult(index) {
        cancelGridFocus();
        const rows = resultRows();
        if (index < 0) search.forceActiveFocus(Qt.TabFocusReason);
        else if (index < rows.length) rows[index].forceActiveFocus(Qt.TabFocusReason);
        else if (showingRecents) recentScroll.focusAt(0);
        else if (grid.count > 0) focusEntry(0);
        else if (settingRows.length > 0) focusSettingRow(0);
        else if (noResults && emptyResults.item) emptyResults.item.focusFirstAction();
    }
    function focusSettingRow(index) {
        cancelGridFocus();
        if (index >= 0) {
            const row = settingRepeater.itemAt(Math.min(index, settingRepeater.count - 1));
            if (row) row.forceActiveFocus(Qt.TabFocusReason);
        } else if (grid.count > 0) focusEntry(grid.currentIndex);
        else focusResult(resultRows().length - 1);
    }
    function replaceSearch(text) {
        cancelGridFocus();
        search.text = text;
        search.cursorPosition = search.length;
        search.forceActiveFocus(Qt.OtherFocusReason);
    }
    function setSearchScope(scope, query) {
        searchScope = scope;
        replaceSearch(query);
    }
    // Keeps the typed words when some setting matches them, else lists them all.
    function findInSettings() {
        const words = Logic.settingQuery(search.text) ?? search.text.trim();
        setSearchScope("settings", Logic.settingMatches(words, settingFeatures).length > 0 ? words : "");
    }
    function clearSearch() {
        setSearchScope(activeScope, "");
    }
    function backFromSearch() {
        if (searchScope === "" && !settingsSearching) {
            if (search.text.length === 0) return false;
            replaceSearch("");
            return true;
        }
        if (searchContext.query.length > 0) {
            clearSearch();
            return true;
        }
        if (activeScope === "") return false;
        setSearchScope("", "");
        return true;
    }
    // Keyboard focus is an input transaction, not a delayed animation.
    // A recycled GridView index may refer to a different app after searching.
    // Only an unmodified request from the same live focus owner may retry.
    function cancelGridFocus() {
        if (!gridFocusRetry) return;
        gridFocusRetry.stop();
        gridFocusRetry.request = null;
    }
    function focusEntry(index) {
        cancelGridFocus();
        if (!Number.isInteger(index) || !visible || !enabled || !grid.visible
                || stateModel.page !== "apps" || appMenu.visible || grid.count === 0) return false;
        const next = Math.min(grid.count - 1, Math.max(0, index));
        const entry = entries[next];
        if (!entry || !entry.id) return false;
        const origin = Window.window ? Window.window.activeFocusItem : null;
        grid.currentIndex = next;
        grid.positionViewAtIndex(next, GridView.Contain);
        const item = grid.itemAtIndex(next);
        if (item && item.modelData && item.modelData.id === entry.id) {
            item.focusButton();
            return true;
        }
        // Delegate creation may be deferred until polish. A single owned
        // retry never steals focus after a search, menu or another navigation.
        if (origin) {
            gridFocusRetry.request = {index:next, id:entry.id, origin:origin, model:entries};
            gridFocusRetry.start();
        }
        return true;
    }
    function finishGridFocus(request) {
        if (!request || !visible || !enabled || !grid.visible || !Window.window
                || stateModel.page !== "apps" || appMenu.visible || !request.origin
                || request.origin !== Window.window.activeFocusItem
                || request.model !== entries || grid.currentIndex !== request.index
                || !entries[request.index] || entries[request.index].id !== request.id) return false;
        const item = grid.itemAtIndex(request.index);
        if (!item || !item.modelData || item.modelData.id !== request.id) return false;
        item.focusButton();
        return true;
    }
    Timer {
        id: gridFocusRetry
        interval: 0
        property var request: null
        onTriggered: {
            const pending = request;
            request = null;
            library.finishGridFocus(pending);
        }
    }
    spacing: 16

    MotionTransition {
        id: categoryPose
        objectName: "launcherCategoryTransition"
        // A controller must not add a row to the ColumnLayout.
        visible: false
        style: launcherMotion
        animateOnCompleted: false
        property int direction: 1
        property bool gestureEntry: false
        entryX: library.enteringSpatial && !gestureEntry
            ? direction * Math.max(Math.abs(launcherMotion.entryX), library.popTravel) : 0
        entryY: library.enteringSpatial && !gestureEntry ? launcherMotion.entryY : 0
        entryScale: library.enteringSpatial && !gestureEntry ? Math.min(library.popScale, launcherMotion.entryScale) : 1
    }
    KineticDriver {
        id: categoryKinetic
        onSampled: values => gridFrame.categoryGestureOffset = values[0]
    }
    KineticDriver {
        id: gestureRebound
        onSampled: values => gridFrame.restingDrag = values[0]
    }
    MotionTransition {
        id: menuPose
        objectName: "launcherMenuTransition"
        visible: false
        style: launcherMotion
        shown: appMenu.presentationOpen
        animateOnCompleted: false
        entryX: 0
        entryY: -library.popTravel
        entryScale: library.popScale
        exitX: 0
        exitY: entryY
        exitScale: entryScale
    }

    // What Enter in the search field runs is told by place, not by a badge:
    // the tinted tile or row gets a thin accent ring that follows its shape.
    // A finger that rests on a tile, row or chip keeps its list still, so the
    // control can follow the finger instead (see PointerPull). The lists here
    // are covered with such controls, so a drag that starts at once still
    // scrolls: only a press that stays put for a moment takes the hold.
    component HoldLock: ScrollContactLock {
        required property Flickable view
        property bool busy: false
        presentationActive: view.visible && view.enabled && !!view.Window.window
            && view.Window.visibility !== Window.Hidden && view.Window.visibility !== Window.Minimized
        dragging: busy || view.dragging
        onLockStarted: view.cancelFlick()
    }
    component BrowseStrip: Flickable {
        id: strip
        required property Repeater buttons
        // Leave room inside the clip for the outer PressSurface focus ring.
        readonly property int gutter: Design.spacing[0]
        contentWidth: buttons.parent.implicitWidth + 2 * gutter
        contentHeight: height
        flickableDirection: Flickable.HorizontalFlick
        boundsBehavior: Flickable.StopAtBounds
        clip: true
        HoldLock { id: hold; view: strip }
        readonly property int interactionLocks: hold.count
        function acquireScrollLock(immediate) { return hold.acquire(immediate); }
        function releaseScrollLock(token) { hold.release(token); }
        interactive: !hold.locked
        function reveal(item) {
            const left = item.x;
            const right = left + item.width + 2 * gutter;
            const next = left < contentX ? left : Math.max(contentX, right - width);
            contentX = Math.max(0, Math.min(contentWidth - width, next));
        }
        function focusAt(index) {
            const item = buttons.itemAt(Math.max(0, Math.min(index, buttons.count - 1)));
            if (item && item.visible && item.enabled) item.forceActiveFocus(Qt.TabFocusReason);
        }
        function navigate(event, index) {
            if (event.modifiers !== Qt.NoModifier) return false;
            if (event.key === Qt.Key_Home) focusAt(0);
            else if (event.key === Qt.Key_End) focusAt(buttons.count - 1);
            else if (event.key === Qt.Key_Left) focusAt(index - 1);
            else if (event.key === Qt.Key_Right) focusAt(index + 1);
            else return false;
            event.accepted = true;
            return true;
        }
    }
    component SectionTitle: Text {
        Layout.fillWidth: true
        color: library.theme.ink
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.DemiBold)
        font.pixelSize: library.theme.typeScale.body
        font.weight: Font.DemiBold
        wrapMode: Text.Wrap
        Accessible.role: Accessible.Heading
    }
    component AppName: Text {
        horizontalAlignment: Text.AlignHCenter
        textFormat: Text.PlainText
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.Medium)
        font.pixelSize: library.theme.typeScale.control
        font.weight: Font.Medium
        elide: Text.ElideRight
        maximumLineCount: 2
        wrapMode: Text.Wrap
        Accessible.ignored: true
    }
    component RunningMark: Rectangle {
        width: Design.spacing[3]
        height: Design.spacing[0]
        radius: height / 2
        color: library.theme.berry
        Accessible.ignored: true
    }
    component TilePointerActions: AppPointerActions {
        enabled: parent.visible && parent.enabled && library.stateModel.page === "apps" && !appMenu.visible
        onTriggered: (selected, button) => {
            if (button === Qt.MiddleButton) library.launch(selected, true);
            else if (button === Qt.RightButton) library.openAppMenu(selected, parent, false);
        }
    }
    // These faces are always clear at rest. Their material is the serving
    // plate, so they never need a canvas, shadow or opaque control rims.
    // Keep PointerPull on the fixed hit target even before the first press.
    component TileFace: Rectangle {
        id: face
        required property T.Button control
        property bool selected: false
        property real curve: library.theme.radius
        readonly property bool held: control.down || pull.tracking
        readonly property bool painting: visible && enabled && Window.visibility !== Window.Hidden
            && Window.visibility !== Window.Minimized
        readonly property alias motion: pull.controlMotion
        readonly property alias motionSignature: pull.motionSignature
        readonly property bool spatial: painting && motion.spatial
        readonly property color foreground: selected && !held && !control.visualFocus ? library.theme.berry : library.theme.ink
        readonly property color fill: held || control.visualFocus ? library.theme.pressed
            : selected ? library.theme.tint : control.hovered ? library.theme.hover : "transparent"
        radius: Math.max(0, Math.min(curve, width / 2, height / 2))
        color: fill
        antialiasing: true
        border.width: library.theme.highContrast ? 2 : 0
        border.color: library.theme.stroke || library.theme.berry
        PointerPull {
            id: pull
            objectName: "pressPointerPull"
            control: face.control
            theme: library.theme
            pressed: face.control.down
        }
        property bool snapping: false
        function settle() {
            if (!pull || !ripple) return;
            ripple.stop();
            snapping = true;
            pressure = Qt.binding(() => face.spatial && face.held ? 1 : 0);
            hover = Qt.binding(() => face.spatial && face.control.hovered && !face.held ? 1 : 0);
            color = Qt.binding(() => face.fill);
            snapping = false;
        }
        onMotionSignatureChanged: settle()
        onPaintingChanged: if (!painting) settle()
        property real pressure: spatial && held ? 1 : 0
        property real hover: spatial && control.hovered && !held ? 1 : 0
        Behavior on color {
            enabled: face.painting && face.motion.enabled && !face.snapping
            ColorAnimation { duration: face.held ? face.motion.times.press : face.motion.times.fade }
        }
        Behavior on pressure {
            enabled: face.spatial && !face.snapping
            NumberAnimation {
                duration: face.held ? face.motion.times.press : face.motion.times.release
                easing.bezierCurve: face.motion.bezierCurve(face.held ? "press" : "release")
            }
        }
        Behavior on hover {
            enabled: face.spatial && !face.snapping
            NumberAnimation {
                duration: face.control.hovered ? face.motion.times.press : face.motion.times.release
                easing.bezierCurve: face.motion.bezierCurve(face.control.hovered ? "press" : "release")
            }
        }
        readonly property var pose: spatial && !pull.suppressed && (pressure !== 0 || hover !== 0)
            ? Motion.pressResponsePose(library.theme.pressResponse, motion.stretch, pressure, hover) : null
        readonly property real responseRotation: pose ? pose.rotation : 0
        readonly property real depth: pose ? pressure * motion.pressDepth + pose.lift : 0
        readonly property real limit: depth || pull.activeMotion
            ? 6 / Math.max(6, Math.hypot(pull.offset.x, depth + pull.offset.y)) : 1
        readonly property real contentOffsetX: spatial ? pull.offset.x * limit : 0
        readonly property real contentOffset: spatial ? (depth + pull.offset.y) * limit : 0
        transform: [
            Translate { x: face.contentOffsetX; y: face.contentOffset },
            Scale {
                origin.x: face.width / 2; origin.y: face.height / 2
                xScale: face.pose ? face.pose.scaleX : 1
                yScale: face.pose ? face.pose.scaleY : 1
            },
            Rotation { origin.x: face.width / 2; origin.y: face.height / 2; angle: face.responseRotation }
        ]
        readonly property bool rippleAllowed: spatial && !pull.suppressed && motion.resolved.pressRipple > 0
            && !library.theme.highContrast && !library.theme.reduceTransparency
            && (library.theme.effectiveGraphicsQuality || library.theme.graphicsQuality) !== "simple"
        readonly property bool rippleRunning: ripple.running
        property real phase: 1
        onHeldChanged: if (held && rippleAllowed) ripple.restart()
        onRippleAllowedChanged: if (!rippleAllowed && ripple) ripple.stop()
        NumberAnimation {
            id: ripple
            target: face; property: "phase"; from: 0; to: 1
            duration: Math.max(1, face.motion.times.release)
        }
        Loader {
            active: face.rippleRunning
            sourceComponent: Rectangle {
                objectName: "pressRippleRing"
                readonly property var envelope: Motion.rippleEnvelope(face.width, face.height, face.radius,
                    pull.contactPosition.x, pull.contactPosition.y)
                readonly property var wave: Motion.rippleFromEnvelope(envelope, face.phase, face.motion.resolved.pressRipple)
                x: wave.x - radius
                y: wave.y - radius
                width: 2 * wave.radius
                height: width
                radius: width / 2
                color: "transparent"
                border.width: Math.min(2, radius)
                border.color: library.theme.pressRippleColor || face.foreground
                opacity: wave.opacity
            }
        }
        Rectangle {
            objectName: "pressFocusRing"
            visible: face.control.visualFocus
            anchors.fill: parent
            anchors.margins: -3
            radius: face.radius + 3
            color: "transparent"
            border.width: library.theme.highContrast ? 3 : 2
            border.color: library.theme.berry
        }
    }
    component EnterRing: Rectangle {
        objectName: "enterRing"
        anchors.fill: parent
        radius: parent ? parent.radius : 0
        color: "transparent"
        border.width: 2
        border.color: library.theme.berry
        antialiasing: true
        Accessible.ignored: true
    }
    // Rows also end in a small arrow, quiet enough to read as direction only.
    component EnterGlyph: ShellGlyph {
        objectName: "enterGlyph"
        theme: library.theme
        tone: library.theme.secondary
        source: Fluent.urlFor("next")
        Layout.preferredWidth: 14
        Layout.preferredHeight: 14
        Accessible.ignored: true
    }
    component ResultRow: T.Button {
        id: act
        required property var modelData
        required property int index
        property bool enterTarget: false
        Layout.fillWidth: true
        implicitHeight: 60
        leftPadding: 20
        rightPadding: 20
        focusPolicy: Qt.StrongFocus
        Accessible.name: modelData.label
        Accessible.description: (enterTarget ? "검색창에서 Enter로 실행. " : "") + modelData.hint
        onClicked: modelData.run()
        Keys.onPressed: event => SemanticKeys.press(event, act.enabled, () => act.click())
        Keys.onReleased: event => SemanticKeys.release(event)
        background: PressSurface {
            id: actFace
            theme: library.theme
            pressed: act.down
            hovered: act.hovered
            selected: act.enterTarget
            keyboardFocus: act.visualFocus
            curve: library.controlCurve
            EnterRing { visible: act.enterTarget }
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
                visible: act.modelData.recentFile !== true && act.modelData.windowResult !== true && act.modelData.folderResult !== true
                text: act.modelData.label
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: actFace.foreground
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Bold)
                font.weight: Font.Bold
                font.pixelSize: library.theme.typeScale.body
            }
            ColumnLayout {
                visible: act.modelData.recentFile === true || act.modelData.windowResult === true || act.modelData.folderResult === true
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                spacing: 2
                Text {
                    Layout.fillWidth: true
                    text: act.modelData.label
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: actFace.foreground
                    font.family: library.theme.fontFamily
                    font.variableAxes: library.theme.fontAxes(Font.Bold)
                    font.weight: Font.Bold
                    font.pixelSize: library.theme.typeScale.body
                }
                Text {
                    Layout.fillWidth: true
                    text: act.modelData.hint
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: library.theme.secondary
                    font.family: library.theme.fontFamily
                    font.variableAxes: library.theme.fontAxes(Font.Normal)
                    font.pixelSize: library.theme.typeScale.caption
                }
            }
            EnterGlyph { visible: act.enterTarget }
            Text {
                visible: text !== "" && act.modelData.recentFile !== true && act.modelData.windowResult !== true && act.modelData.folderResult !== true
                text: act.modelData.hint
                textFormat: Text.PlainText
                color: library.theme.secondary
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Normal)
                font.pixelSize: library.theme.typeScale.caption + 1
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
            radius: Math.max(0, appMenu.background.radius - appMenu.padding)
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
        // The resting place, and how far above it the arriving menu still is.
        property real restY: 0
        property bool presentationOpen: false
        // Native Popup retains modal ownership until exit completes. Paint
        // follows the shared controller, not the popup's own default fade.
        readonly property real lift: launcherMotion.spatial ? menuPose.poseY : 0
        y: Math.max(0, restY + lift)
        scale: launcherMotion.spatial ? menuPose.poseScale : 1
        opacity: launcherMotion.fade ? menuPose.fadeAmount : 1
        transformOrigin: Popup.Top
        function rest() { menuPose.settle(); }
        closePolicy: Popup.CloseOnEscape | Popup.CloseOnPressOutside
        background: Rectangle {
            radius: library.theme.radius
            color: library.theme.paper
            border.width: 1
            border.color: library.theme.stroke
            SurfaceShadow { anchors.fill: parent; z: -1; dark: library.theme.isDark; cornerRadius: parent.radius }
        }
        // Hold the native popup through the shared finite exit. The
        // controller settles immediately on a recipe/accessibility change.
        enter: Transition {}
        exit: Transition {
            PauseAnimation {
                duration: Math.max(menuPose.plannedDuration,
                    launcherMotion.duration("exit"), launcherMotion.duration("fade"))
            }
        }
        onAboutToShow: {
            library.settleAppearances();
            presentationOpen = true;
        }
        onAboutToHide: presentationOpen = false
        onClosed: {
            appMenu.rest();
            if (library.menuFocusSearch)
                search.forceActiveFocus(Qt.PopupFocusReason);
            else if (library.menuByKeyboard && library.menuSource)
                library.menuSource.forceActiveFocus(Qt.PopupFocusReason);
            library.menuSource = null;
            library.menuRecentTarget = null;
            library.menuFocusSearch = false;
            library.menuRecentInvalidated = false;
        }
        AppMenuItem {
            enabled: false
            text: library.menuEntry ? library.menuEntry.name : ""
            Accessible.role: Accessible.Heading
        }
        AppMenuItem {
            objectName: "openAppAction"
            enabled: appMenu.presentationOpen
            text: "앱 열기"
            onTriggered: library.launch(library.menuEntry)
        }
        AppMenuItem {
            objectName: "newWindowAction"
            readonly property bool offered: library.runningId(library.menuEntry) !== ""
            visible: offered
            enabled: appMenu.presentationOpen
            height: offered ? implicitHeight : 0
            text: "새 창"
            onTriggered: library.launch(library.menuEntry, true)
        }
        AppMenuItem {
            objectName: "pinAppAction"
            text: library.isPinned(library.menuEntry) ? "앱 바에서 빼기"
                : library.savedList("pinnedApps").length >= 8 ? "앱 바가 가득 찼습니다 (8/8)" : "앱 바에 고정"
            enabled: appMenu.presentationOpen && (library.isPinned(library.menuEntry) || library.savedList("pinnedApps").length < 8)
            onTriggered: library.togglePin(library.menuEntry)
        }
        AppMenuItem {
            objectName: "forgetRecentAppAction"
            readonly property bool offered: !!library.menuRecentTarget
            visible: offered
            height: offered ? implicitHeight : 0
            enabled: offered && appMenu.presentationOpen && library.canForgetRecent
            text: "최근 기록에서 제외"
            Accessible.name: library.menuEntry ? library.menuEntry.name + " 최근 기록에서 제외" : text
            onTriggered: if (enabled) library.forgetRecent(library.menuRecentTarget)
        }
        AppMenuItem {
            objectName: "desktopShortcutAction"
            visible: typeof library.stateModel.createDesktopShortcut === "function"
            enabled: appMenu.presentationOpen && !!library.menuEntry
            text: "바탕 화면에 바로가기"
            onTriggered: if (library.menuEntry) library.stateModel.createDesktopShortcut(library.menuEntry.id)
        }
    }

    Shortcut {
        sequences: [StandardKey.Find]
        onActivated: search.forceActiveFocus(Qt.ShortcutFocusReason)
    }
    RowLayout {
        id: searchToolbar
        readonly property bool compact: library.width < 296 + 10 * library.theme.typeScale.body
            + (library.stateModel.standaloneMode === true ? Design.touchTarget + Design.spacing[1] : 0)
        Layout.fillWidth: true
        spacing: searchToolbar.compact ? Design.spacing[0] : Design.spacing[1]
        TextField {
            id: search
            objectName: "appSearch"
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredHeight: Design.touchTarget + Design.spacing[1]
            leftPadding: searchToolbar.compact ? Design.spacing[2] : Design.spacing[5] + Design.spacing[2]
            rightPadding: text.length ? Design.touchTarget + Design.spacing[0] : Design.spacing[2]
            placeholderText: library.selectedScope.hint
            maximumLength: 120
            Accessible.name: library.activeScope === "" ? "앱 검색" : library.selectedScope.label + " 검색"
            Accessible.description: "아래 방향키로 검색 결과에 이동합니다."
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
                visible: !searchToolbar.compact
                theme: library.theme
                x: Design.spacing[3]
                tone: library.theme.berry
                anchors.verticalCenter: parent.verticalCenter
                width: 20
                height: width
                source: Qt.resolvedUrl("icons/search.svg")
            }
            TouchButton {
                objectName: "clearLauncherSearch"
                theme: library.theme
                anchors.right: parent.right
                anchors.rightMargin: Design.spacing[0]
                anchors.verticalCenter: parent.verticalCenter
                width: Design.touchTarget
                height: width
                visible: search.text.length > 0
                curve: height / 2
                plain: true
                symbol: "dismiss"
                label: "검색어 지우기"
                onClicked: library.clearSearch()
            }
            Component.onCompleted: {
                forceActiveFocus(Qt.OtherFocusReason);
                if (library.stateModel.initialQuery) {
                    text = library.stateModel.initialQuery;
                    library.stateModel.initialQuery = "";
                }
            }
            // Down reaches the first visible result, including recent apps
            // when browsing. Composition still belongs to the input method.
            Keys.onDownPressed: event => {
                if (inputMethodComposing) { event.accepted = false; return; }
                library.focusResult(0);
            }
            onTextChanged: {
                appMenu.close();
                library.settleAppearances();
                if (typeof library.stateModel.cancelFilePlace === "function") library.stateModel.cancelFilePlace();
                if (library.motionReady && library.scopedSearching) library.resetScopedSearch();
            }
            onInputMethodComposingChanged: if (library.motionReady) {
                if (library.recentSearching) library.resetRecentSearch();
                if (library.scopedSearching) library.resetScopedSearch();
            }
            Keys.onPressed: event => SemanticKeys.searchPress(event, inputMethodComposing, () => library.runEnterTarget())
            onAccepted: {
                if (inputMethodComposing) return;
                library.runEnterTarget();
            }
            // Esc first clears the search and keeps typing here; on an empty
            // field it is not handled, so the sheet closes as everywhere else.
            Keys.onEscapePressed: event => {
                if (inputMethodComposing) { event.accepted = true; return; }
                event.accepted = library.backFromSearch();
            }
        }
        ToolChoice {
            id: scopeChoice
            objectName: "searchScopeControl"
            theme: library.theme
            label: "검색 범위 · " + library.selectedScope.label
            Layout.fillWidth: false
            Layout.preferredWidth: searchToolbar.compact ? 56 : 164
            Layout.preferredHeight: Design.touchTarget + Design.spacing[1]
            leftPadding: searchToolbar.compact ? Design.spacing[1] : Design.spacing[2]
            rightPadding: searchToolbar.compact ? Design.spacing[4] : 30
            popupWidth: Math.min(264, x + width)
            popupMaximumHeight: 380
            model: library.searchScopes.filter(entry => entry.available)
            currentIndex: model.findIndex(entry => entry.id === library.activeScope)
            contentItem: RowLayout {
                ShellGlyph {
                    theme: library.theme
                    tone: library.theme.berry
                    source: Fluent.urlFor(library.selectedScope.icon)
                    Layout.preferredWidth: 20
                    Layout.preferredHeight: 20
                    Accessible.ignored: true
                }
                Text {
                    visible: !searchToolbar.compact
                    Layout.fillWidth: true
                    text: library.activeScope === "" ? "전체 검색" : library.selectedScope.label
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    font.family: library.theme.fontFamily
                    font.variableAxes: library.theme.fontAxes(Font.DemiBold)
                    font.pixelSize: library.theme.typeScale.control
                    color: library.theme.ink
                    Accessible.ignored: true
                }
            }
            property int armedActivationKey: 0
            onActiveFocusChanged: if (!activeFocus) armedActivationKey = 0
            onEnabledChanged: if (!enabled) armedActivationKey = 0
            onVisibleChanged: if (!visible) armedActivationKey = 0
            Connections {
                target: scopeChoice.popup
                function onVisibleChanged() { scopeChoice.armedActivationKey = 0; }
            }
            Keys.onPressed: event => {
                if (!popup.visible)
                    SemanticKeys.press(event, enabled, () => { armedActivationKey = event.key; });
            }
            Keys.onReleased: event => {
                if (!popup.visible && SemanticKeys.release(event) && !event.isAutoRepeat) {
                    const armed = armedActivationKey === event.key;
                    armedActivationKey = 0;
                    if (armed && enabled && activeFocus) popup.open();
                }
            }
            onActivated: index => {
                library.setSearchScope(model[index].id, library.searchContext.query);
                Qt.callLater(search.forceActiveFocus, Qt.OtherFocusReason);
            }
        }
        TouchButton {
            objectName: "openLauncherSettings"
            visible: library.stateModel.standaloneMode === true
            theme: library.theme
            Layout.preferredWidth: searchToolbar.compact ? Design.touchTarget : 56
            Layout.preferredHeight: 56
            curve: 28
            symbol: "settings"
            label: qsTr("설정 열기")
            onClicked: library.stateModel.openPage("settings")
        }
        TouchButton {
            theme: library.theme
            Layout.preferredWidth: searchToolbar.compact ? Design.touchTarget : 56
            Layout.preferredHeight: 56
            curve: 28
            symbol: "window-close"
            label: "앱 보관함 닫기"
            onClicked: library.stateModel.page = ""
        }
    }
    Text {
        objectName: "trashOpenStatus"
        visible: library.trashQuery && library.trashMessage !== ""
        Layout.fillWidth: true
        text: library.trashMessage
        wrapMode: Text.Wrap
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.pixelSize: library.theme.typeScale.caption
        Accessible.role: Accessible.StaticText
    }
    Text {
        objectName: "settingsResultCount"
        visible: library.settingsSearching && library.actions.length > 0
        Layout.fillWidth: true
        text: qsTr("설정 %1개").arg(library.actions.length)
        Accessible.role: Accessible.StaticText
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.variableAxes: library.theme.fontAxes(Font.Normal)
        font.pixelSize: library.theme.typeScale.caption
    }
    BrowseStrip {
        id: filterStrip
        objectName: "categoryStrip"
        visible: !library.searching
        Layout.fillWidth: true
        Layout.preferredHeight: 58
        buttons: categoryButtons
        Row {
            x: filterStrip.gutter
            y: filterStrip.gutter
            spacing: Design.spacing[0]
            Repeater {
                id: categoryButtons
                model: library.categories
                TouchButton {
                    required property var modelData
                    required property int index
                    objectName: "category-" + index
                    theme: library.theme
                    text: modelData[1]
                    accent: modelData[0] === (library.searching ? "" : library.category)
                    Accessible.checkable: true
                    Accessible.checked: accent
                    plain: true
                    onActiveFocusChanged: if (activeFocus) filterStrip.reveal(this)
                    Keys.onUpPressed: search.forceActiveFocus(Qt.TabFocusReason)
                    Keys.onDownPressed: library.focusResult(0)
                    Keys.onPressed: event => {
                        if (!filterStrip.navigate(event, index)) handleActivationKey(event);
                    }
                    onClicked: {
                        library.chooseCategory(index, index > library.categoryIndex ? 1 : -1);
                    }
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
        Keys.onPressed: event => SemanticKeys.press(event, sum.enabled, () => sum.click())
        Keys.onReleased: event => SemanticKeys.release(event)
        Keys.onUpPressed: library.focusResult(-1)
        Keys.onDownPressed: library.focusResult(1)
        Timer { id: copied; interval: 1600 }
        background: PressSurface {
            id: sumFace
            theme: library.theme
            pressed: sum.down
            hovered: sum.hovered
            selected: library.showEnterTarget && library.enterTarget === "answer"
            keyboardFocus: sum.visualFocus
            curve: library.controlCurve
            EnterRing { visible: sumFace.selected }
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
            EnterGlyph { visible: sumFace.selected }
            Text {
                text: copied.running ? "복사했습니다" : "누르면 복사"
                color: library.theme.secondary
                font.family: library.theme.fontFamily
                font.variableAxes: library.theme.fontAxes(Font.Normal)
                font.pixelSize: library.theme.typeScale.caption + 1
            }
        }
    }
    Text {
        objectName: "filePlaceStatus"
        visible: library.fileSearching && !!library.stateModel.filePlaceMessage
        Layout.fillWidth: true
        text: visible ? library.stateModel.filePlaceMessage : ""
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.pixelSize: library.theme.typeScale.caption
        Accessible.role: Accessible.StaticText
    }
    Text {
        objectName: "windowSearchStatus"
        visible: library.windowSearching
        Layout.fillWidth: true
        text: !library.windowSearchReady ? qsTr("이 세션에서 창 전환을 사용할 수 없습니다.")
            : library.windowSearchBusy ? qsTr("앞선 창 작업을 마친 뒤 다시 시도하세요.")
            : qsTr("열린 창 %1개").arg(library.actions.length)
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.pixelSize: library.theme.typeScale.caption
        Accessible.role: Accessible.StaticText
    }
    Text {
        objectName: "launcherRecentStatus"
        visible: library.recentSearching && library.recentMessage !== ""
        Layout.fillWidth: true
        text: library.recentMessage
        textFormat: Text.PlainText
        wrapMode: Text.Wrap
        color: library.theme.secondary
        font.family: library.theme.fontFamily
        font.pixelSize: library.theme.typeScale.caption
        Accessible.role: Accessible.StaticText
    }
    Loader {
        Layout.fillWidth: true
        active: library.recentSearching && library.recentFailed && !library.recentSearchBusy
        visible: active
        sourceComponent: TouchButton {
            objectName: "launcherRecentRetry"
            theme: library.theme
            text: "다시 검색"
            onClicked: library.resetRecentSearch()
        }
    }
    ToolLabel {
        objectName: "launcherScopedStatus"
        theme: library.theme
        Layout.fillWidth: true
        visible: library.scopedSearching
        text: library.scopedMessage || (library.scopedBusy ? "이전 요청을 마치는 중입니다."
            : !library.scopedRoots.length ? "제어 센터에서 즐겨찾기 폴더를 등록하세요."
            : library.scopedQuery && !Scoped.validQuery(library.scopedQuery) ? "검색어는 120자 이내로 입력하세요."
            : "등록한 폴더 안에서만 검색합니다. 검색어 입력 후 Enter를 누르세요. 파일은 포함 폴더로 엽니다. 작업 버튼으로 경로 복사나 미리보기를 선택하세요.")
        Accessible.role: Accessible.StaticText
    }
    Loader {
        Layout.fillWidth: true
        active: library.scopedSearching && library.scopedRows.length > 0 && !library.scopedBusy
        visible: active
        sourceComponent: TouchButton {
            objectName: "launcherScopedRetry"
            theme: library.theme
            text: "다시 검색"
            onClicked: library.startScopedSearch(library.scopedGeneration, library.scopedQuery)
        }
    }
    // Browsing settings, file places or recent files can list more rows than fit.
    Flickable {
        id: actionScroll
        objectName: "actionScroll"
        Layout.fillWidth: true
        Layout.fillHeight: library.navigationSearching
        Layout.preferredHeight: actionColumn.implicitHeight
        Layout.maximumHeight: actionColumn.implicitHeight
        Layout.minimumHeight: library.navigationSearching ? Math.min(60, actionColumn.implicitHeight) : actionColumn.implicitHeight
        visible: library.actions.length > 0
        contentWidth: width
        contentHeight: actionColumn.implicitHeight
        HoldLock { id: actionHold; view: actionScroll }
        readonly property int interactionLocks: actionHold.count
        function acquireScrollLock(immediate) { return actionHold.acquire(immediate); }
        function releaseScrollLock(token) { actionHold.release(token); }
        interactive: contentHeight > height && !actionHold.locked
        clip: contentHeight > height
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollIndicator.vertical: ScrollIndicator {}
        ColumnLayout {
            id: actionColumn
            width: actionScroll.width
            spacing: 6
            Repeater {
                id: actionRepeater
                model: library.actions
                onModelChanged: actionScroll.contentY = 0
                ColumnLayout {
                    id: actionItem
                    required property var modelData
                    required property int index
                    property alias primary: actionRow
                    readonly property var scopedRow: modelData.scopedRow ?? null
                    readonly property bool expanded: !!scopedRow && Scoped.sameTarget(library.scopedActionRow, scopedRow)
                    Layout.fillWidth: true
                    spacing: 4
                    function revealControl(control) {
                        const y = control.mapToItem(actionColumn,0,0).y;
                        if (y < actionScroll.contentY) actionScroll.contentY = y;
                        else if (y + control.height > actionScroll.contentY + actionScroll.height)
                            actionScroll.contentY = y + control.height - actionScroll.height;
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        ResultRow {
                            id: actionRow
                            modelData: actionItem.modelData
                            index: actionItem.index
                            objectName: "quickAction-" + index
                            Layout.minimumWidth: 0
                            enabled: (!library.fileSearching || library.stateModel.filePlaceBusy !== true)
                                && (!library.recentSearching || !library.recentSearchBusy)
                                && (!library.scopedSearching || !library.scopedBusy) && !library.windowSearchBusy
                            enterTarget: library.showEnterTarget && library.enterTarget === "action" && index === 0
                            Keys.onUpPressed: library.focusResult(library.resultRows().indexOf(actionRow) - 1)
                            Keys.onDownPressed: library.focusResult(library.resultRows().indexOf(actionRow) + 1)
                            Keys.onRightPressed: event => {
                                if (quickToggle.item) quickToggle.item.forceActiveFocus(Qt.TabFocusReason);
                                else event.accepted = false;
                            }
                            onActiveFocusChanged: if (activeFocus) actionItem.revealControl(actionRow)
                        }
                        Loader {
                            id: quickToggle
                            active: !!actionItem.scopedRow
                            visible: active
                            Layout.minimumWidth: Design.touchTarget
                            Layout.minimumHeight: Design.touchTarget
                            sourceComponent: TouchButton {
                            objectName: "launcherScopedActions-" + actionItem.index
                            theme: library.theme
                            text: actionItem.expanded ? "닫기" : "작업"
                            label: actionItem.scopedRow ? actionItem.modelData.label + " " + text : text
                            property var pressedAction
                            onPressed: pressedAction = actionItem.modelData
                            onCanceled: pressedAction = undefined
                            onClicked: {
                                const target = pressedAction === undefined ? actionItem.modelData : pressedAction;
                                pressedAction = undefined;
                                library.toggleScopedActions(target.scopedRow,target.scopedGeneration,target.scopedQuery);
                            }
                            Keys.onLeftPressed: actionRow.forceActiveFocus(Qt.TabFocusReason)
                            Keys.onEscapePressed: event => {
                                if (actionItem.expanded) library.closeScopedActions();
                                else event.accepted = false;
                            }
                            onActiveFocusChanged: if (activeFocus) actionItem.revealControl(this)
                            }
                        }
                    }
                    Loader {
                        Layout.fillWidth: true
                        active: actionItem.expanded
                        visible: active
                        sourceComponent: ColumnLayout {
                        id: quickPanel
                        spacing: 4
                        readonly property var preview: actionItem.expanded ? library.scopedPreview : null
                        ToolLabel {
                            theme: library.theme
                            text: actionItem.expanded ? actionItem.scopedRow.path : ""
                            wrapMode: Text.WrapAnywhere
                        }
                        GridLayout {
                            Layout.fillWidth: true
                            columns: width >= 260 && library.theme.typeScale.control <= 18 ? 2 : 1
                            uniformCellWidths: true
                            Repeater {
                                model: [{kind:"open",label:"기본 앱으로 열기"},{kind:"copy",label:"경로 복사"},{kind:"preview",label:"미리보기"}]
                                TouchButton {
                                    id: quickAction
                                    required property var modelData
                                    objectName: "launcherScoped_" + modelData.kind + "_" + actionItem.index
                                    theme: library.theme
                                    Layout.fillWidth: true
                                    visible: modelData.kind === "copy" || (modelData.kind === "open"
                                        ? Scoped.canOpen(actionItem.scopedRow) : !!library.scopedPreviewKind(actionItem.scopedRow))
                                    enabled: actionItem.expanded && !library.scopedBusy
                                    text: modelData.kind === "preview" && quickPanel.preview ? "미리보기 닫기" : modelData.label
                                    label: actionItem.modelData.label + " " + text
                                    property var pressedTarget
                                    function target() { return {row:actionItem.scopedRow,epoch:library.scopedActionEpoch}; }
                                    onPressed: pressedTarget = target()
                                    onCanceled: pressedTarget = undefined
                                    onClicked: {
                                        const chosen = pressedTarget === undefined ? target() : pressedTarget;
                                        pressedTarget = undefined;
                                        library.runScopedQuick(modelData.kind,chosen.row,chosen.epoch);
                                    }
                                    Keys.onEscapePressed: {
                                        if (quickToggle.item) quickToggle.item.forceActiveFocus(Qt.TabFocusReason);
                                        library.closeScopedActions();
                                    }
                                    onActiveFocusChanged: if (activeFocus) actionItem.revealControl(quickAction)
                                }
                            }
                        }
                        ToolLabel {
                            theme: library.theme
                            visible: actionItem.expanded && library.scopedQuickMessage !== ""
                            text: visible ? library.scopedQuickMessage : ""
                        }
                        ToolLabel {
                            theme: library.theme
                            visible: !!quickPanel.preview
                            text: !quickPanel.preview ? "" : quickPanel.preview.kind === "text"
                                ? (quickPanel.preview.truncated ? "텍스트 앞부분 · 일부 생략" : "텍스트")
                                : quickPanel.preview.kind === "pdf" ? "PDF 첫 페이지"
                                : quickPanel.preview.width + " × " + quickPanel.preview.height + " px"
                        }
                        ToolLabel {
                            objectName: "launcherScopedPreviewText-" + actionItem.index
                            theme: library.theme
                            visible: !!quickPanel.preview && quickPanel.preview.kind === "text"
                            text: visible ? (quickPanel.preview.text || "빈 파일") : ""
                            wrapMode: Text.WrapAnywhere
                            maximumLineCount: 16
                            elide: Text.ElideRight
                        }
                        Image {
                            id: thumb
                            objectName: "launcherScopedPreviewImage-" + actionItem.index
                            visible: !!quickPanel.preview && ["image","pdf"].includes(quickPanel.preview.kind)
                            Layout.fillWidth: true
                            Layout.preferredWidth: 1
                            Layout.preferredHeight: 200
                            fillMode: Image.PreserveAspectFit
                            source: visible ? "data:image/png;base64," + quickPanel.preview.png : ""
                            sourceSize.width: 320
                            sourceSize.height: 320
                            cache: false
                            asynchronous: true
                            Accessible.role: Accessible.Graphic
                            Accessible.name: actionItem.modelData.label + " 미리보기"
                        }
                        ToolLabel {
                            theme: library.theme
                            visible: thumb.visible && thumb.status === Image.Error
                            text: "미리보기를 표시하지 못했습니다. 포함 폴더에서 확인하세요."
                            Accessible.role: Accessible.AlertMessage
                        }
                        }
                    }
                }
            }
        }
    }
    MaterialSurface {
        Layout.fillWidth: true
        visible: library.browsing
        implicitHeight: recentContent.implicitHeight + (library.showingRecents ? Design.spacing[2] : 0)
        theme: library.theme
        surfaceRole: "card"
        decorative: false
        glassEdge: library.showingRecents
        preserveContentColor: !library.showingRecents
        color: library.showingRecents ? library.theme.card : "transparent"
        id: recentTray
        radius: library.theme.radius
        ColumnLayout {
            id: recentContent
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.leftMargin: Design.spacing[1]
            anchors.rightMargin: Design.spacing[1]
            anchors.topMargin: library.showingRecents ? Design.spacing[0] : 0
            spacing: 0
            Templates.InlineConfirmBar {
                id: recentConfirm
                objectName: "recentAppsConfirmation"
                Layout.minimumHeight: implicitHeight
                theme: library.theme
                timeoutMs: 10000
                message: library.recentDisableRequested
                    ? "최근 앱 기록을 끄고 기존 기록을 지웁니다."
                    : "최근 앱 기록 " + (library.recentClearTarget ? library.recentClearTarget.length : 0) + "개를 지웁니다."
                confirmText: library.recentDisableRequested ? "기록 끄기" : "지우기"
                onCanceled: library.recentClearTarget = null
                onConfirmed: library.applyRecentClear()
                SectionTitle {
                    objectName: "recentSectionTitle"
                    Layout.leftMargin: Design.spacing[1]
                    text: library.showingRecents ? qsTr("최근 앱") : qsTr("전체 앱")
                }
                TouchButton {
                    objectName: "recentAppsClear"
                    theme: library.theme
                    plain: true
                    visible: library.recentRecording && library.recentIds.length > 0
                    enabled: library.recentHistoryWritable
                    text: "지우기"
                    label: "최근 앱 기록 모두 지우기"
                    onClicked: library.requestRecentClear(false,this)
                }
                TouchButton {
                    objectName: "recentAppsRecording"
                    theme: library.theme
                    plain: true
                    enabled: library.recentHistoryWritable
                    text: library.showingRecents ? qsTr("기록 끄기") : label
                    label: library.recentRecording ? "최근 앱 기록 끄기" : "최근 앱 기록 켜기"
                    onClicked: {
                        if (library.recentRecording) library.requestRecentClear(true,this);
                        else library.theme.setOption("recentAppsRecording",true);
                    }
                }
            }
            BrowseStrip {
                id: recentScroll
                objectName: "recentAppsScroll"
                visible: library.showingRecents
                Layout.fillWidth: true
                Layout.preferredHeight: library.shortView ? Math.max(64, library.nameHeight + 16)
                    : 80 + library.nameHeight
                buttons: recentButtons
                readonly property int tileWidth: {
                    const count = Math.max(1, recentButtons.count);
                    const available = width - 2 * gutter - (count - 1) * recentRow.spacing;
                    const minimum = library.shortView ? 148 : Math.max(88, 6 * library.theme.typeScale.control);
                    return Math.max(minimum, Math.min(library.shortView ? 200 : 160, Math.floor(available / count)));
                }
                property int lastFocused: 0
                function revealFocused() {
                    const item = recentButtons.itemAt(lastFocused);
                    if (item && item.visualFocus) reveal(item);
                }
                onWidthChanged: revealFocused()
                ScrollIndicator.horizontal: ScrollIndicator {}
                Row {
                    id: recentRow
                    // Short mode changes tile widths before the row updates their positions.
                    onPositioningComplete: recentScroll.revealFocused()
                    x: recentScroll.gutter
                    y: recentScroll.gutter
                    height: recentScroll.height - 2 * recentScroll.gutter
                    spacing: Design.spacing[1]
                    Repeater {
                        id: recentButtons
                        model: library.recents
                        T.Button {
                            id: recent
                            required property var modelData
                            required property int index
                            readonly property bool running: library.runningId(modelData) !== ""
                            objectName: "recentApp-" + index
                            width: recentScroll.tileWidth
                            height: recentRow.height
                            padding: Design.spacing[0]
                            focusPolicy: Qt.StrongFocus
                            Accessible.name: modelData.name
                            Accessible.description: (running ? qsTr("실행 중. ") : "") + qsTr("길게 누르면 앱 메뉴를 엽니다.")
                            onClicked: library.launch(modelData)
                            onPressAndHold: library.openAppMenu(modelData, recent, false)
                            TilePointerActions { entry: recent.modelData }
                            Keys.onUpPressed: search.forceActiveFocus(Qt.TabFocusReason)
                            Keys.onDownPressed: library.focusEntry(0)
                            Keys.onMenuPressed: event => {
                                if (!event.isAutoRepeat) library.openAppMenu(modelData, recent, true);
                            }
                            Keys.onPressed: event => {
                                if (SemanticKeys.buttonPress(event, recent.enabled, () => recent.click())) return;
                                if (recentScroll.navigate(event, index)) return;
                                if (event.key === Qt.Key_F10 && event.modifiers === Qt.ShiftModifier) {
                                    if (!event.isAutoRepeat) library.openAppMenu(modelData, recent, true);
                                    event.accepted = true;
                                }
                            }
                            Keys.onReleased: event => SemanticKeys.buttonRelease(event)
                            onActiveFocusChanged: if (activeFocus) {
                                recentScroll.lastFocused = index;
                                recentScroll.reveal(recent);
                            }
                            background: TileFace {
                                id: recentFace
                                control: recent
                                curve: Math.max(0, recentTray.radius - recentScroll.gutter - Design.spacing[0])
                            }
                            contentItem: Item {
                                transform: Translate { x: recentFace.contentOffsetX; y: recentFace.contentOffset }
                                Image {
                                    id: recentIcon
                                    objectName: "recentIcon-" + recent.index
                                    x: library.shortView ? Design.spacing[1] : Math.round((parent.width - width) / 2)
                                    y: library.shortView ? Math.round((parent.height - height) / 2) - 4 : 4
                                    width: library.shortView ? 36 : Design.touchTarget
                                    height: width
                                    sourceSize: Qt.size(64, 64)
                                    asynchronous: true
                                    fillMode: Image.PreserveAspectFit
                                    source: Artwork.AppIcons.source(recent.modelData, "", "application-x-executable")
                                }
                                RunningMark {
                                    objectName: "recentRunningMark-" + recent.index
                                    visible: recent.running
                                    anchors.horizontalCenter: recentIcon.horizontalCenter
                                    anchors.top: recentIcon.bottom
                                    anchors.topMargin: 2
                                }
                                AppName {
                                    objectName: "recentName-" + recent.index
                                    x: library.shortView ? recentIcon.x + recentIcon.width + Design.spacing[2] : 0
                                    y: library.shortView ? Math.round((parent.height - height) / 2)
                                        : recentIcon.y + recentIcon.height + Design.spacing[2]
                                    width: Math.max(0, parent.width - x)
                                    horizontalAlignment: library.shortView ? Text.AlignLeft : Text.AlignHCenter
                                    text: recent.modelData.name
                                    color: recentFace.foreground
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    SectionTitle {
        objectName: "allAppsTitle"
        visible: library.showingRecents && !library.shortView
        Layout.leftMargin: Design.spacing[3]
        text: qsTr("전체 앱")
    }
    RowLayout {
        objectName: "categoryEmptyRow"
        // The chips already name the category; a count adds nothing.
        visible: library.categoryEmpty
        Layout.fillWidth: true
        spacing: 8
        opacity: library.emptyOpacity
        scale: library.emptyScale
        transform: Translate { y: library.emptyLift }
        Text {
            Layout.fillWidth: true
            text: library.categoryName + "에 앱이 없습니다."
            color: library.theme.secondary
            font.family: library.theme.fontFamily
            font.variableAxes: library.theme.fontAxes(Font.Normal)
            font.pixelSize: library.theme.typeScale.caption + 1
            Accessible.role: Accessible.Heading
        }
        TouchButton {
            theme: library.theme
            text: "전체 보기"
            plain: true
            onClicked: { library.category = ""; search.forceActiveFocus(Qt.OtherFocusReason); }
        }
    }
    Item {
        id: gridFrame
        objectName: "appGridFrame"
        // With settings listed below, the grid takes only the height its apps need.
        readonly property bool fitted: library.settingRows.length > 0
        readonly property real appsHeight: Math.ceil(library.entries.length / grid.columns) * grid.cellHeight
        visible: !library.navigationSearching || library.actions.length === 0
        Layout.fillWidth: true
        Layout.fillHeight: true
        Layout.preferredHeight: fitted ? appsHeight : -1
        Layout.maximumHeight: fitted ? appsHeight : Number.POSITIVE_INFINITY
        Layout.minimumHeight: fitted ? Math.min(grid.cellHeight, appsHeight) : 0
        property real categoryGestureOffset: 0
        readonly property real settleOffset: launcherMotion.spatial ? categoryPose.poseX + categoryGestureOffset : 0
        readonly property real settleY: launcherMotion.spatial ? categoryPose.poseY : 0
        readonly property real settleScale: launcherMotion.spatial ? categoryPose.poseScale : 1
        opacity: launcherMotion.fade ? 1 - (1 - categoryPose.fadeAmount) * 0.25 : 1
        property real restingDrag: 0
        property real initialDrag: 0
        readonly property var dragResponse: launcherMotion.boundedDragResponse(categorySwipe.translation * 0.25,
            categorySwipe.effectiveCommitDistance * 0.25, initialDrag, Math.min(-28, initialDrag), Math.max(28, initialDrag))
        readonly property real liveDrag: dragResponse.offset
        readonly property real dragOffset: !launcherMotion.spatial ? 0 : categorySwipe.active ? liveDrag : restingDrag
        readonly property real dragVelocity: launcherMotion.boundaryVelocity(dragResponse, categorySwipe.visualVelocity * 0.25)
        SwipeGesture {
            id: categorySwipe
            visualSmoothing: launcherMotion.resolved.gestureVelocitySmoothing
            distanceSensitivity: launcherMotion.resolved.gestureDistanceSensitivity
            flickSensitivity: launcherMotion.resolved.gestureFlickSensitivity
            deviceFactors: launcherMotion.resolved.gestureDeviceFactors
            holdDuration: launcherMotion.resolved.gestureHoldDuration
            objectName: "categorySwipe"
            anchors.fill: parent
            z: 1
            axis: Qt.Horizontal
            // A held tile keeps the category too, not only the scroll position.
            enabled: library.theme.touchGesturesEnabled !== false && !appMenu.visible && !gridHold.locked
            commitDistance: Math.min(120, Math.max(64, width * 0.16))
            onPressedChanged: {
                if (pressed) {
                    const continuation = gridFrame.dragOffset + gridFrame.settleOffset;
                    library.finishMotion();
                    gridFrame.initialDrag = continuation;
                    gridFrame.restingDrag = continuation;
                } else if (!active) categoryReleaseTurn.restart();
            }
            onActiveChanged: if (!active)
                gridFrame.restingDrag = gridFrame.liveDrag
            // The quarter-speed grid has its own resistance and travel cap.
            onCanceled: library.returnCategoryDrag(gridFrame.dragVelocity)
            onCommitted: direction => library.chooseCategory(library.categoryIndex + (direction < 0 ? 1 : -1), direction < 0 ? 1 : -1, gridFrame.dragVelocity)
        }
        GridView {
            id: grid
            objectName: "appGrid"
            x: -4
            width: gridFrame.width + 8
            height: gridFrame.height
            clip: true
            transform: [
                Translate { x: gridFrame.settleOffset + gridFrame.dragOffset; y: gridFrame.settleY },
                Scale { origin.x: grid.width / 2; origin.y: 0; xScale: gridFrame.settleScale; yScale: gridFrame.settleScale }
            ]
            onMovementStarted: library.settleAppearances()
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            HoldLock { id: gridHold; view: grid; busy: categorySwipe.active }
            readonly property int interactionLocks: gridHold.count
            function acquireScrollLock(immediate) { return gridHold.acquire(immediate); }
            function releaseScrollLock(token) { gridHold.release(token); }
            interactive: !gridHold.locked
            readonly property int columns: Math.max(1, Math.floor(gridFrame.width / 148))
            cellWidth: Math.floor(width / columns)
            readonly property int remainder: Math.round(width - columns * cellWidth)
            cellHeight: Math.max(136, 100 + library.nameHeight)
            // Keep one extra row ready for a flick regardless of Qt's platform default.
            cacheBuffer: cellHeight
            function pageIndex(index, direction) {
                const column = index % columns;
                const rows = Math.max(1, Math.floor(height / cellHeight));
                const targetRow = Math.floor(index / columns) + direction * rows;
                // The final row may not have an app in this column.
                const lastRow = Math.floor((count - 1 - column) / columns);
                return Math.max(0, Math.min(targetRow, lastRow)) * columns + column;
            }
            model: library.entries
            onModelChanged: {
                library.cancelGridFocus();
                currentIndex = count > 0 ? 0 : -1;
                positionViewAtBeginning();
            }
            onVisibleChanged: if (!visible) library.cancelGridFocus()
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
                property real appearance: 1
                property real appearanceOpacity: 1
                property int appearanceDelay: 0
                readonly property bool appearing: tileArrival.running
                function finishAppearance() { tileArrival.stop(); appearance = 1; appearanceOpacity = 1; }
                function appear(order) {
                    finishAppearance();
                    appearanceDelay = launcherMotion.stagger(order);
                    appearance = library.enteringSpatial ? 0 : 1;
                    appearanceOpacity = launcherMotion.entryOpacity;
                    tileArrival.restart();
                }
                function focusButton() { finishAppearance(); tile.forceActiveFocus(Qt.TabFocusReason); }
                Connections { target: library; function onSettleAppearances() { cell.finishAppearance(); } }
                SequentialAnimation {
                    id: tileArrival
                    PauseAnimation { duration: cell.appearanceDelay }
                    ParallelAnimation {
                        NumberAnimation {
                            target: cell
                            property: "appearance"
                            to: 1
                            duration: library.enteringSpatial ? launcherMotion.duration("enter") : 0
                            easing.type: launcherMotion.easing("enter")
                            easing.bezierCurve: launcherMotion.bezierCurve("enter")
                            easing.overshoot: launcherMotion.overshoot
                        }
                        NumberAnimation {
                            target: cell
                            property: "appearanceOpacity"
                            to: 1
                            duration: launcherMotion.fade ? launcherMotion.duration("fade") : 0
                            easing.bezierCurve: launcherMotion.fadeCurve(true)
                        }
                    }
                }
                T.Button {
                    id: tile
                    objectName: "appTile-" + cell.index
                    readonly property bool enterTarget: library.showEnterTarget && library.enterTarget === "app" && cell.index === 0
                    readonly property bool running: library.runningId(cell.modelData) !== ""
                    readonly property bool pinned: library.isPinned(cell.modelData)
                    anchors.fill: parent
                    anchors.margins: 4
                    anchors.leftMargin: 4 + cell.leftAdjust
                    padding: 8
                    focusPolicy: Qt.StrongFocus
                    activeFocusOnTab: activeFocus || cell.GridView.isCurrentItem
                    Accessible.name: cell.modelData ? cell.modelData.name : ""
                    onActiveFocusChanged: if (activeFocus) {
                        library.cancelGridFocus();
                        if (grid.currentIndex !== cell.index) Qt.callLater(() => {
                            // Changing currentIndex during focus delivery can move
                            // focus to the GridView before the button receives keys.
                            if (!tile.activeFocus || tile.pressed || grid.itemAtIndex(cell.index) !== cell
                                    || grid.currentIndex === cell.index) return;
                            grid.currentIndex = cell.index;
                            if (!tile.activeFocus) tile.forceActiveFocus(Qt.OtherFocusReason);
                        });
                    }
                    Keys.onLeftPressed: library.focusEntry(cell.index + (grid.effectiveLayoutDirection === Qt.RightToLeft ? 1 : -1))
                    Keys.onRightPressed: library.focusEntry(cell.index + (grid.effectiveLayoutDirection === Qt.RightToLeft ? -1 : 1))
                    Keys.onUpPressed: {
                        if (cell.index < grid.columns && library.showingRecents) recentScroll.focusAt(recentScroll.lastFocused);
                        else if (cell.index < grid.columns) library.focusResult(library.resultRows().length - 1);
                        else library.focusEntry(cell.index - grid.columns);
                    }
                    Keys.onDownPressed: {
                        const lastRow = Math.floor(cell.index / grid.columns) === Math.floor((grid.count - 1) / grid.columns);
                        if (lastRow && library.settingRows.length > 0) library.focusSettingRow(0);
                        else library.focusEntry(cell.index + grid.columns);
                    }
                    onPressed: library.settleAppearances()
                    onClicked: library.launch(cell.modelData)
                    onPressAndHold: library.openAppMenu(cell.modelData, tile, false)
                    Keys.onMenuPressed: event => {
                        if (!event.isAutoRepeat) library.openAppMenu(cell.modelData, tile, true);
                    }
                    Keys.onPressed: event => {
                        if (SemanticKeys.buttonPress(event, tile.enabled, () => tile.click())) return;
                        if (event.modifiers === Qt.NoModifier && (event.key === Qt.Key_Home || event.key === Qt.Key_End)) {
                            library.focusEntry(event.key === Qt.Key_Home ? 0 : grid.count - 1);
                            event.accepted = true;
                        } else if (event.modifiers === Qt.NoModifier && (event.key === Qt.Key_PageUp || event.key === Qt.Key_PageDown)) {
                            library.focusEntry(grid.pageIndex(cell.index, event.key === Qt.Key_PageUp ? -1 : 1));
                            event.accepted = true;
                        } else if (event.key === Qt.Key_F10 && event.modifiers === Qt.ShiftModifier) {
                            if (!event.isAutoRepeat) library.openAppMenu(cell.modelData, tile, true);
                            event.accepted = true;
                        }
                    }
                    Keys.onReleased: event => SemanticKeys.buttonRelease(event)
                    Accessible.description: (library.enterTarget === "app" && cell.index === 0 ? "검색창에서 Enter로 엽니다. " : "")
                        + (tile.running ? "실행 중. " : "")
                        + (tile.pinned ? "앱 바에 고정됨. " : "") + "길게 누르거나 메뉴 버튼을 눌러 앱 메뉴를 엽니다."
                    TilePointerActions { entry: cell.modelData }
                    background: TileFace {
                        id: tileSurface
                        control: tile
                        selected: tile.enterTarget
                        EnterRing { visible: tile.enterTarget }
                    }
                    contentItem: Item {
                        id: tileContents
                        readonly property var shelfPose: Shelf.geometry(width)
                        // Text keeps its shape; the icon alone carries the dessert's stretch.
                        opacity: cell.appearanceOpacity
                        transform: Translate {
                            x: tileSurface.contentOffsetX + (1 - cell.appearance) * Math.min(8, launcherMotion.entryX * 0.4)
                            y: tileSurface.contentOffset + (1 - cell.appearance) * Math.min(8, launcherMotion.entryY * 0.6)
                        }
                        // A shallow serving plate under the original app icon.
                        // It occupies the existing icon-to-label gap, never a new row.
                        Rectangle {
                            id: servingPlate
                            objectName: "appShelf-" + cell.index
                            x: tileContents.shelfPose.shelfX
                            y: appIcon.y + appIcon.height - 4
                            width: tileContents.shelfPose.shelfWidth
                            height: 12
                            radius: 6
                            visible: tileContents.shelfPose.showShelf && library.theme.highContrast !== true
                                && (library.theme.effectiveGraphicsQuality || library.theme.graphicsQuality) !== "simple"
                            color: library.theme.tint
                            antialiasing: true
                            Accessible.ignored: true
                            readonly property color light: library.theme.isDark ? library.theme.ink : library.theme.paper
                            readonly property color shade: library.theme.isDark ? library.theme.paper : library.theme.ink
                            readonly property real gloss: Math.max(0, Math.min(100,
                                Number.isFinite(library.theme.glossStrength) ? library.theme.glossStrength : 60)) / 100
                            readonly property real texture: Math.max(0, Math.min(100,
                                Number.isFinite(library.theme.textureStrength) ? library.theme.textureStrength : 45)) / 100
                            gradient: gloss > 0 || texture > 0 ? shelfGradient : null
                            Gradient {
                                id: shelfGradient
                                GradientStop { position: 0; color: Qt.tint(servingPlate.color, Qt.rgba(servingPlate.light.r, servingPlate.light.g, servingPlate.light.b, 0.34 * servingPlate.gloss)) }
                                GradientStop { position: 0.45; color: servingPlate.color }
                                GradientStop { position: 1; color: Qt.tint(servingPlate.color, Qt.rgba(servingPlate.shade.r, servingPlate.shade.g, servingPlate.shade.b, 0.16 * servingPlate.texture)) }
                            }
                        }
                        Rectangle {
                            objectName: "appPinnedMark-" + cell.index
                            visible: appIcon.width >= 32 && tile.pinned
                            // Keep the pin away from the independent 48px menu.
                            x: Math.max(0, appIcon.x - 8)
                            y: appIcon.y - 6
                            z: 1
                            width: 22
                            height: 22
                            radius: 11
                            color: library.theme.berry
                            Loader {
                                anchors.centerIn: parent
                                width: 14
                                height: 14
                                active: visible
                                sourceComponent: ShellGlyph {
                                    theme: library.theme
                                    tone: library.theme.paper
                                    source: Qt.resolvedUrl("icons/pin.svg")
                                }
                            }
                        }
                        Image {
                            id: appIcon
                            objectName: "appShelfIcon-" + cell.index
                            transform: Scale {
                                origin.x: appIcon.width / 2
                                origin.y: appIcon.height
                                xScale: library.enteringSpatial ? 1 + (1 - cell.appearance) * launcherMotion.stretch * 0.35 : 1
                                yScale: library.enteringSpatial ? 1 - (1 - cell.appearance) * launcherMotion.stretch : 1
                            }
                            x: tileContents.shelfPose.iconX
                            y: 8
                            width: tileContents.shelfPose.iconSize
                            height: width
                            sourceSize: Qt.size(64, 64)
                            asynchronous: true
                            source: cell.modelData ? Artwork.AppIcons.source(cell.modelData, "", "application-x-executable") : ""
                            fillMode: Image.PreserveAspectFit
                        }
                        RunningMark {
                            objectName: "appRunningMark-" + cell.index
                            visible: tile.running && appIcon.width >= 16
                            anchors.horizontalCenter: appIcon.horizontalCenter
                            anchors.top: appIcon.bottom
                            anchors.topMargin: 2
                        }
                        AppName {
                            objectName: "appName-" + cell.index
                            // The menu reserves the upper right corner. Center the
                            // name on the actual icon even in a narrow column.
                            anchors.horizontalCenter: appIcon.horizontalCenter
                            width: Math.min(parent.width, appIcon.x * 2 + appIcon.width)
                            anchors.top: appIcon.bottom
                            anchors.topMargin: Design.spacing[2]
                            text: cell.modelData ? cell.modelData.name : ""
                            color: tileSurface.foreground
                        }
                    }
                    T.Button {
                        id: options
                        objectName: "appOptions-" + cell.index
                        anchors.right: parent.right
                        anchors.top: parent.top
                        width: 48
                        height: 48
                        focusPolicy: Qt.StrongFocus
                        activeFocusOnTab: cell.GridView.isCurrentItem
                        Accessible.name: (cell.modelData ? cell.modelData.name : "앱") + " 메뉴"
                        onPressed: library.settleAppearances()
                        onClicked: library.openAppMenu(cell.modelData, options, options.visualFocus)
                        background: TileFace {
                            control: options
                            curve: 24
                        }
                        contentItem: Text {
                            text: "⋯"
                            color: library.theme.secondary
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                            font.family: library.theme.fontFamily
                            font.pixelSize: library.theme.typeScale.body + Design.spacing[0]
                            Accessible.ignored: true
                        }
                    }
                }
            }
        }
        Loader {
            id: emptyResults
            anchors.fill: parent
            visible: library.noResults
            z: 2
            // Keep the same recovery controls across edits once a miss occurs.
            active: false
            onVisibleChanged: if (visible) active = true
            sourceComponent: EmptyResults {}
        }
    }
    component EmptyResults: Flickable {
            id: emptyScroll
            function focusFirstAction() { clearSearchButton.forceActiveFocus(Qt.TabFocusReason); }
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            flickableDirection: Flickable.VerticalFlick
            contentWidth: width
            contentHeight: emptyStack.implicitHeight
            interactive: contentHeight > height
            function revealAction(action) {
                if (!interactive) return;
                const top = action.mapToItem(contentItem, 0, 0).y;
                if (top < contentY) contentY = top;
                else if (top + action.height > contentY + height)
                    contentY = top + action.height - height;
            }
            opacity: library.emptyOpacity
            transform: [
                Translate { y: library.emptyLift },
                Scale { origin.x: emptyScroll.width / 2; origin.y: emptyScroll.height / 2
                        xScale: library.emptyScale; yScale: library.emptyScale }
            ]
            ColumnLayout {
                id: emptyStack
                width: parent.width
                y: Math.max(0, (emptyScroll.height - implicitHeight) / 2)
                spacing: Design.spacing[2]
                Mascot {
                    objectName: "launcherEmptyMascot"
                    Layout.alignment: Qt.AlignHCenter
                    visible: emptyScroll.height >= 240
                    presentationActive: library.noResults
                    theme: library.theme
                    // Only ordinary completed searches get a curious face.
                    // An unavailable window source or path prompt is not a miss.
                    mood: search.inputMethodComposing || library.folderQuery !== null || (library.windowSearching && !library.windowSearchReady)
                        || (library.favoriteSearching && library.theme.settingsLoaded !== true)
                        ? "calm" : "curious"
                }
                Text {
                    objectName: "noResultsText"
                    Layout.fillWidth: true
                    Layout.leftMargin: Design.spacing[1]
                    Layout.rightMargin: Design.spacing[1]
                    horizontalAlignment: Text.AlignHCenter
                    text: library.windowSearching ? (library.windowSearchReady ? "맞는 열린 창이 없습니다." : "창 전환을 사용할 수 없습니다.")
                        : library.recentSearching ? "일치하는 최근 파일이 없습니다."
                        : library.favoriteSearching ? (library.theme.settingsLoaded !== true ? "즐겨찾기를 불러오는 중입니다."
                            : !library.theme.favoriteFolders || library.theme.favoriteFolders.length === 0
                                ? "제어 센터에서 즐겨찾는 폴더를 추가하세요." : "맞는 즐겨찾는 폴더가 없습니다.")
                        : library.folderQuery !== null ? (search.length >= search.maximumLength
                            ? "경로가 너무 깁니다. 파일 관리자에서 직접 여세요."
                            : "홈 안의 폴더 경로를 입력하세요.")
                        : library.fileSearching ? "맞는 파일 위치가 없습니다."
                        : library.settingsSearching ? "맞는 설정이 없습니다." : "검색 결과가 없습니다."
                    textFormat: Text.PlainText
                    wrapMode: Text.Wrap
                    color: library.theme.ink
                    font.family: library.theme.fontFamily
                    font.variableAxes: library.theme.fontAxes(Font.DemiBold)
                    font.pixelSize: library.theme.typeScale.body
                    Accessible.role: Accessible.StaticText
                }
                GridLayout {
                    objectName: "noResultsActions"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.maximumWidth: emptyStack.width
                    columns: findSettingButton.visible && clearSearchButton.implicitWidth
                             + findSettingButton.implicitWidth + columnSpacing <= emptyStack.width ? 2 : 1
                    columnSpacing: Design.spacing[1]
                    rowSpacing: Design.spacing[1]
                    TouchButton {
                        id: clearSearchButton
                        objectName: "noResultsClear"
                        theme: library.theme
                        Layout.fillWidth: true
                        text: "검색어 지우기"
                        onClicked: library.clearSearch()
                        onActiveFocusChanged: if (activeFocus) emptyScroll.revealAction(this)
                        Keys.onUpPressed: library.focusResult(-1)
                        Keys.onRightPressed: if (findSettingButton.visible) findSettingButton.forceActiveFocus(Qt.TabFocusReason)
                    }
                    TouchButton {
                        id: findSettingButton
                        objectName: "noResultsSettings"
                        theme: library.theme
                        Layout.fillWidth: true
                        text: "설정에서 찾기"
                        visible: !library.navigationSearching
                        onClicked: library.findInSettings()
                        onActiveFocusChanged: if (activeFocus) emptyScroll.revealAction(this)
                        Keys.onUpPressed: library.focusResult(-1)
                        Keys.onLeftPressed: clearSearchButton.forceActiveFocus(Qt.TabFocusReason)
                    }
                }
            }
    }
    ColumnLayout {
        objectName: "settingSuggestions"
        Layout.fillWidth: true
        visible: library.settingRows.length > 0
        spacing: 6
        Repeater {
            id: settingRepeater
            model: library.settingRows
            ResultRow {
                objectName: "settingResult-" + index
                enterTarget: library.showEnterTarget && library.enterTarget === "setting" && index === 0
                Keys.onUpPressed: library.focusSettingRow(index - 1)
                Keys.onDownPressed: library.focusSettingRow(index + 1)
            }
        }
    }
    // Keeps rows together at the top when the grid is not taking the rest.
    Item {
        Layout.fillHeight: true
        visible: !gridFrame.visible || gridFrame.fitted
    }
}
