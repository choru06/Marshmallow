// SPDX-License-Identifier: MIT
pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Io

// One system-output monitor and six-band analyzer per shell. A view subscribes
// only while its compact media bars are actually being presented.
Scope {
    id: spectrum
    property var command: Quickshell.env("MARSHMALLOW_DAEMON")
        ? [Quickshell.env("MARSHMALLOW_DAEMON"), "--audio-spectrum"]
        : ["sh", "-c", 'for daemon do if [ -x "$daemon" ]; then exec "$daemon" --audio-spectrum; fi; done; exec marshmallow-daemon --audio-spectrum',
           "island-spectrum", Quickshell.shellPath("bin/marshmallow-daemon"),
           Quickshell.shellPath("../build/standalone-rust/release/marshmallow-daemon")]
    property bool directRequested: false
    property var viewers: []
    readonly property bool wanted: directRequested || viewers.length > 0
    property var levels: []
    function watch(owner, requested) {
        if (!owner) return;
        const index = viewers.indexOf(owner);
        if (requested && index < 0) viewers = viewers.concat([owner]);
        else if (!requested && index >= 0) viewers = viewers.filter(viewer => viewer !== owner);
    }
    function clear() {
        if (levels.length) levels = [];
    }
    function accept(line) {
        if (!wanted) return false;
        let frame;
        try { frame = JSON.parse(line).bars; }
        catch (_) { return false; }
        if (!Array.isArray(frame) || frame.length !== 6 || !frame.every(Number.isFinite)) return false;
        const next = frame.map(value => Math.max(0, Math.min(1, value)));
        // Silence and repeated quantized frames need no QML binding updates.
        if (levels.length !== next.length || next.some((value, index) => value !== levels[index]))
            levels = next;
        return true;
    }
    onWantedChanged: if (!wanted) clear()
    Process {
        id: worker
        objectName: "islandSpectrum"
        command: spectrum.command
        running: spectrum.wanted
        onExited: spectrum.clear()
        stdout: SplitParser {
            onRead: line => spectrum.accept(line)
        }
    }
}
