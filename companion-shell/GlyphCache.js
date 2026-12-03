.pragma library

// Tinted copies of the bundled monochrome SVG glyphs, shared by every
// ShellGlyph: each file is read once and each (file, tone) data URL is built
// once, instead of a blocking read and a new URL per glyph instance.
var sources = {};
var tinted = {};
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
    if (!Object.prototype.hasOwnProperty.call(tinted, key))
        tinted[key] = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(sources[file].replace(/#212121/gi, tone));
    return tinted[key];
}
