// SPDX-License-Identifier: MIT
.pragma library

// The direction and media type distinguish capture from playback and output
// monitor streams. Never infer capture from a default source or mute setting.
function inputLinks(links) {
    const result = [];
    if (!links) return result;
    for (let i = 0; i < links.length; ++i) {
        const link = links[i];
        if (!link) continue;
        const source = link.source;
        const target = link.target;
        if (source && source.audio && source.isSink === false && source.isStream === false
                && target && target.audio && target.isSink === true && target.isStream === true
                && Number.isInteger(target.id) && target.id > 0)
            result.push(link);
    }
    return result;
}

// A stereo connection has separate PipeWire links; count its target stream
// once. A muted input may still be connected, so mute is deliberately ignored.
function activeStreams(ready, links, activeState) {
    if (ready !== true || activeState === undefined || activeState === null) return 0;
    const ids = new Set();
    for (const link of inputLinks(links)) {
        if (link.state === activeState) ids.add(link.target.id);
    }
    return ids.size;
}

// The apps behind active capture streams, once per stream. The name comes only
// from the stream's own PipeWire properties (bound by the observer's tracker).
function inputApps(links, activeState) {
    const apps = [];
    if (activeState === undefined || activeState === null) return apps;
    const seen = new Set();
    for (const link of inputLinks(links)) {
        if (link.state !== activeState || seen.has(link.target.id)) continue;
        seen.add(link.target.id);
        const props = link.target.properties && typeof link.target.properties === "object" ? link.target.properties : {};
        const binary = typeof props["application.process.binary"] === "string" ? props["application.process.binary"] : "";
        const name = typeof props["application.name"] === "string" && props["application.name"].trim()
            ? props["application.name"] : binary.slice(binary.lastIndexOf("/") + 1);
        const pid = Number(props["application.process.id"]);
        apps.push({app: name || null, pid: Number.isSafeInteger(pid) && pid > 0 ? pid : null});
    }
    return apps;
}
