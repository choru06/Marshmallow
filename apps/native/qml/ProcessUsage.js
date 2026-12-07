.pragma library

// One logical CPU = 100%. Saturate only the visual track, not the reading.
function cpuFraction(percent) {
    if (typeof percent !== "number" || !isFinite(percent) || percent < 0) return -1;
    return Math.min(1, percent / 100);
}

// RSS is a share of physical RAM, not an exclusive allocation or memory limit.
function memoryFraction(rss, total) {
    if (!Number.isSafeInteger(rss) || rss < 0 || !Number.isSafeInteger(total) || total <= 0)
        return -1;
    return Math.min(1, rss / total);
}
