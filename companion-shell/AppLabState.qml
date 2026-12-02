// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick

// Requests capture their app and draft. Failed writes never replace committed
// data, and a stale response cannot be mistaken for a newer user's selection.
QtObject {
    id: state
    required property var theme
    property bool nativeEnabled: true
    property var transport: nativeTransport.item
    property var apps: []
    property string selectedId: ""
    property var detail: null
    readonly property var selectedApp: detail && detail.id === selectedId ? detail : apps.find(app => app.id === selectedId) || null
    property var previews: []
    property string iconStyle: ""
    property var profileDraft: defaultProfile()
    property var savedProfile: null
    property bool iconOverride: false
    property var drafts: ({})
    property var inFlight: null
    property int nextToken: 0
    property string message: ""
    property bool isError: false
    property string lastOperation: ""
    readonly property bool busy: inFlight !== null
    readonly property bool hasIconOverride: iconOverride
    readonly property bool hasProfile: savedProfile !== null
    readonly property var profileEngines: (detail && Array.isArray(detail.allowedEngines) ? detail.allowedEngines : []).map(engine => [engine, engine === "qt" ? "Qt Widgets" : engine === "gtk3" ? "GTK 3" : "기본 실행"])
    readonly property bool profileSupported: profileEngines.length > 0
    readonly property bool profileColorsValid: theme.flavours.includes(profileDraft.flavour) && ["follow", "light", "dark"].includes(profileDraft.appearance)
        && (profileDraft.accent.trim() === "" || /^#[0-9a-f]{6}$/i.test(profileDraft.accent.trim()))
        && Number.isInteger(profileDraft.radius) && profileDraft.radius >= 8 && profileDraft.radius <= 28
    readonly property bool profileValid: profileColorsValid && profileSupported && profileEngines.some(engine => engine[0] === profileDraft.engine)
    readonly property string profileHint: detail ? detail.reason || "지원하는 앱을 새로 실행할 때 별도의 색상과 밝기를 사용합니다." : "앱 지원 정보를 읽고 있습니다."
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
        onLoaded: Qt.callLater(state.refresh)
    }
    property QtObject responseConnection: Connections {
        target: state.transport
        function onCompleted(token, result) { state.complete(token, result); }
    }

    function defaultProfile() {
        return {engine: detail && detail.recommendedEngine || "original", flavour: theme.flavour, appearance: "follow",
            accent: theme.accentMode === "custom" ? theme.customAccent : "", radius: theme.radius};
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
    function fail(text) { message = text; isError = true; return false; }
    function request(op, values) {
        if (busy) return false;
        lastOperation = op;
        if (!transport || typeof transport.run !== "function") return fail("실험실 도구를 준비하지 못했습니다. 다시 열어 주세요.");
        const payload = Object.assign({op: op}, values || {});
        const token = ++nextToken;
        inFlight = {token: token, op: op, appId: selectedId, payload: payload};
        message = "";
        isError = false;
        if (transport.run(token, payload) === false) {
            inFlight = null;
            return fail("실험실 도구를 실행하지 못했습니다. 다시 시도해 주세요.");
        }
        return true;
    }
    function refresh() { return request("list"); }
    function rememberDraft() {
        if (selectedId && detail) drafts = Object.assign({}, drafts, {[selectedId]: Object.assign({}, profileDraft)});
    }
    function selectApp(id) {
        if (busy || !apps.some(app => app.id === id)) return false;
        rememberDraft();
        selectedId = id;
        detail = null;
        previews = [];
        iconStyle = "";
        iconOverride = false;
        savedProfile = null;
        profileDraft = Object.prototype.hasOwnProperty.call(drafts, id) ? drafts[id] : defaultProfile();
        return request("detail", {appId: id});
    }
    function changeProfile(key, value) {
        if (busy || !detail) return false;
        if (key === "engine" && !profileEngines.some(item => item[0] === value)) return false;
        if (key === "flavour" && !theme.flavours.includes(value)) return false;
        if (key === "appearance" && !["follow", "light", "dark"].includes(value)) return false;
        if (key === "accent" && (typeof value !== "string" || value.length > 32)) return false;
        if (key === "radius" && (!Number.isInteger(value) || value < 8 || value > 28)) return false;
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
        if (!pending || token !== pending.token) return;
        inFlight = null;
        if (!result || typeof result !== "object" || Array.isArray(result) || result.ok !== true) {
            fail(result && typeof result.message === "string" ? result.message : "실험실 작업을 마치지 못했습니다. 다시 시도해 주세요.");
            return;
        }
        if (pending.op === "list") {
            if (!Array.isArray(result.apps)) { fail("앱 목록을 읽을 수 없습니다."); return; }
            apps = result.apps.filter(app => app && typeof app.id === "string" && typeof app.name === "string");
            if (selectedId && !apps.some(app => app.id === selectedId)) {
                selectedId = "";
                detail = null;
                previews = [];
                iconStyle = "";
                iconOverride = false;
                savedProfile = null;
            } else if (selectedId) {
                Qt.callLater(() => state.selectApp(state.selectedId));
            }
        } else {
            if (pending.appId !== selectedId) return;
            if (pending.op === "detail") {
                if (!result.app || result.app.id !== selectedId) { fail("선택한 앱 정보를 읽을 수 없습니다."); return; }
                updateCommitted(result);
                profileDraft = normalizedProfile(Object.prototype.hasOwnProperty.call(drafts, selectedId)
                    ? drafts[selectedId] : savedProfile || defaultProfile());
                if (profileSupported && !profileEngines.some(item => item[0] === profileDraft.engine))
                    profileDraft = Object.assign({}, profileDraft, {engine: detail.recommendedEngine || profileEngines[0][0]});
            } else if (pending.op === "preview-icons") {
                if (!Array.isArray(result.previews) || result.previews.length !== 3
                    || !result.previews.every(item => item && typeof item.style === "string" && typeof item.label === "string"
                        && typeof item.available === "boolean" && (!item.available || typeof item.url === "string" && typeof item.token === "string"))) {
                    fail("아이콘 미리보기를 읽을 수 없습니다. 다시 만들어 주세요.");
                    return;
                }
                updateCommitted(result);
                previews = result.previews;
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
