.pragma library

// Only consecutive absolute level updates supersede one another. Actions
// between them (for example mute) must keep their original order.
function append(queue, verb, argument, limit) {
    const result = queue.slice();
    const latest = result.length ? result[result.length - 1] : null;
    if ((verb === "volume" || verb === "brightness") && latest && latest[0] === verb)
        result[result.length - 1] = [verb, argument];
    else if (result.length < limit)
        result.push([verb, argument]);
    else
        return null;
    return result;
}

function response(text) {
    try {
        const data = JSON.parse(text);
        if (data && typeof data === "object" && !Array.isArray(data) && typeof data.ok === "boolean")
            return data;
    } catch (_) {}
    return {ok: false};
}
