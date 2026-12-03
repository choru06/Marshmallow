.pragma library

// A direction is a sign along the chosen axis, never a screen-edge gesture.
// Keep the undecided band around a diagonal so scrolling can keep its grab.
function intent(primary, cross, direction, threshold) {
    const along = Math.abs(primary);
    const across = Math.abs(cross);
    if (Math.max(along, across) < threshold) return 0;
    if (across > along * 1.15) return -1;
    if (along < across * 1.25) return 0;
    if (direction !== 0 && primary * direction <= 0) return -1;
    return 1;
}

// Rendering speed has a separate filter from gesture acceptance. Ignore
// duplicate coordinates, but accept same-timestamp position samples using the
// minimum sample interval rather than resetting the filtered velocity to zero.
function visualVelocitySample(previous, delta, elapsed, smoothing) {
    if (!Number.isFinite(delta) || !Number.isFinite(elapsed) || elapsed < 0 || elapsed > 150) return 0;
    if (delta === 0) return Number.isFinite(previous) ? previous : 0;
    var dt = Math.max(8, elapsed);
    var sample = Math.max(-4000, Math.min(4000, delta * 1000 / dt));
    if (!Number.isFinite(previous) || sample * previous <= 0) return sample;
    var filter = Number.isFinite(smoothing) ? Math.max(8, Math.min(80, smoothing)) : 32;
    var mix = 1 - Math.exp(-dt / filter);
    return previous + (sample - previous) * mix;
}

// A pause before lift smoothly removes residual visual momentum. Raw commit
// thresholds and their historical 100ms cutoff remain unchanged.
function releaseVisualVelocity(velocity, age) {
    if (!Number.isFinite(velocity) || !Number.isFinite(age) || age < 0 || age >= 100) return 0;
    var t = Math.max(0, (age - 24) / 76);
    return velocity * (1 - t * t * (3 - 2 * t));
}

function commitDirection(distance, velocity, direction, threshold, minimumFlickDistance, flickVelocity) {
    if (!Number.isFinite(distance) || !Number.isFinite(velocity)) return 0;
    const sign = distance < 0 ? -1 : 1;
    if (distance === 0 || (direction !== 0 && sign !== direction)) return 0;
    // Pulling back quickly is an intentional cancellation, even past the detent.
    if (velocity * sign <= -flickVelocity) return 0;
    if (Math.abs(distance) >= threshold) return sign;
    return Math.abs(distance) >= minimumFlickDistance && velocity * sign >= flickVelocity ? sign : 0;
}
