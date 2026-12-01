import QtQuick
import "design.js" as Design

// A cached raster shadow also works with the Qt Quick software renderer.
Canvas {
    id: shadow
    required property real cornerRadius
    property real depth: 1
    // Keep the surrounding layer geometry steady during a press animation.
    readonly property int padding: Math.ceil((Design.elevation.panel.blur + Design.elevation.panel.y)
                                             * Math.max(1, Math.min(1.5, depth) * 2 - 1)) + 1
    anchors.fill: parent
    anchors.margins: -padding
    antialiasing: true
    z: -1
    onCornerRadiusChanged: requestPaint()
    onDepthChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onPaint: {
        const p = getContext("2d");
        p.reset();
        p.clearRect(0, 0, width, height);
        p.fillStyle = "#51313c";
        const bodyWidth = width - 2 * padding;
        const bodyHeight = height - 2 * padding;
        const elevation = Math.max(0, Math.min(1.5, depth));
        if (bodyWidth <= 0 || bodyHeight <= 0 || elevation === 0) return;
        // The three elevations share one raster path so a pressed control can
        // interpolate without a shader or a second copy of its contents.
        let low, high, t;
        if (elevation < 0.25) {
            low = {y: 0, blur: 0, opacity: 0};
            high = Design.elevation.pressed;
            t = elevation / 0.25;
        } else if (elevation < 0.55) {
            low = Design.elevation.pressed;
            high = Design.elevation.rest;
            t = (elevation - 0.25) / 0.30;
        } else {
            low = Design.elevation.rest;
            high = Design.elevation.panel;
            t = (elevation - 0.55) / 0.45;
        }
        const blur = low.blur + (high.blur - low.blur) * t;
        const offset = low.y + (high.y - low.y) * t;
        const opacity = low.opacity + (high.opacity - low.opacity) * t;
        // Each step adds part of a Gaussian falloff (sum of the nine weights).
        const weightSum = 5.6863;
        for (let layer = 8; layer >= 0; --layer) {
            const spread = layer * blur / 8;
            const r = Math.min(cornerRadius, bodyWidth / 2, bodyHeight / 2) + spread;
            p.globalAlpha = 1 - Math.pow(1 - opacity, Math.exp(-layer * layer / 38) / weightSum);
            p.beginPath();
            p.roundedRect(padding - spread, padding + offset - spread,
                          bodyWidth + 2 * spread, bodyHeight + 2 * spread, r, r);
            p.fill();
        }
    }
}
