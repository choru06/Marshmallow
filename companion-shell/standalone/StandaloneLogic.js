// SPDX-License-Identifier: MIT
.pragma library

const btAddressPattern = /^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$/;

const windowIdPatterns = {
    hyprland: /^0x[1-9a-f][0-9a-f]{0,15}$/,
    niri: /^niri:[0-9]+$/,
    wayfire: /^wayfire:[0-9]+$/,
    labwc: /^labwc:[1-9][0-9]*$/,
    "ext-toplevel": /^ext-toplevel:[1-9][0-9]{0,19}$/,
    marshmallow: /^marshmallow:[1-9][0-9]{0,19}$/,
    kwin: /^kwin:(?:[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}|\{[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\})$/,
};

// Never preserve stale compositor state after a failed or malformed record.
function decode(line) {
    try { return decodeValue(JSON.parse(String(line))); }
    catch (_) { return null; }
}
function decodeValue(v) {
    try {
        if (!v || v.version !== 1 || typeof v.backend !== "string" || !Object.prototype.hasOwnProperty.call(windowIdPatterns, v.backend) || v.ok !== true ||
                !Array.isArray(v.windows) || !Array.isArray(v.outputs) ||
                !Array.isArray(v.capabilities) || !v.capabilities.includes("window-list"))
            return null;
        if (v.sessionEpoch !== undefined && (!Number.isInteger(v.sessionEpoch) || v.sessionEpoch < 1 || v.sessionEpoch > 2147483647)) return null;
        if (v.backend === "ext-toplevel" && (v.outputs.length !== 0
                || v.capabilities.some(cap => !["window-list","workspace-list","workspace-focus","window-workspace-membership","window-move-workspace-ref"].includes(cap))
                || new Set(v.capabilities).size !== v.capabilities.length
                || (v.capabilities.includes("workspace-focus") && !v.capabilities.includes("workspace-list"))
                || (v.capabilities.includes("window-workspace-membership") && !v.capabilities.includes("workspace-list"))
                || (v.capabilities.includes("window-move-workspace-ref") && !v.capabilities.includes("window-workspace-membership")))) return null;
        const workspaceRows = decodeWorkspaces(v);
        const displays = decodeDisplays(v);
        const capabilities = v.capabilities.filter(cap => typeof cap === "string"
            && (workspaceRows !== null || !["workspace-list","workspace-focus","window-workspace-membership","window-move-workspace-ref"].includes(cap))
            && (displays !== null || cap !== "display-details"));
        // Prepare protocol-specific validation once per immutable snapshot.
        const backend = v.backend;
        const idPattern = windowIdPatterns[backend];
        const ext = backend === "ext-toplevel";
        const usesSerial = ext || backend === "marshmallow";
        const membership = (ext || backend === "marshmallow") && capabilities.includes("window-workspace-membership");
        const workspaceIds = workspaceRows ? new Set(workspaceRows.map(ws=>ws.id)) : null;
        const stateFlags = ["minimized", "minimizable", "maximized", "fullscreen", "maximizable", "fullscreenable"];
        const forbiddenExt = ["minimized","minimizable","maximized","fullscreen","maximizable","fullscreenable","closeable","geometry","urgent"];
        const counts = Object.create(null), seen = Object.create(null), asking = Object.create(null);
        let active = null;
        const windows = [];
        for (const row of v.windows) {
            if (!row || typeof row.id !== "string" || !idPattern.test(row.id) ||
                    seen[row.id] || (backend === "niri" && !validWorkspaceRef(row.id, "niri")) ||
                    (usesSerial && !validU64(row.id.slice(backend.length + 1), false)) || typeof row.appId !== "string" ||
                    !(row.output === null || typeof row.output === "string") ||
                    typeof row.active !== "boolean") return null;
            if (ext && (row.active || row.output !== null || (row.workspace !== undefined && row.workspace !== null) || forbiddenExt.some(key => key in row))) return null;
            seen[row.id] = true;
            const normalized = {id: row.id, appId: row.appId, output: row.output, active: row.active,
                title: typeof row.title === "string" && row.title ? row.title : row.appId || "창", icon: row.appId};
            // Hyprland numbered workspaces have a bounded, safe integer contract.
            // Niri workspace IDs are u64 and must not be rounded by JavaScript.
            if (backend === "hyprland" && validWorkspace(row.workspace)) {
                normalized.workspace = row.workspace;
                if (workspaceIds && workspaceIds.has("hyprland:" + row.workspace)) normalized.workspaceRef = "hyprland:" + row.workspace;
            }
            if ((backend === "niri" || membership) && workspaceIds && workspaceIds.has(row.workspaceRef))
                normalized.workspaceRef = row.workspaceRef;
            for (const flag of stateFlags)
                if (typeof row[flag] === "boolean") normalized[flag] = row[flag];
            if (backend === "kwin") {
                normalized.geometry = validGeometry(row.geometry);
                normalized.closeable = row.closeable === true;
            }
            // A window asking for attention; the one in front already has it.
            if (row.urgent === true && !row.active) {
                normalized.urgent = true;
                if (row.appId) asking[row.appId] = true;
            }
            windows.push(normalized);
            if (row.appId) counts[row.appId] = (counts[row.appId] || 0) + 1;
            if (row.active) {
                if (active !== null) return null;
                active = row;
            }
        }
        if (membership && windows.some(row=>!row.workspaceRef)) {
            for (const row of windows) delete row.workspaceRef;
            for (const cap of ["window-workspace-membership","window-move-workspace-ref"]) {
                const index = capabilities.indexOf(cap);
                if (index !== -1) capabilities.splice(index,1);
            }
        }
        const result = {appIds: Object.keys(counts).sort(), appCounts: counts, attentionIds: Object.keys(asking).sort(),
                activeAppId: active ? active.appId : "", activeOutput: active ? active.output || "" : "", backend: backend, sessionEpoch: v.sessionEpoch || 0, windows: windows, capabilities: capabilities};
        // Absence means an older folded-ID daemon; never infer exact identity.
        if (v.appIdExact === true) result.appIdExact = true;
        if (workspaceRows !== null) result.workspaces = workspaceRows;
        if (displays !== null) result.displays = displays;
        return result;
    } catch (_) { return null; }
}

// One pass preserves snapshot order, local-output preference and wraparound.
// Keep the global count for dock minimization, without allocating filtered lists.
function windowSelection(windows, appId, output) {
    let count = 0;
    let first = null, next = null, activeSeen = false;
    let localFirst = null, localNext = null, localActiveSeen = false;
    for (const row of windows) {
        if (row.appId !== appId) continue;
        ++count;
        if (!first) first = row;
        if (activeSeen && !next) next = row;
        if (row.active) activeSeen = true;
        if (row.output !== output) continue;
        if (!localFirst) localFirst = row;
        if (localActiveSeen && !localNext) localNext = row;
        if (row.active) localActiveSeen = true;
    }
    return {row: localFirst ? (localNext || localFirst) : (next || first), count};
}
function chooseWindow(windows, appId, output) {
    return windowSelection(windows, appId, output).row;
}

// Keep every other service when a known device record is malformed.
function updateDeviceRecords(records, value, decoded) {
    if (!value || value.kind !== "device" ||
            !["network", "bluetooth", "power", "power-profiles"].includes(value.service)) return records;
    const record = decoded === undefined ? decodeDevice(value) : decoded;
    const next = Object.assign({}, records);
    next[value.service] = record ? record.value : null;
    return next;
}

// Optional BlueZ data must never hide a usable paired device or imply 0%.
function bluetoothBatteryPercent(row) {
    const value = row && row.batteryPercent;
    return row && row.connected === true && Number.isInteger(value) && value >= 0 && value <= 100 ? value : null;
}

// Paired device identity is its validated address, not a mutable display name.
function btPairedKind(row) {
    return row && ["audio","keyboard","mouse","gamepad","phone","computer"].includes(row.kind) ? row.kind : "";
}
function btPairedSummary(rows) {
    if (!Array.isArray(rows)) return null;
    const seen = new Set();
    let connected = 0;
    for (const row of rows) {
        if (!row || typeof row.address !== "string" || !btAddressPattern.test(row.address)
                || typeof row.name !== "string" || typeof row.connected !== "boolean") return null;
        const address = row.address.toUpperCase();
        if (seen.has(address)) return null;
        seen.add(address);
        if (row.connected) connected++;
    }
    return {total:rows.length,connected:connected,disconnected:rows.length-connected};
}
// Search is a projection only. Keep validated addresses and row identities
// unchanged for connect/disconnect, and preserve the connected-first ordering.
function btPairedRows(rows, filter, query = "") {
    if (!btPairedSummary(rows) || !["","connected","disconnected"].includes(filter)
            || typeof query !== "string" || query.length > 120) return [];
    const terms = query.normalize("NFKC").toLowerCase().trim().split(/\s+/).filter(Boolean);
    const connected = [], disconnected = [];
    for (const row of rows) {
        if ((filter === "connected" && !row.connected) || (filter === "disconnected" && row.connected)) continue;
        if (terms.length) {
            const name = row.name.normalize("NFKC").toLowerCase();
            const address = row.address.toLowerCase();
            const compact = address.replace(/:/g, "");
            if (!terms.every(term => name.includes(term) || address.includes(term) || compact.includes(term))) continue;
        }
        (row.connected ? connected : disconnected).push(row);
    }
    return connected.concat(disconnected);
}
// A display-only index, rebuilt for each paired-device snapshot. A null
// address means this name belongs to at least two distinct addresses.
function btPairedNameIndex(rows) {
    const index = new Map();
    if (!Array.isArray(rows)) return index;
    for (const row of rows) {
        if (!row || typeof row.name !== "string" || typeof row.address !== "string") continue;
        const key = row.name.normalize("NFKC").toLowerCase().trim();
        const address = row.address.toUpperCase();
        if (!index.has(key)) index.set(key, address);
        else if (index.get(key) !== address) index.set(key, null);
    }
    return index;
}
function btPairedDuplicateName(rows, row, nameIndex) {
    if (!row || typeof row.address !== "string" || typeof row.name !== "string" || !row.name || !Array.isArray(rows)) return false;
    const name = row.name.normalize("NFKC").toLowerCase().trim();
    const address = row.address.toUpperCase();
    if (nameIndex instanceof Map)
        return nameIndex.has(name) && nameIndex.get(name) !== address;
    return rows.some(other => other && typeof other.name === "string"
        && typeof other.address === "string" && other.address.toUpperCase() !== address
        && other.name.normalize("NFKC").toLowerCase().trim() === name);
}
function btPairedTarget(rows, candidate) {
    if (!btPairedSummary(rows) || !candidate || typeof candidate.address !== "string") return null;
    return rows.find(row => row.address.toUpperCase() === candidate.address.toUpperCase()
        && row.name === candidate.name && row.connected === candidate.connected) || null;
}

// Connectivity is NetworkManager's cached host-wide observation, not a
// per-SSID reachability test. Do not infer a problem from missing telemetry.
function wifiConnectivityPresentation(wifi, state) {
    const normal = status => ({status:status, needsHelp:false, guidance:""});
    if (state === "blocked") return normal("비행기 모드·하드웨어 스위치로 꺼짐");
    if (state === "off") return normal("꺼짐");
    if (state === "connecting") return normal("연결 중…");
    if (state === "disconnected") return normal("켜짐 · 연결 안 됨");
    if (state !== "connected" || !wifi) return normal("");
    if (wifi.connectivity === "portal")
        return {status:"로그인 필요", needsHelp:true,
            guidance:"인터넷을 사용하려면 웹 브라우저에서 네트워크 로그인 안내를 확인하세요."};
    if (wifi.connectivity === "limited")
        return {status:"인터넷 연결 제한", needsHelp:true,
            guidance:"인터넷 연결이 제한됩니다. 공유기 상태를 확인하거나 다른 네트워크에 연결하세요."};
    if (wifi.connectivity === "none")
        return {status:"인터넷 없음", needsHelp:true,
            guidance:"인터넷에 연결되지 않았습니다. 공유기 상태를 확인하거나 다른 네트워크에 연결하세요."};
    return normal(wifi.name ? "연결됨 · " + wifi.name : "연결됨");
}

function decodeDevice(record) {
    if (!record || record.version !== 1 || record.kind !== "device" ||
            !["network", "bluetooth", "power", "power-profiles"].includes(record.service) || typeof record.ok !== "boolean") return null;
    const value = record.value;
    if (!record.ok) return {service: record.service, value: null};
    if (!value || typeof value !== "object" || Array.isArray(value)) return null;
    if (record.service === "network") {
        const wifi = value.wifi;
        if (!(wifi === null || (wifi && typeof wifi.enabled === "boolean" && typeof wifi.name === "string" &&
            (wifi.blocked === undefined || typeof wifi.blocked === "boolean")))) return null;
        return {service: "network", value: {wifi: wifi}};
    }
    if (record.service === "bluetooth") {
        const bt = value.bluetooth;
        if (!(bt === null || (bt && typeof bt.enabled === "boolean")) || !Array.isArray(value.btDevices) ||
            !value.btDevices.every(row => row && typeof row.address === "string" && /^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/.test(row.address)
                && typeof row.name === "string" && typeof row.connected === "boolean")) return null;
        const addresses = value.btDevices.map(row => row.address.toUpperCase());
        if (new Set(addresses).size !== addresses.length) return null;
        const devices = value.btDevices.map(row => {
            const result = {address: row.address, name: row.name, connected: row.connected};
            const battery = bluetoothBatteryPercent(row);
            if (battery !== null) result.batteryPercent = battery;
            const kind = btPairedKind(row);
            if (kind) result.kind = kind;
            return result;
        });
        return {service: "bluetooth", value: {bluetooth: bt, btDevices: devices}};
    }
    if (record.service === "power-profiles") {
        const allowed = ["power-saver","balanced","performance"];
        if (!Array.isArray(value.powerProfiles) || new Set(value.powerProfiles).size !== value.powerProfiles.length
                || !value.powerProfiles.every(p => allowed.includes(p)) || !value.powerProfiles.includes(value.powerProfile)) return null;
        return {service:record.service,value:{powerProfile:value.powerProfile,powerProfiles:value.powerProfiles}};
    }
    const b = value.battery;
    if (!(b === null || (b && b.present === true && typeof b.plugged === "boolean" &&
        Number.isInteger(b.percent) && b.percent >= 0 && b.percent <= 100))) return null;
    return {service: "power", value: {battery: b}};
}

function deviceFields(records) {
    return Object.assign({}, records.network || {}, records.bluetooth || {}, records.power || {}, records["power-profiles"] || {});
}

function validGeometry(g) {
    if (!g || !["x","y","width","height"].every(k => Number.isFinite(g[k])) || g.width <= 0 || g.height <= 0) return null;
    return {x:g.x,y:g.y,width:g.width,height:g.height};
}
// Geometry comes from the shell's live screen objects, not physical modes.
// Diagnostics are observations, never authorization to control a service.
function decodeInputMethods(value) {
    if (!value || !Array.isArray(value.configured) || value.configured.length>128) return null;
    const valid=id=>typeof id==="string" && /^[A-Za-z0-9_.+-]{1,128}$/.test(id);
    if (!value.configured.every(valid) || new Set(value.configured).size!==value.configured.length
            || !(value.current===null || (valid(value.current) && value.configured.includes(value.current)))) return null;
    return {current:value.current,configured:value.configured.slice()};
}
function diagnosticRows(v, includeInputMethods = true) {
    if (!v || v.schema!==1 || !["kwin","wayfire","labwc","hyprland","niri","ext-toplevel","marshmallow","unknown"].includes(v.backend)
            || typeof v.waylandSocket!=="boolean" || typeof v.pipewireSocket!=="boolean"
            || !v.services || !v.portalVersions || !v.imeEnvironment || !v.tools) return null;
    const stateLabels={"running":"실행 중","not-running":"실행되지 않음","unknown":"확인할 수 없음"};
    const managedLabels={"ready":"관리 세션","unmanaged":"외부 세션","stopping":"종료 중","stalled":"종료 지연","unavailable":"연결 불가"};
    const has=(obj,key)=>typeof key==="string" && Object.prototype.hasOwnProperty.call(obj,key);
    if (!has(managedLabels,v.managedSession)) return null;
    const rows=[{label:"컴포지터",value:v.backend},{label:"세션",value:managedLabels[v.managedSession]},
        {label:"Wayland 소켓",value:v.waylandSocket?"확인됨":"없음"},
        {label:"PipeWire 소켓",value:v.pipewireSocket?"확인됨":"없음"}];
    for (const name of ["portal","fcitx5","screensaver"]) {
        if (!has(stateLabels,v.services[name])) return null;
        rows.push({label:({portal:"Desktop Portal",fcitx5:"Fcitx5",screensaver:"ScreenSaver"})[name],value:stateLabels[v.services[name]]});
    }
    // Optional, independently validated Fcitx controller observation.
    const ime=includeInputMethods ? decodeInputMethods(v.inputMethods) : null;
    if (ime) {
        rows.push({label:"Fcitx5 현재 입력기",value:ime.current || "확인 안 됨"});
        rows.push({label:"현재 그룹 입력기",value:String(ime.configured.length)+"개"});
        for (const id of ime.configured)
            rows.push({label:id,value:id===ime.current?"현재 선택":"설정됨"});
    }
    for (const name of ["ScreenCast","Screenshot","FileChooser","GlobalShortcuts"]) {
        const version=v.portalVersions[name];
        if (version!==null && (!Number.isInteger(version)||version<1||version>4294967295)) return null;
        rows.push({label:name,value:version===null?"확인 안 됨":"v"+version});
    }
    for (const name of ["GTK_IM_MODULE","QT_IM_MODULE","XMODIFIERS"]) {
        const value=v.imeEnvironment[name];
        if (!["fcitx","fcitx5","ibus","xim","wayland","none","unset","other"].includes(value)) return null;
        rows.push({label:name,value:value==="unset"?"미설정":value==="other"?"기타":value});
    }
    for (const tool of ["swaylock","grim","slurp","spectacle"]) {
        if (typeof v.tools[tool]!=="boolean") return null;
        rows.push({label:tool,value:v.tools[tool]?"설치됨":"없음"});
    }
    // Night light helpers: optional, so an older daemon report still renders.
    for (const tool of ["hyprsunset","gammastep","wlsunset"]) {
        if (!Object.prototype.hasOwnProperty.call(v.tools,tool)) continue;
        if (typeof v.tools[tool]!=="boolean") return null;
        rows.push({label:"야간 모드 · "+tool,value:v.tools[tool]?"설치됨":"없음"});
    }
    // CUPS client tools: optional. Without lpstat the printer card is hidden.
    for (const tool of ["lpstat","cancel"]) {
        if (!Object.prototype.hasOwnProperty.call(v.tools,tool)) continue;
        if (typeof v.tools[tool]!=="boolean") return null;
        rows.push({label:"인쇄 · "+tool,value:v.tools[tool]?"설치됨"
            :tool==="lpstat"?"없음 · 프린터 항목 숨김":"없음 · 작업 취소 불가"});
    }
    // In-use indicators: optional too. Say what cannot be seen, never guess it.
    if (Object.prototype.hasOwnProperty.call(v,"privacyIndicators")) {
        const sources={pipewire:"PipeWire로 확인",unavailable:"확인할 수 없음"}, privacy=v.privacyIndicators;
        if (!privacy || typeof privacy!=="object") return null;
        for (const [name,label] of [["microphone","마이크"],["camera","카메라"],["screen","화면 공유"]]) {
            if (!has(sources,privacy[name])) return null;
            rows.push({label:"사용 중 표시 · "+label,value:sources[privacy[name]]});
        }
        rows.push({label:"사용 중 표시 · 확인 불가",value:"PipeWire를 거치지 않는 카메라·화면 캡처"});
    }
    return rows;
}
// Ownership is a fixed status vocabulary, not a bus identity or arbitrary string.
function diagnosticOwnershipRows(owners) {
    const labels = {ready:"준비됨", "external-owner":"외부 서비스 사용 중", unavailable:"사용 불가", unknown:"확인할 수 없음"};
    return [["notifications","알림"],["tray","시스템 트레이"],["impanel","입력 후보창"],["fcitx5","입력기 서비스"]].map(([name,label]) => {
        const status = owners && owners[name];
        return {label:label, value:typeof status === "string" && Object.prototype.hasOwnProperty.call(labels,status)
            ? labels[status] : labels.unknown};
    });
}
// Shared report deliberately omits even validated, user-configurable engine IDs.
// Only fixed labels and validated observation values are serialized.
function diagnosticReport(value) {
    if (!value || typeof value !== "object") return "";
    const rows = diagnosticRows(value, false);
    if (!rows) return "";
    return ["마시멜로 연결 상태 점검", "관측된 상태이며 실제 동작을 보장하지 않습니다."].concat(
        rows.concat(diagnosticOwnershipRows(value.ownership)).map(row=>row.label+": "+row.value)).join("\n");
}
function screenLayout(screens) {
    const rows=[], names=new Set();
    for (const screen of screens || []) {
        if (!screen || typeof screen.name !== "string" || !screen.name || screen.name.length>128
                || names.has(screen.name) || ![screen.x,screen.y,screen.width,screen.height].every(Number.isFinite)
                || screen.width<=0 || screen.height<=0 || Math.abs(screen.x)>1000000 || Math.abs(screen.y)>1000000
                || screen.width>1000000 || screen.height>1000000) continue;
        names.add(screen.name);
        rows.push({name:screen.name,x:screen.x,y:screen.y,width:screen.width,height:screen.height});
        if (rows.length>=128) break;
    }
    return rows.sort((a,b)=>a.x-b.x || a.y-b.y || a.name.localeCompare(b.name));
}
// All views use one deterministic number for each currently observed output.
// Refuse an incomplete/ambiguous topology instead of numbering a subset.
function displayIdentificationRows(screens) {
    if (!Array.isArray(screens) || screens.length < 2 || screens.length > 128) return [];
    const rows = screenLayout(screens);
    if (rows.length !== screens.length || rows.some(row => /[\x00-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(row.name))) return [];
    // Use a code-unit tie-breaker, not locale-sensitive collation: distinct
    // canonically equivalent names at the same position must not swap numbers.
    rows.sort((a,b) => a.x-b.x || a.y-b.y || (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
    return rows.map((row, index) => Object.assign({number:index+1}, row));
}

function layoutPreview(rows,width,height,padding) {
    if (!rows.length || width<=2*padding || height<=2*padding) return [];
    const left=Math.min(...rows.map(r=>r.x)), top=Math.min(...rows.map(r=>r.y));
    const right=Math.max(...rows.map(r=>r.x+r.width)), bottom=Math.max(...rows.map(r=>r.y+r.height));
    const scale=Math.min((width-2*padding)/(right-left),(height-2*padding)/(bottom-top));
    if (!Number.isFinite(scale) || scale<=0) return [];
    const x0=(width-(right-left)*scale)/2, y0=(height-(bottom-top)*scale)/2;
    return rows.map(r=>({name:r.name,x:x0+(r.x-left)*scale,y:y0+(r.y-top)*scale,
        width:r.width*scale,height:r.height*scale}));
}
// Read each live QML screen once per batch. Preserve the centre tie-break
// and the handling of unavailable individual rows. Duplicate valid names
// cannot establish a unique output identity, even when geometry differs.
function windowOutputTopology(screens) {
    if (!Array.isArray(screens) || screens.length > 128) return null;
    const rows=[], names=new Set();
    for (const screen of screens) {
        if (!screen) continue;
        const name=screen.name, x=screen.x, y=screen.y, width=screen.width, height=screen.height;
        if (typeof name !== "string" || !name || name.length>128
                || /[\x00-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(name)) continue;
        // Geometry may be temporarily unavailable during hotplug. It cannot
        // make another live object with the same identity unambiguous.
        if (names.has(name)) return null;
        names.add(name);
        if (![x,y,width,height].every(Number.isFinite) || width<=0 || height<=0) continue;
        const right=x+width, bottom=y+height;
        if (![right,bottom].every(Number.isFinite)) continue;
        rows.push({name:name,left:x,top:y,right:right,bottom:bottom});
    }
    return rows;
}

function inferWindowOutput(g, topology) {
    const rect=validGeometry(g);
    if (!rect || !topology) return "";
    const right=rect.x+rect.width, bottom=rect.y+rect.height;
    const cx=rect.x+rect.width/2, cy=rect.y+rect.height/2;
    if (![right,bottom,cx,cy].every(Number.isFinite)) return "";
    let best="", area=0, centered=false, ambiguous=false;
    for (const s of topology) {
        const w=Math.max(0, Math.min(right,s.right)-Math.max(rect.x,s.left));
        const h=Math.max(0, Math.min(bottom,s.bottom)-Math.max(rect.y,s.top));
        const overlap=w*h;
        if (!Number.isFinite(overlap) || overlap<=0) continue;
        const contains=cx>=s.left && cx<s.right && cy>=s.top && cy<s.bottom;
        if (overlap>area || (overlap===area && contains && !centered)) {
            best=s.name; area=overlap; centered=contains; ambiguous=false;
        } else if (overlap===area && contains===centered) {
            ambiguous=true;
        }
    }
    return ambiguous ? "" : best;
}

function outputForGeometry(g, screens) {
    return inferWindowOutput(g, windowOutputTopology(screens));
}

// Snapshots are read-only. Share resolved rows and copy the array only when
// an output needs inference or normalization from null to the empty string.
function windowsWithOutputs(windows, screens) {
    let result = windows;
    let topology;
    for (let i = 0; i < windows.length; ++i) {
        const row = windows[i];
        if (row.output) continue;
        if (row.geometry && topology === undefined) topology = windowOutputTopology(screens);
        const output = row.geometry ? inferWindowOutput(row.geometry, topology) : "";
        if (output === row.output) continue;
        if (result === windows) result = windows.slice();
        result[i] = Object.assign({}, row, {output: output});
    }
    return result;
}

// Dock semantics: only a single currently active, explicitly minimizable window
// may be minimized. Multi-window apps cycle; unsupported backends just focus.
// A dock belongs to a named output, not a position: mirrored or overlapping
// outputs may share their origin. A retired/ambiguous target must not redirect
// an action to the first screen. Keep the unnamed legacy global path explicit.
function dockOutput(screens, rect, name) {
    if (name === undefined && !rect) return "";
    const topology = windowOutputTopology(screens);
    if (!topology) return null;
    if (name !== undefined) {
        return topology.some(row => row.name === name) ? name : null;
    }
    const matches = topology.filter(row => row.left === rect.x && row.top === rect.y);
    return matches.length === 1 ? matches[0].name : null;
}

function dockAction(windows, appId, output, capabilities) {
    const {row, count} = windowSelection(windows, appId, output);
    if (!row) return null;
    if (count === 1 && row.active && (!output || row.output === output)
            && row.minimized === false && row.minimizable !== false && capabilities.includes("window-minimize"))
        return {verb: "minimize", row: row};
    return capabilities.includes("window-focus") ? {verb: "activate", row: row} : null;
}

// Only the active application can establish current output expansion. A window
// on another workspace, a minimized window or an unknown state cannot hide UI.
function activeWindowState(windows, output) {
    const row = windows.find(w => w.active === true && w.minimized !== true && w.output === output);
    if (!row || !output) return {expanded:false, fullscreen:false};
    return {expanded:row.maximized === true || row.fullscreen === true, fullscreen:row.fullscreen === true};
}

function actionCapability(verb) {
    const caps = {activate:"window-focus",close:"window-close",minimize:"window-minimize",restore:"window-minimize",maximize:"window-maximize",unmaximize:"window-maximize",fullscreen:"window-fullscreen",unfullscreen:"window-fullscreen","snap-left":"window-snap-left","snap-right":"window-snap-right","move-workspace":"window-move-workspace"};
    return Object.prototype.hasOwnProperty.call(caps,verb) ? caps[verb] : "";
}
function canWindowAction(row, verb, caps) {
    if (!row || !actionCapability(verb) || !caps.includes(actionCapability(verb))) return false;
    const flags={close:"closeable",minimize:"minimizable",restore:"minimizable",maximize:"maximizable",unmaximize:"maximizable",fullscreen:"fullscreenable",unfullscreen:"fullscreenable"};
    return !flags[verb] || row[flags[verb]] !== false;
}
function decodeDisplays(v) {
    const integerBuffer = ["kwin","labwc","marshmallow"].includes(v.backend);
    if (!v.capabilities.includes("display-details") || !(integerBuffer || ["hyprland","niri"].includes(v.backend))) return null;
    // An invalid output inventory cannot authorize display details. Keep windows usable.
    if (v.outputs.some(name=>typeof name!=="string" || !name) || new Set(v.outputs).size!==v.outputs.length) return null;
    return decodeDisplayRows(v.displays,v.outputs,integerBuffer);
}
function decodeDisplayService(v) {
    if (!v || v.version !== 1 || v.kind !== "display" || v.ok !== true) return null;
    return decodeDisplayRows(v.displays,null,true);
}
function decodeDisplayRows(displays,outputs,integerBuffer) {
    if (!Array.isArray(displays) || displays.length > 128) return null;
    const names = new Set(), rows = [];
    for (const row of displays) {
        if (!row || typeof row.name !== "string" || !row.name || row.name.length > 128
                || /[\x00-\x1f\x7f]/.test(row.name) || names.has(row.name) || (outputs !== null && !outputs.includes(row.name))
                || ![row.width,row.height].every(n=>Number.isInteger(n) && n>=1 && n<=65535)
                || !Number.isFinite(row.scale) || row.scale<0.1 || row.scale>16
                || !Number.isFinite(row.refreshHz) || row.refreshHz<0.1 || row.refreshHz>1000
                || !["normal","90","180","270","flipped","flipped-90","flipped-180","flipped-270"].includes(row.transform)) return null;
        names.add(row.name);
        if (integerBuffer && (row.scaleKind !== "integer-buffer" || !Number.isInteger(row.scale))) return null;
        if (!integerBuffer && row.scaleKind !== undefined) return null;
        const normalized={name:row.name,width:row.width,height:row.height,scale:row.scale,refreshHz:row.refreshHz,transform:row.transform};
        if (integerBuffer) normalized.scaleKind="integer-buffer";
        rows.push(normalized);
    }
    return rows;
}
// The independent Wayland feed establishes the live output topology. Use
// compositor-specific fractional scale only when the reported mode agrees.
// Auxiliary records have flat, primitive fields. Preserve the published
// list identity when the compositor reports unrelated window changes.
// The decoded app summary contains sorted IDs and a flat count map.
function sameAppIds(a, b) {
    return a === b || (a.length === b.length && a.every((id, i) => id === b[i]));
}
function sameAppCounts(a, b) {
    if (a === b) return true;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length
        && keys.every(id => Object.prototype.hasOwnProperty.call(b, id) && a[id] === b[id]);
}

function sameRows(a,b) {
    if (a === b) return true;
    if (!Array.isArray(a) || !Array.isArray(b) || a.length !== b.length) return false;
    for (let i=0;i<a.length;i++) {
        const keys=Object.keys(a[i]);
        if (keys.length!==Object.keys(b[i]).length
                || keys.some(key=>!Object.prototype.hasOwnProperty.call(b[i],key) || a[i][key]!==b[i][key])) return false;
    }
    return true;
}
function mergeDisplayRows(native,wayland) {
    if (wayland === null) return native;
    return wayland.map(row=>{
        const match=native.find(n=>n.name===row.name && n.width===row.width && n.height===row.height
            && n.transform===row.transform && Math.abs(n.refreshHz-row.refreshHz)<0.05);
        // A standard integer-buffer row is fresher than another integer
        // buffer sample from the window adapter; only prefer native UI scale.
        return match && match.scaleKind !== "integer-buffer" ? match : row;
    });
}
// Decimal identifiers cross the Rust/JavaScript boundary without rounding or aliases.
function validU64(raw, allowZero) {
    return typeof raw === "string" && /^(0|[1-9][0-9]{0,19})$/.test(raw)
        && (allowZero || raw !== "0") && (raw.length < 20 || raw <= "18446744073709551615");
}
function validWorkspaceRef(id, backend) {
    if (typeof id !== "string") return false;
    if (backend === "hyprland") return /^hyprland:[1-9][0-9]{0,3}$/.test(id);
    // Plain numbers with one display; with several each names its display.
    if (backend === "ext-toplevel") return /^marshmallow:[1-9]$/.test(id);
    if (backend === "marshmallow") return /^marshmallow:([A-Za-z0-9._-]{1,48}:)?[1-9]$/.test(id);
    return backend === "niri" && id.startsWith("niri:") && validU64(id.slice(5), true);
}
function decodeWorkspaces(v) {
    const marshmallowWorkspaces = v.backend === "ext-toplevel" || v.backend === "marshmallow";
    if (!v.capabilities.includes("workspace-list") || !(marshmallowWorkspaces || ["hyprland","niri"].includes(v.backend))
            || !Array.isArray(v.workspaces) || v.workspaces.length > 4096) return null;
    const ids = new Set(), outputs = new Set();
    // Marshmallow: nine numbered rows with no display, or nine per display.
    const perDisplay = marshmallowWorkspaces && v.workspaces.length > 0
        && v.workspaces[0] && v.workspaces[0].output !== null;
    if (perDisplay && v.backend !== "marshmallow") return null;
    const displayRows = new Map();
    let focused = false;
    const rows = [];
    for (const row of v.workspaces) {
        if (!row || !validWorkspaceRef(row.id,v.backend) || ids.has(row.id) || !validWorkspace(row.index)
                || (v.backend === "hyprland" && row.id !== "hyprland:" + row.index)
                || (v.backend === "niri" && row.index > 255)
                || (marshmallowWorkspaces && !perDisplay && (row.id !== "marshmallow:" + row.index
                    || row.name !== String(row.index) || row.output !== null || row.active !== row.focused))
                || (perDisplay && (typeof row.output !== "string" || row.id !== "marshmallow:" + row.output + ":" + row.index
                    || row.name !== String(row.index) || (row.focused && !row.active)))
                || typeof row.name !== "string" || row.name.length > 256
                || !(row.output === null || (typeof row.output === "string" && row.output.length > 0))
                || typeof row.active !== "boolean" || typeof row.focused !== "boolean"
                || (row.focused && (!row.active || focused))
                || (row.active && row.output !== null && outputs.has(row.output))) return null;
        ids.add(row.id);
        if (row.active && row.output !== null) outputs.add(row.output);
        if (row.focused) focused = true;
        if (perDisplay) {
            const display = displayRows.get(row.output) || {count:0, active:0};
            display.count += 1;
            display.active += row.active ? 1 : 0;
            displayRows.set(row.output, display);
        }
        rows.push({id:row.id,index:row.index,name:row.name,output:row.output,active:row.active,focused:row.focused});
    }
    if (marshmallowWorkspaces && !perDisplay && (rows.length !== 9 || !focused)) return null;
    if (perDisplay && (!focused || displayRows.size > 32
            || Array.from(displayRows.values()).some(display => display.count !== 9 || display.active !== 1))) return null;
    return rows;
}
function activeWorkspaceLabel(rows, output) {
    const row = (rows || []).find(w => w.active && w.output === output)
        || (rows || []).find(w => w.focused && w.output === null);
    return row ? (row.name || String(row.index)) : "";
}
function orderedWorkspaces(rows, output) {
    return rows.slice().sort((a,b) => Number(b.output === output) - Number(a.output === output)
        || String(a.output || "").localeCompare(String(b.output || "")) || a.index-b.index || a.id.localeCompare(b.id));
}
function workspaceFilterRows(windows,id) {
    return id === "" ? windows : windows.filter(row=>row.workspaceRef===id);
}
function workspaceLabel(row,workspaces) {
    const workspace = row && workspaces.find(ws=>ws.id===row.workspaceRef);
    return workspace ? (workspace.name || String(workspace.index)) : "";
}
// Index only the current snapshot; preserve unique endpoint checks and order.
function workspaceDestinationRows(row,workspaces,caps) {
    if (!row || !caps.includes("window-move-workspace-ref") || typeof row.workspaceRef !== "string") return [];
    const counts = new Map();
    for (const ws of workspaces) {
        const id = ws.id;
        counts.set(id,(counts.get(id)||0)+1);
    }
    if (counts.get(row.workspaceRef)!==1) return [];
    const result=[];
    for (const ws of workspaces) {
        const id=ws.id;
        if (id!==row.workspaceRef && counts.get(id)===1 && sameMarshmallowDisplay(workspaces,row.workspaceRef,id))
            result.push({id:id,label:(ws.name || String(ws.index)) + (ws.output ? " · " + ws.output : "")});
    }
    return result;
}

// The first matching label is intentional: workspaceLabel uses find().
function workspaceLabels(workspaces) {
    const labels=new Map();
    for (const ws of workspaces) {
        const id=ws.id;
        if (!labels.has(id)) labels.set(id,ws.name || String(ws.index));
    }
    return labels;
}
function indexedWorkspaceLabel(row,labels) {
    return row && labels.has(row.workspaceRef) ? labels.get(row.workspaceRef) : "";
}

function canFocusWorkspace(rows,id,caps) {
    return caps.includes("workspace-focus") && rows.some(row=>row.id===id && !row.focused);
}
function canMoveToWorkspace(row,rows,id,caps) {
    return !!row && caps.includes("window-move-workspace-ref") && typeof row.workspaceRef === "string" && row.workspaceRef !== id
        && rows.filter(workspace=>workspace.id===row.workspaceRef).length === 1
        && rows.filter(workspace=>workspace.id===id).length === 1
        && sameMarshmallowDisplay(rows,row.workspaceRef,id);
}
// Marshmallow moves a window between workspaces of the display it is on;
// other backends may move it to another display's workspace.
function sameMarshmallowDisplay(workspaces,from,to) {
    if (typeof from !== "string" || !from.startsWith("marshmallow:")) return true;
    const source = workspaces.find(ws=>ws.id===from), target = workspaces.find(ws=>ws.id===to);
    return !!source && !!target && source.output === target.output;
}
function validWorkspace(value) {
    return Number.isInteger(value) && value >= 1 && value <= 9999;
}
function canMoveWorkspace(row, target, caps) {
    return canWindowAction(row, "move-workspace", caps) && validWorkspace(target)
        && row.workspace !== target;
}
function workspaceTarget(text) {
    return typeof text === "string" && /^[1-9][0-9]{0,3}$/.test(text) ? Number(text) : null;
}
function layoutActions(row,caps) {
    if (!row) return [];
    const choices=[];
    if (typeof row.minimized === "boolean") choices.push([row.minimized?"restore":"minimize",row.minimized?"창 복원":"최소화"]);
    if (typeof row.maximized === "boolean" && row.fullscreen !== true) choices.push([row.maximized?"unmaximize":"maximize",row.maximized?"크기 복원":"최대화"]);
    if (typeof row.fullscreen === "boolean") choices.push([row.fullscreen?"unfullscreen":"fullscreen",row.fullscreen?"전체화면 해제":"전체화면"]);
    if (row.fullscreen !== true && row.minimized !== true) choices.push(["snap-left","왼쪽 절반"],["snap-right","오른쪽 절반"]);
    return choices.filter(choice=>canWindowAction(row,choice[0],caps));
}

// Capture the explicit layout verb and window identity at press time, never
// dispatch a different selection or reverse a state that has since changed.
function layoutTarget(row, verb, caps) {
    if (!row || typeof row.id !== "string" || !row.id || typeof row.appId !== "string"
            || !layoutActions(row,caps).some(choice=>choice[0]===verb)) return null;
    return {id:row.id,appId:row.appId,verb:verb};
}
function layoutTargetMatches(target, row, caps) {
    return !!target && !!row && target.id===row.id && target.appId===row.appId
        && layoutActions(row,caps).some(choice=>choice[0]===target.verb);
}

// Semantic actions are idempotent (show, never toggle). The compositor owns
// recognition, lock-screen policy and gesture cancellation.
function gesturePlan(action) {
    switch (action) {
    case "apps": case "windows": case "controls": return {kind:"page",page:action};
    case "dock": return {kind:"dock"};
    case "dismiss": return {kind:"close"};
    default: return null;
    }
}

function connectionFailure(code) {
    switch (code) {
    case "window-protocol-unavailable": return "컴포지터의 창 관리 프로토콜 또는 접근 권한을 확인하세요.";
    case "invalid-session-or-response": return "컴포지터의 세션 정보 또는 응답이 올바르지 않습니다.";
    case "adapter-unimplemented": return "이 컴포지터의 창 관리 어댑터는 지원되지 않습니다.";
    case "invalid-override": return "설정한 컴포지터 이름이 올바르지 않습니다.";
    default: return "컴포지터 연결이 끊겼습니다. 다시 연결하는 중입니다.";
    }
}
function nextRestartDelay(delay, minimum, maximum) {
    return Math.max(minimum, Math.min(maximum, delay * 2));
}
function actionResult(value, count) {
    if (!value || value.version !== 1 || typeof value.ok !== "boolean" || !Number.isInteger(value.completed) || value.completed < 0 || value.completed > count || (value.ok && value.completed !== count)) return null;
    if (value.ok) return {ok:true,message:""};
    const reasons = {"window-closed":"대상 창이 이미 닫혔습니다.","unsupported-action":"이 컴포지터에서 지원하지 않는 작업입니다.","unsupported-window-action":"이 창에서는 지원하지 않는 작업입니다.","disconnected":"컴포지터 연결이 끊겼습니다.","invalid-action":"창 작업 요청이 올바르지 않습니다.","dispatch-failed":"컴포지터가 창 작업 요청을 처리하지 못했습니다.","busy":"다른 창 작업이 진행 중입니다. 완료된 뒤 다시 시도하세요.","worker-unavailable":"창 작업 도구를 사용할 수 없습니다. 다시 연결한 뒤 시도하세요.","stale-session":"컴포지터 연결이 변경되었습니다. 창을 다시 선택하세요.","workspace-unavailable":"작업공간이 사라졌습니다. 다시 선택하세요."};
    const reason = Object.prototype.hasOwnProperty.call(reasons,value.error) ? reasons[value.error] : "창 작업을 완료하지 못했습니다.";
    return {ok:false,message:reason + (value.completed > 0 ? " (" + value.completed + "/" + count + "개 요청 전달됨)" : "")};
}

function radioService(verb) {
    if (["wifi","wifi-connect","wifi-join-secure","wifi-join-hidden","vpn-connect","vpn-disconnect"].includes(verb)) return "network";
    if (["bluetooth","bt-connect","bt-disconnect"].includes(verb)) return "bluetooth";
    return verb === "power-profile" ? "power-profiles" : "";
}
// Secured Wi-Fi join. The passphrase is checked here and in the daemon, and
// travels only in the daemon request: it is never part of a pending setting,
// a queue entry, a result or a message.
function utf8Length(text) {
    let length = 0;
    for (const ch of String(text)) {
        const code = ch.codePointAt(0);
        length += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    }
    return length;
}
// WPA-PSK/SAE: 8 to 63 bytes without control characters, or 64 hex digits.
function wifiPasswordProblem(password) {
    if (typeof password !== "string" || password === "") return "empty";
    if (/^[0-9a-fA-F]{64}$/.test(password)) return "";
    if (/[\x00-\x1f\x7f-\x9f]/.test(password)) return "invalid";
    const length = utf8Length(password);
    return length < 8 ? "short" : length > 63 ? "long" : "";
}
function validWifiPassword(password) { return wifiPasswordProblem(password) === ""; }
// The scanned network a join names; no password field.
// Filter only the existing scan snapshot. Preserve BSSID and order;
// connection eligibility and security collision checks use the full list.
function nearbyWifiBand(row) {
    return row && ["2.4","5","6"].includes(row.band) ? row.band : "";
}
function nearbyWifiBandOptions(rows) {
    const bands = ["2.4","5","6"].filter(band => rows.some(row => nearbyWifiBand(row) === band));
    if (!bands.length) return [];
    if (rows.some(row => !nearbyWifiBand(row))) bands.push("unknown");
    return bands;
}
// Saved profiles use exact names for actions; normalization is search-only.
function savedWifiFilter(rows, query) {
    const needle = String(query || "").normalize("NFKC").toLowerCase().trim();
    return (Array.isArray(rows) ? rows : []).filter(row => row && typeof row.name === "string"
        && row.name !== "" && row.name.normalize("NFKC").toLowerCase().includes(needle));
}
function savedWifiTarget(rows, candidate) {
    if (!Array.isArray(rows) || !candidate || typeof candidate.name !== "string"
            || candidate.name === "" || typeof candidate.active !== "boolean") return null;
    const matches = rows.filter(row => row && row.name === candidate.name);
    if (matches.length !== 1) return null;
    const row = matches[0];
    return row.active === candidate.active && row.disconnectId === candidate.disconnectId ? row : null;
}
function nearbyWifiFilter(rows, band, query) {
    const needle = String(query || "").normalize("NFKC").toLowerCase().trim();
    return rows.filter(row => (!band || (band === "unknown" ? !nearbyWifiBand(row) : nearbyWifiBand(row) === band))
        && String(row.name || "").normalize("NFKC").toLowerCase().includes(needle));
}

function wifiJoinSetting(row) {
    if (!row || typeof row.name !== "string" || typeof row.bssid !== "string" || row.name === ""
            || utf8Length(row.name) > 32 || /[\x00-\x1f\x7f-\x9f]/.test(row.name)
            || !/^(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}$/.test(row.bssid)) return null;
    return {name: row.name, bssid: row.bssid.toUpperCase()};
}
// A hidden network the user names: SSID (1 to 32 UTF-8 bytes, no control
// characters) and the security they chose. No password field.
const hiddenWifiSecurities = ["personal", "wpa3", "open"];
function hiddenWifiNameProblem(name) {
    if (typeof name !== "string" || name === "") return "empty";
    if (/[\x00-\x1f\x7f-\x9f]/.test(name)) return "invalid";
    return utf8Length(name) > 32 ? "long" : "";
}
function hiddenWifiSetting(name, security) {
    if (hiddenWifiNameProblem(name) !== "" || !hiddenWifiSecurities.includes(security)) return null;
    return {name: name, security: security};
}
// Saved NetworkManager VPN profile UUIDs, as the daemon reports them.
const vpnUuidPattern = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;
const vpnStates = ["inactive", "activating", "active", "deactivating"];
function validDeviceSetting(verb, setting) {
    if (verb === "wifi-join-hidden") {
        const valid = !!setting && typeof setting === "object" && hiddenWifiSetting(setting.name, setting.security);
        return !!valid && Object.keys(setting).length === 2;
    }
    if (verb === "wifi-join-secure") {
        const valid = wifiJoinSetting(setting);
        return !!valid && Object.keys(setting).length === 2 && valid.bssid === setting.bssid;
    }
    if (typeof setting !== "string") return false;
    if (verb === "power-profile") return ["power-saver","balanced","performance"].includes(setting);
    if (verb === "wifi-connect") return setting.length > 0 && setting.length <= 256 && !/[\x00-\x1f\x7f]/.test(setting);
    if (verb === "vpn-connect" || verb === "vpn-disconnect") return vpnUuidPattern.test(setting);
    if (verb === "bt-connect" || verb === "bt-disconnect") return /^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$/.test(setting);
    return ["wifi","bluetooth"].includes(verb) && ["on","off"].includes(setting);
}
const wifiJoinMessages = {
    "wrong-password": "암호가 맞지 않습니다. 확인하고 다시 입력하세요.",
    "auth-timeout": "인증 시간이 초과되었습니다. 암호와 신호 세기를 확인하세요.",
    timeout: "연결 시간이 초과되었습니다. 새로 만든 설정은 지웠습니다.",
    "join-failed": "Wi-Fi에 연결하지 못했습니다. 새로 만든 설정은 지웠습니다.",
    "unsupported-security": "이 보안 방식은 아직 지원하지 않습니다.",
    "profile-exists": "이미 저장된 네트워크입니다. 저장된 목록에서 연결하세요.",
    "cleanup-failed": "연결하지 못했고 새로 만든 Wi-Fi 설정을 지우지 못했습니다. 저장된 네트워크 목록을 확인하세요.",
    "target-unavailable": "선택한 Wi-Fi가 보이지 않습니다. 다시 검색하세요.",
    "ambiguous-target": "선택한 Wi-Fi를 하나로 특정할 수 없습니다. 다시 검색하세요.",
    rejected: "NetworkManager가 연결 요청을 거부했습니다. 권한을 확인하세요.",
    unconfirmed: "연결 결과를 확인하지 못했습니다. 잠시 뒤 목록을 확인하세요.",
    "invalid-action": "Wi-Fi 이름이나 암호 형식이 올바르지 않습니다.",
    "not-found": "네트워크를 찾지 못했습니다. 새로 만든 설정은 지웠습니다. 다시 검색하세요."
};
// A hidden network has no scanned row: the same reasons, worded for a name.
const hiddenWifiJoinMessages = {
    "not-found": "이 이름의 네트워크를 찾지 못했습니다. 이름과 보안 방식을 확인하세요. 새로 만든 설정은 지웠습니다.",
    "join-failed": "숨겨진 네트워크에 연결하지 못했습니다. 이름과 보안 방식을 확인하세요. 새로 만든 설정은 지웠습니다.",
    "security-mismatch": "이 이름의 네트워크는 선택한 보안 방식을 쓰지 않습니다. 보안 방식을 확인하세요.",
    "unsupported-security": "이 네트워크의 보안 방식은 아직 지원하지 않습니다. 회사·학교용(802.1X)은 지원하지 않습니다.",
    "profile-exists": "이미 저장된 네트워크입니다. 저장된 네트워크 목록에서 연결하세요.",
    "no-device": "Wi-Fi 장치를 찾을 수 없습니다.",
    "ambiguous-device": "Wi-Fi 장치가 여러 개라 연결할 장치를 정할 수 없습니다.",
    "invalid-action": "네트워크 이름이나 암호 형식이 올바르지 않습니다."
};
// Saved NetworkManager VPN and WireGuard profiles, read by the daemon. Rows
// are addressed by UUID; the name is display text and may repeat.
function decodeVpnProfiles(rows) {
    if (!Array.isArray(rows) || rows.length > 64) return null;
    const seen = new Set();
    const result = [];
    for (const row of rows) {
        if (!row || typeof row !== "object" || Array.isArray(row) || typeof row.uuid !== "string" || !vpnUuidPattern.test(row.uuid)
                || seen.has(row.uuid) || typeof row.name !== "string" || row.name === "" || [...row.name].length > 256
                || /[\x00-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/.test(row.name)
                || typeof row.kind !== "string" || !/^[a-z0-9_-]{1,64}$/.test(row.kind) || !vpnStates.includes(row.state)) return null;
        seen.add(row.uuid);
        result.push({uuid: row.uuid, name: row.name, kind: row.kind, state: row.state});
    }
    return result;
}
function vpnKindLabel(kind) {
    const labels = {openvpn: "OpenVPN", wireguard: "WireGuard", vpnc: "Cisco VPN", openconnect: "OpenConnect",
        l2tp: "L2TP", pptp: "PPTP", strongswan: "IPsec", libreswan: "IPsec", fortisslvpn: "FortiSSL", sstp: "SSTP"};
    return Object.prototype.hasOwnProperty.call(labels, kind) ? labels[kind] : "VPN";
}
// The row a tap meant, only while it still shows the same state.
function vpnTarget(rows, candidate) {
    if (!Array.isArray(rows) || !candidate || typeof candidate.uuid !== "string") return null;
    return rows.find(row => row && row.uuid === candidate.uuid && row.state === candidate.state) || null;
}
// Connect an idle profile; disconnect (or cancel) one that is up or starting.
function vpnVerb(row) {
    if (!row) return "";
    return row.state === "inactive" ? "vpn-connect" : ["active", "activating"].includes(row.state) ? "vpn-disconnect" : "";
}
const vpnSettingsHint = " 배포판의 네트워크 설정 도구에서 확인하세요.";
const vpnMessages = {
    "no-secrets": "VPN 비밀번호나 인증 정보가 필요합니다. 비밀번호를 저장하거나 그곳에서 연결하도록" + vpnSettingsHint,
    "login-failed": "VPN 로그인에 실패했습니다. 계정 정보를" + vpnSettingsHint,
    "vpn-timeout": "VPN 서버가 응답하지 않아 연결하지 못했습니다.",
    "service-failed": "VPN 플러그인을 시작하지 못했습니다. 해당 VPN 플러그인이 설치되어 있는지" + vpnSettingsHint,
    "dependency-failed": "VPN이 사용할 기본 네트워크가 연결되어 있지 않습니다.",
    "vpn-failed": "VPN에 연결하지 못했습니다. 프로필 설정을" + vpnSettingsHint,
    timeout: "제한 시간 안에 연결되지 않았습니다. 아직 연결 중이면 목록에서 취소할 수 있습니다.",
    "target-unavailable": "선택한 VPN 프로필을 찾을 수 없습니다. 목록을 다시 확인하세요.",
    rejected: "NetworkManager가 VPN 요청을 거부했습니다. 권한과 네트워크 연결을 확인하세요.",
    unavailable: "NetworkManager에 연결할 수 없습니다.",
    expired: "VPN 요청이 만료되었습니다. 다시 시도하세요.",
    unconfirmed: "VPN 상태를 확인하지 못했습니다. 잠시 뒤 목록을 확인하세요.",
    "invalid-action": "VPN 요청 형식이 올바르지 않습니다."
};
function vpnResultMessage(verb, error) {
    if (Object.prototype.hasOwnProperty.call(vpnMessages, error)) return vpnMessages[error];
    return verb === "vpn-disconnect" ? "VPN 연결을 끊지 못했습니다." : vpnMessages["vpn-failed"];
}

// The daemon verifies the exact raw backlight level; coarse hardware need
// not report the requested percentage exactly. Validate the observed state.
function backlightResult(record) {
    if (!record || record.version !== 1 || record.kind !== "device-action" || record.service !== "backlight"
            || typeof record.ok !== "boolean" || typeof record.error !== "string" || record.ok !== (record.error === "")) return null;
    const v = record.value;
    if (v === null) return record.ok ? null : {ok:false,value:null,message:"화면 밝기를 변경하지 못했습니다."};
    if (!v || typeof v !== "object" || Array.isArray(v) || typeof v.brightnessControl !== "boolean"
            || !(v.brightness === null || (Number.isInteger(v.brightness) && v.brightness >= 0 && v.brightness <= 100))) return null;
    if (record.ok && (v.brightness === null || !v.brightnessControl)) return null;
    return {ok:record.ok,value:{brightness:v.brightness,brightnessControl:v.brightnessControl},
            message:record.ok ? "" : "화면 밝기를 변경하지 못했습니다."};
}

function radioResult(record, verb, setting) {
    const service = radioService(verb);
    if (!service || !record || record.version !== 1 || record.kind !== "device-action" || record.service !== service || typeof record.ok !== "boolean" || !validDeviceSetting(verb,setting)) return null;
    const decoded = decodeDevice({version:1,kind:"device",service:service,ok:record.value !== null,value:record.value});
    if (!decoded) return null;
    const state = decoded.value && decoded.value[verb];
    if (record.ok && verb === "power-profile" && (!decoded.value || decoded.value.powerProfile !== setting)) return null;
    if (record.ok && verb === "wifi-connect") {
        const wifi = decoded.value && decoded.value.wifi;
        if (!wifi || !wifi.enabled) return null;
        // Older daemons only acknowledged the displayed profile. An explicit
        // confirmation always wins, including when it contradicts that name.
        const confirmed = Object.prototype.hasOwnProperty.call(record, "confirmedProfile")
            ? record.confirmedProfile : wifi.name;
        if (confirmed !== setting) return null;
    }
    if (verb === "vpn-connect" || verb === "vpn-disconnect") {
        const rows = record.value && decodeVpnProfiles(record.value.vpn);
        const row = rows ? rows.find(item => item.uuid === setting) : null;
        // Success is the daemon's own observation of this profile.
        if (record.ok && (!row || row.state !== (verb === "vpn-connect" ? "active" : "inactive"))) return null;
        if (typeof record.error !== "string") return null;
        return {ok:record.ok,value:decoded.value,error:record.ok ? "" : Object.prototype.hasOwnProperty.call(vpnMessages,record.error) ? record.error : "failed",
                message:record.ok ? "" : vpnResultMessage(verb, record.error)};
    }
    if (record.ok && ["wifi-join-secure","wifi-join-hidden"].includes(verb) && (!decoded.value || (decoded.value.wifi && decoded.value.wifi.enabled) !== true || decoded.value.wifi.name !== setting.name)) return null;
    if (record.ok && ["bt-connect","bt-disconnect"].includes(verb) && (!decoded.value || !decoded.value.btDevices.some(row => row.address.toUpperCase() === setting.toUpperCase() && row.connected === (verb === "bt-connect")))) return null;
    if (record.ok && ["wifi","bluetooth"].includes(verb) && (!state || record.value.radioControl !== true || state.enabled !== (setting === "on") || (verb === "wifi" && record.value.radioSetting !== (setting === "on")) || (setting === "on" && state.blocked === true))) return null;
    if (verb === "power-profile") {
        const messages = {"target-unavailable":"선택한 전원 모드를 사용할 수 없습니다.", rejected:"전원 모드 변경 권한 또는 시스템 상태를 확인하세요.",
            unavailable:"전원 모드 서비스 연결을 확인하세요.", expired:"전원 모드 변경 요청이 만료되었습니다.", unconfirmed:"전원 모드 변경 결과를 확인하지 못했습니다."};
        return {ok:record.ok,value:decoded.value,message:record.ok ? "" : Object.prototype.hasOwnProperty.call(messages,record.error)
            ? messages[record.error] : "전원 모드를 변경하지 못했습니다. 다시 시도하세요."};
    }
    const messages = {"target-unavailable":"저장된 연결 대상을 찾을 수 없습니다.","ambiguous-target":"동일한 이름 또는 주소의 연결이 여러 개입니다.",blocked:"무선 차단 스위치나 비행기 모드를 확인하세요.",rejected:"무선 제어 권한 또는 시스템 상태를 확인하세요.","ambiguous-adapter":"블루투스 어댑터를 하나로 특정할 수 없습니다.",unavailable:"무선 서비스 연결을 확인하세요.",expired:"무선 요청이 만료되었습니다.",unconfirmed:"무선 설정 결과를 확인하지 못했습니다."};
    const joining = ["wifi-join-secure","wifi-join-hidden"].includes(verb);
    if (joining) Object.assign(messages, wifiJoinMessages);
    if (verb === "wifi-join-hidden") Object.assign(messages, hiddenWifiJoinMessages);
    const known = Object.prototype.hasOwnProperty.call(messages,record.error);
    return {ok:record.ok,value:decoded.value,error:record.ok ? "" : known ? record.error : "failed",
            message:record.ok ? "" : known ? messages[record.error] : joining ? "Wi-Fi에 연결하지 못했습니다." : "무선 제어를 완료하지 못했습니다."};
}

/* Resolve one current window from the complete, unfiltered list. A native
 * active flag is authoritative even if every row is inactive. Plasma's
 * WindowsRunner lacks that flag; its 0_UUID identifies the same native
 * window as the captured TaskManager UUID. Only use app identity as a last
 * resort when exactly one window matches. Never guess among siblings. */
function currentWindowId(rows, previousKey, activeAppId) {
    const uniqueId = matches => matches.length === 1 && matches[0].id !== undefined
        ? String(matches[0].id) : "";
    const active = rows.filter(row => row.active === true);
    if (active.length || rows.some(row => typeof row.active === "boolean")) return uniqueId(active);
    function uuid(value) {
        const match = /^(?:0_)?(?:\{([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})\}|([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}))$/i.exec(String(value || ""));
        return match ? (match[1] || match[2]).toLowerCase() : "";
    }
    const key = uuid(previousKey);
    if (key) return uniqueId(rows.filter(row => uuid(row.id) === key));
    const normalize = value => String(value || "").toLowerCase().replace(/\.desktop$/, "");
    const app = normalize(activeAppId);
    if (!app) return "";
    return uniqueId(rows.filter(row => [row.appId, row.icon].some(value => {
        const id = normalize(value);
        return id !== "" && (id === app || app.endsWith("." + id) || id.endsWith("." + app));
    })));
}

// Only live, verified logind observations may advertise power actions.
// A positive lock hint is sufficient to forbid an inhibitor, not to
// authorize any privileged operation. Managed sessions require fresh state.
function idleSessionAllowed(lifecycle,managed,lockState,pending) {
    if (["secure","pending"].includes(lockState) || pending) return false;
    if (lifecycle === null || lifecycle === undefined) return managed !== true;
    return lifecycle.active === true && lifecycle.preparingForSleep === false && lifecycle.lockedHint === false;
}
// Recording shares the session boundary already used by idle inhibition.
// Legacy Plasma sessions retain their existing opt-in behavior.
function clipboardSessionAllowed(standalone, lifecycle, managed, lockState, pending) {
    return standalone !== true || idleSessionAllowed(lifecycle, managed, lockState, pending);
}
function validPowerCapabilities(p) {
    return !!p && typeof p === "object" && !Array.isArray(p) && p.sessionVerified === true && p.available === true
        && ["suspend", "reboot", "powerOff"].every(key => typeof p[key] === "boolean");
}
function powerActions(p) {
    if (!validPowerCapabilities(p)) return [];
    return (p.reboot ? ["reboot"] : []).concat(p.powerOff ? ["poweroff"] : []);
}

// A blocked capability offers an explanation, never permission to execute.
// A live device snapshot supersedes the startup probe, including revocation.
function blockedPowerActions(p, startup) {
    if (p != null && !validPowerCapabilities(p)) return [];
    const rows = p == null ? startup : p.sessionBlocked;
    if (!Array.isArray(rows) || rows.length > 2 || !rows.every(k => k === "poweroff" || k === "reboot")) return [];
    return [...new Set(rows)];
}

// Keep only presentation data in the panel. Never retain process IDs or
// details of another session, and never infer consent from missing fields.
function powerReview(value, kind) {
    if (!value || !["poweroff", "reboot"].includes(kind) || value.action !== kind || value.enforced !== true
            || !["allowed","blocked","delayed","truncated"].every(key => typeof value[key] === "boolean")
            || !Array.isArray(value.inhibitors) || value.inhibitors.length > 64) return null;
    const rows = [];
    const safe = (s, limit) => typeof s === "string"
        ? s.slice(0,limit).replace(/[\u0000-\u001f\u007f-\u009f\u200e\u200f\u2028-\u202e\u2066-\u2069]/g," ").trim() : "";
    for (const row of value.inhibitors) {
        if (!row || !["app","daemon","shell"].includes(row.origin)
                || !["self","system","other-user"].includes(row.holder)
                || !["block","block-weak","delay"].includes(row.mode)) return null;
        if (row.origin === "daemon") continue;
        const delayed = row.mode === "delay";
        if (delayed ? !value.delayed : !value.blocked) return null;
        const other = row.holder === "other-user";
        rows.push({delayed, other, name:other ? "" : safe(row.who,80) || safe(row.app,16),
            reason:other ? "" : safe(row.why,160)});
    }
    return {allowed:value.allowed, blocked:value.blocked, delayed:value.delayed, truncated:value.truncated, rows};
}

// Validate the bounded read-only bridge contract. The daemon adds encrypted
// volumes and drive power: a container is shown while it is locked; once
// unlocked, the filesystem it opened stands for it and carries its lock.
function externalStorageRows(value) {
    if (!value || !Array.isArray(value.rows) || value.rows.length > 32 || typeof value.truncated !== "boolean")
        return null;
    const token = text => typeof text === "string" && /^[a-f0-9]{64}$/.test(text);
    const device = text => typeof text === "string" && /^[a-zA-Z0-9_-]{1,64}$/.test(text);
    const bool = item => typeof item === "boolean";
    const optional = (row, key, check) => row[key] === undefined || check(row[key]);
    const seen = new Set();
    for (const row of value.rows) {
        if (!row || !device(row.device)
            || seen.has(row.device) || typeof row.label !== "string" || !row.label || row.label.length > 120
            || typeof row.mounted !== "boolean" || typeof row.url !== "string" || row.url.length > 8192
            || (row.url !== "" && (!row.mounted || !row.url.startsWith("file:///")))) return null;
        // Optional daemon fields: a contradiction rejects the whole listing.
        if (!["encrypted", "locked", "cleartextMounted", "canPowerOff", "readyToRemove"].every(key => optional(row, key, bool))
            || !optional(row, "driveKey", token) || !optional(row, "cleartextDevice", device) || !optional(row, "backingDevice", device)
            || !optional(row, "encryption", kind => ["luks", "bitlocker", "other"].includes(kind))) return null;
        const container = row.locked !== undefined;
        if ((container || row.backingDevice !== undefined || row.encryption !== undefined) && row.encrypted !== true) return null;
        if (container && (row.mounted || row.backingDevice !== undefined || row.locked === (row.cleartextDevice !== undefined)))
            return null;
        if (!container && (row.cleartextDevice !== undefined || row.cleartextMounted !== undefined)) return null;
        seen.add(row.device);
    }
    const listed = new Map(value.rows.map(row => [row.device, row]));
    const shownPowerOff = new Set();
    const rows = [];
    for (const row of value.rows) {
        const container = row.locked !== undefined;
        const opened = container && !row.locked ? listed.get(row.cleartextDevice) : undefined;
        if (opened && opened.backingDevice === row.device) continue;
        const backing = row.backingDevice !== undefined ? listed.get(row.backingDevice) : undefined;
        const normalized = {device:row.device,label:row.label,mounted:row.mounted,url:row.url};
        if (row.encrypted === true) normalized.encrypted = true;
        if (container) normalized.locked = row.locked;
        if (container && row.encryption !== undefined) normalized.encryption = row.encryption;
        if (row.backingDevice !== undefined) normalized.backing = row.backingDevice;
        if (token(row.driveKey)) normalized.driveKey = row.driveKey;
        if (row.mounted && row.url && token(row.openToken))
            normalized.openToken = row.openToken;
        if (row.mounted && row.url && token(row.unmountToken))
            normalized.unmountToken = row.unmountToken;
        if (!row.mounted && !container && token(row.mountToken))
            normalized.mountToken = row.mountToken;
        if (container && row.locked && token(row.unlockToken))
            normalized.unlockToken = row.unlockToken;
        // Locking names the container. An opened filesystem offers it once unmounted;
        // while mounted, unmounting it locks the container again.
        const owner = container && !row.locked ? row
            : backing && backing.locked === false && !row.mounted ? backing : null;
        if (owner && token(owner.lockToken)) {
            normalized.lockToken = owner.lockToken;
            normalized.lockDevice = owner.device;
        }
        if (row.readyToRemove === true && row.canPowerOff === false) normalized.powerOffUnsupported = true;
        // One drive may hold several rows; its power-off action is shown once.
        if (!row.mounted && row.readyToRemove === true && row.canPowerOff === true && token(row.powerOffToken)) {
            const drive = normalized.driveKey || row.powerOffToken;
            normalized.powerOffToken = row.powerOffToken;
            normalized.powerOffShown = !shownPowerOff.has(drive);
            shownPowerOff.add(drive);
        }
        rows.push(normalized);
    }
    return {rows:rows,truncated:value.truncated};
}

function externalStorageState(row) {
    if (!row) return "";
    if (row.locked === true) return "암호화됨 · 잠김";
    if (row.locked === false) return "암호화됨 · 잠금 해제됨";
    const mounted = row.mounted ? "마운트됨" : "마운트되지 않음";
    return row.encrypted ? "암호화됨 · 잠금 해제됨 · " + mounted : mounted;
}

// The daemon takes one line of 1..512 bytes of UTF-8 without NUL. A line
// break cannot be part of it, and a lone surrogate has no UTF-8 form.
function passphraseProblem(text) {
    if (typeof text !== "string" || text === "") return "empty";
    for (const ch of text) {
        const code = ch.codePointAt(0);
        if (code === 0 || code === 0x0a || code === 0x0d || (code >= 0xd800 && code <= 0xdfff)) return "invalid";
    }
    return utf8Length(text) > 512 ? "long" : "";
}

const externalStorageMessages = {
    "storage-changed": "장치 상태가 바뀌었습니다. 다시 확인하세요.",
    "storage-busy": "사용 중인 파일이 있어 꺼낼 수 없습니다. 열린 파일과 앱을 닫은 뒤 다시 시도하세요.",
    "storage-auth-cancelled": "인증을 취소해 작업하지 않았습니다.",
    "storage-not-authorized": "권한이 없어 작업하지 않았습니다. 관리자에게 문의하세요.",
    "storage-timeout": "응답이 늦어 결과를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요."
};

// What the panel shows after an unlock, unmount, lock or power-off request.
// `storage` is the validated listing, null to clear it, or undefined to keep
// it where UDisks reported that nothing changed. Nothing is ever retried here;
// `keepForm` only leaves the passphrase form open for the user to try again.
function externalStorageOutcome(mode, result, target) {
    const done = (storage, message, keepForm) => ({storage:storage, message:message, keepForm:keepForm === true});
    const ok = !!result && result.ok === true;
    const error = result && typeof result.error === "string" ? result.error : "";
    const checked = result && result.value ? externalStorageRows(result.value) : null;
    const rows = checked ? checked.rows : [];
    const find = device => typeof device === "string" && device ? rows.find(row => row.device === device) : undefined;
    const device = target && typeof target.device === "string" ? target.device : "";
    const unchanged = ["storage-busy", "storage-auth-cancelled", "storage-not-authorized"].includes(error);
    // Only a confirmed power-off ever says that a drive may be unplugged.
    const unplug = row => row && row.powerOffToken ? " 빼기 전에 전원 끄기를 누르세요."
        : row && row.powerOffUnsupported ? " 이 장치는 전원 끄기를 지원하지 않습니다."
        : " 장치를 빼려면 파일 관리자에서 안전하게 제거하세요.";
    const locked = name => { const row = find(name); return row && row.locked === true ? row : null; };
    if (mode === "unlock") {
        if (ok && rows.some(row => row.backing === device && row.mounted))
            return done(checked, "잠금을 해제하고 연결했습니다.");
        if (error === "storage-wrong-passphrase") return done(undefined, "암호가 맞지 않습니다. 확인한 뒤 다시 입력하세요.", true);
        if (error === "storage-auth-cancelled") return done(undefined, "인증을 취소했습니다. 잠금을 해제하지 않았습니다.", true);
        if (error === "storage-passphrase") return done(undefined, "암호를 전달하지 못했습니다. 다시 입력하세요.", true);
        if (error === "storage-not-authorized") return done(undefined, "이 장치의 잠금을 해제할 권한이 없습니다. 관리자에게 문의하세요.");
        if (error === "storage-unlocked-not-mounted" && checked)
            return done(checked, "잠금은 해제했지만 연결하지 못했습니다. 장치 연결이나 다시 잠그기를 누르세요.");
        if (error === "storage-already-unlocked" && checked) return done(checked, "이미 잠금이 해제된 볼륨입니다.");
        if (error === "storage-unlock-failed") return done(undefined, "잠금을 해제하지 못했습니다. 파일 관리자에서 확인하세요.");
        // UDisks cannot open it here (BitLocker needs UDisks 2.10 or later): not the passphrase.
        if (error === "storage-unlock-unsupported")
            return done(undefined, target && target.encryption === "bitlocker"
                ? "이 시스템의 UDisks2는 이 BitLocker 볼륨의 잠금 해제를 지원하지 않습니다."
                : "이 시스템의 UDisks2는 이 볼륨의 잠금 해제를 지원하지 않습니다.");
        if (error === "storage-changed") return done(null, externalStorageMessages[error]);
        return done(null, "잠금 해제 결과를 확인하지 못했습니다. 다시 확인하세요.");
    }
    if (mode === "unmount") {
        const backing = target && typeof target.backing === "string" ? target.backing : "";
        if (ok && backing && locked(backing)) return done(checked, "마운트를 해제하고 다시 잠갔습니다." + unplug(locked(backing)));
        const unmounted = ok && !backing ? rows.find(row => row.device === device && !row.mounted) : null;
        if (unmounted) return done(checked, "마운트 해제를 확인했습니다." + unplug(unmounted));
        if (error === "storage-relock-failed" && checked)
            return done(checked, "마운트는 해제했지만 다시 잠그지 못했습니다. 장치를 빼지 말고 다시 잠그기를 누르세요.");
        if (unchanged) return done(undefined, externalStorageMessages[error]);
        if (error === "storage-changed") return done(null, externalStorageMessages[error]);
        if (error === "storage-unmount-failed") return done(null, "마운트를 해제하지 못했습니다. 사용 중인 파일을 닫고 다시 확인하세요.");
        return done(null, "마운트 해제 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
    }
    if (mode === "lock") {
        const owner = target && typeof target.lockDevice === "string" ? target.lockDevice : "";
        if (ok && owner && locked(owner)) return done(checked, "다시 잠갔습니다." + unplug(locked(owner)));
        if (error === "storage-already-locked" && checked) return done(checked, "이미 잠긴 볼륨입니다.");
        if (unchanged) return done(undefined, externalStorageMessages[error]);
        if (error === "storage-changed") return done(null, externalStorageMessages[error]);
        if (error === "storage-lock-failed") return done(undefined, "볼륨을 잠그지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
        return done(null, "잠금 상태를 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
    }
    if (mode === "poweroff") {
        const drive = target && typeof target.driveKey === "string" ? target.driveKey : "";
        // The daemon's confirmed reply, and the drive gone from the listing.
        if (ok && result.value && result.value.poweredOff === true && checked && drive && !rows.some(row => row.driveKey === drive))
            return done(checked, "이제 뽑아도 됩니다.");
        if (error === "storage-power-off-unsupported")
            return done(undefined, "이 장치는 전원 끄기를 지원하지 않습니다. 장치를 빼지 말고 다시 확인하세요.");
        if (error === "storage-not-ready" && checked) return done(checked, "먼저 마운트를 모두 해제하고 암호화 볼륨을 잠그세요.");
        if (unchanged) return done(undefined, externalStorageMessages[error]);
        if (error === "storage-changed") return done(null, externalStorageMessages[error]);
        if (error === "storage-power-off-failed") return done(undefined, "장치 전원을 끄지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
        return done(null, "전원이 꺼졌는지 확인하지 못했습니다. 장치를 빼지 말고 다시 확인하세요.");
    }
    return done(null, "");
}

// A monitor filter is only meaningful when the shell knows multiple connected
// outputs and at least one actual window location. Unknown rows stay in All.
function windowOutputNames(screens, windows, current) {
    const names = screenLayout(screens).map(row => row.name);
    if (names.length < 2 || !windows.some(row => names.includes(row.output))) return [];
    return names.sort((a,b) => Number(b === current) - Number(a === current));
}
function windowOutputName(row, names) {
    return row && names.includes(row.output) ? row.output : "";
}
function windowOutputFilterRows(windows, output, names) {
    return output && names.includes(output) ? windows.filter(row => row.output === output) : windows;
}


// App IDs are opaque, exact identities. Unnamed windows remain in All.
function windowAppGroups(windows, selected) {
    const counts = new Map();
    for (const row of windows) {
        if (row && typeof row.appId === "string" && row.appId)
            counts.set(row.appId, (counts.get(row.appId) || 0) + 1);
    }
    // Preserve an empty selected group until the user explicitly clears it.
    if (selected && !counts.has(selected)) counts.set(selected, 0);
    return Array.from(counts, ([id, count]) => ({id, count})).sort((a, b) => {
        const left = a.id.toLowerCase(), right = b.id.toLowerCase();
        return left < right ? -1 : left > right ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
    });
}

function windowHasMinimizedState(windows) {
    return windows.some(row => row && typeof row.minimized === "boolean");
}

function windowAppStateFilterRows(windows, app, state) {
    return windows.filter(row => {
        if (!row || (app && row.appId !== app)) return false;
        if (!state) return true;
        if (state === "minimized") return row.minimized === true;
        if (state === "not-minimized") return row.minimized === false;
        if (state === "unknown") return typeof row.minimized !== "boolean";
        return false;
    });
}

// A workspace undo is a single in-memory, connection-bound inverse move.
// It never creates a workspace or assumes a command acknowledgement is a
// compositor observation. Treat opaque IDs as strings throughout.
// Workspace IDs are backend-scoped, not a promise that the workspace
// remains attached to the same display. Freeze both endpoints of the undo.
function workspaceUndoEndpoint(workspaces,id) {
    if (!Array.isArray(workspaces)) return null;
    const matches=workspaces.filter(ws=>ws && ws.id===id);
    if (matches.length!==1) return null;
    const output=matches[0].output;
    if (output!=null && (typeof output!=="string" || !output)) return null;
    return {output:output??null};
}
function workspaceUndoWindow(windows,id,appId) {
    if (!Array.isArray(windows)) return null;
    const matches=windows.filter(w=>w && w.id===id);
    return matches.length===1 && matches[0].appId===appId ? matches[0] : null;
}
function workspaceUndoStart(snapshot, row, target) {
    if (!snapshot || !Number.isInteger(snapshot.sessionEpoch) || snapshot.sessionEpoch <= 0
            || !row || !row.appId || typeof row.id !== "string" || typeof row.workspaceRef !== "string"
            || !Array.isArray(snapshot.capabilities) || !snapshot.capabilities.includes("window-move-workspace-ref")
            || row.workspaceRef===target) return null;
    const from=workspaceUndoEndpoint(snapshot.workspaces,row.workspaceRef);
    const to=workspaceUndoEndpoint(snapshot.workspaces,target);
    const live=workspaceUndoWindow(snapshot.windows,row.id,row.appId);
    if (!from || !to || !live || live.workspaceRef!==row.workspaceRef) return null;
    return {backend:snapshot.backend,epoch:snapshot.sessionEpoch,id:row.id,appId:row.appId,
        from:row.workspaceRef,to:target,fromOutput:from.output,toOutput:to.output,acked:false,observed:false};
}
function workspaceUndoObserve(record,snapshot) {
    if (!record || !snapshot || record.backend!==snapshot.backend || record.epoch!==snapshot.sessionEpoch
            || !Array.isArray(snapshot.capabilities) || !snapshot.capabilities.includes("window-move-workspace-ref"))
        return null;
    const from=workspaceUndoEndpoint(snapshot.workspaces,record.from);
    const to=workspaceUndoEndpoint(snapshot.workspaces,record.to);
    if (!from || !to || from.output!==record.fromOutput || to.output!==record.toOutput) return null;
    const row=workspaceUndoWindow(snapshot.windows,record.id,record.appId);
    if (!row) return null;
    if (row.workspaceRef===record.to) return record.observed ? record : Object.assign({},record,{observed:true});
    if (row.workspaceRef===record.from && !record.observed) return record;
    return null;
}
function workspaceUndoAck(record,ok) {
    return record && ok === true ? Object.assign({},record,{acked:true}) : null;
}
function workspaceUndoReady(record,snapshot) {
    return !!record && record.acked === true && record.observed === true
        && workspaceUndoObserve(record,snapshot) !== null;
}

// Resolve an output to its observed active workspace. Never create a
// workspace, guess from geometry, or fall back to a different screen.
function outputMoveChoices(row,workspaces,screens,caps,epoch) {
    if (!row || typeof row.id!=="string" || !row.id || typeof row.appId!=="string" || !row.appId
            || !Number.isInteger(epoch) || epoch<1 || !caps.includes("workspace-list")
            || !caps.includes("window-move-workspace-ref")) return [];
    if (!Array.isArray(screens) || screens.length > 128) return [];
    const names = new Set();
    for (const screen of screens) {
        const name = screen && screen.name;
        if (typeof name !== "string" || !name || name.length > 128 || names.has(name)) return [];
        names.add(name);
    }

    const sourceRef = row.workspaceRef;
    const backend = typeof sourceRef === "string" && sourceRef.startsWith("niri:") ? "niri" : "hyprland";
    if (!validWorkspaceRef(sourceRef,backend)) return [];

    // Index the live topology once. Duplicate IDs or active outputs make it ambiguous.
    const ids = new Set(), activeByOutput = new Map();
    let source = null;
    for (const ws of workspaces) {
        const id = ws.id;
        if (ids.has(id)) return [];
        ids.add(id);
        if (id === sourceRef) source = ws;
        if (ws.active === true && names.has(ws.output)) {
            if (activeByOutput.has(ws.output)) return [];
            activeByOutput.set(ws.output, ws);
        }
    }
    if (!source || !names.has(source.output) || (row.output && row.output !== source.output)) return [];

    // The validated list already guarantees distinct, uniquely present endpoints.
    return Array.from(activeByOutput.values())
        .filter(ws => ws.output !== source.output && validWorkspaceRef(ws.id,backend))
        .sort((a,b)=>a.output.localeCompare(b.output)).map(ws=>({
            id:row.id,appId:row.appId,from:sourceRef,fromOutput:source.output,output:ws.output,
            workspaceRef:ws.id,sessionEpoch:epoch,label:ws.output+" · "+(ws.name || String(ws.index))
        }));
}
function validOutputMove(row,choice,workspaces,screens,caps,epoch) {
    if (!choice) return false;
    const fields=["id","appId","from","fromOutput","output","workspaceRef","sessionEpoch"];
    return outputMoveChoices(row,workspaces,screens,caps,epoch)
        .some(candidate=>fields.every(key=>candidate[key]===choice[key]));
}

// Freeze the semantic move, not a live selection/index. The output move
// retains its existing stricter destination-active contract. Ordinary
// workspace moves also support the ext-toplevel backend's null output.
function workspaceMoveIntent(kind,row,target,workspaces,screens,caps,epoch) {
    if (!row || typeof row.id!=="string" || !row.id || typeof row.appId!=="string"
            || !Number.isInteger(epoch) || epoch<0) return null;
    const base=[kind,epoch,row.id,row.appId,row.workspaceRef??null,row.workspace??null,row.output??null];
    if (kind==="move-output") {
        if (!validOutputMove(row,target,workspaces,screens,caps,epoch)) return null;
        return {key:JSON.stringify([...base,target.from,target.fromOutput,target.output,target.workspaceRef]),
            verb:kind,argument:target};
    }
    if (kind==="move-workspace-ref") {
        if (!canMoveToWorkspace(row,workspaces,target,caps)) return null;
        const from=workspaces.find(ws=>ws.id===row.workspaceRef);
        const to=workspaces.find(ws=>ws.id===target);
        return {key:JSON.stringify([...base,target,from.output??null,to.output??null]),
            verb:kind,argument:{id:row.id,workspaceRef:target}};
    }
    if (kind==="move-workspace" && canMoveWorkspace(row,target,caps))
        return {key:JSON.stringify([...base,target]),verb:kind,argument:{id:row.id,workspace:target}};
    return null;
}
function sameWorkspaceMove(a,b) {
    return !!a && !!b && a.key===b.key;
}

// Bluetooth discovery and pairing (daemon bt_pairing.rs). The daemon owns all
// BlueZ state; these helpers only validate its records and word them.
const btKinds = ["audio", "keyboard", "mouse", "gamepad", "phone", "computer", "other"];
function btText(value, max) {
    return typeof value === "string" && value.trim() !== "" && value.length <= max && !/[\x00-\x1f\x7f]/.test(value);
}
function decodeBtPairing(record) {
    if (!record || record.version !== 1 || record.kind !== "bt-pairing" || typeof record.discovering !== "boolean"
            || !Array.isArray(record.nearby) || record.nearby.length > 24) return null;
    const seen = new Set();
    const nearby = [];
    for (const row of record.nearby) {
        if (!row || typeof row.address !== "string" || !btAddressPattern.test(row.address) || seen.has(row.address.toUpperCase())
                || !btText(row.name, 64) || !btKinds.includes(row.kind) || !(row.signal === null || [1, 2, 3].includes(row.signal))) return null;
        seen.add(row.address.toUpperCase());
        nearby.push({address: row.address.toUpperCase(), name: row.name, kind: row.kind, signal: row.signal});
    }
    let pairing = null;
    const p = record.pairing;
    if (p !== null) {
        if (!p || typeof p.address !== "string" || !btAddressPattern.test(p.address) || typeof p.name !== "string" || p.name.length > 64
                || !["pairing", "confirm", "display", "connecting"].includes(p.phase) || typeof p.passkey !== "string") return null;
        const passkeyValid = p.phase === "confirm" ? /^[0-9]{6}$/.test(p.passkey)
            : p.phase === "display" ? /^[0-9A-Za-z]{1,16}$/.test(p.passkey) : p.passkey === "";
        if (!passkeyValid) return null;
        pairing = {address: p.address.toUpperCase(), name: p.name, phase: p.phase, passkey: p.passkey};
    }
    let result = null;
    const r = record.result;
    if (r !== null) {
        if (!r || typeof r.address !== "string" || !btAddressPattern.test(r.address) || typeof r.name !== "string" || r.name.length > 64
                || typeof r.ok !== "boolean" || typeof r.error !== "string" || r.ok !== (r.error === "") || typeof r.connected !== "boolean"
                || (r.connected && !r.ok)) return null;
        result = {address: r.address.toUpperCase(), name: r.name, ok: r.ok, error: r.error, connected: r.connected};
    }
    return {discovering: record.discovering, nearby: nearby, pairing: pairing, result: result};
}
// One typed request; anything else is refused before it reaches the daemon.
function btPairingRequest(id, verb, arg) {
    if (!Number.isInteger(id) || id < 1 || id > 2147483647) return null;
    const request = {version: 1, kind: "bt-pairing-action", requestId: id, verb: verb};
    if (["discover-start", "discover-stop", "cancel"].includes(verb))
        return arg === undefined || arg === null || arg === "" ? request : null;
    if (verb === "pair" || verb === "remove") {
        if (typeof arg !== "string" || !btAddressPattern.test(arg)) return null;
        request.address = arg.toUpperCase();
        return request;
    }
    if (verb === "confirm" && typeof arg === "boolean") {
        request.accept = arg;
        return request;
    }
    return null;
}
function btPairingReply(record) {
    if (!record || record.version !== 1 || record.kind !== "bt-pairing-action" || !Number.isInteger(record.requestId)
            || typeof record.ok !== "boolean" || typeof record.error !== "string" || record.ok !== (record.error === "")) return null;
    return {requestId: record.requestId, ok: record.ok, error: record.error};
}
const btRequestErrors = {
    "powered-off": "블루투스가 꺼져 있습니다.",
    "ambiguous-adapter": "블루투스 어댑터를 하나로 특정할 수 없습니다.",
    "ambiguous-target": "같은 주소의 기기가 여러 개입니다.",
    "target-unavailable": "기기를 찾을 수 없습니다. 다시 찾아 보세요.",
    "already-exists": "이미 페어링된 기기입니다. 목록에서 연결하세요.",
    busy: "진행 중인 페어링이 끝난 뒤 다시 시도하세요.",
    "invalid-state": "이미 끝난 요청입니다.",
    rejected: "블루투스 서비스가 요청을 거절했습니다.",
    unconfirmed: "결과를 확인하지 못했습니다. 목록을 다시 확인하세요.",
    unavailable: "블루투스 서비스에 연결할 수 없습니다."
};
function btPairingReplyMessage(error) {
    return Object.prototype.hasOwnProperty.call(btRequestErrors, error) ? btRequestErrors[error] : "블루투스 요청을 완료하지 못했습니다.";
}
const btResultErrors = {
    rejected: "페어링이 거절되었습니다.",
    timeout: "기기가 제때 응답하지 않았습니다. 기기를 페어링 모드로 두고 다시 찾아 보세요.",
    "already-exists": "이미 페어링된 기기입니다. 목록에서 연결하세요.",
    cancelled: "페어링을 취소했습니다.",
    busy: "다른 페어링이 진행 중입니다.",
    unconfirmed: "페어링 결과를 확인하지 못했습니다.",
    unavailable: "블루투스 서비스에 연결할 수 없습니다.",
    "target-unavailable": "기기를 찾을 수 없습니다. 다시 찾아 보세요."
};
// The current step, or the last result, in one sentence.
function btPairingMessage(state) {
    if (!state) return "";
    const p = state.pairing;
    if (p) {
        const name = "‘" + (p.name || p.address) + "’";
        if (p.phase === "confirm") return "두 기기에 같은 숫자가 보이나요?";
        if (p.phase === "display") return name + " 기기에서 이 숫자를 입력하고 Enter 키를 누르세요.";
        if (p.phase === "connecting") return name + " 기기에 연결하는 중…";
        return name + " 기기와 페어링하는 중…";
    }
    const r = state.result;
    if (!r) return "";
    const name = "‘" + (r.name || r.address) + "’";
    if (r.ok) return r.connected ? name + " 기기를 페어링하고 연결했습니다."
                                 : name + " 기기를 페어링했지만 연결하지 못했습니다. 목록에서 다시 연결하세요.";
    return Object.prototype.hasOwnProperty.call(btResultErrors, r.error) ? btResultErrors[r.error] : "페어링하지 못했습니다.";
}
function btLookup(map, key, fallback) {
    return Object.prototype.hasOwnProperty.call(map, key) ? map[key] : fallback;
}
function btKindLabel(kind) {
    return btLookup({audio: "오디오", keyboard: "키보드", mouse: "마우스", gamepad: "게임패드", phone: "휴대폰", computer: "컴퓨터"}, kind, "기기");
}
function btKindSymbol(kind) {
    return btLookup({audio: "speaker", keyboard: "keyboard", computer: "display"}, kind, "bluetooth");
}
function btNearbyStatus(row) {
    const signal = btLookup({3: "신호 강함", 2: "신호 보통", 1: "신호 약함"}, row && row.signal, "");
    return [btKindLabel(row && row.kind), signal].filter(Boolean).join(" · ");
}
// ---- Marshmallow lock screen (standalone/LockScreen.qml) ------------------
// swaylock stays the default. The native lock is used only when the user chose
// it AND every requirement was verified (ext-session-lock-v1, the Pam module,
// a readable PAM service). Anything else keeps the swaylock path unchanged.
var lockProviders = ["swaylock", "native"];
function lockProviderPlan(setting, nativeAvailable) {
    return setting === "native" && nativeAvailable === true ? "native" : "swaylock";
}
// Services tried in order inside /etc/pam.d. swaylock's own policy first (the
// same rules as the default locker), then the distribution's login policy,
// which is also Quickshell's default. Never a custom or writable path.
var lockPamServices = ["swaylock", "login"];
function lockPamService(found) {
    if (!Array.isArray(found)) return "";
    for (const name of lockPamServices) if (found.indexOf(name) >= 0) return name;
    return "";
}
// The control center lists the bridge's verified actions. A native lock adds
// "lock"; suspend needs the bridge's separate permission check as well.
function lockSessionActions(bridgeActions, nativeEffective, nativeSuspend) {
    const result = Array.isArray(bridgeActions) ? bridgeActions.filter(name => typeof name === "string") : [];
    if (nativeEffective === true) {
        if (result.indexOf("lock") < 0) result.push("lock");
        if (nativeSuspend === true && result.indexOf("suspend") < 0) result.push("suspend");
    }
    return result;
}
// The first two wrong answers retry at once; then a short delay that doubles
// up to 30 seconds. PAM (pam_faillock) may apply its own, longer policy.
function lockRetryDelayMs(failures) {
    const count = Number.isInteger(failures) && failures > 0 ? failures : 0;
    if (count < 3) return 0;
    return Math.min(30000, 2000 * Math.pow(2, Math.min(count - 3, 10)));
}
// PAM results, by name, from the PamResult enum or a test double. Only
// "success" unlocks; every other or unknown value keeps the session locked.
function lockAuthOutcome(result) {
    if (result === "success") return {unlock: true, failure: false, message: ""};
    if (result === "failed") return {unlock: false, failure: true, message: "비밀번호가 맞지 않습니다. 다시 입력하세요."};
    if (result === "maxTries") return {unlock: false, failure: true, message: "시도 횟수를 넘었습니다. 잠시 뒤 다시 시도하세요."};
    return {unlock: false, failure: false, message: "인증 중 문제가 생겼습니다. 화면은 잠긴 상태로 유지됩니다."};
}
function lockPamErrorMessage(error) {
    if (error === "startFailed") return "인증을 시작하지 못했습니다. 잠시 뒤 다시 시도하세요.";
    if (error === "tryAuthFailed") return "인증을 확인하지 못했습니다. 다시 시도하세요.";
    return "인증 모듈에 문제가 생겼습니다. 화면은 잠긴 상태로 유지됩니다.";
}
// Externally visible state for IPC and the sleep guards.
function lockStateName(locked, secure) {
    return secure === true ? "secure" : locked === true ? "pending" : "unlocked";
}
// Clock and date in Korean, following the widget's 12/24-hour choice.
function lockClockFormat(choice) { return choice === "12h" ? "AP h:mm" : "HH:mm"; }
// A short weather line from the shared provider, never a location name.
function lockWeatherSummary(data, label, temperature) {
    if (!data || typeof label !== "string" || !label) return "";
    return typeof temperature === "string" && temperature && temperature !== "—" ? label + " · " + temperature : label;
}

// This metadata only describes generated bindings; it never registers or
// executes a shortcut. Older profiles still show their original defaults.
function profileShortcutMap(raw) {
    const defaults={apps:"Super+A",windows:"Super+W",controls:"Super+C",dock:"Super+D",
        notifications:"Super+N",island:"Super+I",lock:"Super+L",files:"Super+E",clipboard:"Super+V"};
    if (typeof raw!=="string" || raw.length>2048 || !raw) return defaults;
    try {
        const value=JSON.parse(raw), keys=Object.keys(defaults);
        if (!value || typeof value!=="object" || Array.isArray(value) || Object.keys(value).length!==keys.length) return defaults;
        if (!keys.every(key=>Object.prototype.hasOwnProperty.call(value,key) && typeof value[key]==="string"
                && (Object.values(defaults).includes(value[key]) || /^Super\+Ctrl\+[A-Z]$/.test(value[key])))) return defaults;
        if (new Set(keys.map(key=>value[key])).size!==keys.length) return defaults;
        return Object.fromEntries(keys.map(key=>[key,value[key]]));
    } catch (_) { return defaults; }
}

// Staging never invents a setting. Omit unchanged options (including an
// existing scale outside the GUI's selectable range) from the helper command.
// A mode is only ever one the output itself advertised in the preview. A
// placement ("left:eDP-1") is staged only when it is possible for the outputs
// of the same preview and actually moves a screen.
function displayChange(original,scale,rotation,mode,place,outputs) {
    const rotations=["normal","90","180","270"], scales=[1,1.25,1.5,1.75,2,2.5,3];
    if (!original || typeof original.name!=="string" || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(original.name)
            || !Number.isFinite(original.scale) || original.scale<0.5 || original.scale>4
            || !rotations.includes(original.rotation) || !rotations.includes(rotation)
            || !Number.isFinite(scale) || (scale!==original.scale && !scales.includes(scale))) return null;
    const modeChanged=mode!==undefined && mode!==null && mode!==original.mode;
    if (modeChanged && (typeof mode!=="string" || !displayModeText(mode) || !Array.isArray(original.modes)
            || !original.modes.includes(mode) || typeof original.mode!=="string")) return null;
    let placement=null;
    if (place!==undefined && place!==null) {
        const parts=typeof place==="string" ? /^(left|right|above|below):([A-Za-z0-9][A-Za-z0-9_.-]{0,127})$/.exec(place) : null;
        placement=parts && displayPlacement(outputs,original.name,parts[1],parts[2],
            {scale:scale,rotation:rotation,mode:modeChanged ? mode : original.mode});
        if (!placement) return null;
        if (!placement.moved.length) placement=null;
    }
    const args=[];
    if (modeChanged) args.push("--mode",mode);
    if (scale!==original.scale) args.push("--scale",String(scale));
    if (rotation!==original.rotation) args.push("--rotation",rotation);
    if (placement) args.push("--place",placement.place);
    if (!args.length) return null;
    const change={scale:scale,rotation:rotation,args:args};
    if (modeChanged) change.mode=mode;
    if (placement) {
        change.place=placement.place;
        change.layout=placement.layout;
    }
    return change;
}

// ---- arrangement: the same rules as the output helper's ---------------------

const displaySides=["left","right","above","below"];
const displayLayoutLimit=65536;

// `XxY` as the helper reports it, or null.
function displayPosition(text) {
    const match=typeof text==="string" && text.length<=16 ? /^(-?\d{1,6})x(-?\d{1,6})$/.exec(text) : null;
    if (!match) return null;
    const x=Number(match[1]), y=Number(match[2]);
    return Math.abs(x)<=displayLayoutLimit && Math.abs(y)<=displayLayoutLimit ? {x:x,y:y} : null;
}

// The output's rectangle in the compositor's logical layout: its mode divided
// by its scale, turned for 90 and 270 degrees. `change` may carry the scale,
// rotation and mode it is about to get.
function displayLogicalRect(row,change) {
    if (!row || !row.position) return null;
    const scale=change && change.scale!==undefined ? change.scale : row.scale;
    const rotation=change && change.rotation ? change.rotation : row.rotation;
    const mode=displayModeText(change && change.mode ? change.mode : row.mode);
    if (!mode || typeof scale!=="number" || !(scale>=0.5 && scale<=4)) return null;
    const turned=rotation==="90" || rotation==="270";
    const logical=pixels=>Math.max(1,Math.round(pixels/scale));
    return {name:row.name,x:row.position.x,y:row.position.y,
        width:logical(turned ? mode.height : mode.width),height:logical(turned ? mode.width : mode.height)};
}

// Why a layout cannot be used, or "": screens may not overlap, must start at
// non-negative positions within the compositor's bound, and must all touch.
function displayLayoutProblem(rects) {
    if (!Array.isArray(rects) || !rects.length) return "empty";
    if (rects.some(r=>!r || ![r.x,r.y,r.width,r.height].every(Number.isInteger) || r.x<0 || r.y<0
            || r.x>displayLayoutLimit || r.y>displayLayoutLimit || r.width<1 || r.height<1)) return "range";
    const span=(a,al,b,bl)=>Math.min(a+al,b+bl)-Math.max(a,b);
    for (let i=0;i<rects.length;i++)
        for (let j=i+1;j<rects.length;j++)
            if (span(rects[i].x,rects[i].width,rects[j].x,rects[j].width)>0
                    && span(rects[i].y,rects[i].height,rects[j].y,rects[j].height)>0) return "overlap";
    const touch=(a,b)=>((a.x+a.width===b.x || b.x+b.width===a.x) && span(a.y,a.height,b.y,b.height)>0)
        || ((a.y+a.height===b.y || b.y+b.height===a.y) && span(a.x,a.width,b.x,b.width)>0);
    const reached=[0];
    for (let k=0;k<reached.length;k++)
        rects.forEach((other,index)=>{
            if (!reached.includes(index) && touch(rects[reached[k]],other)) reached.push(index);
        });
    return reached.length===rects.length ? "" : "apart";
}

// `name` placed on `side` of `anchor`, edge-aligned, with the whole layout
// shifted to start at 0,0. Null when any position is unknown or the result
// would overlap or leave a screen apart.
function displayPlacement(rows,name,side,anchor,change) {
    if (!Array.isArray(rows) || rows.length<2 || rows.length>16 || !displaySides.includes(side) || name===anchor) return null;
    const chosen=rows.find(row=>row && row.name===name);
    if (!chosen || !rows.some(row=>row && row.name===anchor)) return null;
    const target=displayLogicalRect(chosen,change);
    const others=rows.filter(row=>row!==chosen).map(row=>displayLogicalRect(row));
    if (!target || others.some(rect=>!rect)) return null;
    const base=others.find(rect=>rect.name===anchor);
    const x=side==="left" ? base.x-target.width : side==="right" ? base.x+base.width : base.x;
    const y=side==="above" ? base.y-target.height : side==="below" ? base.y+base.height : base.y;
    const left=Math.min(x,...others.map(rect=>rect.x)), top=Math.min(y,...others.map(rect=>rect.y));
    const layout=[Object.assign({},target,{x:x-left,y:y-top})]
        .concat(others.map(rect=>Object.assign({},rect,{x:rect.x-left,y:rect.y-top})));
    if (displayLayoutProblem(layout)) return null;
    const moved=layout.filter(rect=>{
        const row=rows.find(item=>item.name===rect.name);
        return row.position.x!==rect.x || row.position.y!==rect.y;
    }).map(rect=>rect.name);
    return {place:side+":"+anchor,layout:layout,moved:moved};
}

// The side of another screen that `name` sits on now, edge-aligned as a
// placement would put it, or null.
function displayRelation(rows,name) {
    if (!Array.isArray(rows)) return null;
    const chosen=rows.find(row=>row && row.name===name);
    const own=displayLogicalRect(chosen);
    if (!own) return null;
    for (const row of rows) {
        if (!row || row===chosen) continue;
        const other=displayLogicalRect(row);
        if (!other) continue;
        const side=own.y===other.y && own.x===other.x+other.width ? "right"
            : own.y===other.y && own.x+own.width===other.x ? "left"
            : own.x===other.x && own.y===other.y+other.height ? "below"
            : own.x===other.x && own.y+own.height===other.y ? "above" : "";
        if (side) return {side:side,anchor:row.name,place:side+":"+row.name};
    }
    return null;
}

// For each other screen, the four places beside it, each marked possible or
// not for the draft settings of the chosen screen.
function displayArrangeChoices(rows,name,change) {
    if (!Array.isArray(rows) || rows.length<2 || !rows.every(row=>displayLogicalRect(row))) return [];
    const labels={left:"왼쪽",right:"오른쪽",above:"위",below:"아래"};
    return rows.filter(row=>row.name!==name).map(row=>({anchor:row.name,choices:displaySides.map(side=>({
        side:side,place:side+":"+row.name,label:labels[side],
        valid:!!displayPlacement(rows,name,side,row.name,change)}))}));
}

// `WxH@R` exactly as the helper reports it; R keeps wlr-randr's digits.
function displayModeText(mode) {
    const match=typeof mode==="string" && mode.length<=32 ? /^(\d{1,5})x(\d{1,5})@(\d{1,3}(?:\.\d{1,6})?)$/.exec(mode) : null;
    if (!match) return null;
    const width=Number(match[1]), height=Number(match[2]), refresh=Number(match[3]);
    if (width<1 || height<1 || width>65535 || height>65535 || !(refresh>0 && refresh<1000)) return null;
    return {width:width,height:height,refresh:refresh,refreshText:match[3]};
}

function displayLabelText(value) {
    return typeof value==="string" && value.length>0 && value.length<=128
        && !/[\x00-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(value) ? value : "";
}

// One preview row, or null. Mode details are optional: a row without a
// current mode among its advertised modes offers only scale and rotation.
function displayOutputRow(row) {
    if (!row || typeof row.name!=="string" || !/^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$/.test(row.name)
            || typeof row.scale!=="number" || !Number.isFinite(row.scale) || row.scale<0.5 || row.scale>4
            || !["normal","90","180","270"].includes(row.rotation)) return null;
    const result={name:row.name,scale:row.scale,rotation:row.rotation,make:displayLabelText(row.make),
        model:displayLabelText(row.model),mode:null,modes:[],position:displayPosition(row.position)};
    const modes=Array.isArray(row.modes) && row.modes.length<=256 ? row.modes : [];
    if (typeof row.mode==="string" && modes.includes(row.mode) && modes.every(mode=>displayModeText(mode))
            && new Set(modes).size===modes.length) {
        result.mode=row.mode;
        result.modes=modes.slice();
    }
    return result;
}

// The editable outputs of one preview, or null when any row is unusable:
// the expected-state token covers every row, so none may be dropped.
function displayPreviewRows(value) {
    if (!value || value.canApply!==true || !Array.isArray(value.outputs) || value.outputs.length<1
            || value.outputs.length>16 || typeof value.expectedState!=="string" || !/^[a-f0-9]{64}$/.test(value.expectedState)) return null;
    const rows=value.outputs.map(displayOutputRow);
    if (rows.some(row=>!row) || new Set(rows.map(row=>row.name)).size!==rows.length) return null;
    if (value.canChangeMode!==true) for (const row of rows) { row.mode=null; row.modes=[]; }
    if (value.canArrange!==true) for (const row of rows) row.position=null;
    return rows;
}

// Mode choices in the order the output advertised them. Refresh rates are
// rounded for reading unless two choices of one size would read the same.
function displayModeChoices(row) {
    if (!row || !Array.isArray(row.modes) || row.modes.length<2) return [];
    const parsed=row.modes.map(mode=>({mode:mode,text:displayModeText(mode)})).filter(item=>item.text);
    const short=item=>String(Math.round(item.text.refresh*100)/100);
    const full=item=>item.text.refreshText.replace(/(\.\d*?)0+$/,"$1").replace(/\.$/,"");
    return parsed.map(item=>{
        const clash=parsed.some(other=>other!==item && other.text.width===item.text.width
            && other.text.height===item.text.height && short(other)===short(item));
        return {mode:item.mode,current:item.mode===row.mode,
            label:item.text.width+" × "+item.text.height+" · "+(clash ? full(item) : short(item))+" Hz"};
    });
}

// The name to pick a screen by: its number and connector, then its maker.
function displayOutputTitle(row,number) {
    if (!row) return "";
    const detail=[row.make,row.model].filter(Boolean).join(" ");
    return (number ? number+" · " : "")+row.name+(detail ? " · "+detail : "");
}
