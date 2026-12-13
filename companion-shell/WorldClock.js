// SPDX-License-Identifier: MIT
.pragma library

// World clock and time-zone conversion without Intl.
//
// Qt 6's QML JavaScript engine has no Intl object, and Date ignores the
// `timeZone` option of toLocaleString (checked on Qt 6.12). Each city therefore
// carries its standard UTC offset and, when it observes daylight saving time,
// the current rule for it. Past or future years whose rules differ (for example
// Brazil before 2019) are not modelled; the tool says so on screen.

const MINUTE = 60000;
const HOUR = 60 * MINUTE;

// base: standard offset in minutes east of UTC. dst: rule name or "".
var cities = [
    {id: "seoul", name: "서울", zone: "Asia/Seoul", base: 540, dst: ""},
    {id: "tokyo", name: "도쿄", zone: "Asia/Tokyo", base: 540, dst: ""},
    {id: "beijing", name: "베이징", zone: "Asia/Shanghai", base: 480, dst: ""},
    {id: "singapore", name: "싱가포르", zone: "Asia/Singapore", base: 480, dst: ""},
    {id: "bangkok", name: "방콕", zone: "Asia/Bangkok", base: 420, dst: ""},
    {id: "newdelhi", name: "뉴델리", zone: "Asia/Kolkata", base: 330, dst: ""},
    {id: "dubai", name: "두바이", zone: "Asia/Dubai", base: 240, dst: ""},
    {id: "london", name: "런던", zone: "Europe/London", base: 0, dst: "eu"},
    {id: "paris", name: "파리", zone: "Europe/Paris", base: 60, dst: "eu"},
    {id: "berlin", name: "베를린", zone: "Europe/Berlin", base: 60, dst: "eu"},
    {id: "newyork", name: "뉴욕", zone: "America/New_York", base: -300, dst: "us"},
    {id: "chicago", name: "시카고", zone: "America/Chicago", base: -360, dst: "us"},
    {id: "losangeles", name: "로스앤젤레스", zone: "America/Los_Angeles", base: -480, dst: "us"},
    {id: "honolulu", name: "호놀룰루", zone: "Pacific/Honolulu", base: -600, dst: ""},
    {id: "saopaulo", name: "상파울루", zone: "America/Sao_Paulo", base: -180, dst: ""},
    {id: "sydney", name: "시드니", zone: "Australia/Sydney", base: 600, dst: "au"},
    {id: "auckland", name: "오클랜드", zone: "Pacific/Auckland", base: 720, dst: "nz"}
];

var defaultSelection = ["seoul", "london", "newyork", "sydney"];

function city(id) {
    for (let i = 0; i < cities.length; i++) if (cities[i].id === id) return cities[i];
    return null;
}

// Localized system time-zone search reuses the world-clock city catalog.
// Only the provider's actual zone identifiers can be returned. These names
// are display/search aliases, never an offset or a system mutation target.
function systemZoneCity(zone) {
    return cities.find(entry => entry.zone === zone) || null;
}
function systemZoneLabel(zone) {
    if (typeof zone !== "string") return "";
    const entry = systemZoneCity(zone);
    return entry ? entry.name + " · " + zone : zone;
}
// Korean (and a few English) country or city names for common zones, so that
// "서울", "한국" or "미국" finds the exact identifier. Search terms only: labels
// and the value written to the system stay the provider's identifier.
var systemZoneAliases = {
    "Asia/Seoul": "서울 한국 대한민국 korea",
    "Asia/Pyongyang": "평양 북한",
    "Asia/Tokyo": "도쿄 일본 japan",
    "Asia/Shanghai": "상하이 중국 china",
    "Asia/Hong_Kong": "홍콩",
    "Asia/Taipei": "타이베이 대만 taiwan",
    "Asia/Manila": "마닐라 필리핀",
    "Asia/Ho_Chi_Minh": "호찌민 호치민 베트남 vietnam",
    "Asia/Bangkok": "태국 thailand",
    "Asia/Kuala_Lumpur": "쿠알라룸푸르 말레이시아",
    "Asia/Jakarta": "자카르타 인도네시아",
    "Asia/Kolkata": "인도 콜카타 뭄바이 india",
    "Asia/Dubai": "아랍에미리트",
    "Asia/Ulaanbaatar": "울란바토르 몽골",
    "Asia/Vladivostok": "블라디보스토크 러시아",
    "Europe/Moscow": "모스크바 러시아",
    "Europe/London": "영국 uk",
    "Europe/Paris": "프랑스 france",
    "Europe/Berlin": "독일 germany",
    "Europe/Rome": "로마 이탈리아",
    "Europe/Madrid": "마드리드 스페인",
    "Europe/Amsterdam": "암스테르담 네덜란드",
    "Europe/Istanbul": "이스탄불 튀르키예 터키",
    "America/New_York": "미국 동부 usa",
    "America/Chicago": "미국 중부 usa",
    "America/Denver": "덴버 미국 산악 usa",
    "America/Los_Angeles": "엘에이 샌프란시스코 미국 서부 usa",
    "America/Anchorage": "앵커리지 알래스카",
    "America/Toronto": "토론토 캐나다",
    "America/Vancouver": "밴쿠버 캐나다",
    "America/Mexico_City": "멕시코시티 멕시코",
    "America/Sao_Paulo": "브라질",
    "America/Argentina/Buenos_Aires": "부에노스아이레스 아르헨티나",
    "Pacific/Honolulu": "하와이",
    "Pacific/Guam": "괌",
    "Pacific/Auckland": "뉴질랜드",
    "Australia/Sydney": "호주",
    "Australia/Melbourne": "멜버른 호주",
    "Australia/Perth": "퍼스 호주",
    "Africa/Cairo": "카이로 이집트",
    "Africa/Johannesburg": "요하네스버그 남아공 남아프리카",
    "UTC": "협정 세계시 세계 표준시",
    "Etc/UTC": "협정 세계시 세계 표준시"
};

// The provider snapshot is bounded to 1024 exact identifiers by SystemTimeCard.
// Prepare comparison strings and display rows once per snapshot, not per
// keystroke. Keep duplicates/order for callers outside that card as before.
function buildSystemZoneIndex(zones) {
    if (!Array.isArray(zones)) return [];
    const aliasesByZone = new Map(cities.map(entry => [entry.zone, entry]));
    return zones.filter(zone => typeof zone === "string" && zone).map(zone => {
        const entry = aliasesByZone.get(zone);
        const canonical = zone.toLowerCase();
        const aliases = Object.prototype.hasOwnProperty.call(systemZoneAliases, zone) ? " " + systemZoneAliases[zone] : "";
        return {
            row: {id: zone, label: entry ? entry.name + " · " + zone : zone},
            canonical: canonical,
            searchable: canonical.replace(/[_/]/g, " ") + (entry ? " " + entry.name + " " + entry.id : "") + aliases
        };
    });
}

function filterSystemZoneIndex(index, query) {
    const needle = typeof query === "string" ? query.normalize("NFKC").toLowerCase().trim() : "";
    const terms = needle.split(/[\s/_-]+/).filter(Boolean);
    if (!needle) return index.map(record => record.row);
    return index.filter(record => record.canonical.includes(needle)
        || (terms.length > 0 && terms.every(term => record.searchable.includes(term))))
        .map(record => record.row);
}

function systemZoneFilter(zones, query) {
    return filterSystemZoneIndex(buildSystemZoneIndex(zones), query).map(row => row.id);
}

// Day of month of the nth (1-based) or last (n = -1) weekday in a month (0-based).
function nthWeekday(year, month, weekday, n) {
    if (n > 0) {
        const first = new Date(Date.UTC(year, month, 1)).getUTCDay();
        return 1 + (weekday - first + 7) % 7 + (n - 1) * 7;
    }
    const lastDay = new Date(Date.UTC(year, month + 1, 0)).getUTCDate();
    const last = new Date(Date.UTC(year, month, lastDay)).getUTCDay();
    return lastDay - (last - weekday + 7) % 7;
}

// UTC instant of a wall-clock time written in a fixed offset.
function wallToUtc(year, month, day, hour, offset) {
    return Date.UTC(year, month, day, hour) - offset * MINUTE;
}

// The model's UTC rules depend only on rule, standard offset and year.
// Keep one year per rule/offset, bounded even for unusual callers.
const dstTransitionCache = new Map();
function dstTransitions(rule, base, year) {
    const summer = base + 60;
    if (rule === "eu") {
        // Last Sunday of March to last Sunday of October, both at 01:00 UTC.
        const start = Date.UTC(year, 2, nthWeekday(year, 2, 0, -1), 1);
        const end = Date.UTC(year, 9, nthWeekday(year, 9, 0, -1), 1);
        return {start, end, southern: false};
    }
    if (rule === "us") {
        // Second Sunday of March 02:00 to first Sunday of November 02:00 local.
        const start = wallToUtc(year, 2, nthWeekday(year, 2, 0, 2), 2, base);
        const end = wallToUtc(year, 10, nthWeekday(year, 10, 0, 1), 2, summer);
        return {start, end, southern: false};
    }
    if (rule === "au" || rule === "nz") {
        // Southern summer: ends the first Sunday of April at 03:00 local
        // summer time, starts again at 02:00 local standard time on the first
        // Sunday of October (Australia) or the last Sunday of September (NZ).
        const end = wallToUtc(year, 3, nthWeekday(year, 3, 0, 1), 3, summer);
        const start = rule === "au"
            ? wallToUtc(year, 9, nthWeekday(year, 9, 0, 1), 2, base)
            : wallToUtc(year, 8, nthWeekday(year, 8, 0, -1), 2, base);
        return {start, end, southern: true};
    }
    return null;
}

function dstActive(rule, base, utcMs) {
    if (!rule) return false;
    const year = new Date(utcMs + base * MINUTE).getUTCFullYear();
    if (!Number.isFinite(year)) return false;
    // Date.UTC is independent of the system time zone. Invalid or
    // nonnumeric offsets do not participate in the cache.
    const cacheable = typeof rule === "string" && typeof base === "number" && Number.isFinite(base);
    const key = cacheable ? rule + ":" + base : "";
    let entry = cacheable ? dstTransitionCache.get(key) : null;
    if (!entry || entry.year !== year) {
        const transitions = dstTransitions(rule, base, year);
        if (!transitions) return false;
        entry = {year, transitions};
        if (cacheable) {
            if (dstTransitionCache.size >= 16 && !dstTransitionCache.has(key))
                dstTransitionCache.delete(dstTransitionCache.keys().next().value);
            dstTransitionCache.set(key, entry);
        }
    }
    const {start, end, southern} = entry.transitions;
    return southern ? utcMs < end || utcMs >= start : utcMs >= start && utcMs < end;
}

// Minutes east of UTC for a city at an instant.
function offsetAt(cityId, utcMs) {
    const c = city(cityId);
    if (!c || !Number.isFinite(utcMs) || !Number.isFinite(new Date(utcMs + c.base * MINUTE).getTime())) return null;
    return c.base + (dstActive(c.dst, c.base, utcMs) ? 60 : 0);
}

function isSummerTime(cityId, utcMs) {
    const c = city(cityId);
    return !!c && offsetAt(cityId, utcMs) !== null && dstActive(c.dst, c.base, utcMs);
}

// Wall-clock fields of a city at an instant.
function localParts(cityId, utcMs) {
    return localPartsForCity(city(cityId), utcMs);
}

function localPartsForCity(c, utcMs) {
    if (!c || !Number.isFinite(utcMs)) return null;
    const offset = c.base + (dstActive(c.dst, c.base, utcMs) ? 60 : 0);
    const d = new Date(utcMs + offset * MINUTE);
    if (!Number.isFinite(d.getTime())) return null;
    return {year: d.getUTCFullYear(), month: d.getUTCMonth() + 1, day: d.getUTCDate(),
            hour: d.getUTCHours(), minute: d.getUTCMinutes(), weekday: d.getUTCDay(), offset: offset};
}

// Instant of a wall-clock time in a city. Times skipped by a spring-forward
// change resolve one hour later and report `shifted`; repeated autumn times
// use the earlier (summer-time) instant by default, or the later one when
// explicitly selected.
function toUtc(cityId, year, month, day, minutes, preferLater) {
    const c = city(cityId);
    if (!c) return null;
    // Date.UTC silently rolls over invalid dates and treats years 0–99
    // specially. Bound the rule model and validate before conversion.
    if (!Number.isInteger(year) || year < 1900 || year > 9998
            || !Number.isInteger(month) || !Number.isInteger(day)
            || !Number.isInteger(minutes) || minutes < 0 || minutes >= 1440) return null;
    const wall = Date.UTC(year, month - 1, day, 0, minutes);
    const check = new Date(wall);
    if (check.getUTCFullYear() !== year || check.getUTCMonth() !== month - 1 || check.getUTCDate() !== day) return null;
    const candidates = [wall - c.base * MINUTE];
    if (c.dst) candidates.unshift(wall - (c.base + 60) * MINUTE);
    const matches = candidates.filter(candidate =>
        offsetAt(cityId, candidate) * MINUTE === wall - candidate);
    if (matches.length === 1) return {utcMs: matches[0], shifted: false};
    if (matches.length === 2) return {
        utcMs: matches[preferLater === true ? 1 : 0], shifted: false,
        repeated: true, earlierUtcMs: matches[0], laterUtcMs: matches[1]
    };
    // Nonexistent local time: read it with the offset in force just before.
    const before = candidates[candidates.length - 1];
    return {utcMs: before, shifted: true};
}

function twoDigits(value) {
    return (value < 10 ? "0" : "") + value;
}

function formatTime(parts) {
    return parts ? twoDigits(parts.hour) + ":" + twoDigits(parts.minute) : "";
}

const weekdays = ["일", "월", "화", "수", "목", "금", "토"];

function formatDate(parts) {
    return parts ? parts.month + "월 " + parts.day + "일 (" + weekdays[parts.weekday] + ")" : "";
}

function formatOffset(minutes) {
    const sign = minutes < 0 ? "-" : "+";
    const abs = Math.abs(minutes);
    return "UTC" + sign + Math.floor(abs / 60) + (abs % 60 ? ":" + twoDigits(abs % 60) : "");
}

// "7시간 느림", "3시간 30분 빠름", "시차 없음" for a city compared with the base.
function differenceLabel(minutes) {
    if (!minutes) return "시차 없음";
    const abs = Math.abs(minutes);
    const hours = Math.floor(abs / 60), rest = abs % 60;
    const amount = (hours ? hours + "시간" : "") + (hours && rest ? " " : "") + (rest ? rest + "분" : "");
    return amount + (minutes > 0 ? " 빠름" : " 느림");
}

// Calendar-day relation of a city's date to the base city's date.
function dayRelation(parts, baseParts) {
    if (!parts || !baseParts) return "";
    const a = Date.UTC(parts.year, parts.month - 1, parts.day);
    const b = Date.UTC(baseParts.year, baseParts.month - 1, baseParts.day);
    const days = Math.round((a - b) / (24 * HOUR));
    return days === 0 ? "같은 날" : days === 1 ? "다음 날" : days === -1 ? "전날"
        : Math.abs(days) + (days > 0 ? "일 뒤" : "일 전");
}

// "14:30", "1430", "9", "9:5", "오후 2:30", "pm 2" -> minutes after midnight.
function parseTime(text) {
    let s = String(text === undefined || text === null ? "" : text).normalize("NFKC").trim().toLowerCase();
    if (!s) return null;
    // Exact names avoid ambiguous combinations such as "오전 정오".
    if (s === "정오" || s === "noon") return 720;
    if (s === "자정" || s === "midnight") return 0;
    let meridiem = "";
    const marker = /^(오전|오후|am|pm|a\.m\.|p\.m\.)\s*|\s*(오전|오후|am|pm|a\.m\.|p\.m\.)$/.exec(s);
    if (marker) {
        meridiem = (marker[1] || marker[2]).replace(/\./g, "");
        s = s.replace(marker[0], "").trim();
    }
    let hour, minute;
    let m = /^(\d{1,2})\s*[:.시]\s*(\d{1,2})\s*분?$/.exec(s);
    if (m) { hour = +m[1]; minute = +m[2]; }
    else if ((m = /^(\d{1,2})\s*시\s*반$/.exec(s))) { hour = +m[1]; minute = 30; }
    else if ((m = /^(\d{1,2})\s*시?$/.exec(s))) { hour = +m[1]; minute = 0; }
    else if ((m = /^(\d{1,2})(\d{2})$/.exec(s))) { hour = +m[1]; minute = +m[2]; }
    else return null;
    if (minute > 59) return null;
    if (meridiem) {
        if (hour < 1 || hour > 12) return null;
        const pm = meridiem === "오후" || meridiem === "pm";
        hour = hour % 12 + (pm ? 12 : 0);
    } else if (hour > 23) {
        return null;
    }
    return hour * 60 + minute;
}

// One row per selected city for an instant, compared with the base city.
function rows(cityIds, baseId, utcMs, includeYear = false) {
    const baseParts = localParts(baseId, utcMs);
    if (!baseParts) return [];
    const result = [];
    for (let i = 0; i < cityIds.length; i++) {
        const c = city(cityIds[i]);
        if (!c) continue;
        const parts = c.id === baseId ? baseParts : localPartsForCity(c, utcMs);
        if (!parts) continue;
        result.push({
            id: c.id, name: c.name, time: formatTime(parts),
            date: (includeYear ? parts.year + "년 " : "") + formatDate(parts),
            fullDate: parts.year + "년 " + formatDate(parts),
            offset: formatOffset(parts.offset), summer: parts.offset !== c.base,
            difference: c.id === baseId ? "기준" : differenceLabel(parts.offset - baseParts.offset),
            day: dayRelation(parts, baseParts)
        });
    }
    return result;
}

function summary(rowList) {
    // Copy a self-contained local date and offset even when the screen uses
    // compact dates or only a destination (not the base) repeats an hour.
    return rowList.map(row => row.name + " " + row.fullDate + " " + row.time
        + (row.difference === "기준" ? " (기준)" : " · " + row.difference
           + (row.day !== "같은 날" ? " · " + row.day : ""))
        + " · " + row.offset).join("\n");
}
