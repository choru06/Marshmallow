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

function commitDirection(distance, velocity, direction, threshold, minimumFlickDistance, flickVelocity) {
    if (!Number.isFinite(distance) || !Number.isFinite(velocity)) return 0;
    const sign = distance < 0 ? -1 : 1;
    if (distance === 0 || (direction !== 0 && sign !== direction)) return 0;
    // Pulling back quickly is an intentional cancellation, even past the detent.
    if (velocity * sign <= -flickVelocity) return 0;
    if (Math.abs(distance) >= threshold) return sign;
    return Math.abs(distance) >= minimumFlickDistance && velocity * sign >= flickVelocity ? sign : 0;
}
