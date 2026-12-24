.pragma library
.import "JsonValueEqual.js" as JsonValueEqual
.import "motion.js" as Motion
.import "FavoriteFolderLogic.js" as Folders
.import "NotificationPolicy.js" as NotificationPolicy

// Shared by Config.qml and the headless migration/backup tests. Keep this module pure.
var schemaVersion = 5;
var profileVersion = 1;
var legacyWidgetIds = ["clock", "timer", "memo", "media"];
var plannerWidgetIds = ["clock", "timer", "memo", "media", "calendar", "tasks"];
var weatherWidgetIds = plannerWidgetIds.concat(["weather"]);
var widgetIds = weatherWidgetIds.concat(["system", "shortcuts", "dday", "habit"]);
var defaultShortcuts = ["notifications", "memo", "tasks", "capture", "appearance", "tips"];
var shortcutIds = defaultShortcuts.concat(["tools", "remote", "weather", "applab", "search", "pairing"]);
var colorModes = ["palette", "accent", "custom"];
var materialIds = ["milk", "wallpaper", "translucent", "pudding", "glass", "jelly", "marshmallow", "porcelain", "paper", "honey", "sorbet", "knit", "sticker", "pearl"];
var decorationIds = ["none", "sparkles", "pearls", "sprinkles", "hearts", "bows", "flowers", "moons", "cherries", "paws"];
var effectIds = ["prism", "aurora", "sugar", "bubbles", "stitches", "foil"];
var surfaceRoles = ["panel", "dock", "widget", "control"];
var profileKeys = [
    "flavour", "appearanceMode", "nightStartHour", "nightEndHour", "material", "opacityPercent",
    "colorMode", "accentMode", "surfaceRadius", "decoration", "surfaceRoundness", "glossStrength", "textureStrength", "decorationStrength", "shadowStrength",
    "customColorsEnabled", "customAccent", "customTint", "pressColorMode", "customPressColor", "effectLayers", "effectStrength", "surfaceMaterials", "surfaceOptics", "surfaceRadii",
    "styleApps", "appIconMode", "appIconTheme", "appIconOverlay", "dockAutoHide", "touchGesturesEnabled", "fontChoice", "textScale", "highContrast", "reduceTransparency", "animationsEnabled", "reducedMotion", "pressResponse", "motionStrength",
    "speed", "motionDistance", "graphicsQuality", "graphicsOnBattery", "motionSchema", "motionBase", "motionDessert", "motionOverrides",
    "roundedEdges", "edgeRadius", "fades", "desktopWidget", "widgetOrder",
    "widgetEnabled", "widgetPosition", "widgetSize", "widgetClockFormat", "widgetShowMascot",
    "widgetWidth", "widgetSpacing", "widgetColumnLimit", "widgetFlow",
    "calendarWeekStart", "tasksShowCompleted", "mediaArtworkMode", "mediaSeekStep",
    "weatherUnits", "weatherSceneMode", "weatherAnimations", "weatherIntensity", "wallpaperMode",
    "wallpaperScene", "wallpaperMascot", "wallpaperDrift",
    "focusMinutes", "breakMinutes", "islandEnabled", "islandShowMedia", "islandShowTimer",
    "islandShowVolume", "islandShowNotices", "islandAutoCollapseSeconds", "islandWidth",
    "islandSize", "islandTopMargin", "controlCenterShortcuts", "controlCenterHidden"
];
// Accessibility and behaviour choices. Presets, saved presets and "기본값으로"
// change the look; they never switch these, which stay the user's own.
var behaviourKeys = ["textScale", "highContrast", "reduceTransparency", "animationsEnabled", "reducedMotion", "fades", "touchGesturesEnabled", "reachHand", "dockAutoHide", "weatherUnits", "graphicsQuality", "graphicsOnBattery", "autoLockMinutes", "autoPowerMode", "idleDimAcMinutes", "idleOffAcMinutes", "idleDimBatteryMinutes", "idleOffBatteryMinutes"];

var idleMinutes = [0, 1, 2, 5, 10, 15, 30];
function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
function own(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
}
// Ordinary keys can use assignment without invoking any inherited setter.
function putOwn(result, key, value) {
    if (key in result)
        Object.defineProperty(result, key, {value: value, enumerable: true, writable: true, configurable: true});
    else
        result[key] = value;
}
function clone(value) {
    if (Array.isArray(value)) return value.map(clone);
    if (!isObject(value)) return value;
    var result = {};
    for (const key of Object.keys(value)) putOwn(result, key, clone(value[key]));
    return result;
}
// Queued option snapshots already share the immutable task list. Avoid
// cloning its rows only to discard that clone. All other keys keep clone's
// own-property and deep-copy semantics, including unusual JSON key names.
function copyOptions(values) {
    if (!isObject(values) || !Array.isArray(values.tasks)) return clone(values);
    const result = {};
    for (const key of Object.keys(values))
        putOwn(result, key, key === "tasks" ? values.tasks : clone(values[key]));
    if (!own(result, "tasks")) putOwn(result, "tasks", values.tasks);
    return result;
}
function sameValue(a, b) {
    return JsonValueEqual.equal(a, b);
}
function bounded(value, fallback, low, high) {
    return typeof value === "number" && Number.isFinite(value) ? Math.max(low, Math.min(high, value)) : fallback;
}
function flag(value, fallback) {
    return typeof value === "boolean" ? value : fallback;
}
function choice(value, values, fallback) {
    return values.indexOf(value) >= 0 ? value : fallback;
}
function colour(value, fallback) {
    return typeof value === "string" && value.length === 7 && /^#[0-9A-Fa-f]{6}$/.test(value) ? value.toUpperCase() : fallback;
}
// Version 3 existed independently in the personalization and material branches.
// Read the actual fields, not that number, to recover the user's colour intent.
// The aliases remain accepted by existing controls and version-1 profile files.
function resolveColorMode(data) {
    if (colorModes.indexOf(data.colorMode) >= 0) return data.colorMode;
    if (data.customColorsEnabled === true) return "custom";
    return data.accentMode === "custom" ? "accent" : "palette";
}
function resolveRoundness(data) {
    if (own(data, "surfaceRoundness")) return Math.round(bounded(data.surfaceRoundness, 24, 8, 40));
    if (own(data, "surfaceRadius")) return Math.round(bounded(data.surfaceRadius, 16, 8, 40));
    // Before either material release, an unversioned/main or v2 profile used
    // the fixed 16px radius. Empty preferences are a fresh install, using 24px.
    var oldLook = !own(data, "colorMode") && !own(data, "customColorsEnabled")
        && !own(data, "decoration") && !own(data, "customTint")
        && ((typeof data.schemaVersion === "number" && data.schemaVersion <= 2)
            || own(data, "accentMode")
            || (!own(data, "schemaVersion") && ["flavour", "appearanceMode", "material", "fontChoice",
                "animationScale", "useSystemFont", "desktopWidget", "widgetOrder"].some(function (key) { return own(data, key); })));
    return oldLook ? 16 : 24;
}
// Manual quiet mode transfers ownership in the same atomic snapshot.
// Timer writes explicitly include timerSession and are not manual choices.
function quietOwnershipPatch(previous, values) {
    if (!isObject(previous) || !isObject(values) || !own(values, "doNotDisturb")
            || typeof values.doNotDisturb !== "boolean" || own(values, "timerSession")) return values;
    var session = previous.timerSession;
    if (!session || session.focus !== true || session.quietOwned !== true) return values;
    var patch = clone(values);
    patch.timerSession = clone(session);
    patch.timerSession.quietOwned = false;
    return patch;
}
function normalizePatch(values) {
    if (!isObject(values)) return {};
    var result = clone(values);
    // Resolve the changed fields before merging into a saved snapshot. Otherwise
    // its old canonical value would hide an edit through a compatibility alias.
    if (own(values, "colorMode") || own(values, "accentMode") || own(values, "customColorsEnabled")) {
        var mode = resolveColorMode(values);
        result.colorMode = mode;
        result.accentMode = mode === "palette" ? "palette" : "custom";
        result.customColorsEnabled = mode === "custom";
    }
    if (own(values, "surfaceRoundness") || own(values, "surfaceRadius")) {
        result.surfaceRoundness = resolveRoundness(values);
        result.surfaceRadius = result.surfaceRoundness;
    }
    // The old keyboard switch, flipped by hand, is a choice of its own.
    if (typeof values.touchKeyboardEnabled === "boolean" && own(values, "touchKeyboardEnabled") && !own(values, "touchKeyboardMode"))
        result.touchKeyboardMode = values.touchKeyboardEnabled ? "on" : "off";
    return result;
}
function unique(values, allowed, limit = allowed.length) {
    var seen = Object.create(null), result = [];
    for (var index = 0; index < values.length && result.length < limit; index++) {
        var value = values[index];
        if (typeof value !== "string" || seen[value] || allowed.indexOf(value) < 0) continue;
        seen[value] = true;
        result.push(value);
    }
    return result;
}
function isLegacyWidgetOrder(order) {
    return Array.isArray(order) && [legacyWidgetIds, plannerWidgetIds, weatherWidgetIds].some(function (ids) {
        return order.length === ids.length && unique(order, ids).length === ids.length;
    });
}
function completeWidgetOrder(order, ids) {
    return order.concat(ids.filter(function (id) { return order.indexOf(id) < 0; }));
}
function appIds(values, fallback, limit) {
    if (!Array.isArray(values)) return fallback.slice();
    var seen = Object.create(null), result = [];
    for (var index = 0; index < values.length; ++index) {
        var id = values[index];
        if (typeof id !== "string" || !/^[\w.-]{1,120}$/.test(id) || seen[id]) continue;
        seen[id] = true;
        result.push(id);
        if (result.length >= limit) break;
    }
    return result;
}
// The standalone wallpaper's own photo. Only an absolute local path survives,
// stored as a plain path so a literal # or ? never becomes a URL suffix. The
// photo is personal, like the weather location, and never part of a profile.
var wallpaperModes = ["theme", "weather", "media"];
var nightLightSchedules = ["off", "custom", "sun"];
// The standalone lock provider. Never exported in a profile.
var lockProviders = ["swaylock", "native"];
// On-screen keyboard for apps: with a touch screen, always, or never.
var touchKeyboardModes = ["auto", "on", "off"];
function wallpaperPath(value) {
    if (typeof value !== "string") return "";
    var path = value.trim();
    if (/^file:\/\//i.test(path)) {
        var match = /^file:\/\/(?:localhost)?(\/[^?#]*)$/i.exec(path);
        if (!match) return "";
        try { path = decodeURIComponent(match[1]); } catch (_) { return ""; }
    }
    if (path.length === 0 || path.length > 4096 || path.charAt(0) !== "/" || path.slice(0, 2) === "//"
        || /[\x00-\x1f\x7f\\]/.test(path)) return "";
    return path;
}
// QML counts UTF-16 positions. Avoid splitting a surrogate pair at the limit.
function boundedText(value, fallback, limit) {
    if (typeof value !== "string") return fallback;
    var end = Math.min(limit, value.length);
    var last = value.charCodeAt(end - 1);
    if (end < value.length && last >= 0xd800 && last <= 0xdbff) end--;
    return value.slice(0, end);
}
function memoText(value) {
    return boundedText(value, "", 2000);
}
function calendarDate(value) {
    if (typeof value !== "string" || value.length !== 10 || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return "";
    var date = new Date(value + "T00:00:00Z");
    return Number.isFinite(date.getTime()) && date.toISOString().slice(0, 10) === value ? value : "";
}
// Task text is bounded in UTF-16 units (the QML editor's length scale),
// but never split a valid surrogate pair. Replace already malformed legacy
// units explicitly so a recovered task is valid Unicode, not silently lost.
function taskText(value) {
    if (typeof value !== "string") return "";
    let result = "";
    for (const character of value.trim()) {
        if (result.length + character.length > 160) break;
        const code = character.charCodeAt(0);
        result += character.length === 1 && code >= 0xd800 && code <= 0xdfff ? "\uFFFD" : character;
    }
    return result.trim();
}
function normalizeTasks(values) {
    if (!Array.isArray(values)) return [];
    var result = [], ids = [];
    for (var index = 0; index < values.length && result.length < 100; index++) {
        var item = values[index];
        if (!isObject(item) || typeof item.id !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(item.id)
            || ids.indexOf(item.id) >= 0 || typeof item.text !== "string") continue;
        var text = taskText(item.text);
        if (!text) continue;
        result.push({id: item.id, text: text, done: flag(item.done, false)});
        ids.push(item.id);
    }
    return result;
}
// Role curvature follows the same 8..40px base range as the global shape.
function normalizeSurfaceRadii(value) {
    const result = {};
    surfaceRoles.forEach(role => {
        const n = isObject(value) && own(value,role) ? value[role] : -1;
        result[role] = typeof n === "number" && Number.isFinite(n) && n >= 0
            ? Math.round(Math.max(8,Math.min(40,n))) : -1;
    });
    return result;
}
// Optical channels are independently inherited (-1), disabled (0), or tuned.
function normalizeSurfaceOptics(value) {
    const result = {};
    surfaceRoles.forEach(role => {
        const source = isObject(value) && own(value,role) && isObject(value[role]) ? value[role] : {};
        const entry = {};
        ["glossStrength","textureStrength"].forEach(key => {
            const n = own(source,key) ? source[key] : -1;
            entry[key] = typeof n === "number" && Number.isFinite(n) && n >= 0
                ? Math.round(Math.min(100,n)) : -1;
        });
        result[role] = entry;
    });
    return result;
}
function surfaceOverrides(value) {
    var result = {};
    surfaceRoles.forEach(function (role) {
        result[role] = isObject(value) && own(value, role) ? choice(value[role], ["inherit"].concat(materialIds), "inherit") : "inherit";
    });
    return result;
}
function favoriteIds(values) {
    if (!Array.isArray(values)) return [];
    var seen = Object.create(null), result = [];
    // As with appIds(), only the retained IDs need duplicate tracking.
    for (var index = 0; index < values.length && result.length < 32; index++) {
        var id = values[index];
        if (typeof id !== "string" || seen[id] || id.length > 80 || id.trim() !== id
                || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) continue;
        seen[id] = true;
        result.push(id);
    }
    return result;
}
// Per-app popup choices of the shell's own notification service, kept across
// restarts. Each key is a sender-supplied display name (NotificationPolicy.muteKey),
// not an authenticated app ID. Private, never part of an appearance profile.
function notificationMutedApps(values) {
    if (!Array.isArray(values)) return [];
    var seen = new Set(), result = [];
    for (var index = 0; index < values.length && result.length < NotificationPolicy.mutedAppLimit; index++) {
        var key = NotificationPolicy.muteKey(values[index]);
        if (!key || seen.has(key)) continue;
        seen.add(key);
        result.push(key);
    }
    return result;
}
function isNightHour(hour, start, end) {
    if (start === end) return false;
    return start > end ? hour >= start || hour < end : hour >= start && hour < end;
}
// A running countdown, kept so a restarted shell resumes it (or completes it
// once) and gives back the quiet mode it turned on. Private, never in a profile.
function timerSession(value) {
    if (!isObject(value)) return null;
    var total = value.total;
    if (typeof total !== "number" || !Number.isInteger(total) || total < 1 || total > 180 * 60) return null;
    var paused = value.paused === true;
    var endsAt = value.endsAt, left = value.pausedMilliseconds;
    if (paused ? typeof left !== "number" || !Number.isFinite(left) || left <= 0 || left > total * 1000
               : typeof endsAt !== "number" || !Number.isFinite(endsAt) || endsAt <= 0) return null;
    var focus = value.focus === true;
    var owned = focus && value.quietOwned === true;
    return {endsAt: paused ? 0 : endsAt, total: total, paused: paused, pausedMilliseconds: paused ? left : 0,
            focus: focus, rest: !focus && value.rest === true,
            quietOwned: owned, quietBefore: owned ? false : value.quietBefore === true};
}
// What the settings file holds, decided before anything may be written to it.
// loadState is "missing" (no file: a fresh install), "error" (the file exists
// but could not be read), "loaded", or "" when the reader gave no answer.
function inspectStoreText(raw, loadState) {
    if (loadState === "error") return {problem: "unreadable", data: null};
    var text = typeof raw === "string" ? raw : "";
    if (text.trim() === "") {
        // A zero-length or blank file (power loss during a write) is damage, not a fresh install.
        return loadState === "loaded" ? {problem: "empty", data: null} : {problem: "", data: null};
    }
    var data;
    try { data = JSON.parse(text); } catch (_) { return {problem: "invalid", data: null}; }
    if (!isObject(data)) return {problem: "invalid", data: null};
    if (own(data, "schemaVersion")) {
        var version = data.schemaVersion;
        if (typeof version !== "number" || !Number.isInteger(version) || version < 0) return {problem: "version", data: null};
        if (version > schemaVersion) return {problem: "newer", data: null};
    }
    return {problem: "", data: data};
}
function normalize(data, design) {
    data = isObject(data) ? data : {};
    design = design || {travel: 12, displayRadius: 16};
    // The motion studio and persistence share exactly the same recipe contract.
    // Named motionRecipes stay local, like customProfiles; sharing/applying an
    // appearance profile changes the active motion without replacing that library.
    var motion = Motion.normalize(data);
    // Version 0 used an inverted duration multiplier; zero disabled all movement.
    var scale = bounded(data.animationScale, 1, 0, 2);
    var font = choice(data.fontChoice, ["rounded", "suit", "system"],
                      typeof data.useSystemFont === "boolean" ? (data.useSystemFont ? "system" : "suit") : "rounded");
    var order = Array.isArray(data.widgetOrder) ? unique(data.widgetOrder, widgetIds) : widgetIds.slice();
    var enabled = Array.isArray(data.widgetEnabled) ? unique(data.widgetEnabled, widgetIds) : ["clock", "timer"];
    // Keep complete legacy layouts round-trippable in v1 profiles. Config expands
    // their order for the live editor, without opting the user into any new card.
    var legacyLayout = isLegacyWidgetOrder(data.widgetOrder) && enabled.every(function (id) { return weatherWidgetIds.indexOf(id) >= 0; });
    order = completeWidgetOrder(order, legacyLayout ? weatherWidgetIds : widgetIds);
    var mode = resolveColorMode(data);
    // Before there was a mode the keyboard was a switch, off by default. Only
    // a stored "on" is certainly a choice; a stored "off" may be that default,
    // so it becomes the new one.
    var keyboardMode = choice(data.touchKeyboardMode, touchKeyboardModes, data.touchKeyboardEnabled === true ? "on" : "auto");
    var roundness = resolveRoundness(data);
    var locationValid = typeof data.weatherLocationName === "string" && data.weatherLocationName.trim().length > 0
        && data.weatherLocationName.length <= 160 && !/[\u0000-\u001f]/.test(data.weatherLocationName)
        && typeof data.weatherLatitude === "number" && Number.isFinite(data.weatherLatitude) && Math.abs(data.weatherLatitude) <= 90
        && typeof data.weatherLongitude === "number" && Number.isFinite(data.weatherLongitude) && Math.abs(data.weatherLongitude) <= 180;
    var result = {
        schemaVersion: schemaVersion,
        flavour: choice(data.flavour, ["Strawberry", "Cream", "Lavender", "Mint"], "Strawberry"),
        appearanceMode: choice(data.appearanceMode, ["system", "light", "dark", "evening"], "system"),
        nightStartHour: Math.round(bounded(data.nightStartHour, 19, 0, 23)),
        nightEndHour: Math.round(bounded(data.nightEndHour, 7, 0, 23)),
        material: choice(data.material, materialIds, "milk"),
        opacityPercent: Math.round(bounded(data.opacityPercent, 90, 82, 96)),
        decoration: choice(data.decoration, decorationIds, "none"),
        surfaceRoundness: roundness,
        surfaceRadius: roundness,
        glossStrength: Math.round(bounded(data.glossStrength, 60, 0, 100)),
        textureStrength: Math.round(bounded(data.textureStrength, 45, 0, 100)),
        decorationStrength: Math.round(bounded(data.decorationStrength, 40, 0, 100)),
        shadowStrength: Math.round(bounded(data.shadowStrength, 55, 0, 100)),
        colorMode: mode,
        accentMode: mode === "palette" ? "palette" : "custom",
        customColorsEnabled: mode === "custom",
        customAccent: colour(data.customAccent, mode === "accent" ? "#934358" : "#A34F70"),
        pressColorMode: choice(data.pressColorMode, ["auto", "custom"], "auto"),
        customPressColor: colour(data.customPressColor, ""),
        highContrast: flag(data.highContrast, false),
        reduceTransparency: flag(data.reduceTransparency, false),
        customTint: colour(data.customTint, "#F5CEDB"),
        effectLayers: Array.isArray(data.effectLayers) ? unique(data.effectLayers, effectIds, 2) : [],
        effectStrength: Math.round(bounded(data.effectStrength, 55, 0, 100)),
        graphicsQuality: choice(data.graphicsQuality, ["simple", "balanced", "detail"], "balanced"),
        graphicsOnBattery: flag(data.graphicsOnBattery, false),
        surfaceMaterials: surfaceOverrides(data.surfaceMaterials),
        surfaceOptics: normalizeSurfaceOptics(data.surfaceOptics),
        surfaceRadii: normalizeSurfaceRadii(data.surfaceRadii),
        favoriteThemes: favoriteIds(data.favoriteThemes),
        favoriteFolders: Folders.normalizeFolders(data.favoriteFolders),
        styleApps: flag(data.styleApps, false),
        appIconMode: choice(data.appIconMode, ["custom","original","system","pack"], "custom"),
        appIconTheme: typeof data.appIconTheme === "string" && /^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$/.test(data.appIconTheme)
            && data.appIconTheme === data.appIconTheme.trim() && data.appIconTheme !== "hicolor" ? data.appIconTheme : "",
        appIconOverlay: flag(data.appIconOverlay, false),
        dockAutoHide: flag(data.dockAutoHide, true),
        touchGesturesEnabled: flag(data.touchGesturesEnabled, true),
        // On-screen keyboard for apps. A device choice, never part of a profile.
        touchKeyboardMode: keyboardMode,
        touchKeyboardAutoShow: flag(data.touchKeyboardAutoShow, true),
        // The switch from before there was a mode, for an older shell.
        touchKeyboardEnabled: keyboardMode === "on",
        reachHand: choice(data.reachHand, ["off", "left", "right"], "off"),
        shellNotifications: flag(data.shellNotifications, false),
        doNotDisturb: flag(data.doNotDisturb, false),
        notificationMutedApps: notificationMutedApps(data.notificationMutedApps),
        desktopWidget: flag(data.desktopWidget, true),
        controlCenterShortcuts: Array.isArray(data.controlCenterShortcuts) ? unique(data.controlCenterShortcuts, shortcutIds) : defaultShortcuts.slice(),
        controlCenterHidden: Array.isArray(data.controlCenterHidden) ? unique(data.controlCenterHidden, shortcutIds).filter(function (id) {
            return id !== "appearance" && id !== "tips";
        }) : [],
        widgetOrder: order,
        widgetEnabled: enabled,
        widgetPosition: choice(data.widgetPosition, ["top-left", "top-right", "bottom-left", "bottom-right"], "top-left"),
        widgetSize: choice(data.widgetSize, ["compact", "comfortable"], "comfortable"),
        widgetWidth: choice(data.widgetWidth, ["narrow", "standard", "wide"], "standard"),
        widgetSpacing: choice(data.widgetSpacing, ["tight", "normal", "airy"], "normal"),
        widgetColumnLimit: choice(data.widgetColumnLimit, [0, 1, 2, 3], 0),
        widgetFlow: choice(data.widgetFlow, ["reading", "edge"], "reading"),
        widgetClockFormat: choice(data.widgetClockFormat, ["24h", "12h"], "24h"),
        widgetShowMascot: flag(data.widgetShowMascot, true),
        calendarWeekStart: choice(data.calendarWeekStart, ["system", "monday", "sunday"], "system"),
        tasksShowCompleted: flag(data.tasksShowCompleted, true),
        tasks: normalizeTasks(data.tasks),
        ddayTitle: boundedText(data.ddayTitle, "목표일", 40),
        ddayDate: calendarDate(data.ddayDate),
        habitTitle: boundedText(data.habitTitle, "물 마시기", 40),
        habitCount: Math.round(bounded(data.habitCount, 0, 0, 99)),
        habitGoal: Math.round(bounded(data.habitGoal, 8, 1, 99)),
        mediaArtworkMode: choice(data.mediaArtworkMode, ["off", "local", "all"], "local"),
        mediaSeekStep: Math.round(bounded(data.mediaSeekStep, 10, 5, 60)),
        // Location and the permission to use the weather service are personal
        // preferences, deliberately excluded from exported appearance profiles.
        weatherEnabled: locationValid && flag(data.weatherEnabled, false),
        weatherLocationName: locationValid ? data.weatherLocationName.trim() : "",
        weatherLatitude: locationValid ? data.weatherLatitude : 0,
        weatherLongitude: locationValid ? data.weatherLongitude : 0,
        weatherUnits: choice(data.weatherUnits, ["celsius", "fahrenheit"], "celsius"),
        weatherSceneMode: choice(data.weatherSceneMode, ["live", "clear", "cloudy", "rain", "snow", "storm", "fog"], "live"),
        weatherAnimations: flag(data.weatherAnimations, true),
        weatherIntensity: Math.round(bounded(data.weatherIntensity, 60, 0, 100)),
        wallpaperMode: choice(data.wallpaperMode, wallpaperModes, "theme"),
        wallpaperScene: choice(data.wallpaperScene, ["hills", "ribbon", "solid"], "hills"),
        wallpaperMascot: choice(data.wallpaperMascot, ["left", "right", "hidden"], "right"),
        wallpaperDrift: flag(data.wallpaperDrift, true),
        wallpaperMediaPath: wallpaperPath(data.wallpaperMediaPath),
        // Night light (standalone session only). A device preference, like the
        // weather location it may follow; never part of an appearance profile.
        nightLightEnabled: flag(data.nightLightEnabled, false),
        nightLightSchedule: choice(data.nightLightSchedule, nightLightSchedules, "off"),
        nightLightTemperature: Math.round(bounded(data.nightLightTemperature, 4000, 2500, 6500)),
        nightLightStartMinute: Math.round(bounded(data.nightLightStartMinute, 21 * 60, 0, 1439)),
        nightLightEndMinute: Math.round(bounded(data.nightLightEndMinute, 7 * 60, 0, 1439)),
        // Security choice for this device; swaylock unless the user opts in.
        lockProvider: choice(data.lockProvider, lockProviders, "swaylock"),
        focusMinutes: Math.round(bounded(data.focusMinutes, 25, 5, 120)),
        breakMinutes: Math.round(bounded(data.breakMinutes, 5, 1, 30)),
        // Local auditory preference, never imported or exported by look profiles.
        timerCompletionSound: flag(data.timerCompletionSound, false),
        autoPowerMode: flag(data.autoPowerMode, false),
        // Rotation lock for this device's screen; never part of a profile.
        rotationLock: flag(data.rotationLock, false),
        // A security policy is private, not part of exported appearance presets.
        autoLockMinutes: choice(data.autoLockMinutes, [0, 5, 10, 15, 30], 0),
        // Idle dim and screen off per power source (standalone/IdleScreenLogic.js).
        // A device preference like auto-lock: never in a profile or preset.
        idleDimAcMinutes: choice(data.idleDimAcMinutes, idleMinutes, 5),
        idleOffAcMinutes: choice(data.idleOffAcMinutes, idleMinutes, 10),
        idleDimBatteryMinutes: choice(data.idleDimBatteryMinutes, idleMinutes, 2),
        idleOffBatteryMinutes: choice(data.idleOffBatteryMinutes, idleMinutes, 5),
        islandEnabled: flag(data.islandEnabled, true),
        islandShowMedia: flag(data.islandShowMedia, true),
        islandShowTimer: flag(data.islandShowTimer, true),
        islandShowVolume: flag(data.islandShowVolume, true),
        islandShowNotices: flag(data.islandShowNotices, true),
        islandAutoCollapseSeconds: Math.round(bounded(data.islandAutoCollapseSeconds, 6, 0, 30)),
        islandWidth: Math.round(bounded(data.islandWidth, 360, 280, 480)),
        islandSize: choice(data.islandSize, ["compact", "standard", "large"], "standard"),
        islandTopMargin: choice(data.islandTopMargin, ["tight", "standard", "relaxed"], "standard"),
        memo: memoText(data.memo),
        tipsSeen: flag(data.tipsSeen, false),
        // The first-start hint is shown once; private like tipsSeen, never in a profile.
        startHintShown: flag(data.startHintShown, false),
        timerSession: timerSession(data.timerSession),
        pinnedApps: appIds(data.pinnedApps, ["org.kde.dolphin", "firefox", "org.kde.konsole", "org.kde.kate", "systemsettings"], 8),
        // Private local preference, deliberately excluded from profileKeys.
        recentAppsRecording: flag(data.recentAppsRecording, true),
        recentApps: data.recentAppsRecording === false ? [] : appIds(data.recentApps, [], 7),
        fontChoice: font,
        textScale: bounded(data.textScale, 1, 0.9, 1.3),
        useSystemFont: font === "system",
        animationsEnabled: flag(data.animationsEnabled, scale > 0),
        reducedMotion: flag(data.reducedMotion, false),
        pressResponse: choice(data.pressResponse, ["classic", "squish", "lift", "tilt"], "classic"),
        motionStrength: bounded(data.motionStrength, 1, 0, 2),
        speed: bounded(data.speed, scale > 0 ? Math.min(2, 1 / scale) : 1, 0.5, 2),
        motionDistance: Math.round(bounded(data.motionDistance, design.travel, 0, 48)),
        motionSchema: motion.motionSchema,
        motionBase: motion.motionBase,
        motionDessert: motion.motionDessert,
        motionOverrides: motion.motionOverrides,
        motionRecipes: motion.motionRecipes,
        edgeRadius: Math.round(bounded(data.edgeRadius, design.displayRadius, 0, 48)),
        roundedEdges: flag(data.roundedEdges, true),
        fades: flag(data.fades, true)
    };
    result.customProfiles = normalizeProfiles(data.customProfiles, design);
    return result;
}
function profile(values) {
    var result = {};
    profileKeys.forEach(function (key) {
        if (own(values, key)) result[key] = clone(values[key]);
    });
    return result;
}
// The look of a profile without the user's accessibility/behaviour choices.
function lookOnly(values) {
    var result = {};
    Object.keys(isObject(values) ? values : {}).forEach(function (key) {
        if (behaviourKeys.indexOf(key) < 0) result[key] = clone(values[key]);
    });
    return result;
}
// Public, disjoint ingredients. Scoped transfer never includes accessibility,
// performance, security or private settings.
var profileScopes = [
    {id:"all", name:"전체", note:"전체 꾸밈"},
    {id:"appearance", name:"외형", note:"색상·재질·형태·마감·배경과 화면 모드"},
    {id:"motion", name:"움직임", note:"움직임 스타일·속도·강도·직접 만든 곡선"},
    {id:"layout", name:"배치", note:"위젯·아일랜드·빠른 설정 배치"},
    {id:"font", name:"글꼴", note:"글꼴만, 글자 크기는 유지"},
    {id:"icons", name:"아이콘", note:"앱 아이콘 방식과 설치된 팩 이름"},
    {id:"activity", name:"생활 도구", note:"타이머·달력·날씨·미디어 표시 설정"}
];
var profileScopeKeys = {
    appearance: ["flavour","appearanceMode","nightStartHour","nightEndHour","material","opacityPercent",
        "colorMode","accentMode","surfaceRadius","decoration","surfaceRoundness","glossStrength","textureStrength",
        "decorationStrength","shadowStrength","customColorsEnabled","customAccent","customTint","pressColorMode",
        "customPressColor","effectLayers","effectStrength","surfaceMaterials","surfaceOptics","surfaceRadii","styleApps","roundedEdges","edgeRadius",
        "wallpaperMode","wallpaperScene","wallpaperMascot","wallpaperDrift"],
    motion: ["pressResponse","motionStrength","speed","motionDistance","motionSchema","motionBase","motionDessert","motionOverrides"],
    layout: ["desktopWidget","widgetOrder","widgetEnabled","widgetPosition","widgetSize","widgetClockFormat","widgetShowMascot",
        "widgetWidth","widgetSpacing","widgetColumnLimit","widgetFlow",
        "islandEnabled","islandShowMedia","islandShowTimer","islandShowVolume","islandShowNotices","islandAutoCollapseSeconds",
        "islandWidth","islandSize","islandTopMargin","controlCenterShortcuts","controlCenterHidden"],
    font: ["fontChoice"],
    icons: ["appIconMode","appIconTheme","appIconOverlay"],
    activity: ["calendarWeekStart","tasksShowCompleted","mediaArtworkMode","mediaSeekStep","weatherSceneMode",
        "weatherAnimations","weatherIntensity","focusMinutes","breakMinutes"]
};
function scopedProfile(values, scope, includeBehaviour) {
    if (!isObject(values)) return null;
    if (scope === undefined || scope === "all") return includeBehaviour === true ? profile(values) : lookOnly(profile(values));
    if (typeof scope !== "string" || !own(profileScopeKeys, scope)) return null;
    var result = {};
    profileScopeKeys[scope].forEach(function (key) {
        if (own(values,key)) result[key] = clone(values[key]);
    });
    return result;
}
// Alias pairs and widget order/membership must be restored atomically.
var profileAtomicKeys = [
    ["flavour","colorMode","accentMode","customColorsEnabled","customAccent","customTint"],
    ["pressColorMode","customPressColor"], ["surfaceRoundness","surfaceRadius"], ["widgetOrder","widgetEnabled"],
    ["appIconMode","appIconTheme","appIconOverlay"]
];
function profileGroups() {
    var grouped = profileAtomicKeys.reduce(function (all, group) { return all.concat(group); }, []);
    return profileAtomicKeys.concat(profileKeys.filter(function (key) {
        return grouped.indexOf(key) < 0;
    }).map(function (key) { return [key]; }));
}
function profileDelta(before, after) {
    var result = {before:{}, after:{}};
    if (!isObject(before) || !isObject(after)) return result;
    profileGroups().forEach(function (group) {
        if (!group.every(function (key) { return own(before,key) && own(after,key); })
                || group.every(function (key) { return sameValue(before[key],after[key]); })) return;
        group.forEach(function (key) {
            result.before[key] = clone(before[key]);
            result.after[key] = clone(after[key]);
        });
    });
    return result;
}
// Undo only touched groups that still equal the values this action applied.
function profileUndoPatch(before, applied, current) {
    var result = {};
    if (!isObject(before) || !isObject(applied) || !isObject(current)) return result;
    profileGroups().forEach(function (group) {
        if (group[0] === "surfaceOptics") {
            if (![before,applied,current].every(x => own(x,"surfaceOptics") && isObject(x.surfaceOptics))) return;
            const old = normalizeSurfaceOptics(before.surfaceOptics);
            const written = normalizeSurfaceOptics(applied.surfaceOptics);
            const next = normalizeSurfaceOptics(current.surfaceOptics);
            let changed = false;
            surfaceRoles.forEach(role => ["glossStrength","textureStrength"].forEach(key => {
                if (old[role][key] !== written[role][key] && next[role][key] === written[role][key]) {
                    next[role][key] = old[role][key];
                    changed = true;
                }
            }));
            if (changed) result.surfaceOptics = next;
            return;
        }
        if (group[0] === "surfaceMaterials" || group[0] === "surfaceRadii") {
            // Each role is independently reversible, including shape.
            const key = group[0], old = before[key], written = applied[key], latest = current[key];
            if (!isObject(old) || !isObject(written) || !isObject(latest)) return;
            var next = clone(latest), changed = false;
            surfaceRoles.forEach(function (role) {
                if (own(old,role) && own(written,role) && own(latest,role)
                    && !sameValue(old[role],written[role]) && sameValue(latest[role],written[role])) {
                    next[role] = clone(old[role]);
                    changed = true;
                }
            });
            if (changed) result[key] = next;
            return;
        }
        if (!group.every(function (key) {
            return own(before,key) && own(applied,key) && own(current,key) && sameValue(current[key],applied[key]);
        }) || group.every(function (key) { return sameValue(before[key],applied[key]); })) return;
        group.forEach(function (key) { result[key] = clone(before[key]); });
    });
    return result;
}
function normalizeProfiles(values, design) {
    if (!Array.isArray(values)) return [];
    var names = [];
    var result = [];
    values.forEach(function (entry) {
        if (result.length >= 8 || !isObject(entry) || typeof entry.name !== "string" || !isObject(entry.settings)) return;
        var name = entry.name.trim().slice(0, 32);
        if (!name || names.indexOf(name.toLocaleLowerCase()) >= 0) return;
        // profile() removes nested profiles before normalization, so imports cannot recurse.
        result.push({name: name, settings: profile(normalize(profile(entry.settings), design))});
        names.push(name.toLocaleLowerCase());
    });
    return result;
}
// look: leave out behaviourKeys, as the undo of a preset or reset does.
function exportProfile(values, look, scope) {
    var settings = scopedProfile(values, scope, look !== true);
    if (!settings || Object.keys(settings).length === 0) return "";
    return JSON.stringify({format: "marshmallow-customization", version: profileVersion, settings: settings}, null, 2) + "\n";
}
function importProfile(text, design) {
    if (typeof text !== "string" || text.length > 65536) throw new Error("설정은 64KB 이하의 JSON으로 가져와 주세요.");
    var data;
    try { data = JSON.parse(text); } catch (_) { throw new Error("JSON 형식을 확인해 주세요. 설정은 바뀌지 않았습니다."); }
    if (!isObject(data) || data.format !== "marshmallow-customization" || data.version !== profileVersion || !isObject(data.settings)
        || Object.keys(data).some(function (key) { return ["format", "version", "settings"].indexOf(key) < 0; }))
        throw new Error("마시멜로에서 내보낸 버전 1 설정을 붙여 넣어 주세요.");
    var keys = Object.keys(data.settings);
    if (keys.length === 0) throw new Error("가져올 설정이 비어 있습니다.");
    var clean = profile(normalize(data.settings, design));
    keys.forEach(function (key) {
        if (profileKeys.indexOf(key) < 0) throw new Error("지원하지 않는 설정이 있습니다: " + key);
        var supplied = data.settings[key];
        if ((key === "customAccent" || key === "customTint" || key === "customPressColor") && typeof supplied === "string") supplied = supplied.toUpperCase();
        // Older exports contain every widget known to that release, in any order.
        var legacyOrder = key === "widgetOrder" && isLegacyWidgetOrder(supplied);
        // PR4's schema-4 full-colour profiles exported accentMode="palette"
        // alongside customColorsEnabled=true. That pair predates colorMode;
        // accept only its valid string spellings, then return canonical aliases.
        var legacyFullColor = key === "accentMode" && !own(data.settings, "colorMode")
            && data.settings.customColorsEnabled === true
            && (supplied === "palette" || supplied === "custom");
        if (!legacyOrder && !legacyFullColor && !sameValue(supplied, clean[key]))
            throw new Error("설정값이나 범위를 확인해 주세요: " + key);
    });
    // A partial profile updates only supplied fields, preserving every other choice.
    var imported = {};
    keys.forEach(function (key) { imported[key] = clone(clean[key]); });
    return normalizePatch(imported);
}
function preset(id) {
    var presets = {
        soft: {flavour: "Strawberry", accentMode: "palette", appearanceMode: "system", material: "milk", fontChoice: "rounded",
               speed: 1, motionStrength: 1, motionDistance: 12,
               desktopWidget: true, widgetEnabled: ["clock", "timer"], widgetSize: "comfortable", islandEnabled: true},
        focus: {flavour: "Mint", accentMode: "palette", appearanceMode: "system", material: "milk", desktopWidget: true, widgetEnabled: ["timer", "memo"],
                widgetOrder: ["timer", "memo", "clock", "media", "calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"], islandEnabled: true, islandShowTimer: true},
        evening: {flavour: "Lavender", accentMode: "palette", appearanceMode: "evening", material: "milk", nightStartHour: 19, nightEndHour: 7,
                  fontChoice: "rounded", desktopWidget: true,
                  widgetEnabled: ["clock", "media"], islandEnabled: true, islandShowMedia: true},
        minimal: {flavour: "Cream", accentMode: "palette", appearanceMode: "system", material: "milk",
                  desktopWidget: true, widgetEnabled: ["clock"], widgetSize: "compact",
                  widgetShowMascot: false, islandEnabled: true, islandWidth: 300, islandAutoCollapseSeconds: 3},
        planner: {flavour: "Mint", accentMode: "palette", appearanceMode: "system", material: "milk", desktopWidget: true,
                  widgetEnabled: ["calendar", "tasks", "clock"], widgetOrder: ["calendar", "tasks", "clock", "timer", "memo", "media", "weather", "system", "shortcuts", "dday", "habit"],
                  widgetSize: "comfortable", calendarWeekStart: "monday", tasksShowCompleted: false, islandEnabled: true},
        listening: {flavour: "Lavender", accentMode: "palette", appearanceMode: "system", material: "milk", desktopWidget: true,
                    widgetEnabled: ["media", "clock"], widgetOrder: ["media", "clock", "timer", "memo", "calendar", "tasks", "weather", "system", "shortcuts", "dday", "habit"],
                    widgetSize: "comfortable", islandEnabled: true, islandShowMedia: true, islandWidth: 420,
                    islandAutoCollapseSeconds: 0, mediaArtworkMode: "local", mediaSeekStep: 10}
    };
    return own(presets, id) ? normalizePatch(lookOnly(presets[id])) : null;
}

// settings-rescue: run as `python3 -B -c rescueHelper <command> <settings path> <schema>`.
// Config.qml never writes over a settings file it could not read; these are
// the few file operations a FileView cannot do safely (atomic, private, and
// never deleting anything but broken copies beyond the newest five).
// Kept here as text so the shell ships no extra file; tests run it directly.
var rescueHelper = [
    "\"\"\"Keep the shell's settings file recoverable.",
    "",
    "Config.qml never writes over a settings file it could not read. This helper",
    "does the few file operations a QML FileView cannot do safely:",
    "",
    "  status     PATH  report whether a usable last-known-good backup exists",
    "  backup     PATH  copy a valid PATH to PATH.last-good (atomic, mode 0600)",
    "  seed       PATH  like backup, but only while no usable PATH.last-good exists",
    "  quarantine PATH  move PATH aside to PATH.broken-<stamp> (mode 0600); an",
    "                   existing PATH.last-good is moved to PATH.broken-<stamp>.last-good",
    "  restore    PATH  move PATH aside, then put a copy of PATH.last-good in its place",
    "",
    "Every command prints one JSON object: {\"ok\": bool, ...}. Nothing is ever",
    "deleted except the oldest broken copies beyond the newest KEEP_BROKEN.",
    "\"\"\"",
    "import errno",
    "import json",
    "import os",
    "import re",
    "import stat",
    "import sys",
    "import tempfile",
    "import time",
    "",
    "KEEP_BROKEN = 5",
    "LIMIT = 4 * 1024 * 1024",
    "",
    "",
    "def reply(ok, **values):",
    "    print(json.dumps(dict(values, ok=ok), ensure_ascii=False))",
    "    return 0 if ok else 1",
    "",
    "",
    "def reject_constant(value):",
    "    # Python accepts NaN and Infinity by default; QML JSON.parse does not.",
    "    raise ValueError(\"invalid JSON constant: \" + value)",
    "",
    "",
    "def read_usable(path, newest):",
    "    \"\"\"The bytes of PATH if it is a JSON object this shell version can read, else None.\"\"\"",
    "    try:",
    "        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)",
    "        with os.fdopen(fd, \"rb\") as source:",
    "            info = os.fstat(source.fileno())",
    "            if not stat.S_ISREG(info.st_mode) or info.st_size > LIMIT:",
    "                return None",
    "            raw = source.read(LIMIT + 1)",
    "    except FileNotFoundError:",
    "        return None",
    "    except OSError as error:",
    "        if error.errno == errno.ELOOP:",
    "            return None  # A symlink is not a usable settings file.",
    "        raise  # Do not let seed overwrite an unreadable backup.",
    "    if not raw.strip() or len(raw) > LIMIT:",
    "        return None",
    "    try:",
    "        data = json.loads(raw.decode(\"utf-8\"), parse_constant=reject_constant)",
    "    except (UnicodeDecodeError, ValueError, RecursionError):",
    "        return None",
    "    if not isinstance(data, dict):",
    "        return None",
    "    version = data.get(\"schemaVersion\", 0)",
    "    if not isinstance(version, int) or isinstance(version, bool) or not 0 <= version <= newest:",
    "        return None",
    "    return raw",
    "",
    "",
    "def prepare_private(target, raw):",
    "    \"\"\"Write RAW to a private temporary file next to TARGET; returns its path.\"\"\"",
    "    folder = os.path.dirname(target) or \".\"",
    "    handle, temporary = tempfile.mkstemp(prefix=\".marshmallow-rescue-\", dir=folder)",
    "    try:",
    "        with os.fdopen(handle, \"wb\") as output:",
    "            os.fchmod(output.fileno(), 0o600)",
    "            output.write(raw)",
    "            output.flush()",
    "            os.fsync(output.fileno())",
    "    except BaseException:",
    "        discard(temporary)",
    "        raise",
    "    return temporary",
    "",
    "",
    "def discard(path):",
    "    try:",
    "        os.unlink(path)",
    "    except OSError:",
    "        pass",
    "",
    "",
    "def sync_parent(path):",
    "    fd = os.open(os.path.dirname(path) or \".\", os.O_RDONLY | os.O_DIRECTORY)",
    "    try:",
    "        os.fsync(fd)",
    "    finally:",
    "        os.close(fd)",
    "",
    "",
    "def write_private(target, raw):",
    "    temporary = prepare_private(target, raw)",
    "    try:",
    "        os.replace(temporary, target)",
    "        sync_parent(target)",
    "    except BaseException:",
    "        discard(temporary)",
    "        raise",
    "",
    "",
    "def stamp_of(name, prefix):",
    "    return name[len(prefix):].split(\".\", 1)[0]",
    "",
    "",
    "def broken_groups(path):",
    "    \"\"\"Stamps of the broken copies, oldest first (names sort by time).\"\"\"",
    "    folder, name = os.path.split(path)",
    "    prefix = name + \".broken-\"",
    "    try:",
    "        pattern = re.compile(re.escape(prefix) + r\"\\d{8}-\\d{6}-\\d{6}(?:\\.last-good)?\\Z\")",
    "        entries = [entry for entry in os.listdir(folder or \".\") if pattern.fullmatch(entry)]",
    "    except OSError:",
    "        return {}",
    "    groups = {}",
    "    for entry in entries:",
    "        groups.setdefault(stamp_of(entry, prefix), []).append(os.path.join(folder, entry))",
    "    return groups",
    "",
    "",
    "def new_target(path):",
    "    # Stamps sort by time (microseconds included), so pruning keeps the newest.",
    "    now = time.time_ns() // 1000",
    "    while True:",
    "        stamp = time.strftime(\"%Y%m%d-%H%M%S\", time.localtime(now // 1000000)) + \"-%06d\" % (now % 1000000)",
    "        target = f\"{path}.broken-{stamp}\"",
    "        if not exists(target) and not exists(target + \".last-good\"):",
    "            return stamp, target",
    "        now += 1",
    "",
    "",
    "def prune(path, keep):",
    "    groups = broken_groups(path)",
    "    # Keep this operation even if the wall clock moved backwards.",
    "    excess = max(0, len(groups) - KEEP_BROKEN)",
    "    for stamp in sorted(key for key in groups if key != keep)[:excess]:",
    "        for old in groups[stamp]:",
    "            discard(old)",
    "",
    "",
    "def private(path):",
    "    try:",
    "        if stat.S_ISREG(os.lstat(path).st_mode):",
    "            os.chmod(path, 0o600, follow_symlinks=False)",
    "    except OSError:",
    "        pass",
    "",
    "",
    "def exists(path):",
    "    # Unlike lexists(), do not mistake a permission or I/O error for absence.",
    "    try:",
    "        os.lstat(path)",
    "        return True",
    "    except FileNotFoundError:",
    "        return False",
    "",
    "",
    "def quarantine(path):",
    "    \"\"\"Archive both files before allowing a fresh start; return their paths.\"\"\"",
    "    backup = path + \".last-good\"",
    "    has_live, has_backup = exists(path), exists(backup)",
    "    if not has_live and not has_backup:",
    "        return \"\", \"\"",
    "    stamp, target = new_target(path)",
    "    moved, kept = \"\", \"\"",
    "    if has_backup:",
    "        # Publish a durable archive without removing the discoverable backup.",
    "        # An interruption before the last step leaves the normal restore path.",
    "        kept = target + \".last-good\"",
    "        backup_info = os.lstat(backup)",
    "        os.link(backup, kept, follow_symlinks=False)",
    "        if not os.path.samestat(backup_info, os.lstat(kept)):",
    "            raise OSError(\"Backup changed during archival\")",
    "        private(kept)",
    "        sync_parent(path)",
    "    if has_live:",
    "        os.rename(path, target)",
    "        moved = target",
    "        private(moved)",
    "        sync_parent(path)",
    "    if kept:",
    "        # A concurrent atomic replacement must never be removed as if it were",
    "        # the archived inode. The caller will keep settings writes blocked.",
    "        if not os.path.samestat(backup_info, os.lstat(backup)):",
    "            raise OSError(\"Backup changed during archival\")",
    "        os.unlink(backup)",
    "        sync_parent(path)",
    "    prune(path, stamp)",
    "    return moved, kept",
    "",
    "",
    "def restore(path, newest):",
    "    raw = read_usable(path + \".last-good\", newest)",
    "    if raw is None:",
    "        return reply(False, error=\"no-backup\")",
    "    # Keep the damaged file reachable at its original name until the new",
    "    # file is atomically published. A kill between these steps leaves either",
    "    # the original or the restored file at PATH, never an empty first run.",
    "    temporary = prepare_private(path, raw)",
    "    moved = \"\"",
    "    stamp = \"\"",
    "    try:",
    "        if exists(path):",
    "            original = os.lstat(path)",
    "            if not stat.S_ISREG(original.st_mode):",
    "                raise OSError(\"Settings path is not a regular file; quarantine it first\")",
    "            stamp, target = new_target(path)",
    "            os.link(path, target, follow_symlinks=False)",
    "            moved = target",
    "            linked = os.lstat(target)",
    "            if (not os.path.samestat(original, linked)",
    "                    or (original.st_mode, original.st_size, original.st_mtime_ns)",
    "                    != (linked.st_mode, linked.st_size, linked.st_mtime_ns)):",
    "                raise OSError(\"Settings changed during archival\")",
    "            sync_parent(path)",
    "            observed = os.lstat(path)",
    "            if (not os.path.samestat(linked, observed)",
    "                    or (linked.st_mode, linked.st_size, linked.st_mtime_ns, linked.st_ctime_ns)",
    "                    != (observed.st_mode, observed.st_size, observed.st_mtime_ns, observed.st_ctime_ns)):",
    "                raise OSError(\"Settings changed during archival\")",
    "            os.replace(temporary, path)",
    "        else:",
    "            # No old file was archived: publication must not overwrite a new one.",
    "            os.link(temporary, path, follow_symlinks=False)",
    "            os.unlink(temporary)",
    "        sync_parent(path)",
    "    except BaseException:",
    "        discard(temporary)",
    "        # Keep any archived link; it is safe even if publication was interrupted.",
    "        raise",
    "    if moved:",
    "        private(moved)",
    "        prune(path, stamp)",
    "    return reply(True, path=moved)",
    "",
    "",
    "def main(argv):",
    "    if len(argv) not in (3, 4) or argv[1] not in (\"status\", \"backup\", \"seed\", \"quarantine\", \"restore\"):",
    "        return reply(False, error=\"usage\")",
    "    command, path = argv[1], os.path.abspath(argv[2])",
    "    newest = int(argv[3]) if len(argv) == 4 and argv[3].isdigit() else 5",
    "    backup = path + \".last-good\"",
    "    try:",
    "        if command == \"status\":",
    "            available = read_usable(backup, newest) is not None",
    "            saved = time.strftime(\"%Y-%m-%d %H:%M\", time.localtime(os.stat(backup).st_mtime)) if available else \"\"",
    "            return reply(True, lastGood=available, savedAt=saved, broken=len(broken_groups(path)))",
    "        if command in (\"backup\", \"seed\"):",
    "            if command == \"seed\" and read_usable(backup, newest) is not None:",
    "                return reply(True, path=backup, kept=True)",
    "            # Validated and copied from the same read: never a later, different file.",
    "            raw = read_usable(path, newest)",
    "            if raw is None:",
    "                return reply(False, error=\"invalid\")",
    "            write_private(backup, raw)",
    "            return reply(True, path=backup)",
    "        if command == \"quarantine\":",
    "            moved, kept = quarantine(path)",
    "            return reply(True, path=moved, lastGood=kept)",
    "        return restore(path, newest)",
    "    except OSError as error:",
    "        return reply(False, error=error.strerror or str(error))",
    "",
    "",
    "if __name__ == \"__main__\":",
    "    sys.exit(main(sys.argv))"
].join("\n") + "\n";
