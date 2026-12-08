// SPDX-License-Identifier: MIT
.pragma library

// Tightly packed, uncompressed 2D texel payload, not driver allocation.
// Dimensions halve with floor rounding independently, down to 1 x 1.
function estimate(width, height, channels, bits, mipmaps, count) {
    if (![width, height].every(n => Number.isInteger(n) && n >= 1 && n <= 10000000)
            || ![1, 2, 3, 4].includes(channels) || ![8, 16, 32].includes(bits)
            || typeof mipmaps !== "boolean" || !Number.isInteger(count) || count < 1 || count > 1000)
        return null;
    const bytesPerPixel = channels * bits / 8;
    const baseBytes = width * height * bytesPerPixel;
    let bytes = baseBytes, levels = 1;
    if (mipmaps) {
        while (width > 1 || height > 1) {
            width = Math.max(1, Math.floor(width / 2));
            height = Math.max(1, Math.floor(height / 2));
            bytes += width * height * bytesPerPixel;
            levels++;
        }
    }
    const totalBytes = bytes * count;
    if (!Number.isSafeInteger(totalBytes)) return null;
    return {baseBytes, textureBytes: bytes, totalBytes, levels};
}

function displayBytes(bytes) {
    if (!Number.isSafeInteger(bytes) || bytes < 0) return "";
    const units = ["B", "KiB", "MiB", "GiB", "TiB", "PiB"];
    let value = bytes, i = 0;
    while (i < units.length - 1 && value >= 1024) {
        value /= 1024;
        i++;
    }
    if (i < units.length - 1 && Number(value.toFixed(2)) >= 1024) {
        value /= 1024;
        i++;
    }
    return (i === 0 ? String(value) : String(Number(value.toFixed(2)))) + " " + units[i];
}
