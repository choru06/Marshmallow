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
