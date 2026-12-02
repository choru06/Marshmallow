import QtQuick

// Static, cached paint: no timers, shaders, random noise or input handlers.
// Texture lives at the edges so text and symbols keep a quiet centre.
Canvas {
    id: finish
    required property var theme
    property real cornerRadius: 24
    property color surfaceColor: theme.card
    property string material: "milk"
    property string decoration: "none"
    property real gloss: 0.6
    property real texture: 0.45
    property real ornaments: 0.55
    // The dynamic island can have a dark fill even in a light shell palette.
    readonly property bool dark: surfaceColor.r * 0.2126 + surfaceColor.g * 0.7152 + surfaceColor.b * 0.0722 < 0.45
    readonly property color accent: theme.berry
    readonly property color tint: theme.tint
    readonly property color ink: theme.ink
    antialiasing: true
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    onCornerRadiusChanged: requestPaint()
    onSurfaceColorChanged: requestPaint()
    onMaterialChanged: requestPaint()
    onDecorationChanged: requestPaint()
    onGlossChanged: requestPaint()
    onTextureChanged: requestPaint()
    onOrnamentsChanged: requestPaint()
    onAccentChanged: requestPaint()
    onTintChanged: requestPaint()
    onInkChanged: requestPaint()
    onDarkChanged: requestPaint()
    onVisibleChanged: if (visible) requestPaint()

    function alpha(tone, amount) { return Qt.rgba(tone.r, tone.g, tone.b, Math.max(0, Math.min(1, amount))); }
    function mix(a, b, amount) {
        return Qt.rgba(a.r + (b.r - a.r) * amount, a.g + (b.g - a.g) * amount, a.b + (b.b - a.b) * amount, 1);
    }

    onPaint: {
        const p = getContext("2d");
        p.reset();
        p.clearRect(0, 0, width, height);
        if (width <= 0 || height <= 0 || surfaceColor.a <= 0) return;
        const w = width, h = height;
        const r = Math.max(0, Math.min(cornerRadius, w / 2, h / 2));
        const small = h < 72 || w < 100;
        const white = Qt.rgba(1, 1, 1, 1);
        const shine = gloss * (dark ? 0.45 : 1);
        const grain = texture;
        p.save();
        p.beginPath(); p.roundedRect(0, 0, w, h, r, r); p.clip();

        function wash(top, middle, bottom) {
            const gradient = p.createLinearGradient(0, 0, 0, h);
            gradient.addColorStop(0, top);
            gradient.addColorStop(0.48, middle);
            gradient.addColorStop(1, bottom);
            p.fillStyle = gradient; p.fillRect(0, 0, w, h);
        }
        function outline(inset, lineWidth, tone) {
            const innerRadius = Math.max(0, r - inset);
            p.strokeStyle = tone; p.lineWidth = lineWidth;
            p.beginPath(); p.roundedRect(inset, inset, Math.max(0, w - 2 * inset), Math.max(0, h - 2 * inset), innerRadius, innerRadius); p.stroke();
        }
        function ellipse(x, y, ew, eh, tone) {
            if (ew <= 0 || eh <= 0) return;
            p.fillStyle = tone; p.beginPath(); p.ellipse(x, y, ew, eh); p.fill();
        }
        function topGlint(length, thickness, opacity) {
            const left = Math.min(r + 7, w * 0.18);
            p.fillStyle = alpha(white, opacity * shine);
            p.beginPath(); p.roundedRect(left, 5, Math.max(0, Math.min(length, w - left * 2)), thickness, thickness / 2, thickness / 2); p.fill();
        }

        if (material === "pudding") {
            wash(alpha(white, 0.22 * shine), alpha(tint, 0), alpha(accent, 0.10 * grain));
            // A thin caramel cap and little drips stay outside the content inset.
            const cap = Math.min(small ? 6 : 10, h * 0.13);
            const caramel = mix(accent, Qt.rgba(0.71, 0.43, 0.23, 1), 0.56);
            const syrup = p.createLinearGradient(0, 0, 0, cap + 5);
            syrup.addColorStop(0, alpha(caramel, (dark ? 0.48 : 0.68) * grain));
            syrup.addColorStop(1, alpha(caramel, 0.24 * grain));
            p.fillStyle = syrup;
            p.beginPath(); p.moveTo(0, 0); p.lineTo(w, 0); p.lineTo(w, cap);
            p.bezierCurveTo(w * 0.82, cap - 2, w * 0.80, cap + 5, w * 0.74, cap + 3);
            p.bezierCurveTo(w * 0.66, cap, w * 0.64, cap - 2, w * 0.58, cap + 1);
            p.bezierCurveTo(w * 0.38, cap + 5, w * 0.28, cap - 1, 0, cap + 1);
            p.closePath(); p.fill();
            outline(1.2, 1.5, alpha(accent, 0.15 * grain));
            ellipse(w - Math.min(62, w * 0.27), cap + 3, Math.min(33, w * 0.16), 3, alpha(white, 0.8 * shine));
            p.strokeStyle = alpha(accent, 0.14 * grain); p.lineWidth = 2;
            p.beginPath(); p.moveTo(r, h - 5); p.quadraticCurveTo(w / 2, h + 1, w - r, h - 5); p.stroke();
        } else if (material === "glass") {
            wash(alpha(white, 0.23 * shine), alpha(white, 0), alpha(tint, 0.14 * grain));
            // The diagonal reflection is restrained; native backdrop blur is
            // provided by the shell, and this finish also works without it.
            const reflection = p.createLinearGradient(0, 0, w * 0.5, h);
            reflection.addColorStop(0, alpha(white, 0));
            reflection.addColorStop(0.42, alpha(white, 0.02 * shine));
            reflection.addColorStop(0.48, alpha(white, 0.20 * shine));
            reflection.addColorStop(0.58, alpha(white, 0.03 * shine));
            reflection.addColorStop(1, alpha(white, 0));
            p.fillStyle = reflection; p.fillRect(0, 0, w, h);
            outline(0.8, 1.6, alpha(white, (dark ? 0.40 : 0.90) * gloss));
            outline(3.1, 0.9, alpha(accent, 0.18 * grain));
            topGlint(w * 0.40, 2, 0.94);
            // A narrow angled facet makes glass read crisply even in a swatch.
            p.fillStyle = alpha(white, 0.42 * shine);
            p.beginPath(); p.moveTo(w - 10, Math.max(r, h * 0.18));
            p.lineTo(w - 5, Math.max(r, h * 0.10));
            p.lineTo(w - 5, h * 0.64); p.lineTo(w - 10, h * 0.78); p.closePath(); p.fill();
        } else if (material === "jelly") {
            wash(alpha(white, 0.12 * shine), alpha(tint, 0), alpha(accent, 0.14 * grain));
            outline(3, 6, alpha(accent, 0.19 * grain));
            outline(6.5, 1.2, alpha(white, 0.53 * shine));
            const jellyLip = p.createLinearGradient(0, h - 10, 0, h);
            jellyLip.addColorStop(0, alpha(tint, 0.10 * grain));
            jellyLip.addColorStop(0.55, alpha(accent, 0.29 * grain));
            jellyLip.addColorStop(1, alpha(accent, 0.10 * grain));
            p.fillStyle = jellyLip;
            p.beginPath(); p.roundedRect(4, h - 11, Math.max(0, w - 8), 9, Math.min(4.5, r), Math.min(4.5, r)); p.fill();
            ellipse(Math.max(9, r * 0.55), 6, Math.min(58, w * 0.34), small ? 4 : 7, alpha(white, 0.83 * shine));
            ellipse(Math.max(8, r * 0.42), 14, 4, Math.min(28, h * 0.22), alpha(white, 0.46 * shine));
            ellipse(w - Math.min(43, w * 0.25), h - 10, Math.min(26, w * 0.16), 3, alpha(white, 0.5 * shine));
        } else if (material === "marshmallow") {
            wash(alpha(white, 0.38 * shine), alpha(white, 0), alpha(accent, 0.055 * grain));
            // A soft padded lip is built from translucent nested outlines.
            for (let i = 0; i < 7; ++i) outline(1.5 + i * 1.15, 2.2, alpha(white, (0.19 - i * 0.023) * shine));
            p.strokeStyle = alpha(accent, 0.07 * grain); p.lineWidth = 3;
            p.beginPath(); p.moveTo(r, h - 3); p.quadraticCurveTo(w * 0.5, h + 3, w - r, h - 3); p.stroke();
            // The flecks are confined to the lower lip, like a little icing sugar.
            for (let i = 0; i < Math.min(36, Math.floor(w / 12)); ++i) {
                const x = 10 + (i * 29 % Math.max(1, w - 20));
                const y = h - 4 - (i % 3) * 2;
                ellipse(x, y, 1.2, 1.2, alpha(white, 0.7 * grain));
            }
        } else if (material === "porcelain") {
            wash(alpha(white, 0.30 * shine), alpha(white, 0), alpha(accent, 0.06 * grain));
            outline(1.5, 1, alpha(accent, 0.18 * grain));
            outline(4.5, 1.1, alpha(accent, 0.10 * grain));
            topGlint(w * 0.58, 2.5, 0.95);
            ellipse(w - Math.min(40, w * 0.24), 8, 9, 3, alpha(white, 0.7 * shine));
        } else if (material === "paper") {
            wash(alpha(white, 0.08 * shine), alpha(white, 0), alpha(accent, 0.035 * grain));
            outline(0.8, 1, alpha(accent, 0.16 * grain));
            // Fibres have fixed positions and only repaint on a setting/size change.
            p.strokeStyle = alpha(ink, (dark ? 0.08 : 0.06) * grain); p.lineWidth = 0.65;
            for (let i = 0; i < Math.min(140, Math.ceil((w + h) / 5)); ++i) {
                const side = i % 4;
                const along = (i * 37 + 11);
                const inset = 3 + (i % 4) * 2;
                const x = side < 2 ? along % w : side === 2 ? inset : w - inset;
                const y = side < 2 ? side === 0 ? inset : h - inset : along % h;
                p.beginPath(); p.moveTo(x, y); p.lineTo(x + 2 + i % 3, y + (i % 2 ? 1 : -1)); p.stroke();
            }
            if (!small) {
                const fold = Math.min(17, r + 4);
                p.fillStyle = alpha(accent, 0.08 * grain);
                p.beginPath(); p.moveTo(w - fold, h); p.lineTo(w, h - fold); p.lineTo(w, h); p.closePath(); p.fill();
                p.strokeStyle = alpha(white, 0.65 * shine); p.lineWidth = 1;
                p.beginPath(); p.moveTo(w - fold, h - 1); p.lineTo(w - 1, h - fold); p.stroke();
            }
        }

        // Preserve the exact caller colour behind labels and icons. Even the
        // strongest finish must not consume a custom palette's contrast margin.
        // A short feather makes the clear centre meet the painted lip softly.
        const inset = Math.min(12, w * 0.22, h * 0.22);
        const feather = Math.min(4, inset / 2);
        p.save();
        p.globalCompositeOperation = "destination-out";
        for (let step = 0; step <= 4; ++step) {
            const edge = inset - feather + feather * step / 4;
            const innerRadius = Math.max(0, r - edge);
            p.fillStyle = alpha(white, 1 / (5 - step));
            p.beginPath();
            p.roundedRect(edge, edge, Math.max(0, w - 2 * edge), Math.max(0, h - 2 * edge), innerRadius, innerRadius);
            p.fill();
        }
        p.restore();

        // Decorations sit in the lower edge gutter. Compact controls stay quiet.
        if (!small && ornaments > 0 && decoration !== "none") {
            const count = Math.min(9, Math.max(3, Math.floor(w / 58)));
            const start = Math.max(r + 8, 18), end = Math.max(start, w - r - 8);
            for (let i = 0; i < count; ++i) {
                const x = start + (end - start) * (count === 1 ? 0.5 : i / (count - 1));
                const y = h - 6 - (i % 2) * 2;
                const tone = i % 2 ? accent : mix(accent, tint, 0.45);
                p.save(); p.translate(x, y);
                if (decoration === "sprinkles") {
                    p.rotate((i % 3 - 1) * 0.58);
                    p.strokeStyle = alpha(tone, 0.5 * ornaments); p.lineWidth = 2.2; p.lineCap = "round";
                    p.beginPath(); p.moveTo(-2, 0); p.lineTo(2, 0); p.stroke();
                } else if (decoration === "pearls") {
                    ellipse(-2.5, -2.5, 5, 5, alpha(tone, 0.3 * ornaments));
                    ellipse(-1.4, -1.8, 1.8, 1.8, alpha(white, 0.85 * ornaments));
                } else if (decoration === "hearts") {
                    p.fillStyle = alpha(tone, 0.34 * ornaments);
                    p.beginPath(); p.moveTo(0, 2.8);
                    p.bezierCurveTo(-6, -1, -3.5, -4.6, 0, -2);
                    p.bezierCurveTo(3.5, -4.6, 6, -1, 0, 2.8); p.fill();
                } else if (decoration === "sparkles") {
                    p.fillStyle = alpha(tone, 0.42 * ornaments);
                    p.beginPath(); p.moveTo(0, -3.8); p.quadraticCurveTo(0.7, -0.7, 3.8, 0);
                    p.quadraticCurveTo(0.7, 0.7, 0, 3.8); p.quadraticCurveTo(-0.7, 0.7, -3.8, 0);
                    p.quadraticCurveTo(-0.7, -0.7, 0, -3.8); p.fill();
                }
                p.restore();
            }
        }
        p.restore();
    }
}
