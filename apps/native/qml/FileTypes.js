.pragma library

// Display hints only: extensions do not validate file contents or permissions.
const groups = {
    '3D': ['blend', 'obj', 'mtl', 'fbx', 'gltf', 'glb', 'usd', 'usda', 'usdc', 'usdz', 'stl', 'abc', 'ply', 'dae'],
    IMG: ['png', 'jpg', 'jpeg', 'webp', 'gif', 'bmp', 'tif', 'tiff', 'exr', 'hdr', 'psd', 'svg', 'avif'],
    TXT: ['txt', 'md', 'markdown', 'log', 'csv', 'json', 'py', 'js', 'qml', 'rs', 'toml', 'yaml', 'yml', 'ini', 'xml', 'html', 'css'],
    PDF: ['pdf'],
    ZIP: ['zip', '7z', 'rar', 'tar', 'gz', 'bz2', 'xz', 'zst'],
    VID: ['mp4', 'mov', 'mkv', 'webm', 'avi'],
    AUD: ['mp3', 'wav', 'flac', 'ogg', 'm4a', 'aac', 'opus'],
    DOC: ['doc', 'docx', 'odt', 'xls', 'xlsx', 'ods', 'ppt', 'pptx', 'odp']
};
const markers = Object.create(null);
for (const group of Object.keys(groups))
    for (const suffix of groups[group]) markers[suffix] = group;

function typeMarker(name, kind) {
    if (kind === 'link') return '↗';
    if (kind === 'other') return '?';
    if (kind !== 'file' || typeof name !== 'string') return '';
    const dot = name.lastIndexOf('.');
    if (dot <= 0 || dot === name.length - 1) return '';
    return markers[name.slice(dot + 1).toLowerCase()] || '';
}

// Mirror files_mutations.validate_name for draft feedback only. The Python
// helper remains the authority for filesystem identity, permissions and names.
function nameDraft(value) {
    if (typeof value !== "string") return {bytes:0,error:"invalid"};
    let bytes = 0;
    for (const ch of value) {
        const code = ch.codePointAt(0);
        if (code >= 0xd800 && code <= 0xdfff) return {bytes,error:"invalid"};
        bytes += code < 0x80 ? 1 : code < 0x800 ? 2 : code < 0x10000 ? 3 : 4;
    }
    // Python str.strip differs from ECMAScript trim (notably FEFF).
    if (!value || value === "." || value === ".."
            || /^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]|[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]$/.test(value)
            || /[\/\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/.test(value))
        return {bytes,error:"invalid"};
    return {bytes,error:bytes > 255 ? "too-long" : ""};
}

// Preserve the ordinary file suffix during an initial rename selection.
// Treat common compressed tar suffixes as one unit. Dotfiles and directories
// are literal names, not a stem plus an extension.
function renameSuffix(name, kind) {
    if (kind !== "file" || typeof name !== "string") return "";
    const dot = name.lastIndexOf(".");
    if (dot <= 0 || dot === name.length-1 || !/[^.]/.test(name.slice(0,dot))) return "";
    const compound = /(\.tar\.(?:gz|bz2|xz|zst))$/i.exec(name);
    if (compound && /[^.]/.test(name.slice(0,compound.index))) return compound[1];
    return name.slice(dot);
}
function renameSelectionEnd(name, kind) {
    return typeof name === "string" ? name.length - renameSuffix(name,kind).length : 0;
}
