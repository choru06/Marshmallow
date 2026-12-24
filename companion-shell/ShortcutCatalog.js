.pragma library

// Built-in keyboard controls the shell binds today, for the shortcut guide.
// Only what the code actually does: the global keys are the ones
// standalone/session_profile.py writes into a generated login profile, and the
// rest are each panel's own key handlers. Shortcuts the user defines are a
// separate feature and are not listed here.
//
// keys:  alternatives, each one chord of key caps ([["Super"], ["Super", "A"]]).
// needs: "any"         every session (keys handled inside the shell itself)
//        "standalone"  the standalone session's generated login profile
//        "profile"     only profiles new enough to bind it (profileShortcuts)
// plasmaKeys: what Plasma's own compositor already provides for the same job.
var groups = [
    {id: "global", title: "어디서나", entries: [
        {id: "apps", keys: [["Super"], ["Super", "A"]], label: "앱 보관함 열기", needs: "standalone"},
        {id: "windows", keys: [["Super", "W"]], label: "열린 창 보기", needs: "standalone"},
        {id: "switch-next", keys: [["Alt", "Tab"], ["Super", "Tab"]], label: "다음 창으로 전환", needs: "standalone",
         plasmaKeys: [["Alt", "Tab"]]},
        {id: "switch-back", keys: [["Alt", "Shift", "Tab"], ["Super", "Shift", "Tab"]], label: "이전 창으로 전환", needs: "standalone",
         plasmaKeys: [["Alt", "Shift", "Tab"]]},
        {id: "controls", keys: [["Super", "C"]], label: "제어 센터 열기", needs: "standalone"},
        {id: "notifications", keys: [["Super", "N"]], label: "알림 센터 열기", needs: "standalone"},
        {id: "island", keys: [["Super", "I"]], label: "진행 중인 일 펼치기", needs: "standalone"},
        {id: "dock", keys: [["Super", "D"]], label: "앱 바 열기", needs: "standalone"},
        {id: "capture-region", keys: [["Super", "Shift", "S"]], label: "영역 캡처", needs: "standalone"},
        {id: "capture-full", keys: [["PrtSc"]], label: "전체 화면 캡처", needs: "standalone"},
        {id: "lock", keys: [["Super", "L"]], label: "화면 잠그기", needs: "standalone", plasmaKeys: [["Super", "L"]]},
        {id: "files", keys: [["Super", "E"]], label: "파일 관리자 열기", needs: "profile"},
        {id: "clipboard", keys: [["Super", "V"]], label: "클립보드 기록 열기", needs: "profile"},
        {id: "task-manager", keys: [["Ctrl", "Shift", "Esc"]], label: "작업 관리자 열기", needs: "profile",
         capability: "taskManagerShortcut", backends: ["wayfire", "labwc", "hyprland", "niri"]},
        {id: "magnifier-reset", keys: [["Super", "Alt", "0"]], label: "화면 확대 초기화", needs: "profile",
         capability: "magnifierAvailable", backends: ["hyprland"]}
    ]},
    {id: "sheet", title: "열린 화면", entries: [
        {id: "back", keys: [["Esc"]], label: "한 단계 뒤로 가거나 닫기", needs: "any"},
        {id: "previous-page", keys: [["Alt", "←"]], label: "이전 화면으로", needs: "any"},
        {id: "focus", keys: [["Tab"], ["Shift", "Tab"]], label: "다음·이전 항목으로 이동", needs: "any"},
        {id: "activate", keys: [["Enter"], ["Space"]], label: "고른 항목 실행", needs: "any"}
    ]},
    {id: "switcher", title: "창 전환 중", entries: [
        {id: "pick", keys: [["←"], ["→"]], label: "창 고르기", needs: "standalone"},
        {id: "ends", keys: [["Home"], ["End"]], label: "처음·마지막 창 고르기", needs: "standalone"},
        {id: "commit", keys: [["Enter"], ["Space"]], label: "고른 창으로 전환", needs: "standalone"},
        {id: "cancel", keys: [["Esc"]], label: "전환 취소", needs: "standalone"}
    ]},
    {id: "apps", title: "앱 보관함", entries: [
        {id: "find", keys: [["Ctrl", "F"]], label: "검색창으로 이동", needs: "any"},
        {id: "results", keys: [["↓"]], label: "검색창에서 결과로 이동", needs: "any"},
        {id: "grid", keys: [["↑"], ["←"], ["→"]], label: "결과와 앱 사이 이동", needs: "any"},
        {id: "run", keys: [["Enter"]], label: "검색창에서 첫 결과 실행", needs: "any"},
        {id: "clear", keys: [["Esc"]], label: "검색어 지우기", needs: "any"},
        {id: "menu", keys: [["Shift", "F10"], ["Menu"]], label: "앱 메뉴 열기", needs: "any"}
    ]},
    {id: "windows", title: "열린 창", entries: [
        {id: "move", keys: [["←"], ["→"], ["↑"], ["↓"]], label: "창 사이 이동", needs: "any"},
        {id: "open", keys: [["Enter"]], label: "고른 창으로 전환", needs: "any"},
        {id: "close", keys: [["Delete"], ["Ctrl", "W"]], label: "고른 창 닫기", needs: "any"}
    ]},
    {id: "dock", title: "앱 바", entries: [
        {id: "move", keys: [["←"], ["→"]], label: "앱 바 버튼 사이 이동", needs: "any"},
        {id: "close", keys: [["Esc"]], label: "앱 바 닫기", needs: "any"}
    ]},
    {id: "island", title: "진행 중인 일", entries: [
        {id: "expand", keys: [["Enter"]], label: "펼치기", needs: "any"},
        {id: "toggle", keys: [["Space"]], label: "재생 또는 일시 정지", needs: "any"},
        {id: "seek", keys: [["←"], ["→"]], label: "뒤로·앞으로 이동", needs: "any"},
        {id: "track", keys: [["Ctrl", "←"], ["Ctrl", "→"]], label: "이전·다음 곡", needs: "any"},
        {id: "collapse", keys: [["Esc"]], label: "접기", needs: "any"}
    ]},
    {id: "tools", title: "빠른 도구", entries: [
        {id: "tab", keys: [["←"], ["→"]], label: "도구 탭 이동", needs: "any"},
        {id: "ends", keys: [["Home"], ["End"]], label: "첫·마지막 도구 탭", needs: "any"},
        {id: "search-result", keys: [["↑"], ["↓"]], label: "검색창에서 결과 선택", needs: "any"},
        {id: "search-open", keys: [["Enter"]], label: "검색창에서 고른 결과 열기", needs: "any"},
        {id: "search-cancel", keys: [["Esc"]], label: "검색 전환 확인 취소", needs: "any"}
    ]},
    {id: "calendar", title: "달력", entries: [
        {id: "day", keys: [["←"], ["→"]], label: "하루씩 이동", needs: "any"},
        {id: "week", keys: [["↑"], ["↓"]], label: "한 주씩 이동", needs: "any"},
        {id: "week-ends", keys: [["Home"], ["End"]], label: "그 주의 처음·끝", needs: "any"},
        {id: "month", keys: [["PgUp"], ["PgDn"]], label: "이전·다음 달", needs: "any"},
        {id: "year", keys: [["Shift", "PgUp"], ["Shift", "PgDn"]], label: "이전·다음 해", needs: "any"}
    ]}
];

// How a screen reader says a key cap that is a symbol or abbreviation.
var spokenKeys = {
    "←": "왼쪽 화살표", "→": "오른쪽 화살표", "↑": "위쪽 화살표", "↓": "아래쪽 화살표",
    "PgUp": "Page Up", "PgDn": "Page Down", "PrtSc": "Print Screen", "Esc": "Escape",
    // Keys of a Korean or Japanese keyboard, as the input method's row names them.
    "한/영": "한영", "반각/전각": "반각 전각"
};

function chordText(chord) {
    return chord.join(" + ");
}

function spokenChord(chord) {
    return chord.map(function (key) { return spokenKeys[key] || key; }).join(" + ");
}

// "앱 보관함 열기, Super 또는 Super + A 키". An entry the session's live keys
// (ShortcutBinds.js) left without a key, or with a warning, says that too.
function accessibleName(entry) {
    var name = entry.label;
    if (entry.keys.length > 0) name += ", " + entry.keys.map(spokenChord).join(" 또는 ") + " 키";
    var note = entry.spokenNote || entry.note;
    if (typeof note === "string" && note) name += (entry.keys.length > 0 ? ". " : ", ") + note;
    return name;
}

// The entries this session actually has. context: {standalone, profileShortcuts}.
// Outside the standalone session only the shell's own keys and what Plasma
// already binds are listed, shown with Plasma's keys.
function entryFor(entry, context) {
    var standalone = !context || context.standalone !== false;
    var profile = !!context && context.profileShortcuts === true;
    if (entry.needs === "profile" && (!standalone || !profile)) return null;
    if (entry.capability && (!context || context[entry.capability] !== true
            || !entry.backends.includes(context.profileBackend))) return null;
    if (entry.needs === "standalone" && !standalone) {
        if (!entry.plasmaKeys) return null;
        return {id: entry.id, keys: entry.plasmaKeys, label: entry.label, needs: entry.needs};
    }
    // The generated niri profile does not bind a modifier-only Super tap.
    // Newer compositor versions may support it, but availability follows
    // our actual generated bindings, not theoretical backend capability.
    let keys = standalone && context && context.profileBackend === "niri" && entry.id === "apps"
        ? entry.keys.filter(original => original.length !== 1 || original[0] !== "Super") : entry.keys;
    const chord = standalone && profile && context.profileKeymap && context.profileKeymap[entry.id];
    if (typeof chord === "string") {
        keys = keys.map(original => original.length > 1 && original[0] === "Super"
            && original[original.length - 1].length === 1 ? chord.split("+") : original);
    }
    return keys === entry.keys ? entry : {id: entry.id, keys, label: entry.label, needs: entry.needs};
}

function visibleGroups(context) {
    var shown = [];
    for (var i = 0; i < groups.length; i++) {
        var entries = [];
        for (var j = 0; j < groups[i].entries.length; j++) {
            var entry = entryFor(groups[i].entries[j], context);
            if (entry) entries.push(entry);
        }
        if (entries.length > 0) shown.push({id: groups[i].id, title: groups[i].title, entries: entries});
    }
    return shown;
}

// Search the effective session catalog, not the unfiltered default bindings.
// Names and spoken keys use the same normalization as the beginner guide.
// A '+' query describes one complete chord, never a mix of its alternatives.
function searchNormalized(value) {
    return String(value || "").normalize("NFKC").toLowerCase().trim();
}
// Accept familiar keyboard names without changing the displayed binding.
function canonicalKey(value) {
    const key = searchNormalized(value);
    switch (key) {
    case "win": case "windows": case "meta": case "윈도우": return "super";
    case "control": case "컨트롤": return "ctrl";
    case "escape": return "esc";
    case "return": return "enter";
    case "print screen": case "printscreen": return "prtsc";
    case "page up": case "pageup": return "pgup";
    case "page down": case "pagedown": return "pgdn";
    case "left": return "←";
    case "right": return "→";
    case "up": return "↑";
    case "down": return "↓";
    default: return key;
    }
}
function filterGroups(visible, text) {
    const query = searchNormalized(text);
    if (!query) return visible;
    const exactChord = query.includes("+");
    const words = query.split(exactChord ? /\s*\+\s*/ : /\s+/);
    if (words.some(word => !word)) return [];
    const chordQuery = exactChord ? words.map(canonicalKey).sort() : [];
    const result = [];
    for (const group of visible) {
        const entries = group.entries.filter(entry => {
            const names = searchNormalized(group.title + " " + entry.label);
            // An action that has no key now is found by its name only.
            if (entry.keys.length === 0)
                return !exactChord && words.every(word => !/^[a-z0-9]$/.test(word) && names.includes(word));
            return entry.keys.some(chord => {
                const keys = chord.map(canonicalKey);
                if (exactChord) return chordQuery.length === keys.length
                    && keys.sort().every((key, index) => key === chordQuery[index]);
                const spoken = searchNormalized(spokenChord(chord));
                return words.every(word => /^[a-z0-9]$/.test(word) ? keys.includes(word)
                    : names.includes(word) || keys.includes(canonicalKey(word)) || spoken.includes(word));
            });
        });
        if (entries.length) result.push({id:group.id,title:group.title,entries});
    }
    return result;
}
