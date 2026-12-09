.pragma library

function ownPath(map, key) {
    return map && Object.prototype.hasOwnProperty.call(map,key) && typeof map[key] === "string" ? map[key] : "";
}
function overrideFor(mode, map, id) {
    return mode === "custom" ? ownPath(map,id) : "";
}
// Return either a checked catalogue file or an icon name for the system
// provider. Installed packs never change the user's global desktop theme.
function resolve(entry, fallbackIcon, generic, mode, originals, overrides, pack) {
    var name = (entry && entry.icon) || fallbackIcon || generic;
    var id = (entry && entry.id) || fallbackIcon || "";
    var selected = overrideFor(mode,overrides,id);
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
    if (mode === "original" || mode === "pack" || (mode === "custom" && !branded))
        selected = ownPath(originals,key);
    return {file:selected,name:name};
}
