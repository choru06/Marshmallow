// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Requests capture their app and draft. Failed writes never replace committed
// data, and a stale response cannot be mistaken for a newer user's selection.
QtObject {
    id: state
    required property var theme
    property bool nativeEnabled: true
    property bool preloadApps: true
    property bool listRequested: false
    property var transport: nativeTransport.item
    property var apps: []
    property string selectedId: ""
    property var detail: null
    readonly property var selectedApp: detail && detail.id === selectedId ? detail : apps.find(app => app.id === selectedId) || null
    property var previews: []
    property string previewSignature: ""
    property string iconStyle: ""
    property var profileDraft: defaultProfile()
    property var savedProfile: null
    property bool iconOverride: false
    property var drafts: ({})
    property var inFlight: null
    property int nextToken: 0
    readonly property var requestGate: ({launching:false,selecting:false,completing:false})
    property string message: ""
    property bool isError: false
    property string lastOperation: ""
    readonly property bool busy: inFlight !== null
    readonly property bool hasIconOverride: iconOverride
    readonly property bool hasProfile: savedProfile !== null
    readonly property var profileEngines: (detail && Array.isArray(detail.allowedEngines) ? detail.allowedEngines : []).map(engine => [engine, engine === "qt" ? "Qt Widgets" : engine === "gtk3" ? "GTK 3" : "기본 실행"])
    readonly property bool profileSupported: profileEngines.length > 0
    readonly property bool profileColorsValid: validProfileColors(profileDraft)
    readonly property bool profileValid: profileColorsValid && profileSupported && profileEngines.some(engine => engine[0] === profileDraft.engine)
    readonly property bool previewsStale: previews.length > 0 && previewSignature !== iconSignature(profileDraft, theme.isDark)
    readonly property bool canApplyIcon: profileColorsValid && !previewsStale
        && previews.some(item => item.style === iconStyle && item.available === true && item.token)
    readonly property string profileHint: detail ? detail.reason || "" : "앱 지원 정보를 읽고 있습니다."
    readonly property bool profileDirty: profileValid && (profileDraft.engine === "original" ? hasProfile : JSON.stringify(profilePayload()) !== JSON.stringify(savedProfile))
    readonly property string busyMessage: !inFlight ? "" : ({
        list: "설치한 앱을 읽고 있습니다…", detail: "앱 지원 정보를 확인하고 있습니다…",
        "preview-icons": "세 가지 아이콘을 만들고 있습니다…", "apply-icon": "선택한 아이콘을 적용하고 있습니다…",
        "reset-icon": "원래 아이콘으로 돌리고 있습니다…", "save-profile": "앱 설정을 저장하고 있습니다…",
        launch: "선택한 외형으로 앱을 열고 있습니다…", "reset-profile": "기본 실행 설정으로 돌리고 있습니다…"
    })[inFlight.op] || "처리하고 있습니다…"
    signal configurationChanged()

    property QtObject nativeLoader: Loader {
        id: nativeTransport
        active: state.nativeEnabled
        source: Qt.resolvedUrl("AppLabTransport.qml")
        onLoaded: if (state.preloadApps) Qt.callLater(state.ensureInitialList)
    }
    property QtObject responseConnection: Connections {
        target: state.transport
        function onCompleted(token, result) { state.complete(token, result); }
    }

    function defaultProfile() {
        return {engine: detail && detail.recommendedEngine || "original", flavour: theme.flavour, appearance: "follow",
            accent: theme.customColorsEnabled === true || theme.accentMode === "custom" ? theme.customAccent : "", radius: theme.radius};
    }
    function normalizedProfile(profile) {
        const base = defaultProfile();
        if (!profile || typeof profile !== "object" || Array.isArray(profile)) return base;
        return {engine: profile.engine || base.engine, flavour: profile.flavour || base.flavour,
            appearance: profile.appearance || base.appearance, accent: typeof profile.accent === "string" ? profile.accent.trim().toLowerCase() : "",
            radius: Number.isInteger(profile.radius) ? profile.radius : base.radius};
    }
    function profilePayload() {
        const profile = normalizedProfile(profileDraft);
        profile.accent = profile.accent.trim().toLowerCase();
        return profile;
    }
    function validProfileColors(profile) {
        return profile && typeof profile === "object" && !Array.isArray(profile)
            && theme.flavours.includes(profile.flavour) && ["follow", "light", "dark"].includes(profile.appearance)
            && typeof profile.accent === "string" && (profile.accent.trim() === "" || /^#[0-9a-f]{6}$/i.test(profile.accent.trim()))
            && Number.isInteger(profile.radius) && profile.radius >= 8 && profile.radius <= 40;
    }
    function validProfile(profile) {
        return validProfileColors(profile) && ["original", "qt", "gtk3"].includes(profile.engine);
    }
    function validApp(app, detailed) {
        if (!app || typeof app !== "object" || Array.isArray(app) || typeof app.id !== "string" || !app.id
            || typeof app.name !== "string" || !app.name) return false;
        if (app.icon !== undefined && typeof app.icon !== "string") return false;
        if (app.genericName !== undefined && typeof app.genericName !== "string") return false;
        if (app.reason !== undefined && typeof app.reason !== "string") return false;
        if (app.profile !== undefined && app.profile !== null && !validProfile(app.profile)) return false;
        if (app.iconOverride !== undefined && typeof app.iconOverride !== "string" && typeof app.iconOverride !== "boolean") return false;
        return !detailed || Array.isArray(app.allowedEngines) && app.allowedEngines.length > 0
            && app.allowedEngines.every((engine, index) => ["original", "qt", "gtk3"].includes(engine) && app.allowedEngines.indexOf(engine) === index)
            && app.allowedEngines.includes(app.recommendedEngine);
    }
    function validDetailResult(result) {
        if (!validApp(result.app, true) || result.app.id !== selectedId) return false;
        const hasProfile = Object.prototype.hasOwnProperty.call(result, "profile") || Object.prototype.hasOwnProperty.call(result.app, "profile");
        const hasIcon = Object.prototype.hasOwnProperty.call(result, "iconOverride") || Object.prototype.hasOwnProperty.call(result.app, "iconOverride");
        return hasProfile && hasIcon
            && (result.profile === undefined || result.profile === null || validProfile(result.profile))
            && (result.iconOverride === undefined || typeof result.iconOverride === "string" || typeof result.iconOverride === "boolean");
    }
    // Only inputs used by the icon renderer matter: changing the app engine
    // does not invalidate a picture, and fixed brightness ignores shell changes.
    function iconSignature(profile, dark) {
        const normalized = normalizedProfile(profile);
        return JSON.stringify({flavour: normalized.flavour,
            dark: normalized.appearance === "dark" || normalized.appearance === "follow" && dark,
            accent: normalized.accent, radius: normalized.radius});
    }
    function fail(text) { message = text; isError = true; return false; }
    function requestBlocked() {
        return busy || requestGate.launching || requestGate.selecting || requestGate.completing;
    }
    function request(op, values) {
        if (requestBlocked()) return false;
        return dispatchRequest(op, values);
    }
    function dispatchRequest(op, values) {
        if (busy || requestGate.launching || requestGate.completing) return false;
        requestGate.launching = true;
        let pending = null;
        try {
            const target = transport, appId = selectedId;
            if (!target || typeof target.run !== "function")
                return fail("실험실 도구를 준비하지 못했습니다. 다시 열어 주세요.");
            const payload = Object.assign({op: op}, values || {});
            const token = ++nextToken;
            pending = {token: token, op: op, appId: appId, payload: payload};
            lastOperation = op;
            inFlight = pending;
            message = "";
            isError = false;
            // A Loader replacement or selection change during publication
            // must not redirect the prepared command to another target.
            if (transport !== target || selectedId !== appId || inFlight !== pending
                    || target.run(token, payload) === false) {
                if (inFlight === pending) {
                    fail("실험실 도구를 실행하지 못했습니다. 다시 시도해 주세요.");
                    inFlight = null;
                }
                return false;
            }
            return true;
        } catch (_) {
            if (pending === null || inFlight === pending) {
                fail("실험실 도구를 실행하지 못했습니다. 다시 시도해 주세요.");
                if (pending !== null) inFlight = null;
            }
            return false;
        } finally {
            requestGate.launching = false;
        }
    }
    function refresh() {
        const accepted = request("list");
        if (accepted) listRequested = true;
        return accepted;
    }
    function ensureInitialList() {
        // An empty successful catalogue is still a loaded catalogue. Multiple
        // views share this state and must not repeat the initial request.
        if (listRequested || busy) return false;
        return refresh();
    }
    function rememberDraft() {
        if (selectedId && detail) drafts = Object.assign({}, drafts, {[selectedId]: Object.assign({}, profileDraft)});
    }
    function selectApp(id) {
        if (requestBlocked() || !apps.some(app => app.id === id)) return false;
        requestGate.selecting = true;
        try {
            rememberDraft();
            selectedId = id;
            detail = null;
            previews = [];
            previewSignature = "";
            iconStyle = "";
            iconOverride = false;
            savedProfile = null;
            profileDraft = Object.prototype.hasOwnProperty.call(drafts, id) ? drafts[id] : defaultProfile();
            return dispatchRequest("detail", {appId: id});
        } finally {
            requestGate.selecting = false;
        }
    }
    function changeProfile(key, value) {
        if (requestBlocked() || !detail) return false;
        if (key === "engine" && !profileEngines.some(item => item[0] === value)) return false;
        if (key === "flavour" && !theme.flavours.includes(value)) return false;
        if (key === "appearance" && !["follow", "light", "dark"].includes(value)) return false;
        if (key === "accent" && (typeof value !== "string" || value.length > 32)) return false;
        if (key === "radius" && (!Number.isInteger(value) || value < 8 || value > 40)) return false;
        if (!["engine", "flavour", "appearance", "accent", "radius"].includes(key)) return false;
        profileDraft = Object.assign({}, profileDraft, {[key]: value});
        rememberDraft();
        return true;
    }
    function previewIcons() {
        if (!selectedApp || !profileColorsValid) return false;
        return request("preview-icons", {appId: selectedId, profile: profilePayload(), dark: theme.isDark});
    }
    function applyIcon(style) {
        if (requestBlocked()) return false;
        if (!profileColorsValid || previewsStale) {
            lastOperation = "apply-icon";
            return fail("색상이나 모서리가 바뀌었습니다. 미리보기를 다시 만든 뒤 적용해 주세요.");
        }
        const preview = previews.find(item => item.style === style && item.available === true && item.token);
        if (!preview) return false;
        return request("apply-icon", {appId: selectedId, token: preview.token});
    }
    function resetIcon() { return hasIconOverride && request("reset-icon", {appId: selectedId}); }
    function saveProfile() {
        return profileValid && request("save-profile", {appId: selectedId, profile: profilePayload(), dark: theme.isDark});
    }
    function launchProfile() {
        return profileValid && request("launch", {appId: selectedId, profile: profilePayload(), dark: theme.isDark});
    }
    function resetProfile() { return hasProfile && request("reset-profile", {appId: selectedId}); }

    function updateCommitted(result) {
        if (result.app && result.app.id === selectedId) {
            detail = result.app;
            apps = apps.map(app => app.id === selectedId ? result.app : app);
        }
        if (Object.prototype.hasOwnProperty.call(result, "profile"))
            savedProfile = result.profile ? normalizedProfile(result.profile) : null;
        else if (result.app && Object.prototype.hasOwnProperty.call(result.app, "profile"))
            savedProfile = result.app.profile ? normalizedProfile(result.app.profile) : null;
        if (Object.prototype.hasOwnProperty.call(result, "iconOverride")) iconOverride = !!result.iconOverride;
        else if (result.app && Object.prototype.hasOwnProperty.call(result.app, "iconOverride")) iconOverride = !!result.app.iconOverride;
    }
    function complete(token, result) {
        const pending = inFlight;
        if (!pending || token !== pending.token || requestGate.completing) return;
        requestGate.completing = true;
        try {
            publishResult(pending, result);
        } finally {
            // Preserve the lease through every notifying result field. No
            // second selection may observe a partially committed draft.
            if (inFlight === pending) inFlight = null;
            requestGate.completing = false;
        }
    }
    function publishResult(pending, result) {
        if (!result || typeof result !== "object" || Array.isArray(result) || result.ok !== true) {
            fail(pending.op === "launch" && (!result || result.outcomeUnknown === true)
                ? "앱 실행 여부를 확인하지 못했습니다. 열린 창을 확인해 주세요."
                : result && typeof result.message === "string" ? result.message : "실험실 작업을 마치지 못했습니다. 다시 시도해 주세요.");
            return;
        }
        if (pending.op === "list") {
            if (!Array.isArray(result.apps) || !result.apps.every((app, index) => validApp(app, false)
                && result.apps.findIndex(other => other && other.id === app.id) === index)) {
                fail("앱 목록을 읽을 수 없습니다. 다시 새로 고침해 주세요."); return;
            }
            apps = result.apps;
            if (selectedId && !apps.some(app => app.id === selectedId)) {
                selectedId = "";
                detail = null;
                previews = [];
                previewSignature = "";
                iconStyle = "";
                iconOverride = false;
                savedProfile = null;
            } else if (selectedId) {
                const selected = selectedId;
                Qt.callLater(() => { if (state.selectedId === selected && !state.busy) state.selectApp(selected); });
            }
        } else {
            if (pending.appId !== selectedId) return;
            if (!validDetailResult(result)) {
                fail("선택한 앱의 응답을 확인할 수 없습니다. 목록을 새로 고쳐 적용 상태를 확인해 주세요."); return;
            }
            if (pending.op === "detail") {
                updateCommitted(result);
                profileDraft = normalizedProfile(Object.prototype.hasOwnProperty.call(drafts, selectedId)
                    ? drafts[selectedId] : savedProfile || defaultProfile());
                if (profileSupported && !profileEngines.some(item => item[0] === profileDraft.engine))
                    profileDraft = Object.assign({}, profileDraft, {engine: detail.recommendedEngine || profileEngines[0][0]});
            } else if (pending.op === "preview-icons") {
                if (!Array.isArray(result.previews) || result.previews.length !== 3
                    || !result.previews.every((item, index) => item && ["badge", "engraved", "monogram"].includes(item.style)
                        && result.previews.findIndex(other => other && other.style === item.style) === index
                        && typeof item.label === "string" && typeof item.available === "boolean"
                        && (item.reason === undefined || typeof item.reason === "string")
                        && (!item.available || typeof item.url === "string" && item.url.startsWith("file://")
                            && typeof item.token === "string" && item.token.length > 0))) {
                    fail("아이콘 미리보기를 읽을 수 없습니다. 다시 만들어 주세요.");
                    return;
                }
                updateCommitted(result);
                previews = result.previews;
                previewSignature = iconSignature(pending.payload.profile, pending.payload.dark);
                const first = previews.find(item => item.available);
                iconStyle = first ? first.style : "";
            } else {
                updateCommitted(result);
                if (pending.op === "save-profile") {
                    profileDraft = savedProfile || normalizedProfile(pending.payload.profile);
                    rememberDraft();
                    configurationChanged();
                } else if (pending.op === "reset-profile") {
                    profileDraft = defaultProfile();
                    rememberDraft();
                    configurationChanged();
                } else if (pending.op === "apply-icon" || pending.op === "reset-icon") {
                    configurationChanged();
                }
            }
        }
        isError = false;
        message = typeof result.message === "string" ? result.message : "";
    }
}
