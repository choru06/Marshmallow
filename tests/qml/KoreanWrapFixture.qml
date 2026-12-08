// SPDX-License-Identifier: MIT
import QtQuick
import Quickshell

// Exercise real Korean glyph metrics instead of depending on the runner's
// installed sans-serif fallback. This is the same bundled font as Config.qml.
Item {
    visible: false
    readonly property string family: bundled.name
    readonly property bool ready: bundled.status === FontLoader.Ready
    FontLoader {
        id: bundled
        source: "file://" + Quickshell.shellPath("../typography/SUIT-Variable.ttf").split("/").map(encodeURIComponent).join("/")
    }
    TextMetrics { id: metrics }
    function advance(font, text) {
        metrics.font = font;
        metrics.text = text;
        return metrics.advanceWidth;
    }
    // Short words avoid depending on a particular word-break position.
    // Use a title within the real 40-character settings limit.
    function twoLineSample(font, width) {
        let text = "한글";
        while (text.length + 3 <= 40 && advance(font, text) <= width * 1.15)
            text += " 한글";
        return text;
    }
}
