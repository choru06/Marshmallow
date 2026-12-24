// SPDX-License-Identifier: MIT
.pragma library
.import "Format.js" as Format

// Installed Flatpak apps on the settings screen (marshmallow-daemon --helper
// flatpak-apps, flatpak-permissions, flatpak-update, flatpak-uninstall and
// apps-store-status). Installing new apps stays with the distribution's app
// manager. Every reply is checked before anything is shown or offered.

var MAX_APPS = 1000;
var appIdPattern = /^(?=.{1,255}$)[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*\.[A-Za-z_-][A-Za-z0-9_-]*$/;
var refPattern = /^app\/([^/]+)\/[A-Za-z0-9_]{1,64}\/[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}$/;
var remotePattern = /^[A-Za-z0-9_][A-Za-z0-9._-]{0,127}$/;
var hiddenPattern = /[\x00-\x1f\x7f-\x9f\u00ad\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/;

function plainObject(value) {
    return !!value && typeof value === "object" && !Array.isArray(value);
}

function byteCount(value) {
    return value === null || (typeof value === "number" && Number.isSafeInteger(value) && value >= 0);
}

function text(value, max) {
    return value === null || (typeof value === "string" && value.length > 0 && value.length <= max && !hiddenPattern.test(value));
}

// Flatpak's application ID rule: three or more parts, `-` only in the last.
function validAppId(id) {
    return typeof id === "string" && appIdPattern.test(id) && id.split(".").length >= 3;
}

function validRef(ref, id) {
    const match = typeof ref === "string" ? refPattern.exec(ref) : null;
    return !!match && match[1] === id;
}

function validApp(app) {
    if (!plainObject(app) || !validAppId(app.appId)) return false;
    if (!(app.ref === null || validRef(app.ref, app.appId))) return false;
    if (!text(app.name, 256) || !text(app.version, 128)) return false;
    if (!(app.origin === null || (typeof app.origin === "string" && remotePattern.test(app.origin)))) return false;
    if ([null, "user", "system", "other"].indexOf(app.installation) < 0) return false;
    if (!byteCount(app.installedBytes)) return false;
    if (!(app.updateAvailable === null || typeof app.updateAvailable === "boolean")) return false;
    if (app.update === null) return app.updateAvailable !== true;
    return app.updateAvailable === true && plainObject(app.update)
        && byteCount(app.update.downloadBytes) && byteCount(app.update.installedBytes);
}

// The `flatpak-apps` reply, or null for anything the daemon would not send.
function validApps(value) {
    if (!plainObject(value) || !Array.isArray(value.apps) || value.apps.length > MAX_APPS) return null;
    if (!Number.isSafeInteger(value.skipped) || value.skipped < 0 || typeof value.truncated !== "boolean") return null;
    const updates = value.updates;
    if (!plainObject(updates) || ["cache", "network"].indexOf(updates.source) < 0) return null;
    if (updates.state === "ok") {
        if (!Number.isSafeInteger(updates.count) || updates.count < 0) return null;
    } else if (["timeout", "failed", "unsupported", "flatpak-missing"].indexOf(updates.state) < 0) return null;
    for (let i = 0; i < value.apps.length; ++i) {
        const app = value.apps[i];
        if (!validApp(app)) return null;
        if (updates.state !== "ok" && app.updateAvailable !== null) return null;
    }
    return value;
}

// One row per installed copy: the same app may be in both installations.
function appKey(app) {
    return app ? (app.ref || app.appId) + "@" + (app.installation || "") : "";
}

function findApp(list, key) {
    if (!list) return null;
    for (let i = 0; i < list.apps.length; ++i)
        if (appKey(list.apps[i]) === key) return list.apps[i];
    return null;
}

function title(app) {
    return app ? app.name || app.appId : "";
}

function scopeText(installation) {
    switch (installation) {
    case "user": return "사용자 설치";
    case "system": return "시스템 설치";
    case "other": return "관리자가 지정한 설치";
    default: return "설치 위치 알 수 없음";
    }
}

function detailText(app) {
    const parts = [app.origin ? app.origin + "에서 받음" : "출처 알 수 없음", scopeText(app.installation)];
    const size = Format.storageBytes(app.installedBytes);
    if (size) parts.push(size);
    return parts.join(" · ");
}

function updateText(app) {
    if (!app || app.updateAvailable !== true) return "";
    const size = Format.storageBytes(app.update.downloadBytes);
    return size ? "업데이트 있음 · 내려받기 약 " + size : "업데이트 있음";
}

// Only a copy with a known ref in the user or default system installation.
function changeable(app) {
    return !!app && app.ref !== null && (app.installation === "user" || app.installation === "system");
}

function unchangeableText(app) {
    if (!app || changeable(app)) return "";
    if (app.installation === "other") return "관리자가 지정한 설치 위치라 여기서는 업데이트하거나 제거할 수 없습니다.";
    return "설치 정보를 확인하지 못해 여기서는 업데이트하거나 제거할 수 없습니다.";
}

function updatable(list) {
    if (!list) return [];
    return list.apps.filter(app => changeable(app) && app.updateAvailable === true);
}

function summaryText(list) {
    if (!list) return "";
    if (list.apps.length === 0) return "설치된 Flatpak 앱이 없습니다.";
    const count = "Flatpak 앱 " + list.apps.length + "개";
    if (list.updates.state !== "ok") return count + " · 업데이트 확인 안 됨";
    const updates = list.apps.filter(app => app.updateAvailable === true).length;
    return updates === 0 ? count + " · 모두 최신" : count + " · 업데이트 " + updates + "개";
}

function updatesText(list) {
    if (!list) return "";
    const updates = list.updates;
    switch (updates.state) {
    case "ok":
        return updates.source === "network" ? "방금 원격 저장소에서 업데이트를 확인했습니다."
            : "이미 받아 둔 정보로 업데이트를 표시합니다. ‘다시 확인’을 누르면 원격 저장소에 새로 묻습니다.";
    case "timeout": return "원격 저장소가 제때 응답하지 않아 업데이트를 확인하지 못했습니다.";
    case "unsupported": return "이 Flatpak은 저장된 정보만으로 업데이트를 확인할 수 없습니다. ‘다시 확인’을 누르세요.";
    default:
        return updates.source === "network" ? "원격 저장소에 연결하지 못해 업데이트를 확인하지 못했습니다."
            : "저장된 정보로 업데이트를 확인하지 못했습니다. ‘다시 확인’을 누르세요.";
    }
}

function limitsText(list) {
    if (!list) return "";
    return [list.truncated ? "앱이 많아 처음 " + MAX_APPS + "개만 표시합니다." : "",
            list.skipped > 0 ? "정보를 읽지 못한 앱 " + list.skipped + "개는 표시하지 않습니다." : ""]
        .filter(part => part !== "").join(" ");
}

function dataPath(app) {
    return app ? "~/.var/app/" + app.appId : "";
}

function removeQuestion(app) {
    return title(app) + "(" + app.appId + ", " + scopeText(app.installation) + ")을(를) 제거할까요?";
}

function dataText(app, deleteData) {
    return deleteData ? dataPath(app) + "의 앱 데이터와 설정도 함께 삭제합니다. 삭제한 데이터는 되돌릴 수 없습니다."
        : "앱 데이터와 설정은 " + dataPath(app) + "에 그대로 남습니다. 다시 설치하면 이어서 쓸 수 있습니다.";
}

function authText(app) {
    return app && app.installation === "system" ? "시스템 설치를 바꾸면 관리자 암호를 물을 수 있습니다." : "";
}

function progressText(app, index, total) {
    const name = title(app);
    return total > 1 ? name + " 업데이트 중… (" + total + "개 중 " + (index + 1) + "번째)" : name + " 업데이트 중…";
}

// After an update run that stopped, finished or was cancelled.
function updateResult(done, total, failedApp, failure, cancelled) {
    const left = total - done - (failedApp ? 1 : 0);
    if (cancelled)
        return "업데이트를 취소했습니다. 진행 중이던 단계에 따라 일부가 이미 적용되었을 수 있습니다."
            + (done > 0 ? " 완료 " + done + "개." : "") + " 목록을 다시 확인합니다.";
    if (failedApp)
        return title(failedApp) + " 업데이트 실패: " + (failure || "업데이트하지 못했습니다.")
            + (done > 0 ? " 완료 " + done + "개." : "") + (left > 0 ? " 남은 " + left + "개는 진행하지 않았습니다." : "");
    return total > 1 ? "앱 " + done + "개를 업데이트했습니다." : "업데이트를 마쳤습니다.";
}

function removeResult(app, deleteData) {
    return title(app) + "을(를) 제거했습니다. "
        + (deleteData ? "앱 데이터도 삭제했습니다." : "앱 데이터는 " + dataPath(app) + "에 남아 있습니다.");
}

function listFailure(result) {
    if (result && result.error === "timeout") return "Flatpak 응답이 늦습니다. 잠시 후 다시 확인하세요.";
    return result && typeof result.message === "string" && result.message ? result.message
        : "Flatpak 앱 목록을 읽지 못했습니다. 다시 확인하세요.";
}

function changeFailure(result) {
    if (result && result.error === "timeout") return "응답이 없어 작업을 중단했습니다. 목록을 다시 확인하세요.";
    return result && typeof result.message === "string" && result.message ? result.message : "작업을 마치지 못했습니다.";
}

// ---- permissions ---------------------------------------------------------------

function flags(value, names) {
    return plainObject(value) && names.every(name => typeof value[name] === "boolean");
}

function counts(value, names) {
    return plainObject(value) && names.every(name => Number.isSafeInteger(value[name]) && value[name] >= 0);
}

function access(value) {
    return value === null || value === "ro" || value === "rw";
}

function validPermissions(value, appId) {
    if (!plainObject(value) || value.appId !== appId) return null;
    const files = value.filesystems;
    if (!plainObject(files) || !access(files.host) || !access(files.hostSystem) || !access(files.home)
            || !counts(files, ["homeFolders", "otherPaths"])) return null;
    if (typeof value.network !== "boolean" || typeof value.ipc !== "boolean") return null;
    if (!flags(value.sockets, ["x11", "fallbackX11", "wayland", "pulseaudio", "sessionBus", "systemBus", "sshAuth",
                               "pcsc", "cups", "gpgAgent"])
            || !flags(value.devices, ["all", "gpu", "input", "usb", "kvm", "shm"])
            || !flags(value.features, ["devel", "multiarch", "bluetooth", "canbus"])
            || !counts(value.dbus, ["sessionTalk", "sessionOwn", "systemTalk", "systemOwn"])
            || !Number.isSafeInteger(value.unknown) || value.unknown < 0) return null;
    return value;
}

function fileLine(level, readOnly, readWrite) {
    return level === "rw" ? readWrite : readOnly;
}

// Plain Korean lines; `caution` marks access worth a second look.
function permissionLines(value) {
    const lines = [];
    const add = (on, line, caution) => { if (on) lines.push({text: line, caution: caution === true}); };
    const files = value.filesystems, sockets = value.sockets, devices = value.devices, features = value.features;
    add(files.host !== null, fileLine(files.host, "컴퓨터의 모든 파일 읽기", "컴퓨터의 모든 파일 읽기·쓰기"), true);
    add(files.hostSystem !== null, fileLine(files.hostSystem, "운영체제 폴더 읽기", "운영체제 폴더 읽기·쓰기"), files.hostSystem === "rw");
    add(files.home !== null, fileLine(files.home, "홈 폴더 전체 읽기", "홈 폴더 전체 읽기·쓰기"), true);
    add(files.homeFolders > 0, "홈 안의 지정된 폴더 " + files.homeFolders + "곳");
    add(files.otherPaths > 0, "그 밖의 지정된 경로 " + files.otherPaths + "곳");
    add(value.network, "인터넷과 네트워크 사용");
    add(sockets.wayland, "화면에 창 표시(Wayland)");
    add(sockets.x11, "X11로 창 표시(다른 창의 입력을 엿볼 수 있음)", true);
    add(sockets.fallbackX11 && !sockets.x11, "Wayland를 못 쓸 때 X11로 창 표시");
    add(sockets.pulseaudio, "소리 재생과 마이크 사용");
    add(devices.all, "모든 장치 사용(카메라·USB 장치 등)", true);
    add(devices.gpu && !devices.all, "그래픽 가속(GPU) 사용");
    add(devices.input && !devices.all, "입력 장치 직접 사용");
    add(devices.usb && !devices.all, "USB 장치 사용");
    add(devices.kvm && !devices.all, "가상 머신 가속(KVM) 사용");
    add(devices.shm, "공유 메모리 장치 사용");
    add(features.bluetooth, "블루투스 사용");
    add(sockets.cups, "프린터 사용");
    add(sockets.pcsc, "스마트카드 사용");
    add(sockets.sshAuth, "SSH 키 사용");
    add(sockets.gpgAgent, "GPG 키 사용");
    add(sockets.sessionBus, "세션 버스 전체 접근(다른 앱과 제한 없이 통신)", true);
    add(sockets.systemBus, "시스템 버스 전체 접근(시스템 서비스와 제한 없이 통신)", true);
    const dbus = value.dbus;
    add(dbus.sessionTalk + dbus.systemTalk > 0, "지정된 서비스와 통신(세션 " + dbus.sessionTalk + "개, 시스템 " + dbus.systemTalk + "개)");
    add(dbus.sessionOwn + dbus.systemOwn > 0, "서비스 이름 " + (dbus.sessionOwn + dbus.systemOwn) + "개 사용");
    add(value.ipc, "다른 프로그램과 메모리 공유(IPC)");
    add(features.devel, "개발 도구 권한(다른 프로그램 추적 등)", true);
    add(features.multiarch, "다른 CPU 아키텍처용 프로그램 실행");
    add(features.canbus, "CAN 버스 장치 사용");
    add(value.unknown > 0, "해석하지 못한 권한 " + value.unknown + "개", true);
    if (lines.length === 0) lines.push({text: "따로 요청한 권한이 없습니다.", caution: false});
    return lines;
}

// ---- app manager ---------------------------------------------------------------

function validStore(value) {
    if (!plainObject(value) || !Array.isArray(value.managers) || value.managers.length > 16) return null;
    if (!(value.preferred === null || typeof value.preferred === "string")) return null;
    for (let i = 0; i < value.managers.length; ++i) {
        const manager = value.managers[i];
        if (!plainObject(manager) || typeof manager.id !== "string" || typeof manager.openable !== "boolean"
                || !(manager.desktopId === null || (typeof manager.desktopId === "string"
                     && /^[A-Za-z0-9_][A-Za-z0-9._-]{0,250}\.desktop$/.test(manager.desktopId)))) return null;
    }
    return value;
}

// The detected app manager's desktop entry: the desktop's own first, then any
// other that can be opened. Only entries the shell already lists can launch.
function managerEntry(store, entries) {
    if (!store || !entries || typeof entries.length !== "number") return null;
    const order = store.managers.filter(manager => manager.openable && manager.desktopId)
        .sort((a, b) => (b.id === store.preferred) - (a.id === store.preferred));
    for (const manager of order) {
        const base = manager.desktopId.slice(0, -".desktop".length);
        for (let i = 0; i < entries.length && i < 10000; ++i) {
            const entry = entries[i];
            if (entry && entry.noDisplay !== true && (entry.id === base || entry.id === manager.desktopId)) return entry;
        }
    }
    return null;
}

function managerName(entry) {
    const name = entry ? String(entry.name || entry.id || "") : "";
    return name.length > 64 || hiddenPattern.test(name) ? "" : name;
}
