.pragma library

// Pure data and colour helpers shared by the shell, previews, and Node tests.
// Recipes change appearance only: movement, accessibility, widgets and activities
// remain the user's choices. Native application styling keeps its four flavours.
var materials = [
    {id: "milk", name: "우유빛", note: "차분하고 매끈한 기본 표면"},
    {id: "wallpaper", name: "배경빛", note: "배경색을 살짝 머금은 표면"},
    {id: "translucent", name: "반투명", note: "흐림을 지원하면 배경이 은은하게 비쳐요"},
    {id: "pudding", name: "푸딩", note: "캐러멜 윗면과 말랑한 층"},
    {id: "glass", name: "유리", note: "반짝이는 테두리와 맑은 빛"},
    {id: "jelly", name: "젤리", note: "탱글한 윤기와 도톰한 가장자리"},
    {id: "marshmallow", name: "마시멜로", note: "보송하고 폭신한 구름 표면"},
    {id: "porcelain", name: "도자기", note: "부드러운 유약과 섬세한 테두리"},
    {id: "paper", name: "종이", note: "작은 종이결과 다정한 편지지"}
];
var decorations = [
    {id: "none", name: "없음", note: "재질만 담백하게"},
    {id: "sparkles", name: "반짝별", note: "작은 별빛을 톡톡"},
    {id: "pearls", name: "진주알", note: "동글동글 맺힌 빛방울"},
    {id: "sprinkles", name: "스프링클", note: "알록달록 작은 축하"},
    {id: "hearts", name: "하트", note: "사랑스러운 마음 한 스푼"}
];
var appearanceKeys = ["flavour", "material", "opacityPercent", "decoration", "surfaceRoundness",
    "glossStrength", "textureStrength", "decorationStrength", "shadowStrength",
    "customColorsEnabled", "customAccent", "customTint"];

function look(flavour, material, decoration, roundness, gloss, texture, ornaments, shadow, accent, tint) {
    return {flavour: flavour, material: material, opacityPercent: 90, decoration: decoration,
        surfaceRoundness: roundness, glossStrength: gloss, textureStrength: texture,
        decorationStrength: ornaments, shadowStrength: shadow, customColorsEnabled: true,
        customAccent: accent, customTint: tint};
}
var recipes = [
    {id: "custard-pudding", name: "커스터드 푸딩", note: "바닐라 크림 위 캐러멜 한 숟갈",
        settings: look("Cream", "pudding", "pearls", 32, 64, 66, 30, 66, "#986026", "#F8D993")},
    {id: "strawberry-pudding", name: "딸기 푸딩", note: "딸기 시럽과 사랑스러운 하트",
        settings: look("Strawberry", "pudding", "hearts", 32, 60, 58, 38, 62, "#AC4569", "#F8B9CC")},
    {id: "soda-glass", name: "소다 유리", note: "맑은 소다에 동글동글 빛방울",
        settings: look("Mint", "glass", "pearls", 24, 90, 32, 48, 45, "#287E9A", "#B8EAF4")},
    {id: "aurora-glass", name: "오로라 유리", note: "보랏빛 유리컵에 반짝별",
        settings: look("Lavender", "glass", "sparkles", 26, 86, 50, 50, 48, "#7851A9", "#DCC9F4")},
    {id: "grape-jelly", name: "포도 젤리", note: "탱글탱글 보랏빛 과즙",
        settings: look("Lavender", "jelly", "pearls", 36, 88, 58, 34, 72, "#85479B", "#DDB0EA")},
    {id: "strawberry-gummy", name: "딸기 구미", note: "쫀득한 딸기 젤리에 하트 톡",
        settings: look("Strawberry", "jelly", "hearts", 36, 82, 60, 42, 68, "#BC4168", "#F4AFC7")},
    {id: "cloud-marshmallow", name: "구름 마시멜로", note: "뽀얀 구름 위에 작은 별",
        settings: look("Lavender", "marshmallow", "sparkles", 40, 24, 72, 32, 62, "#727DA5", "#DEE5FA")},
    {id: "cocoa-marshmallow", name: "코코아 마시멜로", note: "따뜻한 코코아와 폭신한 한 입",
        settings: look("Cream", "marshmallow", "hearts", 36, 18, 68, 28, 64, "#8F6054", "#EACBBB")},
    {id: "rose-porcelain", name: "장미 도자기", note: "장미빛 찻잔과 작은 진주",
        settings: look("Strawberry", "porcelain", "pearls", 22, 72, 34, 25, 42, "#A44D72", "#F0CBDD")},
    {id: "mint-porcelain", name: "민트 도자기", note: "민트빛 유약에 별빛 한 점",
        settings: look("Mint", "porcelain", "sparkles", 22, 68, 38, 28, 44, "#397D70", "#C1E9DB")},
    {id: "confetti-paper", name: "색종이 파티", note: "종이결 위 알록달록 축하 조각",
        settings: look("Cream", "paper", "sprinkles", 16, 10, 70, 70, 35, "#AA6553", "#F7D5BC")},
    {id: "lavender-paper", name: "라벤더 편지지", note: "다정한 편지에 하트를 붙여요",
        settings: look("Lavender", "paper", "hearts", 18, 8, 62, 35, 32, "#7E5AA1", "#DED2EF")}
];

function recipe(id) {
    for (var i = 0; i < recipes.length; ++i)
        if (recipes[i].id === id) return Object.assign({}, recipes[i].settings);
    return null;
}
function matchRecipe(options) {
    if (!options || typeof options !== "object") return "";
    for (var i = 0; i < recipes.length; ++i) {
        var expected = recipes[i].settings;
        var same = appearanceKeys.every(function (key) {
            if (!expected.customColorsEnabled && (key === "customAccent" || key === "customTint")) return true;
            if (key === "customAccent" || key === "customTint")
                return typeof options[key] === "string" && options[key].toUpperCase() === expected[key].toUpperCase();
            return options[key] === expected[key];
        });
        if (same) return recipes[i].id;
    }
    return "";
}
function validHex(value) {
    return typeof value === "string" && value.length === 7 && /^#[0-9A-Fa-f]{6}$/.test(value);
}
function rgb(value) {
    var hex = validHex(value) ? value.slice(1) : "000000";
    return [parseInt(hex.slice(0, 2), 16), parseInt(hex.slice(2, 4), 16), parseInt(hex.slice(4, 6), 16)];
}
function hex(value) {
    return "#" + value.map(function (channel) {
        return Math.round(Math.max(0, Math.min(255, channel))).toString(16).padStart(2, "0");
    }).join("").toUpperCase();
}
function mix(from, to, amount) {
    var a = rgb(from), b = rgb(to);
    var t = Math.max(0, Math.min(1, amount));
    return hex(a.map(function (channel, index) { return channel + (b[index] - channel) * t; }));
}
function luminance(colour) {
    var channels = rgb(colour).map(function (channel) {
        var c = channel / 255;
        return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}
function contrast(a, b) {
    var first = luminance(a), second = luminance(b);
    return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}
function readable(colour, backgrounds, dark) {
    var target = dark ? "#FFFFFF" : "#000000";
    for (var step = 0; step <= 100; ++step) {
        var candidate = mix(colour, target, step / 100);
        if (backgrounds.every(function (background) { return contrast(candidate, background) >= 4.5; })) return candidate;
    }
    return target;
}
// Use the same solid material body in the live shell and every preview. Blur
// adds alpha outside this helper, keeping the fallback useful without a compositor.
function surfaceTone(palette, material) {
    if (material === "glass" || material === "translucent" || material === "wallpaper")
        return mix(palette.paper, palette.wallpaper, 0.32);
    if (material === "jelly") return mix(palette.paper, palette.tint, 0.28);
    if (material === "pudding") return mix(palette.paper, palette.tint, 0.10);
    return palette.paper;
}
// Text can appear on cards, highlighted controls, and the wallpaper-tinted
// panel. For translucent panels, check both worst-case desktop extremes.
function textBackgrounds(palette, options) {
    var panel = mix(palette.paper, palette.wallpaper, 0.32);
    var body = surfaceTone(palette, options ? options.material : "milk");
    var backgrounds = [palette.paper, palette.card, palette.tint, panel, body,
        mix(palette.paper, palette.berry, 0.08), mix(palette.tint, palette.berry, 0.15)];
    if (options && (options.material === "glass" || options.material === "translucent")) {
        var opacity = typeof options.opacityPercent === "number" ? Math.max(82, Math.min(96, options.opacityPercent)) / 100 : 0.9;
        backgrounds.push(mix("#000000", body, opacity), mix("#FFFFFF", body, opacity));
    }
    return backgrounds;
}
function resolvePalette(base, options, dark) {
    var result = Object.assign({}, base);
    if (!options || options.customColorsEnabled !== true) return result;
    var accent = validHex(options.customAccent) ? options.customAccent.toUpperCase() : "#A34F70";
    var tint = validHex(options.customTint) ? options.customTint.toUpperCase() : "#F5CEDB";
    // Keep backgrounds inside the light/dark tonal family even for black,
    // white, or saturated custom colours. This keeps all combinations readable.
    result.paper = mix(dark ? "#18141D" : "#FFFFFF", tint, dark ? 0.07 : 0.06);
    result.card = mix(dark ? "#241D2B" : "#FFFFFF", tint, dark ? 0.09 : 0.14);
    result.tint = mix(dark ? "#302637" : "#FFFFFF", tint, dark ? 0.14 : 0.26);
    result.wallpaper = mix(dark ? "#211A28" : "#FFFFFF", tint, dark ? 0.10 : 0.34);
    // Pressed backgrounds include the accent, so evaluate them for each shade.
    var target = dark ? "#FFFFFF" : "#000000";
    for (var step = 0; step <= 100; ++step) {
        result.berry = mix(accent, target, step / 100);
        if (textBackgrounds(result, options).every(function (background) { return contrast(result.berry, background) >= 4.5; })) break;
    }
    var backgrounds = textBackgrounds(result, options);
    result.ink = readable(base.ink, backgrounds, dark);
    result.secondary = readable(base.secondary, backgrounds, dark);
    return result;
}
