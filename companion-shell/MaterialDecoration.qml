import QtQuick
import "CrystalFinish.js" as Crystal
import "EdgeDetail.js" as Edge

// Static, cached paint: no shaders, random noise or input handlers. Its only
// timer throttles repaints of costly finishes while the surface is resized.
// Texture lives at the edges so text and symbols keep a quiet centre.
Canvas {
    id: finish
    required property var theme
    property real cornerRadius: 24
    property color surfaceColor: theme.card
    property string material: "milk"
    property string decoration: "none"
    property var effectLayers: []
    property real effectStrength: 0.55
    property real gloss: 0.6
    property real texture: 0.45
    property real ornaments: 0.55
    // The dynamic island can have a dark fill even in a light shell palette.
    readonly property bool dark: surfaceColor.r * 0.2126 + surfaceColor.g * 0.7152 + surfaceColor.b * 0.0722 < 0.45
    readonly property color accent: theme.berry
    readonly property color tint: theme.tint
    readonly property color ink: theme.ink
    antialiasing: true
    // The paint reads the fill only through `dark` and whether there is a fill
    // at all, so press and hover colour fades never repaint the texture.
    readonly property bool filled: surfaceColor.a > 0
    // Qt repaints a Canvas on every geometry change. Ordinary cheap finishes
    // follow their surface; expensive resizes are throttled. A structural
    // morph explicitly holds its cached geometry until the final pose.
    property bool holdRaster: false
    property bool heldStale: false
    readonly property bool canHold: holdRaster && rasterSize.width > 0 && rasterSize.height > 0
    property real targetWidth: parent ? parent.width : 0
    property real targetHeight: parent ? parent.height : 0
    property size rasterSize: Qt.size(0, 0)
    property real rasterRadius: 0
    width: rasterSize.width
    height: rasterSize.height
    transform: Scale {
        xScale: finish.rasterSize.width > 0 ? finish.targetWidth / finish.rasterSize.width : 1
        yScale: finish.rasterSize.height > 0 ? finish.targetHeight / finish.rasterSize.height : 1
    }
    function syncRaster() {
        // A throttled resize must paint the old size with its old corner radius.
        rasterRadius = Number.isFinite(cornerRadius) ? Math.max(0, cornerRadius) : 0;
        rasterSize = Qt.size(Math.max(0, targetWidth), Math.max(0, targetHeight));
        invalidatePaint();
    }
    // Hidden surfaces retain their last valid cache but must not enqueue
    // new paint work. A single refresh reads the latest state on reveal.
    property bool paintDirty: true
    function invalidatePaint() {
        paintDirty = true;
        if (visible && available && paintTurn && !paintTurn.running) paintTurn.start();
    }
    Timer {
        id: paintTurn
        interval: 0
        onTriggered: if (finish.visible && finish.available && finish.paintDirty) {
            finish.paintDirty = false;
            finish.requestPaint();
        }
    }
    onAvailableChanged: if (available && visible) invalidatePaint()
    // A one-off size change paints at once. During a resize animation a costly
    // raster follows at most every 90 ms, and once more at the final size.
    property bool resizePending: false
    // How long the last paint took, and the cost above which resizes are throttled.
    property real paintMs: 0
    readonly property bool detailed: (theme.effectiveGraphicsQuality || theme.graphicsQuality) === "detail"
    property real throttleAboveMs: detailed ? 8 : 4
    property double paintStarted: 0
    onPainted: paintMs = Date.now() - paintStarted
    function resized() {
        // Hidden finishes must not resize backing rasters or paint while the
        // user edits another sheet; catch up once when they become visible.
        if (!visible) return;
        if (canHold) { heldStale = true; return; }
        heldStale = false;
        if (resizePaint.running) { resizePending = true; return; }
        syncRaster();
        if (paintMs > throttleAboveMs) resizePaint.start();
    }
    Timer {
        id: resizePaint
        interval: finish.detailed ? 60 : 90
        onTriggered: {
            if (!finish.resizePending) return;
            finish.resizePending = false;
            if (finish.canHold) { finish.heldStale = true; return; }
            if (finish.visible) { finish.syncRaster(); restart(); }
        }
    }
    onHoldRasterChanged: {
        if (holdRaster) {
            if (resizePending) heldStale = true;
            resizePaint.stop();
            resizePending = false;
        } else if (heldStale) {
            heldStale = false;
            if (visible) syncRaster();
        }
    }
    onTargetWidthChanged: resized()
    onTargetHeightChanged: resized()
    onCornerRadiusChanged: resized()
    onFilledChanged: invalidatePaint()
    onMaterialChanged: invalidatePaint()
    onDecorationChanged: invalidatePaint()
    onEffectLayersChanged: invalidatePaint()
    onEffectStrengthChanged: invalidatePaint()
    onGlossChanged: invalidatePaint()
    onTextureChanged: invalidatePaint()
    onOrnamentsChanged: invalidatePaint()
    onAccentChanged: invalidatePaint()
    onTintChanged: invalidatePaint()
    onInkChanged: invalidatePaint()
    onDarkChanged: invalidatePaint()
    onDetailedChanged: invalidatePaint()
    onVisibleChanged: {
        if (visible) {
            heldStale = false;
            syncRaster();
        } else {
            resizePaint.stop();
            if (paintTurn) paintTurn.stop();
            paintDirty = true;
            resizePending = false;
            heldStale = false;
        }
    }
    Component.onCompleted: if (visible) syncRaster()

    function alpha(tone, amount) { return Qt.rgba(tone.r, tone.g, tone.b, Math.max(0, Math.min(1, amount))); }
    function mix(a, b, amount) {
        return Qt.rgba(a.r + (b.r - a.r) * amount, a.g + (b.g - a.g) * amount, a.b + (b.b - a.b) * amount, 1);
    }

    onPaint: {
        if (!visible) { paintDirty = true; return; }
        // Canvas can paint automatically after a size change. That paint
        // already contains the latest settings; skip a redundant queued paint.
        paintDirty = false;
        paintStarted = Date.now();
        const p = getContext("2d");
        p.reset();
        const w = rasterSize.width, h = rasterSize.height;
        p.clearRect(0, 0, w, h);
        if (w <= 0 || h <= 0 || !filled || !visible) return;
        const r = Math.max(0, Math.min(rasterRadius, w / 2, h / 2));
        const small = h < 72 || w < 100;
        // Clearing the previous raster is mandatory. After that, avoid
        // transparent paths, gradients and destination-out passes if their
        // independent finish channel has no visible contribution.
        const paintedMaterial = gloss > 0 || texture > 0 ? material : "";
        const basePaint = ["pudding", "glass", "jelly", "marshmallow", "porcelain",
            "paper", "honey", "sorbet", "knit", "sticker", "pearl"].includes(paintedMaterial);
        const strength = Math.max(0, Math.min(1, effectStrength));
        const layers = Array.isArray(effectLayers) ? effectLayers.slice(0, 2) : [];
        const effectPaint = strength > 0 && layers.length > 0;
        const ornamentPaint = !small && ornaments > 0 && decoration !== "none";
        if (!basePaint && !effectPaint && !ornamentPaint) return;
        const white = Qt.rgba(1, 1, 1, 1);
        const shine = gloss * (dark ? 0.45 : 1);
        const grain = texture;
        const detailed = finish.detailed;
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
            const innerWidth = w - 2 * inset, innerHeight = h - 2 * inset;
            if (innerWidth <= 0 || innerHeight <= 0 || lineWidth <= 0) return;
            const innerRadius = Math.max(0, Math.min(r - inset, innerWidth / 2, innerHeight / 2));
            p.strokeStyle = tone; p.lineWidth = lineWidth;
            p.beginPath(); p.roundedRect(inset, inset, innerWidth, innerHeight, innerRadius, innerRadius); p.stroke();
        }
        function ellipse(x, y, ew, eh, tone) {
            if (ew <= 0 || eh <= 0) return;
            p.fillStyle = tone; p.beginPath(); p.ellipse(x, y, ew, eh); p.fill();
        }
        function topGlint(length, thickness, opacity) {
            const left = Math.min(r + 7, w * 0.18);
            const glintWidth = Math.min(length, w - left * 2);
            const glintHeight = Math.min(thickness, h - 5);
            if (glintWidth <= 0 || glintHeight <= 0) return;
            const glintRadius = Math.min(glintWidth, glintHeight) / 2;
            p.fillStyle = alpha(white, opacity * shine);
            p.beginPath(); p.roundedRect(left, 5, glintWidth, glintHeight, glintRadius, glintRadius); p.fill();
        }
        function star(x, y, size, tone) {
            p.fillStyle = tone;
            p.beginPath(); p.moveTo(x, y - size);
            p.quadraticCurveTo(x + size * 0.2, y - size * 0.2, x + size, y);
            p.quadraticCurveTo(x + size * 0.2, y + size * 0.2, x, y + size);
            p.quadraticCurveTo(x - size * 0.2, y + size * 0.2, x - size, y);
            p.quadraticCurveTo(x - size * 0.2, y - size * 0.2, x, y - size);
            p.fill();
        }
        // Sparse, stable micro-facets catch a broad light without a repeating
        // grid, noisy centre, texture file, or per-frame material work.
        function crystalEdge(strength, frost) {
            if (!(strength > 0)) return;
            const plan = Crystal.paintPlan(w, h, r, finish.detailed, frost);
            const stride = Crystal.paintPlanStride;
            const body = mix(accent, white, dark ? 0.52 : 0.30);
            for (let i=0;i<plan.length;i+=stride) {
                const x = plan[i], y = plan[i+1], size = plan[i+2], light = plan[i+3];
                if (!plan[i+4]) {
                    const d = size * 1.25;
                    ellipse(x - d/2, y - d/2, d, d,
                        alpha(white, strength * light * 0.40));
                    continue;
                }
                const opacity = strength * light;
                p.fillStyle = alpha(body, (dark ? 0.46 : 0.32) * opacity);
                p.beginPath(); p.moveTo(plan[i+5],plan[i+6]);
                for (let j=7;j<stride;j+=2) p.lineTo(plan[i+j],plan[i+j+1]);
                p.closePath(); p.fill();
                // Upper-facing half is brighter. The split remains subtle,
                // even at 100% texture/effect strength.
                const upper = plan[i+8] < plan[i+12] ? i+7 : i+11;
                p.fillStyle = alpha(white, (frost ? 0.66 : 0.78) * opacity);
                p.beginPath(); p.moveTo(plan[i+5],plan[i+6]);
                p.lineTo(plan[upper],plan[upper+1]); p.lineTo(plan[i+9],plan[i+10]);
                p.closePath(); p.fill();
            }
        }
        function hexagon(x, y, size, tone) {
            p.strokeStyle = tone; p.lineWidth = 0.9;
            p.beginPath();
            for (let vertex = 0; vertex < 6; ++vertex) {
                const a = Math.PI / 3 * vertex;
                const px = x + Math.cos(a) * size, py = y + Math.sin(a) * size;
                if (vertex === 0) p.moveTo(px, py); else p.lineTo(px, py);
            }
            p.closePath(); p.stroke();
        }

        if (paintedMaterial === "pudding") {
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
        } else if (paintedMaterial === "glass") {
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
        } else if (paintedMaterial === "jelly") {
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
        } else if (paintedMaterial === "marshmallow") {
            // Diffuse directional lighting, not a glossy plastic rim. The grain
            // channel owns the padded volume even on low-gloss cloud/cocoa recipes.
            const band = Math.min(10, w * 0.19, h * 0.19);
            const shade = mix(accent, Qt.rgba(0, 0, 0, 1), dark ? 0.72 : 0.38);
            const light = Math.min(0.46, (dark ? 0.18 : 0.28) * grain + 0.24 * shine);
            const occlusion = (dark ? 0.48 : 0.34) * grain;
            if (band > 0 && (light > 0 || occlusion > 0)) {
                // Five overlapping, progressively softer bands make the surface
                // appear rounded without allocating another image or using a blur.
                for (let i = 0; i < 5; ++i) {
                    const falloff = 1 - i / 5;
                    const rim = p.createLinearGradient(0, 0, 0, h);
                    rim.addColorStop(0, alpha(white, light * falloff));
                    rim.addColorStop(0.36, alpha(white, light * 0.23 * falloff));
                    rim.addColorStop(0.64, alpha(shade, occlusion * 0.24 * falloff));
                    rim.addColorStop(1, alpha(shade, occlusion * falloff));
                    outline(band * (i + 0.5) / 5, band / 3, rim);
                }
            }
            // Tiny paired marks resemble aerated dough dusted with starch rather
            // than glitter. Keep them on the straight edge gutters, off the text.
            // A fixed sequence and per-side cap keep repaint cost bounded.
            if (!small && grain > 0 && band >= 4) {
                for (let side = 0; side < 4; ++side) {
                    const horizontal = side < 2;
                    const plan = Edge.edgePlan(horizontal ? w : h, r + 3, 9, 18, detailed);
                    for (let i = 0; i < plan.count; ++i) {
                        const jitter = ((i * 13 + side * 5) % 7 - 3) / 14;
                        const along = plan.start + plan.step * (i + jitter);
                        const depth = band * (0.25 + ((i * 5 + side * 3) % 7) * 0.075);
                        const x = horizontal ? along : side === 2 ? depth : w - depth;
                        const y = horizontal ? side === 0 ? depth : h - depth : along;
                        const size = 0.65 + ((i * 11 + side * 3) % 5) * 0.20;
                        ellipse(x - size / 2, y - size / 2, size, size,
                            alpha(shade, (dark ? 0.28 : 0.18) * grain));
                        ellipse(x - size / 2 - 0.35, y - size / 2 - 0.45, size * 0.7, size * 0.7,
                            alpha(white, (dark ? 0.24 : 0.38) * grain));
                    }
                }
            }
        } else if (paintedMaterial === "porcelain") {
            wash(alpha(white, 0.30 * shine), alpha(white, 0), alpha(accent, 0.06 * grain));
            outline(1.5, 1, alpha(accent, 0.18 * grain));
            outline(4.5, 1.1, alpha(accent, 0.10 * grain));
            topGlint(w * 0.58, 2.5, 0.95);
            ellipse(w - Math.min(40, w * 0.24), 8, 9, 3, alpha(white, 0.7 * shine));
        } else if (paintedMaterial === "paper") {
            wash(alpha(white, 0.08 * shine), alpha(white, 0), alpha(accent, 0.035 * grain));
            outline(0.8, 1, alpha(accent, 0.16 * grain));
            // Fibres have fixed positions and only repaint on a setting/size change.
            p.strokeStyle = alpha(ink, (dark ? 0.08 : 0.06) * grain); p.lineWidth = 0.65;
            if (grain > 0) for (let side = 0; side < 4; ++side) {
                const horizontal = side < 2;
                const plan = Edge.edgePlan(horizontal ? w : h, r + 5, 10, 35, detailed);
                for (let i = 0; i < plan.count; ++i) {
                    const along = plan.start + plan.step * i;
                    const inset = 3 + ((i + side) % 4) * 1.5;
                    const x = horizontal ? along : side === 2 ? inset : w - inset;
                    const y = horizontal ? side === 0 ? inset : h - inset : along;
                    const dx = horizontal ? 2 + i % 3 : (i % 2 ? 1 : -1);
                    const dy = horizontal ? (i % 2 ? 1 : -1) : 2 + i % 3;
                    p.beginPath(); p.moveTo(x, y); p.lineTo(x + dx, y + dy); p.stroke();
                }
            }
            if (!small) {
                const fold = Math.min(17, r + 4);
                p.fillStyle = alpha(accent, 0.08 * grain);
                p.beginPath(); p.moveTo(w - fold, h); p.lineTo(w, h - fold); p.lineTo(w, h); p.closePath(); p.fill();
                p.strokeStyle = alpha(white, 0.65 * shine); p.lineWidth = 1;
                p.beginPath(); p.moveTo(w - fold, h - 1); p.lineTo(w - 1, h - fold); p.stroke();
            }
        } else if (paintedMaterial === "honey") {
            const amber = mix(accent, Qt.rgba(0.94, 0.57, 0.12, 1), 0.78);
            wash(alpha(amber, 0.32 * grain), alpha(white, 0), alpha(amber, 0.18 * grain));
            outline(2.2, 4.4, alpha(amber, 0.36 * grain));
            // Rounded honey droplets and little honeycomb cells form the lip.
            const honey = p.createLinearGradient(0, 0, 0, 13);
            honey.addColorStop(0, alpha(amber, 0.77 * grain));
            honey.addColorStop(1, alpha(amber, 0.19 * grain));
            p.fillStyle = honey;
            p.beginPath(); p.moveTo(0, 0); p.lineTo(w, 0); p.lineTo(w, 5);
            p.lineTo(w * 0.81, 5); p.bezierCurveTo(w * 0.80, 14, w * 0.75, 14, w * 0.74, 5);
            p.lineTo(w * 0.39, 5); p.bezierCurveTo(w * 0.38, 10, w * 0.34, 10, w * 0.33, 5);
            p.lineTo(0, 5); p.closePath(); p.fill();
            if (grain > 0) {
                const plan = Edge.edgePlan(w, r + 5, 13, 18, detailed);
                for (let i = 0; i < plan.count; ++i)
                    hexagon(plan.start + plan.step * i, h - 5, 3.5, alpha(amber, 0.48 * grain));
            }
            outline(5.1, 1.2, alpha(white, 0.42 * shine));
            topGlint(w * 0.25, 2.8, 0.95);
            ellipse(w - 9, Math.max(r + 3, h * 0.28), 2.7, Math.min(14, h * 0.18), alpha(white, 0.66 * shine));
        } else if (paintedMaterial === "sorbet") {
            wash(alpha(white, 0.22 * shine), alpha(white, 0), alpha(accent, 0.08 * grain));
            outline(3.3, 6, alpha(mix(accent, white, 0.65), 0.40 * grain));
            outline(1.1, 1.2, alpha(white, 0.68 * shine));
            // Fine ice facets scatter light along the lip, not the text area.
            crystalEdge(grain, true);
            topGlint(w * 0.20, 1.1, 0.50);
        } else if (paintedMaterial === "knit") {
            wash(alpha(white, 0.09 * shine), alpha(white, 0), alpha(accent, 0.06 * grain));
            outline(2.3, 3.8, alpha(accent, 0.12 * grain));
            p.lineCap = "round";
            // Paired yarn loops are actual geometry, not noise or a bitmap.
            const horizontal = Edge.edgePlan(w, r + 5, 9, 90, detailed);
            const vertical = Edge.edgePlan(h, r + 4, 10, 70, detailed);
            for (let i = 0; grain > 0 && i < horizontal.count; ++i) {
                const x = horizontal.start + horizontal.step * i;
                for (let side = 0; side < 2; ++side) {
                    const y = side ? h - 6 : 6;
                    p.strokeStyle = alpha(accent, 0.42 * grain); p.lineWidth = 1.45;
                    p.beginPath(); p.moveTo(x - 3.2, y - 3);
                    p.bezierCurveTo(x + 0.8, y - 1, x + 2, y + 1.7, x, y + 3.2);
                    p.bezierCurveTo(x - 2, y + 1.7, x - 0.8, y - 1, x + 3.2, y - 3); p.stroke();
                    p.strokeStyle = alpha(white, 0.63 * grain); p.lineWidth = 0.65;
                    p.beginPath(); p.moveTo(x - 2.3, y - 2.7); p.quadraticCurveTo(x + 0.5, y, x, y + 2); p.stroke();
                }
            }
            for (let i = 0; grain > 0 && i < vertical.count; ++i) {
                const y = vertical.start + vertical.step * i;
                p.strokeStyle = alpha(accent, 0.30 * grain); p.lineWidth = 1.2;
                p.beginPath(); p.moveTo(3, y - 3); p.quadraticCurveTo(11, y, 3, y + 3); p.stroke();
                p.beginPath(); p.moveTo(w - 3, y - 3); p.quadraticCurveTo(w - 11, y, w - 3, y + 3); p.stroke();
            }
        } else if (paintedMaterial === "sticker") {
            // An offset backing, white die-cut outline and a tiny lifted tab.
            outline(3.9, 5.8, alpha(ink, (dark ? 0.20 : 0.12) * grain));
            outline(2.0, 3.8, alpha(white, 0.95 * grain));
            outline(5.0, 0.8, alpha(accent, 0.31 * grain));
            p.strokeStyle = alpha(white, 0.60 * shine); p.lineWidth = 1.2;
            p.beginPath(); p.moveTo(r + 4, 6); p.lineTo(Math.max(r + 4, w - r - 4), 6); p.stroke();
            if (!small) {
                const fold = Math.min(22, r + 7);
                p.fillStyle = alpha(ink, 0.16 * grain);
                p.beginPath(); p.moveTo(w - fold - 2, h - 2); p.lineTo(w - 2, h - fold - 2);
                p.lineTo(w - 2, h - 2); p.closePath(); p.fill();
                p.fillStyle = alpha(white, 0.92 * grain);
                p.beginPath(); p.moveTo(w - fold, h - 4); p.quadraticCurveTo(w - 5, h - 5, w - 4, h - fold);
                p.lineTo(w - 4, h - 4); p.closePath(); p.fill();
                p.strokeStyle = alpha(accent, 0.29 * grain); p.lineWidth = 0.8;
                p.beginPath(); p.moveTo(w - fold, h - 4); p.quadraticCurveTo(w - 5, h - 5, w - 4, h - fold); p.stroke();
            }
        } else if (paintedMaterial === "pearl") {
            const nacre = p.createLinearGradient(0, 0, w, h);
            nacre.addColorStop(0, alpha(Qt.rgba(0.98, 0.73, 0.84, 1), 0.65 * grain));
            nacre.addColorStop(0.28, alpha(Qt.rgba(0.73, 0.90, 0.94, 1), 0.58 * grain));
            nacre.addColorStop(0.55, alpha(Qt.rgba(0.83, 0.76, 0.97, 1), 0.61 * grain));
            nacre.addColorStop(0.78, alpha(Qt.rgba(0.99, 0.91, 0.70, 1), 0.55 * grain));
            nacre.addColorStop(1, alpha(Qt.rgba(0.96, 0.76, 0.88, 1), 0.65 * grain));
            outline(3.4, 6.2, nacre);
            outline(1.1, 1.3, alpha(white, 0.86 * shine));
            outline(6.1, 1.1, alpha(white, 0.44 * shine));
            ellipse(Math.max(9, r * 0.65), 5, Math.min(55, w * 0.31), 4.5, alpha(white, 0.75 * shine));
            p.strokeStyle = alpha(white, 0.39 * shine); p.lineWidth = 1.8;
            p.beginPath(); p.moveTo(w * 0.46, h - 5); p.quadraticCurveTo(w * 0.67, h - 10, w - r - 4, h - 6); p.stroke();
        }

        // Independent finishes can be layered over every base material. They
        // are static and share the clear-centre mask below with that material.
        for (const effect of effectPaint ? layers : []) {
            if (effect === "prism") {
                const rainbow = p.createLinearGradient(0, 0, w, h * 0.2);
                const colours = [Qt.rgba(0.96, 0.61, 0.75, 1), Qt.rgba(1, 0.73, 0.53, 1),
                    Qt.rgba(0.96, 0.87, 0.51, 1), Qt.rgba(0.53, 0.86, 0.78, 1),
                    Qt.rgba(0.55, 0.74, 0.91, 1), Qt.rgba(0.75, 0.63, 0.93, 1), Qt.rgba(0.93, 0.63, 0.81, 1)];
                for (let i = 0; i < colours.length; ++i) rainbow.addColorStop(i / (colours.length - 1), alpha(colours[i], 0.88 * strength));
                outline(2.0, 3.2, rainbow);
                outline(4.2, 0.8, alpha(white, 0.55 * strength));
                p.strokeStyle = alpha(white, 0.77 * strength); p.lineWidth = 1.1;
                for (let i = 0; i < 5; ++i) {
                    const x = r + 10 + (Math.max(0, w - 2 * r - 20)) * i / 4;
                    p.beginPath(); p.moveTo(x - 2, 2); p.lineTo(x + 2, 6); p.stroke();
                }
            } else if (effect === "aurora") {
                const lights = p.createLinearGradient(0, h, w, 0);
                lights.addColorStop(0, alpha(Qt.rgba(0.45, 0.86, 0.78, 1), 0.57 * strength));
                lights.addColorStop(0.40, alpha(Qt.rgba(0.52, 0.75, 0.96, 1), 0.49 * strength));
                lights.addColorStop(0.70, alpha(Qt.rgba(0.79, 0.61, 0.96, 1), 0.58 * strength));
                lights.addColorStop(1, alpha(Qt.rgba(0.94, 0.68, 0.84, 1), 0.52 * strength));
                outline(4.4, 8.4, lights);
                p.strokeStyle = alpha(white, 0.45 * strength); p.lineWidth = 1.4;
                p.beginPath(); p.moveTo(r, 6); p.bezierCurveTo(w * 0.40, 10, w * 0.55, 1, w - r, 5); p.stroke();
                p.strokeStyle = alpha(Qt.rgba(0.57, 0.89, 0.82, 1), 0.68 * strength); p.lineWidth = 1.8;
                p.beginPath(); p.moveTo(r, h - 5); p.bezierCurveTo(w * 0.43, h - 1, w * 0.71, h - 9, w - r, h - 5); p.stroke();
            } else if (effect === "sugar") {
                crystalEdge(strength, false);
            } else if (effect === "bubbles") {
                const count = Math.min(12, Math.max(4, Math.floor((w + h) / 44)));
                for (let i = 0; i < count; ++i) {
                    const side = i % 4;
                    const along = (i * 47 + r + 12);
                    const x = side < 2 ? along % Math.max(1, w - 18) + 9 : side === 2 ? 5.5 : w - 5.5;
                    const y = side < 2 ? side === 0 ? 5.5 : h - 5.5 : along % Math.max(1, h - 18) + 9;
                    const size = 2.4 + i % 3 * 0.7;
                    ellipse(x - size, y - size, size * 2, size * 2, alpha(mix(accent, white, 0.6), 0.16 * strength));
                    p.strokeStyle = alpha(mix(accent, white, dark ? 0.7 : 0.2), 0.62 * strength); p.lineWidth = 0.85;
                    p.beginPath(); p.arc(x, y, size, 0, Math.PI * 2); p.stroke();
                    ellipse(x - size * 0.6, y - size * 0.65, size * 0.65, size * 0.44, alpha(white, 0.98 * strength));
                }
            } else if (effect === "stitches") {
                p.lineCap = "round";
                const plan = Edge.edgePlan(w, r + 4, 10, 96, detailed);
                for (let i = 0; i < plan.count; ++i) {
                    const x = plan.start + plan.step * i;
                    p.strokeStyle = alpha(accent, 0.65 * strength); p.lineWidth = 1.35;
                    p.beginPath(); p.moveTo(x - 2, 3.5); p.lineTo(x + 2, 7.5);
                    p.moveTo(x + 2, 3.5); p.lineTo(x - 2, 7.5);
                    p.moveTo(x - 2, h - 7.5); p.lineTo(x + 2, h - 3.5);
                    p.moveTo(x + 2, h - 7.5); p.lineTo(x - 2, h - 3.5); p.stroke();
                    p.strokeStyle = alpha(white, 0.67 * strength); p.lineWidth = 0.65;
                    p.beginPath(); p.moveTo(x - 1.6, 3); p.lineTo(x + 1.5, 6.1);
                    p.moveTo(x - 1.6, h - 8); p.lineTo(x + 1.5, h - 4.9); p.stroke();
                }
            } else if (effect === "foil") {
                const gold = Qt.rgba(0.85, 0.62, 0.26, 1), paleGold = Qt.rgba(1, 0.9, 0.58, 1);
                for (let i = 0; i < Math.min(34, Math.ceil((w + h) / 18)); ++i) {
                    const side = i % 4, along = i * 43 + 17;
                    const edge = 3 + i % 3 * 2;
                    const x = side < 2 ? along % w : side === 2 ? edge : w - edge;
                    const y = side < 2 ? side === 0 ? edge : h - edge : along % h;
                    const size = 1.7 + i % 3 * 0.8;
                    p.fillStyle = alpha(i % 2 ? paleGold : gold, 0.82 * strength);
                    p.beginPath(); p.moveTo(x, y - size); p.lineTo(x + size * 0.9, y - size * 0.25);
                    p.lineTo(x + size * 0.35, y + size); p.lineTo(x - size * 0.8, y + size * 0.4); p.closePath(); p.fill();
                    p.strokeStyle = alpha(white, 0.76 * strength); p.lineWidth = 0.7;
                    p.beginPath(); p.moveTo(x - size * 0.55, y); p.lineTo(x, y - size * 0.8); p.stroke();
                }
            }
        }

        // Preserve the exact caller colour behind labels and icons. Even the
        // strongest finish must not consume a custom palette's contrast margin.
        // A short feather makes the clear centre meet the painted lip softly.
        if (basePaint || effectPaint) {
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
        }

        // Decorations sit in the lower edge gutter. Compact controls stay quiet.
        if (ornamentPaint) {
            const count = Math.min(9, Math.max(3, Math.floor(w / 58)));
            const start = Math.max(r + 8, 18), end = Math.max(start, w - r - 8);
            for (let i = 0; i < count; ++i) {
                const x = start + (end - start) * (count === 1 ? 0.5 : i / (count - 1));
                const y = h - 6 - (i % 2);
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
                } else if (decoration === "bows") {
                    p.fillStyle = alpha(tone, 0.69 * ornaments);
                    p.beginPath(); p.moveTo(0, 0); p.bezierCurveTo(-6, -6, -7, 4, 0, 1);
                    p.bezierCurveTo(7, 4, 6, -6, 0, 0); p.fill();
                    p.strokeStyle = alpha(tone, 0.64 * ornaments); p.lineWidth = 1.2;
                    p.beginPath(); p.moveTo(-0.6, 0.5); p.lineTo(-2, 3.5); p.moveTo(0.6, 0.5); p.lineTo(2, 3.5); p.stroke();
                    ellipse(-1, -1, 2, 2, alpha(white, 0.72 * ornaments));
                } else if (decoration === "flowers") {
                    for (let petal = 0; petal < 5; ++petal) {
                        const angle = petal * Math.PI * 2 / 5 - Math.PI / 2;
                        ellipse(Math.cos(angle) * 2.4 - 1.6, Math.sin(angle) * 2.4 - 1.6, 3.2, 3.2, alpha(tone, 0.62 * ornaments));
                    }
                    ellipse(-1.3, -1.3, 2.6, 2.6, alpha(Qt.rgba(0.99, 0.79, 0.35, 1), 0.93 * ornaments));
                } else if (decoration === "moons") {
                    p.fillStyle = alpha(tone, 0.68 * ornaments);
                    p.beginPath(); p.moveTo(1.6, -4);
                    p.bezierCurveTo(-4.8, -4.9, -5.2, 3.7, 1.2, 4);
                    p.bezierCurveTo(3, 4, 4, 2.5, 4, 1.2);
                    p.bezierCurveTo(-0.2, 3.1, -2.4, -1.3, 1.6, -4); p.fill();
                    star(5.8, -2.5, 1.3, alpha(tone, 0.63 * ornaments));
                } else if (decoration === "cherries") {
                    p.strokeStyle = alpha(mix(accent, Qt.rgba(0.36, 0.64, 0.40, 1), 0.7), 0.82 * ornaments); p.lineWidth = 0.9;
                    p.beginPath(); p.moveTo(-2.5, 0.7); p.quadraticCurveTo(0, -1.5, 0.4, -4);
                    p.quadraticCurveTo(1.1, -1.5, 3, 0.2); p.stroke();
                    ellipse(-4.5, -0.6, 4.2, 4.2, alpha(tone, 0.79 * ornaments));
                    ellipse(1, -1, 4.2, 4.2, alpha(tone, 0.79 * ornaments));
                    ellipse(-3.7, 0, 1.1, 1.1, alpha(white, 0.9 * ornaments));
                    ellipse(1.8, -0.4, 1.1, 1.1, alpha(white, 0.9 * ornaments));
                } else if (decoration === "paws") {
                    ellipse(-2.6, -0.5, 5.2, 4.1, alpha(tone, 0.65 * ornaments));
                    ellipse(-4.2, -3.1, 2, 2.5, alpha(tone, 0.65 * ornaments));
                    ellipse(-1.7, -4.8, 2.1, 2.7, alpha(tone, 0.65 * ornaments));
                    ellipse(0.9, -4.5, 2.1, 2.7, alpha(tone, 0.65 * ornaments));
                    ellipse(3.1, -2.4, 2, 2.5, alpha(tone, 0.65 * ornaments));
                }
                p.restore();
            }
        }
        p.restore();
    }
}
