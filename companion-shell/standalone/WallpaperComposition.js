.pragma library

function dessertBounds(width, height) {
    if (!Number.isFinite(width) || !Number.isFinite(height) || width <= 0 || height <= 0)
        return {x: 0, y: 0, width: 0, height: 0};
    const size = Math.min(width * 0.44, height * 0.49, 720);
    const tall = size * 190 / 320;
    return {x: width * 0.955 - size, y: height * 0.88 - tall, width: size, height: tall};
}
