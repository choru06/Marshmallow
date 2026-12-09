.pragma library

// Tinted copies of the bundled monochrome SVG glyphs, shared by every
// ShellGlyph: each file is read once and each (file, tone) data URL is built
// once, instead of a blocking read and a new URL per glyph instance.
var sources = Object.create(null);
// Static URI fragments are encoded once per source, not for every new tone.
var encodedParts = Object.create(null);
// Map insertion order is the LRU order; hits no longer scan or shift an array.
var tinted = new Map();
// A live colour mixer can generate thousands of distinct tones in one session.
// Bound the data-URL cache without invalidating URLs held by existing glyphs.
var toneLimit = 256;
// Files read so far, for checks.
var reads = 0;

function has(file) {
    return Object.prototype.hasOwnProperty.call(sources, file);
}

// A file that could not be read is remembered too, so it is not read again;
// its glyphs keep the untinted image.
function store(file, text) {
    reads += 1;
    if (file) {
        if (has(file)) {
            // Existing glyphs keep their URLs; later callers must not reuse
            // an obsolete compiled source if a fixture/provider replaces it.
            delete encodedParts[file];
            const prefix=file+"|";
            for (const key of tinted.keys()) if (key.startsWith(prefix)) tinted.delete(key);
        }
        sources[file] = typeof text === "string" && text ? text : null;
    }
}

// The tinted data URL, or "" while the file has not been read or is unreadable.
function url(file, tone) {
    if (!has(file) || !sources[file]) return "";
    var key = file + "|" + tone;
    if (tinted.has(key)) {
        var cached = tinted.get(key);
        tinted.delete(key);
        tinted.set(key, cached);
        return cached;
    }
    var body;
    // Canonical RGB is the only hot path from ShellGlyph. Preserve the old
    // String.replace semantics for other callers (including dollar escapes).
    if (typeof tone === "string" && /^#[0-9a-f]{6}$/i.test(tone)) {
        if (!encodedParts[file]) encodedParts[file] = sources[file]
            .split(/#212121\b|\bcurrentColor\b/gi).map(encodeURIComponent);
        body = encodedParts[file].join("%23"+tone.slice(1));
    } else {
        body = encodeURIComponent(sources[file].replace(/#212121\b|\bcurrentColor\b/gi, tone));
    }
    var result = "data:image/svg+xml;charset=utf-8," + body;
    if (tinted.size >= toneLimit) tinted.delete(tinted.keys().next().value);
    tinted.set(key, result);
    return result;
}

// QML colour strings use ARGB for alpha, while SVG may interpret the
// eight-digit colour differently. Cache opaque RGB only; the image applies
// alpha once as a whole, preserving the artwork's own antialiasing/opacity.
function rgbTone(r,g,b) {
    if (![r,g,b].every(Number.isFinite)) return "";
    return "#" + [r,g,b].map(channel => Math.round(Math.max(0,Math.min(1,channel))*255)
        .toString(16).padStart(2,"0")).join("");
}
