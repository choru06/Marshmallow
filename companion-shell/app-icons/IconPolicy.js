.pragma library

function ownPath(map, key) {
    return map && Object.prototype.hasOwnProperty.call(map,key) && typeof map[key] === "string" ? map[key] : "";
}
function overrideFor(mode, map, id, overlay) {
    return mode === "custom" || overlay === true ? ownPath(map,id) : "";
}
function validPack(value) {
    if (!value || typeof value !== "object" || Array.isArray(value)) return false;
    var keys = Object.keys(value);
    return keys.length <= 4096 && keys.every(function (key) {
        return key.length > 0 && key.length <= 255 && !key.includes("/") &&
            typeof value[key] === "string" && value[key].length <= 8192 && value[key].startsWith("file:///");
    });
}
// Return either a checked catalogue file or an icon name for the system
// provider. Installed packs never change the user's global desktop theme.
function resolve(entry, fallbackIcon, generic, mode, originals, overrides, pack, overlay) {
    var name = (entry && entry.icon) || fallbackIcon || generic;
    var id = (entry && entry.id) || fallbackIcon || "";
    var selected = overrideFor(mode,overrides,id,overlay);
    if (selected) return {file:selected,name:""};
    var absolute = name.startsWith("/") || name.startsWith("file:///");
    var key = name.replace(/\.(?:svgz?|png|xpm)$/i,"");
    if (mode === "pack") {
        selected = (!absolute ? ownPath(pack,key) : "") || ownPath(pack,id);
        if (selected) return {file:selected,name:""};
    }
    if (absolute) return {file:ownPath(originals,name),name:generic};
    var branded = id.toLowerCase().startsWith("org.kde.") || id.toLowerCase().startsWith("org.marshmallow.")
        || name.startsWith("org.kde.");
    // An app-named Marshmallow icon is shipped artwork, not a generic
    // desktop icon alias. The catalogue finds it even without a Qt theme.
    var nativeArtwork = id === key && id.startsWith("org.marshmallow.");
    if (mode === "original" || mode === "pack" || (mode === "custom" && (!branded || nativeArtwork)))
        selected = ownPath(originals,key);
    return {file:selected,name:name};
}
