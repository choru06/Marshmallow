.pragma library

// Binary memory units, independent of decimal disk-capacity formatting.
// Missing/unsafe measurements must not be presented as zero.
function memoryBytes(value) {
    if (!Number.isSafeInteger(value) || value < 0) return "";
    if (value < 1024) return String(value) + " B";
    const units = ["KiB", "MiB", "GiB", "TiB", "PiB"];
    let scaled = value / 1024;
    let index = 0;
    // Promote values whose displayed precision reaches the next unit.
    while (index < units.length - 1 && Math.round(scaled * 10) >= 10240) {
        scaled /= 1024;
        index++;
    }
    return (Math.round(scaled * 10) / 10).toFixed(1) + " " + units[index];
}
