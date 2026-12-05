.pragma library

// Tinted copies of the bundled monochrome SVG glyphs, shared by every
// ShellGlyph: each file is read once and each (file, tone) data URL is built
// once, instead of a blocking read and a new URL per glyph instance.
var sources = Object.create(null);
var tinted = Object.create(null);
// A live colour mixer can generate thousands of distinct tones in one session.
// Bound the data-URL cache without invalidating URLs held by existing glyphs.
var toneLimit = 256;
var toneOrder = [];
// Files read so far, for checks.
var reads = 0;

function has(file) {
    return Object.prototype.hasOwnProperty.call(sources, file);
}

// A file that could not be read is remembered too, so it is not read again;
// its glyphs keep the untinted image.
function store(file, text) {
    reads += 1;
    if (file) sources[file] = typeof text === "string" && text ? text : null;
}

// The tinted data URL, or "" while the file has not been read or is unreadable.
function url(file, tone) {
    if (!has(file) || !sources[file]) return "";
    var key = file + "|" + tone;
    var index = toneOrder.indexOf(key);
    if (index >= 0) toneOrder.splice(index, 1);
    else {
        tinted[key] = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(sources[file].replace(/#212121\b|\bcurrentColor\b/gi, tone));
        if (toneOrder.length >= toneLimit) delete tinted[toneOrder.shift()];
    }
    toneOrder.push(key);
    return tinted[key];
}
