.pragma library

// Shared by Config.qml and the headless migration/backup tests. Keep this module pure.
var schemaVersion = 4;
var profileVersion = 1;
var legacyWidgetIds = ["clock", "timer", "memo", "media"];
var plannerWidgetIds = ["clock", "timer", "memo", "media", "calendar", "tasks"];
var widgetIds = ["clock", "timer", "memo", "media", "calendar", "tasks", "weather"];
var profileKeys = [
    "flavour", "appearanceMode", "nightStartHour", "nightEndHour", "material", "opacityPercent",
    "accentMode", "customAccent", "surfaceRadius",
    "styleApps", "dockAutoHide", "fontChoice", "animationsEnabled", "reducedMotion", "motionStrength",
    "speed", "motionDistance", "roundedEdges", "edgeRadius", "fades", "desktopWidget", "widgetOrder",
    "widgetEnabled", "widgetPosition", "widgetSize", "widgetClockFormat", "widgetShowMascot",
    "calendarWeekStart", "tasksShowCompleted", "mediaArtworkMode", "mediaSeekStep",
    "weatherUnits", "weatherSceneMode", "weatherAnimations", "weatherIntensity",
    "focusMinutes", "breakMinutes", "islandEnabled", "islandShowMedia", "islandShowTimer",
    "islandShowVolume", "islandShowNotices", "islandAutoCollapseSeconds", "islandWidth"
];

function isObject(value) {
    return value !== null && typeof value === "object" && !Array.isArray(value);
}
function own(object, key) {
    return Object.prototype.hasOwnProperty.call(object, key);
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
function unique(values, allowed) {
    return values.filter(function (value, index) {
        return typeof value === "string" && allowed.indexOf(value) >= 0 && values.indexOf(value) === index;
    });
}
function appIds(values, fallback, limit) {
    return Array.isArray(values) ? values.filter(function (id, index) {
        return typeof id === "string" && /^[\w.-]{1,120}$/.test(id) && values.indexOf(id) === index;
    }).slice(0, limit) : fallback.slice();
}
function normalizeTasks(values) {
    if (!Array.isArray(values)) return [];
    var result = [], ids = [];
    for (var index = 0; index < values.length && result.length < 100; index++) {
        var item = values[index];
        if (!isObject(item) || typeof item.id !== "string" || !/^[A-Za-z0-9_-]{1,64}$/.test(item.id)
            || ids.indexOf(item.id) >= 0 || typeof item.text !== "string") continue;
        var text = item.text.trim().slice(0, 160);
        if (!text) continue;
        result.push({id: item.id, text: text, done: flag(item.done, false)});
        ids.push(item.id);
    }
    return result;
}
function isNightHour(hour, start, end) {
    if (start === end) return false;
    return start > end ? hour >= start || hour < end : hour >= start && hour < end;
}
function normalize(data, design) {
    data = isObject(data) ? data : {};
    design = design || {travel: 12, displayRadius: 16};
    // Version 0 used an inverted duration multiplier; zero disabled all movement.
    var scale = bounded(data.animationScale, 1, 0, 2);
    var font = choice(data.fontChoice, ["rounded", "suit", "system"],
                      typeof data.useSystemFont === "boolean" ? (data.useSystemFont ? "system" : "suit") : "rounded");
    var order = Array.isArray(data.widgetOrder) ? unique(data.widgetOrder, widgetIds) : widgetIds.slice();
    order = order.concat(widgetIds.filter(function (id) { return order.indexOf(id) < 0; }));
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
        material: choice(data.material, ["milk", "wallpaper", "translucent"], "milk"),
        opacityPercent: Math.round(bounded(data.opacityPercent, 90, 82, 96)),
        accentMode: choice(data.accentMode, ["palette", "custom"], "palette"),
        customAccent: typeof data.customAccent === "string" && /^#[0-9a-f]{6}$/i.test(data.customAccent)
            ? data.customAccent.toLowerCase() : "#934358",
        surfaceRadius: Math.round(bounded(data.surfaceRadius, 16, 8, 28)),
        styleApps: flag(data.styleApps, false),
        dockAutoHide: flag(data.dockAutoHide, true),
        shellNotifications: flag(data.shellNotifications, false),
        doNotDisturb: flag(data.doNotDisturb, false),
        desktopWidget: flag(data.desktopWidget, true),
        widgetOrder: order,
        widgetEnabled: Array.isArray(data.widgetEnabled) ? unique(data.widgetEnabled, widgetIds) : ["clock", "timer"],
        widgetPosition: choice(data.widgetPosition, ["top-left", "top-right", "bottom-left", "bottom-right"], "top-left"),
        widgetSize: choice(data.widgetSize, ["compact", "comfortable"], "comfortable"),
        widgetClockFormat: choice(data.widgetClockFormat, ["24h", "12h"], "24h"),
        widgetShowMascot: flag(data.widgetShowMascot, true),
        calendarWeekStart: choice(data.calendarWeekStart, ["system", "monday", "sunday"], "system"),
        tasksShowCompleted: flag(data.tasksShowCompleted, true),
        tasks: normalizeTasks(data.tasks),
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
        focusMinutes: Math.round(bounded(data.focusMinutes, 25, 5, 120)),
        breakMinutes: Math.round(bounded(data.breakMinutes, 5, 1, 30)),
        islandEnabled: flag(data.islandEnabled, true),
        islandShowMedia: flag(data.islandShowMedia, true),
        islandShowTimer: flag(data.islandShowTimer, true),
        islandShowVolume: flag(data.islandShowVolume, true),
        islandShowNotices: flag(data.islandShowNotices, true),
        islandAutoCollapseSeconds: Math.round(bounded(data.islandAutoCollapseSeconds, 6, 0, 30)),
        islandWidth: Math.round(bounded(data.islandWidth, 360, 280, 480)),
        memo: typeof data.memo === "string" ? data.memo.slice(0, 2000) : "",
        tipsSeen: flag(data.tipsSeen, false),
        pinnedApps: appIds(data.pinnedApps, ["org.kde.dolphin", "firefox", "org.kde.konsole", "org.kde.kate", "systemsettings"], 8),
        recentApps: appIds(data.recentApps, [], 7),
        fontChoice: font,
        useSystemFont: font === "system",
        animationsEnabled: flag(data.animationsEnabled, scale > 0),
        reducedMotion: flag(data.reducedMotion, false),
        motionStrength: bounded(data.motionStrength, 1, 0, 2),
        speed: bounded(data.speed, scale > 0 ? Math.min(2, 1 / scale) : 1, 0.5, 2),
        motionDistance: Math.round(bounded(data.motionDistance, design.travel, 0, 24)),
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
        if (own(values, key)) result[key] = Array.isArray(values[key]) ? values[key].slice() : values[key];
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
function exportProfile(values) {
    return JSON.stringify({format: "marshmallow-customization", version: profileVersion, settings: profile(values)}, null, 2) + "\n";
}
function importProfile(text, design) {
    if (typeof text !== "string" || text.length > 65536) throw new Error("설정은 64KB 이하의 JSON으로 가져와 주세요.");
    var data;
    try { data = JSON.parse(text); } catch (_) { throw new Error("JSON 형식을 확인해 주세요. 설정은 바뀌지 않았습니다."); }
    if (!isObject(data) || data.format !== "marshmallow-customization" || data.version !== profileVersion || !isObject(data.settings))
        throw new Error("마시멜로에서 내보낸 버전 1 설정을 붙여 넣어 주세요.");
    var keys = Object.keys(data.settings);
    if (keys.length === 0) throw new Error("가져올 설정이 비어 있습니다.");
    var clean = profile(normalize(data.settings, design));
    var imported = {};
    keys.forEach(function (key) {
        if (profileKeys.indexOf(key) < 0) throw new Error("지원하지 않는 설정이 있습니다: " + key);
        var supplied = data.settings[key];
        // Version 1 exports from the four/six-widget shells remain valid. Append new
        // widgets after the old complete order; arbitrary partial orders still fail.
        var legacyOrder = key === "widgetOrder" && Array.isArray(supplied)
            && ((supplied.length === legacyWidgetIds.length
                 && unique(supplied, legacyWidgetIds).length === legacyWidgetIds.length)
                || (supplied.length === plannerWidgetIds.length
                    && unique(supplied, plannerWidgetIds).length === plannerWidgetIds.length));
        if (key === "customAccent" && typeof supplied === "string") supplied = supplied.toLowerCase();
        if (!legacyOrder && JSON.stringify(supplied) !== JSON.stringify(clean[key]))
            throw new Error("설정값이나 범위를 확인해 주세요: " + key);
        imported[key] = clean[key];
    });
    // A partial profile updates only supplied fields, preserving every other choice.
    return imported;
}
function preset(id) {
    var presets = {
        soft: {flavour: "Strawberry", accentMode: "palette", appearanceMode: "system", material: "milk", fontChoice: "rounded",
               animationsEnabled: true, reducedMotion: false, speed: 1, motionStrength: 1, motionDistance: 12,
               desktopWidget: true, widgetEnabled: ["clock", "timer"], widgetSize: "comfortable", islandEnabled: true},
        focus: {flavour: "Mint", accentMode: "palette", appearanceMode: "system", material: "milk", dockAutoHide: true,
                animationsEnabled: true, reducedMotion: true, desktopWidget: true, widgetEnabled: ["timer", "memo"],
                widgetOrder: ["timer", "memo", "clock", "media", "calendar", "tasks", "weather"], islandEnabled: true, islandShowTimer: true},
        evening: {flavour: "Lavender", accentMode: "palette", appearanceMode: "evening", material: "milk", nightStartHour: 19, nightEndHour: 7,
                  fontChoice: "rounded", animationsEnabled: true, reducedMotion: true, desktopWidget: true,
                  widgetEnabled: ["clock", "media"], islandEnabled: true, islandShowMedia: true},
        minimal: {flavour: "Cream", accentMode: "palette", appearanceMode: "system", material: "milk", dockAutoHide: true,
                  reducedMotion: true, desktopWidget: true, widgetEnabled: ["clock"], widgetSize: "compact",
                  widgetShowMascot: false, islandEnabled: true, islandWidth: 300, islandAutoCollapseSeconds: 3},
        planner: {flavour: "Mint", accentMode: "palette", appearanceMode: "system", material: "milk", desktopWidget: true,
                  widgetEnabled: ["calendar", "tasks", "clock"], widgetOrder: ["calendar", "tasks", "clock", "timer", "memo", "media", "weather"],
                  widgetSize: "comfortable", calendarWeekStart: "monday", tasksShowCompleted: false, islandEnabled: true},
        listening: {flavour: "Lavender", accentMode: "palette", appearanceMode: "system", material: "milk", desktopWidget: true,
                    widgetEnabled: ["media", "clock"], widgetOrder: ["media", "clock", "timer", "memo", "calendar", "tasks", "weather"],
                    widgetSize: "comfortable", islandEnabled: true, islandShowMedia: true, islandWidth: 420,
                    islandAutoCollapseSeconds: 0, mediaArtworkMode: "local", mediaSeekStep: 10}
    };
    return own(presets, id) ? presets[id] : null;
}
