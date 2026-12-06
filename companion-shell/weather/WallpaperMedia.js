// SPDX-License-Identifier: MIT
.pragma library

// Only explicitly selected local files reach Qt's image/video decoders. Absolute
// paths are encoded as paths, so a literal # or ? cannot turn into a URL suffix.
function inspectSource(value) {
    const input = String(value || "");
    if (!input) return {source: "", kind: "", error: ""};
    if (input.length > 4096 || /[\x00-\x1f\x7f\\]/.test(input))
        return {source: "", kind: "", error: "invalid"};
    let path = "";
    if (input.startsWith("/") && !input.startsWith("//")) {
        path = input;
    } else {
        const match = /^file:\/\/(?:localhost)?(\/[^?#]*)$/i.exec(input);
        if (!match) return {source: "", kind: "", error: "local-only"};
        try { path = decodeURIComponent(match[1]); }
        catch (_) { return {source: "", kind: "", error: "invalid"}; }
    }
    if (!path.startsWith("/") || path.startsWith("//") || /[\x00-\x1f\x7f\\]/.test(path))
        return {source: "", kind: "", error: "invalid"};
    const extension = path.slice(path.lastIndexOf(".") + 1).toLowerCase();
    const kind = extension === "gif" ? "gif"
        : ["mp4", "webm", "mkv", "mov", "m4v", "ogv"].includes(extension) ? "video" : "";
    if (!kind) return {source: "", kind: "", error: "format"};
    let source = "";
    // An unpaired UTF-16 surrogate cannot be percent-encoded (URIError).
    try { source = "file://" + path.split("/").map(encodeURIComponent).join("/"); }
    catch (_) { return {source: "", kind: "", error: "invalid"}; }
    return {source: source, kind: kind, error: ""};
}

function message(code, korean) {
    const labels = {
        "local-only": ["로컬 GIF 또는 동영상 파일을 선택해 주세요. 원격 주소는 재생하지 않습니다.", "Choose a local GIF or video file. Remote URLs are not played."],
        "invalid": ["파일 경로가 올바르지 않습니다.", "The file path is invalid."],
        "format": ["GIF, MP4, WebM, MKV, MOV, M4V 또는 OGV 파일을 선택해 주세요.", "Choose a GIF, MP4, WebM, MKV, MOV, M4V or OGV file."],
        "gif-error": ["GIF를 열 수 없습니다. 파일 위치와 접근 권한을 확인해 주세요.", "Cannot open the GIF. Check its location and permissions."],
        "video-unavailable": ["이 환경에서 Qt Multimedia 영상 모듈을 불러올 수 없습니다. 그림과 GIF는 계속 사용할 수 있습니다.", "Qt Multimedia could not be loaded here. Artwork and GIFs remain available."],
        "video-error": ["영상을 재생할 수 없습니다. 파일과 설치된 영상 코덱을 확인해 주세요.", "Cannot play this video. Check the file and installed video codecs."]
    };
    return labels[code] ? labels[code][korean ? 0 : 1] : "";
}
