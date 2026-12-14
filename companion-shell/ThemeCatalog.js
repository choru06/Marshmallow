.pragma library
.import "JsonValueEqual.js" as JsonValueEqual
.import "design.js" as Design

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
    {id: "paper", name: "종이", note: "작은 종이결과 다정한 편지지"},
    {id: "honey", name: "꿀", note: "봉긋한 꿀방울과 달콤한 윤기"},
    {id: "sorbet", name: "셔벗", note: "사르르 녹는 얼음 알갱이"},
    {id: "knit", name: "뜨개", note: "포근한 실 고리와 작은 코"},
    {id: "sticker", name: "스티커", note: "도톰한 종이 테두리와 들뜬 귀퉁이"},
    {id: "pearl", name: "진주", note: "조개빛으로 은은하게 빛나는 표면"}
];
var decorations = [
    {id: "none", name: "없음", note: "재질만 담백하게"},
    {id: "sparkles", name: "반짝별", note: "작은 별빛을 톡톡"},
    {id: "pearls", name: "진주알", note: "동글동글 맺힌 빛방울"},
    {id: "sprinkles", name: "스프링클", note: "알록달록 작은 축하"},
    {id: "hearts", name: "하트", note: "사랑스러운 마음 한 스푼"},
    {id: "bows", name: "리본", note: "작은 선물처럼 살포시 묶어요"},
    {id: "flowers", name: "꽃송이", note: "동글동글 피어난 작은 꽃"},
    {id: "moons", name: "초승달", note: "포근한 밤을 담은 달 조각"},
    {id: "cherries", name: "체리", note: "새콤달콤한 체리 한 쌍"},
    {id: "paws", name: "발바닥", note: "귀여운 발자국을 콕콕"}
];
var effects = [
    {id: "prism", name: "프리즘", note: "무지갯빛 조각을 살짝 얹어요"},
    {id: "aurora", name: "오로라", note: "몽글몽글 번지는 파스텔 빛"},
    {id: "sugar", name: "설탕가루", note: "반짝이는 설탕을 사르르"},
    {id: "bubbles", name: "비눗방울", note: "투명한 방울이 동글동글"},
    {id: "stitches", name: "바느질", note: "가장자리에 다정한 한 땀"},
    {id: "foil", name: "금박", note: "작은 금빛 조각을 톡톡"}
];
var categories = [
    {id: "dessert", name: "디저트 가게"}, {id: "dreamy", name: "꿈꾸는 빛"},
    {id: "cozy", name: "포근한 방"}, {id: "craft", name: "작은 공방"},
    {id: "signature", name: "시그니처"}
];
var surfaceRoles = ["panel", "dock", "widget", "control"];
var appearanceKeys = ["colorMode", "accentMode", "surfaceRadius", "flavour", "material", "opacityPercent", "decoration", "surfaceRoundness",
    "glossStrength", "textureStrength", "decorationStrength", "shadowStrength",
    "customColorsEnabled", "customAccent", "customTint", "pressColorMode", "customPressColor", "effectLayers", "effectStrength", "surfaceMaterials", "surfaceOptics", "surfaceRadii"];

function inheritedRadii() {
    const result = {};
    surfaceRoles.forEach(role => { result[role] = -1; });
    return result;
}
function validRadii(value) {
    return !!value && surfaceRoles.every(role => value[role] === -1 ||
        (Number.isInteger(value[role]) && value[role] >= 8 && value[role] <= 40));
}
// Resolve a base radius, preserving each caller's established inherited
// geometry. Semantic circles, offsets and size clamps stay at the call site.
function roleRadius(options,role,inheritedRadius) {
    const local = options && options.surfaceRadii && surfaceRoles.includes(role) ? options.surfaceRadii[role] : -1;
    if (Number.isFinite(local) && local >= 0) return Math.max(8,Math.min(40,local));
    return Number.isFinite(inheritedRadius) ? Math.max(0,inheritedRadius) : 24;
}
// The smallest spacing unit accommodates both sides of a focus ring.
// A non-focus outline is half as heavy, on the same logical-pixel grid.
function controlStroke(spacing,focused) {
    const focusWidth = spacing[0] / 2;
    return focused ? focusWidth : focusWidth / 2;
}
// Native themes expose a QVariantList; shell themes inherit generated tokens.
// Only use an ordered, positive set of spacing ranks for corner geometry.
function controlSpacing(spacing) {
    return spacing && Number.isFinite(spacing[0]) && spacing[0] > 0
        && Number.isFinite(spacing[1]) && spacing[1] > spacing[0]
        && Number.isFinite(spacing[2]) && spacing[2] > spacing[1] ? spacing : Design.spacing;
}
// Keep ordinary controls a step inside their container. An explicit role
// setting takes precedence; each face clamps to its own available height.
function controlRadius(theme) {
    const spacing = controlSpacing(theme.spacing);
    const outer = Number.isFinite(theme.surfaceRoundness) ? theme.surfaceRoundness
        : Number.isFinite(theme.radius) ? theme.radius : Design.radius;
    return roleRadius(theme, "control",
        Math.min(spacing[2], Math.max(spacing[1], Math.round(outer - spacing[0]))));
}
// Fit the role once to the painted face. An enclosing track wraps the
// same corner with its real inset; no saved radius or input bounds change.
function controlFaceRadius(theme,width,height,inset = 0) {
    return Math.max(0, Math.min(controlRadius(theme) + Math.max(0,inset), width / 2, height / 2));
}
var opticalKeys = ["glossStrength","textureStrength"];
function inheritedOptics() {
    const result = {};
    surfaceRoles.forEach(role => { result[role] = {glossStrength:-1,textureStrength:-1}; });
    return result;
}
// A missing role, unknown key, or malformed local value cannot override the global finish.
function opticalStrength(options,role,key,fallback) {
    const global = options ? options[key] : undefined;
    if (opticalKeys.includes(key) && surfaceRoles.includes(role)) {
        const entry = options && options.surfaceOptics && options.surfaceOptics[role];
        const local = entry && entry[key];
        if (typeof local === "number" && Number.isFinite(local) && local >= 0)
            return Math.max(0,Math.min(100,local));
    }
    return typeof global === "number" && Number.isFinite(global) ? Math.max(0,Math.min(100,global)) : fallback;
}
function validOptics(value) {
    return !!value && surfaceRoles.every(role => !!value[role] &&
        opticalKeys.every(key => Number.isInteger(value[role][key]) && value[role][key] >= -1 && value[role][key] <= 100));
}
function inheritedMaterials() {
    return {panel: "inherit", dock: "inherit", widget: "inherit", control: "inherit"};
}
function look(flavour, material, decoration, roundness, gloss, texture, ornaments, shadow, accent, tint, layers, strength) {
    return {flavour: flavour, material: material, opacityPercent: 90, decoration: decoration,
        surfaceRoundness: roundness, surfaceRadius: roundness, colorMode: "custom", accentMode: "custom", glossStrength: gloss, textureStrength: texture,
        decorationStrength: ornaments, shadowStrength: shadow, customColorsEnabled: true,
        pressColorMode: "auto", customPressColor: "", customAccent: accent, customTint: tint, effectLayers: layers ? layers.slice() : [],
        effectStrength: typeof strength === "number" ? strength : 55, surfaceMaterials: inheritedMaterials(), surfaceOptics: inheritedOptics(), surfaceRadii: inheritedRadii()};
}
// Signature desserts express the material itself, not decorative motifs.
// These settings are ordinary version-1 ingredients, not a separate theme engine.
function signatureLook(flavour, material, roundness, gloss, texture, shadow, accent, tint) {
    var settings = look(flavour, material, "none", roundness, gloss, texture, 0,
        shadow, accent, tint, [], 0);
    settings.opacityPercent = 96;
    return settings;
}
var recipes = [
    {id: "custard-pudding", category: "dessert", name: "커스터드 푸딩", note: "바닐라 크림 위 캐러멜 한 숟갈",
        settings: look("Cream", "pudding", "pearls", 32, 64, 66, 30, 66, "#986026", "#F8D993")},
    {id: "strawberry-pudding", category: "dessert", name: "딸기 푸딩", note: "딸기 시럽과 사랑스러운 하트",
        settings: look("Strawberry", "pudding", "hearts", 32, 60, 58, 38, 62, "#AC4569", "#F8B9CC")},
    {id: "soda-glass", category: "dreamy", name: "소다 유리", note: "맑은 소다에 동글동글 빛방울",
        settings: look("Mint", "glass", "pearls", 24, 90, 32, 48, 45, "#287E9A", "#B8EAF4")},
    {id: "aurora-glass", category: "dreamy", name: "오로라 유리", note: "보랏빛 유리컵에 반짝별",
        settings: look("Lavender", "glass", "sparkles", 26, 86, 50, 50, 48, "#7851A9", "#DCC9F4")},
    {id: "grape-jelly", category: "dessert", name: "포도 젤리", note: "탱글탱글 보랏빛 과즙",
        settings: look("Lavender", "jelly", "pearls", 36, 88, 58, 34, 72, "#85479B", "#DDB0EA")},
    {id: "strawberry-gummy", category: "dessert", name: "딸기 구미", note: "쫀득한 딸기 젤리에 하트 톡",
        settings: look("Strawberry", "jelly", "hearts", 36, 82, 60, 42, 68, "#BC4168", "#F4AFC7")},
    {id: "cloud-marshmallow", category: "cozy", name: "구름 마시멜로", note: "뽀얀 구름 위에 작은 별",
        settings: look("Lavender", "marshmallow", "sparkles", 40, 24, 72, 32, 62, "#727DA5", "#DEE5FA")},
    {id: "cocoa-marshmallow", category: "cozy", name: "코코아 마시멜로", note: "따뜻한 코코아와 폭신한 한 입",
        settings: look("Cream", "marshmallow", "hearts", 36, 18, 68, 28, 64, "#8F6054", "#EACBBB")},
    {id: "rose-porcelain", category: "craft", name: "장미 도자기", note: "장미빛 찻잔과 작은 진주",
        settings: look("Strawberry", "porcelain", "pearls", 22, 72, 34, 25, 42, "#A44D72", "#F0CBDD")},
    {id: "mint-porcelain", category: "craft", name: "민트 도자기", note: "민트빛 유약에 별빛 한 점",
        settings: look("Mint", "porcelain", "sparkles", 22, 68, 38, 28, 44, "#397D70", "#C1E9DB")},
    {id: "confetti-paper", category: "craft", name: "색종이 파티", note: "종이결 위 알록달록 축하 조각",
        settings: look("Cream", "paper", "sprinkles", 16, 10, 70, 70, 35, "#AA6553", "#F7D5BC")},
    {id: "lavender-paper", category: "craft", name: "라벤더 편지지", note: "다정한 편지에 하트를 붙여요",
        settings: look("Lavender", "paper", "hearts", 18, 8, 62, 35, 32, "#7E5AA1", "#DED2EF")},
    {id: "honey-toast", category: "dessert", name: "꿀토스트", note: "따끈한 토스트에 꿀 한 바퀴",
        settings: look("Cream", "honey", "flowers", 30, 82, 55, 34, 64, "#956020", "#F4CF79", ["foil"], 42)},
    {id: "lemon-honey", category: "dessert", name: "레몬꿀", note: "상큼한 레몬빛 꿀방울",
        settings: look("Cream", "honey", "pearls", 32, 86, 48, 36, 58, "#8A7323", "#F2E99B", ["bubbles"], 48)},
    {id: "peach-sorbet", category: "dessert", name: "복숭아셔벗", note: "복숭아 얼음에 설탕 눈이 사르르",
        settings: look("Strawberry", "sorbet", "flowers", 36, 24, 72, 38, 48, "#AF5A62", "#F8C4B7", ["sugar"], 58)},
    {id: "mint-ice", category: "dessert", name: "민트빙수", note: "시원한 민트 얼음과 무지개 조각",
        settings: look("Mint", "sorbet", "sparkles", 34, 28, 76, 34, 46, "#397C77", "#BDEBDE", ["sugar", "prism"], 44)},
    {id: "vanilla-knit", category: "cozy", name: "바닐라뜨개", note: "바닐라 우유처럼 포근한 담요",
        settings: look("Cream", "knit", "paws", 30, 8, 76, 32, 50, "#8A6956", "#F0DDC4", ["stitches"], 62)},
    {id: "lilac-knit", category: "cozy", name: "라일락뜨개", note: "라일락 실로 묶은 작은 리본",
        settings: look("Lavender", "knit", "bows", 32, 12, 72, 34, 48, "#816197", "#DECBEA", ["stitches", "sugar"], 40)},
    {id: "ribbon-sticker", category: "craft", name: "리본스티커", note: "다이어리에 붙인 분홍 선물",
        settings: look("Strawberry", "sticker", "bows", 22, 32, 42, 52, 56, "#AD4E7D", "#F2C2DB", ["foil"], 38)},
    {id: "cherry-sticker", category: "craft", name: "체리스티커", note: "체리 스티커와 반짝이는 한 페이지",
        settings: look("Strawberry", "sticker", "cherries", 20, 38, 48, 56, 52, "#AC4F5B", "#F5C9C7", ["prism"], 38)},
    {id: "moon-pearl", category: "dreamy", name: "달빛진주", note: "작은 조개에 담긴 은은한 달빛",
        settings: look("Lavender", "pearl", "moons", 30, 78, 38, 40, 48, "#716395", "#DDD7EF", ["aurora"], 44)},
    {id: "rainbow-pearl", category: "dreamy", name: "무지개진주", note: "진주 표면을 감싸는 일곱 빛깔",
        settings: look("Mint", "pearl", "pearls", 28, 86, 44, 38, 50, "#637FA1", "#D3E9ED", ["prism", "foil"], 46)},
    {id: "galaxy-glass", category: "dreamy", name: "은하수유리", note: "맑은 유리 안에 작은 밤하늘",
        settings: look("Lavender", "glass", "moons", 28, 92, 42, 46, 52, "#7456A5", "#D9C9F0", ["aurora", "prism"], 54)},
    {id: "sugar-jelly", category: "dessert", name: "설탕젤리", note: "탱글한 젤리에 반짝 설탕옷",
        settings: look("Strawberry", "jelly", "cherries", 38, 86, 58, 36, 66, "#AB4978", "#F1B8D8", ["sugar", "bubbles"], 52)},
    {id: "vanilla-souffle", category: "signature", name: "바닐라 수플레", note: "공기를 머금은 크림빛, 부드러운 확산광",
        settings: signatureLook("Cream", "marshmallow", 30, 14, 48, 32, "#796251", "#EEE0CC")},
    {id: "matcha-mousse", category: "signature", name: "말차 무스", note: "차분한 말차색과 매끈한 크림층",
        settings: signatureLook("Mint", "pudding", 26, 28, 34, 30, "#48664E", "#D6E1CF")},
    {id: "cacao-ganache", category: "signature", name: "카카오 가나슈", note: "따뜻한 카카오색과 절제된 새틴 광택",
        settings: signatureLook("Strawberry", "porcelain", 22, 38, 20, 26, "#76534B", "#E7D4CC")},
    {id: "lilac-meringue", category: "signature", name: "라일락 머랭", note: "가벼운 보랏빛과 은은한 진주 광택",
        settings: signatureLook("Lavender", "pearl", 28, 32, 25, 28, "#6E638A", "#E2DCEB")}
];

// Search the current gallery subset, preserving its order and identity when empty.
function searchRecipes(entries, query) {
    var normalize = function (value) { return String(value || "").normalize("NFKC").toLowerCase(); };
    var terms = normalize(query).trim().split(/\s+/).filter(Boolean);
    if (!terms.length) return entries;
    function label(catalogue, id) {
        var entry = catalogue.find(function (item) { return item.id === id; });
        return entry ? entry.id + " " + entry.name : id || "";
    }
    return entries.filter(function (entry) {
        var settings = entry.settings;
        var haystack = normalize([entry.id, entry.name, entry.note,
            label(categories, entry.category), settings.flavour,
            label(materials, settings.material), label(decorations, settings.decoration)]
            .concat((settings.effectLayers || []).map(function (id) { return label(effects, id); })).join(" "));
        return terms.every(function (term) { return haystack.includes(term); });
    });
}

function copy(value) {
    if (Array.isArray(value)) return value.map(copy);
    if (value !== null && typeof value === "object") {
        var result = {};
        Object.keys(value).forEach(function (key) { result[key] = copy(value[key]); });
        return result;
    }
    return value;
}
function appearance(options) {
    var result = {};
    appearanceKeys.forEach(function (key) {
        if (options && Object.prototype.hasOwnProperty.call(options, key)) result[key] = copy(options[key]);
    });
    return result;
}
function recipe(id) {
    for (var i = 0; i < recipes.length; ++i)
        if (recipes[i].id === id) return copy(recipes[i].settings);
    return null;
}
// A gallery recipe is an ingredient source, not just a full theme. Keep
// alias pairs atomic; material-only application deliberately retains role
// overrides, and colour-only application deliberately retains press colour.
var recipeScopes = [
    {id: "all", name: "전체", note: "색, 재질, 형태, 장식, 눌림 색과 부위별 재질을 교체합니다."},
    {id: "color", name: "색상", note: "기본 색과 강조색만 가져옵니다."},
    {id: "material", name: "재질", note: "전체 재질, 투명도, 광택과 질감만 가져옵니다. 부위별 재질은 유지합니다."},
    {id: "shape", name: "형태", note: "모서리 둥글기만 가져옵니다."},
    {id: "finish", name: "마감", note: "장식, 효과, 그림자와 각각의 강도만 가져옵니다."},
    {id: "press", name: "눌림 색", note: "눌림 색만 가져옵니다. 움직임은 유지합니다."}
];
var scopeKeys = {
    color: ["flavour", "colorMode", "accentMode", "customColorsEnabled", "customAccent", "customTint"],
    material: ["material", "opacityPercent", "glossStrength", "textureStrength"],
    shape: ["surfaceRoundness", "surfaceRadius"],
    finish: ["decoration", "decorationStrength", "effectLayers", "effectStrength", "shadowStrength"],
    press: ["pressColorMode", "customPressColor"],
    body: ["material"],
    opacity: ["opacityPercent"],
    gloss: ["glossStrength"],
    texture: ["textureStrength"],
    ornament: ["decoration", "decorationStrength"],
    effects: ["effectLayers", "effectStrength"],
    shadow: ["shadowStrength"]
};
// The primary scopes stay disjoint and backwards compatible. These child
// scopes refine a parent without adding another row of primary choices.
var recipeSubscopes = {
    material: [
        {id: "body", name: "바탕", note: "전체 기본 재질만 가져옵니다. 강도와 부위별 재질은 유지합니다."},
        {id: "opacity", name: "투명도", note: "불투명도만 가져옵니다. 접근성 정책은 유지합니다."},
        {id: "gloss", name: "광택", note: "광택 강도만 가져옵니다."},
        {id: "texture", name: "질감", note: "질감 강도만 가져옵니다."}
    ],
    finish: [
        {id: "ornament", name: "장식", note: "장식과 장식 농도만 가져옵니다."},
        {id: "effects", name: "효과", note: "효과와 효과 농도만 가져옵니다."},
        {id: "shadow", name: "그림자", note: "그림자 강도만 가져옵니다."}
    ]
};
function recipeParentScope(scope) {
    return Object.keys(recipeSubscopes).find(function (parent) {
        return recipeSubscopes[parent].some(function (entry) { return entry.id === scope; });
    }) || scope;
}
function recipeScopeOptions(scope) {
    var parent = recipeParentScope(scope);
    if (!Object.prototype.hasOwnProperty.call(recipeSubscopes, parent)) return [];
    var primary = recipeScopes.find(function (entry) { return entry.id === parent; });
    return [{id: parent, name: "묶음", note: primary.note}].concat(recipeSubscopes[parent]);
}
function recipeScopeInfo(scope) {
    return recipeScopeOptions(scope).find(function (entry) { return entry.id === scope; })
        || recipeScopes.find(function (entry) { return entry.id === scope; }) || recipeScopes[0];
}
var recipeMaterialTargets = [
    {id: "global", name: "전체 기본"}, {id: "panel", name: "패널"},
    {id: "dock", name: "독"}, {id: "widget", name: "위젯"}, {id: "control", name: "버튼"}
];
function opticalRecipeKey(scope) {
    return scope === "gloss" ? "glossStrength" : scope === "texture" ? "textureStrength" : "";
}
function recipePatch(id, scope, options, role) {
    var values = recipe(id);
    if (!values) return null;
    if (role !== undefined && role !== "global") {
        if (surfaceRoles.indexOf(role) < 0) return null;
        var channel = opticalRecipeKey(scope);
        if (channel) {
            var optics = inheritedOptics(), currentOptics = options && options.surfaceOptics;
            surfaceRoles.forEach(function (target) {
                opticalKeys.forEach(function (key) {
                    var entry = currentOptics && currentOptics[target];
                    var n = entry && entry[key];
                    if (Number.isInteger(n) && n >= -1 && n <= 100) optics[target][key] = n;
                });
            });
            optics[role][channel] = values[channel];
            return {surfaceOptics: optics};
        }
        if (scope !== "material") return null;
        var overrides = inheritedMaterials();
        var current = options && options.surfaceMaterials;
        surfaceRoles.forEach(function (key) {
            if (current && materials.some(function (entry) { return entry.id === current[key]; }))
                overrides[key] = current[key];
        });
        overrides[role] = values.material;
        return {surfaceMaterials: overrides};
    }
    if (scope === undefined || scope === "all") return values;
    if (typeof scope !== "string" || !Object.prototype.hasOwnProperty.call(scopeKeys, scope)) return null;
    var result = {};
    scopeKeys[scope].forEach(function (key) { result[key] = values[key]; });
    return result;
}
// Describe the exact patch shown and applied by a partial gallery card.
// Do not infer numbers from a specimen: opacity, gloss and radius can look
// identical under reduced transparency or simplified graphics.
function ingredientSummary(patch, scope, role) {
    if (!patch || scope === "all" || scope === undefined) return "";
    function label(entries,id) {
        var entry = entries.find(function (item) { return item.id === id; });
        return entry ? entry.name : "";
    }
    function percent(name,value) { return name + " " + value + "%"; }
    function ornament() {
        return (label(decorations,patch.decoration) || "없음") + " · " + percent("장식 농도",patch.decorationStrength);
    }
    function finishEffects() {
        var layers = (patch.effectLayers || []).map(function (id) { return label(effects,id); }).filter(Boolean);
        return (layers.length ? layers.join(" + ") : "효과 없음") + " · " + percent("효과 농도",patch.effectStrength);
    }
    if (scope === "material" && surfaceRoles.indexOf(role) >= 0 && patch.surfaceMaterials)
        return label(recipeMaterialTargets,role) + " · " + label(materials,patch.surfaceMaterials[role]);
    var channel = opticalRecipeKey(scope);
    if (channel && surfaceRoles.indexOf(role) >= 0 && patch.surfaceOptics)
        return label(recipeMaterialTargets,role) + " · " + percent(scope === "gloss" ? "광택" : "질감",patch.surfaceOptics[role][channel]);
    switch (scope) {
    case "color":
        return "강조 " + patch.customAccent + " · 바탕 " + patch.customTint;
    case "material":
        return [label(materials,patch.material),percent("불투명도",patch.opacityPercent),
            percent("광택",patch.glossStrength),percent("질감",patch.textureStrength)].join(" · ");
    case "shape": return "둥글기 " + patch.surfaceRoundness + " px";
    case "finish": return [ornament(),finishEffects(),percent("그림자",patch.shadowStrength)].join(" · ");
    case "press": return patch.pressColorMode === "custom" ? "직접 " + patch.customPressColor : "자동";
    case "body": return label(materials,patch.material);
    case "opacity": return percent("불투명도",patch.opacityPercent);
    case "gloss": return percent("광택",patch.glossStrength);
    case "texture": return percent("질감",patch.textureStrength);
    case "ornament": return ornament();
    case "effects": return finishEffects();
    case "shadow": return percent("그림자",patch.shadowStrength);
    default: return "";
    }
}
function scopeMatches(options, id, scope, role) {
    var patch = recipePatch(id, scope, options, role);
    return !!patch && !!options && Object.keys(patch).every(function (key) {
        return sameValue(options[key], patch[key]);
    });
}
// Only renderer-relevant public settings enter gallery previews. A memo,
// favourite, or pending -> saved transition must not invalidate their model.
function previewContext(options, scope, role) {
    var result = appearance(options);
    // Do not invalidate a gallery when a value already supplied by every
    // recipe changes. For a single role, keep the other three overrides.
    if (scope === "all") appearanceKeys.forEach(function (key) { delete result[key]; });
    else if (scope === "material" && surfaceRoles.indexOf(role) >= 0) {
        if (result.surfaceMaterials) delete result.surfaceMaterials[role];
    } else if (opticalRecipeKey(scope) && surfaceRoles.indexOf(role) >= 0) {
        if (result.surfaceOptics && result.surfaceOptics[role]) delete result.surfaceOptics[role][opticalRecipeKey(scope)];
    } else if (typeof scope === "string" && Object.prototype.hasOwnProperty.call(scopeKeys, scope))
        scopeKeys[scope].forEach(function (key) { delete result[key]; });
    ["appearanceMode", "highContrast", "reduceTransparency", "graphicsQuality",
        "graphicsOnBattery", "pressResponse"].forEach(function (key) {
        if (options && Object.prototype.hasOwnProperty.call(options, key)) result[key] = copy(options[key]);
    });
    return result;
}
function sameValue(a, b) {
    return JsonValueEqual.equal(a, b);
}
// A draft holds appearance-only snapshots. Roles are separate entries;
// compatibility aliases are atomic. Untouched settings always come from the
// latest desktop, not the snapshot from the moment the board was opened.
var draftAliases = [scopeKeys.color, scopeKeys.shape, scopeKeys.press];
var draftMaterialIds = ["inherit"].concat(materials.map(function (item) { return item.id; }));
function draftGroups() {
    var aliases = draftAliases.reduce(function (all, group) { return all.concat(group); }, []);
    return draftAliases.concat(appearanceKeys.filter(function (key) {
        return key !== "surfaceMaterials" && key !== "surfaceOptics" && key !== "surfaceRadii" && aliases.indexOf(key) < 0;
    }).map(function (key) { return [key]; }));
}
function startDraft(options) {
    return {base: appearance(options), values: appearance(options)};
}
function validDraft(draft) {
    return !!draft && !!draft.base && !!draft.values && appearanceKeys.every(function (key) {
        return Object.prototype.hasOwnProperty.call(draft.base,key) && Object.prototype.hasOwnProperty.call(draft.values,key);
    }) && validOptics(draft.base.surfaceOptics) && validOptics(draft.values.surfaceOptics)
        && validRadii(draft.base.surfaceRadii) && validRadii(draft.values.surfaceRadii)
        && !!draft.base.surfaceMaterials && !!draft.values.surfaceMaterials && surfaceRoles.every(function (role) {
        return draftMaterialIds.indexOf(draft.base.surfaceMaterials[role]) >= 0
            && draftMaterialIds.indexOf(draft.values.surfaceMaterials[role]) >= 0;
    });
}
function draftChanges(draft, scalar, surface, optic, radius) {
    if (!validDraft(draft)) return;
    draftGroups().forEach(function (group) {
        if (group.some(function (key) { return !sameValue(draft.base[key],draft.values[key]); }))
            scalar(group);
    });
    surfaceRoles.forEach(function (role) {
        if (draft.base.surfaceMaterials[role] !== draft.values.surfaceMaterials[role]) surface(role);
        if (radius && draft.base.surfaceRadii[role] !== draft.values.surfaceRadii[role]) radius(role);
        if (optic) opticalKeys.forEach(key => {
            if (draft.base.surfaceOptics[role][key] !== draft.values.surfaceOptics[role][key]) optic(role,key);
        });
    });
}
function draftPlan(draft, current) {
    var patch = {}, conflicts = [], count = 0;
    if (!validDraft(draft) || !current || !current.surfaceMaterials || !validOptics(current.surfaceOptics) || !validRadii(current.surfaceRadii))
        return {patch:patch, conflicts:conflicts, count:count, valid:false};
    draftChanges(draft, function (group) {
        if (group.every(function (key) { return sameValue(current[key],draft.values[key]); })) return;
        if (group.some(function (key) { return !sameValue(current[key],draft.base[key]); }))
            conflicts.push(group[0]);
        group.forEach(function (key) { patch[key] = copy(draft.values[key]); });
        ++count;
    }, function (role) {
        if (current.surfaceMaterials[role] === draft.values.surfaceMaterials[role]) return;
        if (current.surfaceMaterials[role] !== draft.base.surfaceMaterials[role]) conflicts.push("surface:" + role);
        if (!patch.surfaceMaterials) patch.surfaceMaterials = copy(current.surfaceMaterials);
        patch.surfaceMaterials[role] = draft.values.surfaceMaterials[role];
        ++count;
    }, function (role,key) {
        if (current.surfaceOptics[role][key] === draft.values.surfaceOptics[role][key]) return;
        if (current.surfaceOptics[role][key] !== draft.base.surfaceOptics[role][key]) conflicts.push("optic:" + role + ":" + key);
        if (!patch.surfaceOptics) patch.surfaceOptics = copy(current.surfaceOptics);
        patch.surfaceOptics[role][key] = draft.values.surfaceOptics[role][key];
        ++count;
    }, function(role) {
        if (current.surfaceRadii[role] === draft.values.surfaceRadii[role]) return;
        if (current.surfaceRadii[role] !== draft.base.surfaceRadii[role]) conflicts.push("radius:" + role);
        if (!patch.surfaceRadii) patch.surfaceRadii = copy(current.surfaceRadii);
        patch.surfaceRadii[role] = draft.values.surfaceRadii[role];
        ++count;
    });
    return {patch:patch, conflicts:conflicts, count:count, valid:true};
}
function stageAppearance(draft, current, patch) {
    if (!validDraft(draft) || !patch || !current || !current.surfaceMaterials || !validOptics(current.surfaceOptics) || !validRadii(current.surfaceRadii)) return null;
    var next = startDraft(current);
    // Retain old baselines only for previously touched groups, even if the
    // latest system settings have changed since the first ingredient.
    draftChanges(draft, function (group) {
        group.forEach(function (key) {
            next.base[key] = copy(draft.base[key]);
            next.values[key] = copy(draft.values[key]);
        });
    }, function (role) {
        next.base.surfaceMaterials[role] = draft.base.surfaceMaterials[role];
        next.values.surfaceMaterials[role] = draft.values.surfaceMaterials[role];
    }, function (role,key) {
        next.base.surfaceOptics[role][key] = draft.base.surfaceOptics[role][key];
        next.values.surfaceOptics[role][key] = draft.values.surfaceOptics[role][key];
    }, function(role) {
        next.base.surfaceRadii[role] = draft.base.surfaceRadii[role];
        next.values.surfaceRadii[role] = draft.values.surfaceRadii[role];
    });
    appearanceKeys.forEach(function (key) {
        if (Object.prototype.hasOwnProperty.call(patch,key)) next.values[key] = copy(patch[key]);
    });
    return next;
}
function stageRecipe(draft, current, id, scope, role) {
    var plan = draftPlan(draft,current);
    if (!plan.valid) return null;
    var values = Object.assign({}, appearance(current), plan.patch);
    var patch = recipePatch(id,scope,values,role);
    return patch ? stageAppearance(draft,current,patch) : null;
}
// Explicit conflict resolution keeps staged values, adopts the newest
// baseline for comparison, and leaves all unedited groups current.
function rebaseDraft(draft,current) {
    var plan = draftPlan(draft,current);
    if (!plan.valid) return null;
    var next = startDraft(current);
    Object.keys(plan.patch).forEach(function (key) { next.values[key] = copy(plan.patch[key]); });
    return next;
}
// Drop only conflicts, preserving other groups and the latest unrelated roles.
function keepCurrentOnConflicts(draft, current) {
    var plan = draftPlan(draft,current);
    if (!plan.valid) return null;
    var next = startDraft(current);
    draftChanges(draft, function (group) {
        if (plan.conflicts.indexOf(group[0]) < 0)
            group.forEach(function (key) { next.values[key] = copy(draft.values[key]); });
    }, function (role) {
        if (plan.conflicts.indexOf("surface:" + role) < 0)
            next.values.surfaceMaterials[role] = draft.values.surfaceMaterials[role];
    }, function (role,key) {
        if (!plan.conflicts.includes("optic:" + role + ":" + key))
            next.values.surfaceOptics[role][key] = draft.values.surfaceOptics[role][key];
    }, function(role) {
        if (!plan.conflicts.includes("radius:" + role))
            next.values.surfaceRadii[role] = draft.values.surfaceRadii[role];
    });
    return next;
}
// Undo is the inverse of a draft, with the applied snapshot as the baseline.
// If another editor changed a group, do not revert it.
function themeUndoPatch(record, current) {
    if (!record) return {};
    var safe = keepCurrentOnConflicts({base:record.after,values:record.before},current);
    return safe ? draftPlan(safe,current).patch : {};
}
function matchRecipe(options) {
    if (!options || typeof options !== "object") return "";
    for (var i = 0; i < recipes.length; ++i) {
        var expected = recipes[i].settings;
        var same = appearanceKeys.every(function (key) {
            if (key === "pressColorMode") return (options.pressColorMode || "auto") === expected.pressColorMode;
            if (key === "customPressColor" && expected.pressColorMode === "auto") return true;
            if (!expected.customColorsEnabled && (key === "customAccent" || key === "customTint")) return true;
            if (key === "customAccent" || key === "customTint")
                return typeof options[key] === "string" && options[key].toUpperCase() === expected[key].toUpperCase();
            return sameValue(options[key], expected[key]);
        });
        if (same) return recipes[i].id;
    }
    return "";
}
function effectiveMaterial(options, role) {
    options = options || {};
    var overrides = options.surfaceMaterials;
    var candidate = surfaceRoles.indexOf(role) >= 0 && overrides && typeof overrides === "object" ? overrides[role] : "inherit";
    if (candidate !== "inherit" && materials.some(function (entry) { return entry.id === candidate; })) return candidate;
    return materials.some(function (entry) { return entry.id === options.material; }) ? options.material : "milk";
}
// A suggestion, not a setting: recipes remain appearance-only. Pair with
// the actual control material, including a per-role override.
function motionPair(options) {
    var material = effectiveMaterial(options, "control");
    var pairs = {
        milk: ["marshmallow", "우유빛 표면의 폭신한 복귀"],
        wallpaper: ["souffle", "배경빛처럼 가볍게 떠오르는 움직임"],
        translucent: ["sorbet", "맑은 표면에 어울리는 빠른 정착"],
        pudding: ["pudding", "묵직한 층과 둥근 탄성"],
        glass: ["sorbet", "유리처럼 가볍고 또렷한 정착"],
        jelly: ["jelly", "탱글한 늘어남과 선명한 탄성"],
        marshmallow: ["marshmallow", "보송한 표면과 폭신한 복귀"],
        porcelain: ["macaron", "단단한 유약과 짧고 또렷한 눌림"],
        paper: ["macaron", "종이처럼 간결한 눌림"],
        honey: ["caramel", "꿀처럼 느리게 이어지는 감속"],
        sorbet: ["sorbet", "차갑고 가벼운 미끄러짐"],
        knit: ["mochi", "실의 쫀득한 복원감"],
        sticker: ["macaron", "스티커처럼 작고 또렷한 눌림"],
        pearl: ["souffle", "은은한 빛과 공기처럼 느긋한 움직임"]
    };
    var pair = pairs[material];
    return {material: material, dessert: pair[0], note: pair[1]};
}
function isTranslucent(material) { return material === "glass" || material === "translucent"; }
// A seeded generator makes surprises reproducible in tests and shareable as a
// saved recipe. Palette and material recipes stay within one visual family.
function surprise(options, seed, keepColors) {
    var seedText = String(seed === undefined ? 0 : seed), state = 2166136261;
    for (var i = 0; i < seedText.length; ++i) state = Math.imul(state ^ seedText.charCodeAt(i), 16777619) >>> 0;
    function random() { state = (Math.imul(state, 1664525) + 1013904223) >>> 0; return state / 4294967296; }
    function pick(values) { return values[Math.floor(random() * values.length)]; }
    // Preserve existing seed-to-look mapping; curated signature recipes
    // are deliberately opt-in rather than randomized decorative looks.
    var shufflePool = recipes.filter(function (entry) { return entry.category !== "signature"; });
    var colourRecipe = pick(shufflePool);
    var family = shufflePool.filter(function (entry) { return entry.category === colourRecipe.category; });
    var materialRecipe = pick(family);
    var result = recipe(materialRecipe.id);
    ["flavour", "colorMode", "accentMode", "customColorsEnabled", "customAccent", "customTint", "pressColorMode", "customPressColor"].forEach(function (key) { result[key] = colourRecipe.settings[key]; });
    result.decoration = pick([colourRecipe.settings.decoration, materialRecipe.settings.decoration, "none"]);
    var layerPools = {
        honey: ["sugar", "bubbles", "foil"], sorbet: ["sugar", "bubbles", "prism"], knit: ["stitches", "sugar"],
        sticker: ["foil", "prism", "sugar"], pearl: ["prism", "aurora", "foil"], paper: ["stitches", "foil", "sugar"],
        marshmallow: ["sugar", "stitches", "bubbles"], glass: ["prism", "aurora", "bubbles"],
        pudding: ["sugar", "foil", "bubbles"], jelly: ["bubbles", "sugar", "prism"], porcelain: ["foil", "prism", "aurora"]
    };
    var pool = (layerPools[result.material] || ["prism", "sugar", "bubbles"]).slice();
    var amount = random();
    var count = amount < 0.15 ? 0 : amount < 0.7 ? 1 : 2;
    result.effectLayers = [];
    for (var layer = 0; layer < count; ++layer) {
        var chosen = Math.floor(random() * pool.length);
        result.effectLayers.push(pool.splice(chosen, 1)[0]);
    }
    result.effectStrength = 40 + Math.floor(random() * 31);
    if (keepColors && options) {
        ["flavour", "colorMode", "accentMode", "customColorsEnabled", "customAccent", "customTint", "pressColorMode", "customPressColor"].forEach(function (key) {
            if (Object.prototype.hasOwnProperty.call(options, key)) result[key] = options[key];
        });
    }
    return result;
}
function validHex(value) {
    return typeof value === "string" && value.length === 7 && /^#[0-9A-Fa-f]{6}$/.test(value);
}
/* Adapted from @kurkle/color src/hex.ts (MIT), 83b07109628a774bed2728084db9f1340a9c23e7.
 * https://github.com/kurkle/color/blob/83b07109628a774bed2728084db9f1340a9c23e7/src/hex.ts
 * Changes: only validated six-digit RGB, keep original clamping, rounding,
 * uppercase, malformed-input behavior and array formatting. No dependency.
 *
 * The MIT License (MIT)
 *
 * Copyright (c) 2018-2024 Jukka Kurkela
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
 */
var hexNibbles = {
    0: 0, 1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8, 9: 9,
    A: 10, a: 10, B: 11, b: 11, C: 12, c: 12,
    D: 13, d: 13, E: 14, e: 14, F: 15, f: 15
};
var hexDigits = "0123456789ABCDEF";
function rgb(value) {
    if (!validHex(value)) return [0, 0, 0];
    return [(hexNibbles[value[1]] << 4) | hexNibbles[value[2]],
        (hexNibbles[value[3]] << 4) | hexNibbles[value[4]],
        (hexNibbles[value[5]] << 4) | hexNibbles[value[6]]];
}
function hex(value) {
    return "#" + value.map(function (channel) {
        var byte = Math.round(Math.max(0, Math.min(255, channel)));
        return Number.isNaN(byte) ? "NAN" : hexDigits[(byte & 0xf0) >> 4] + hexDigits[byte & 0xf];
    }).join("");
}
function mix(from, to, amount) {
    var a = rgb(from), b = rgb(to);
    var t = Math.max(0, Math.min(1, amount));
    return hex(a.map(function (channel, index) { return channel + (b[index] - channel) * t; }));
}
// Every colour channel is an 8-bit integer. Share the fixed sRGB transfer
// table rather than repeating exponentiation for every contrast comparison.
var linearChannels = (function () {
    var values = [];
    for (var channel = 0; channel < 256; ++channel) {
        var c = channel / 255;
        values.push(c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4));
    }
    return values;
})();
function luminance(colour) {
    var channels = rgb(colour);
    return 0.2126 * linearChannels[channels[0]] + 0.7152 * linearChannels[channels[1]] + 0.0722 * linearChannels[channels[2]];
}
function contrast(a, b) {
    var first = luminance(a), second = luminance(b);
    return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05);
}
// Search in exactly the same rounded 8-bit channel space as mix(). Only
// serialize the accepted shade. Invariant surfaces are converted once.
function roundedMixRGB(a, b, t) {
    return [
        Math.round(a[0] + (b[0] - a[0]) * t),
        Math.round(a[1] + (b[1] - a[1]) * t),
        Math.round(a[2] + (b[2] - a[2]) * t)
    ];
}
function rgbLuminance(channels) {
    return 0.2126 * linearChannels[channels[0]] + 0.7152 * linearChannels[channels[1]] + 0.0722 * linearChannels[channels[2]];
}
function luminancePasses(first, second, minimum) {
    return (Math.max(first, second) + 0.05) / (Math.min(first, second) + 0.05) >= minimum;
}
/* Lower-bound loop adapted from Lodash baseSortedIndexBy (MIT).
 * https://github.com/lodash/lodash/blob/2b5e6f7399a7b48005140b5d5c6bc6c0e62919a8/lodash.js
 * Changes: implicit integer steps, exact contrast predicate, no generic array
 * ordering, monotone fixed backgrounds only, preserve dynamic shade search.
 *
 * Copyright OpenJS Foundation and other contributors <https://openjsf.org/>
 *
 * Based on Underscore.js, copyright Jeremy Ashkenas,
 * DocumentCloud and Investigative Reporters & Editors <http://underscorejs.org/>
 *
 * This software consists of voluntary contributions made by many
 * individuals. For exact contribution history, see the revision history
 * available at https://github.com/lodash/lodash
 *
 * The following license applies to all parts of this software except as
 * documented below:
 *
 * ====
 *
 * Permission is hereby granted, free of charge, to any person obtaining
 * a copy of this software and associated documentation files (the
 * "Software"), to deal in the Software without restriction, including
 * without limitation the rights to use, copy, modify, merge, publish,
 * distribute, sublicense, and/or sell copies of the Software, and to
 * permit persons to whom the Software is furnished to do so, subject to
 * the following conditions:
 *
 * The above copyright notice and this permission notice shall be
 * included in all copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
 * EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
 * MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
 * NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
 * LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
 * OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
 * WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
 *
 * ====
 *
 * Copyright and related rights for sample code are waived via CC0. Sample
 * code is defined as all source code displayed within the prose of the
 * documentation.
 *
 * CC0: http://creativecommons.org/publicdomain/zero/1.0/
 *
 * ====
 *
 * Files located in the node_modules and vendor directories are externally
 * maintained libraries used by this software which have their own
 * licenses; we recommend you read them, as their terms may differ from the
 * terms above.
 */
// A failed fixed contrast predicate lies inside its forbidden luminance
// interval. Along a monotone rounded RGB path to black or white it cannot
// pass and then fail again after this point. Find the first passing step,
// using the original ratio comparison (not rearranged floating-point bounds).
function nextFixedStep(source, pole, step, steps, ground, minimum) {
    if (!luminancePasses(rgbLuminance(pole), ground, minimum)) return steps + 1;
    var low = step + 1, high = steps;
    while (low < high) {
        var mid = Math.floor((low + high) / 2);
        var light = rgbLuminance(roundedMixRGB(source, pole, mid / steps));
        if (!luminancePasses(light, ground, minimum)) low = mid + 1;
        else high = mid;
    }
    return low;
}
function blockedGround(grounds, light, minimum) {
    // Like Array.every, skip holes in sparse arrays.
    for (var i = 0; i < grounds.length; ++i)
        if (i in grounds && !luminancePasses(light, grounds[i], minimum)) return i;
    return -1;
}
function readable(colour, backgrounds, dark, minimum) {
    var target = dark ? "#FFFFFF" : "#000000";
    var source = rgb(colour), pole = rgb(target), limit = minimum || 4.5;
    var grounds = backgrounds.map(luminance);
    for (var step = 0; step <= 100; ++step) {
        var candidate = roundedMixRGB(source, pole, step / 100);
        var light = rgbLuminance(candidate);
        var blocked = blockedGround(grounds, light, limit);
        if (blocked < 0) return hex(candidate);
        if (typeof limit === "number" && step < 100)
            step = nextFixedStep(source, pole, step, 100, grounds[blocked], limit) - 1;
    }
    return target;
}
// The hover and selected backgrounds change with the candidate. Fixed
// surfaces do not. Only skip on fixed-surface failure; the dynamic tests
// retain the exact original order at every remaining candidate.
function readableBerry(palette, fixed, accent, dark, minimum, steps) {
    var source = rgb(accent), pole = rgb(dark ? "#FFFFFF" : "#000000");
    var paper = rgb(palette.paper), tint = rgb(palette.tint);
    var grounds = fixed.map(luminance);
    var jump = typeof minimum === "number" && Number.isInteger(steps) && steps > 0 && steps <= 1024;
    var candidate;
    for (var step = 0; step <= steps; ++step) {
        candidate = roundedMixRGB(source, pole, step / steps);
        var light = rgbLuminance(candidate);
        var blocked = blockedGround(grounds, light, minimum);
        if (blocked >= 0) {
            if (jump && step < steps) {
                var next = nextFixedStep(source, pole, step, steps, grounds[blocked], minimum);
                if (next > steps) return hex(pole);
                step = next - 1;
            }
            continue;
        }
        if (luminancePasses(light, rgbLuminance(roundedMixRGB(paper, candidate, 0.08)), minimum)
                && luminancePasses(light, rgbLuminance(roundedMixRGB(tint, candidate, 0.15)), minimum)) break;
    }
    return hex(candidate);
}
// Use the same solid material body in the live shell and every preview. Blur
// adds alpha outside this helper, keeping the fallback useful without a compositor.
function surfaceTone(palette, material) {
    if (material === "glass" || material === "translucent" || material === "wallpaper")
        return mix(palette.paper, palette.wallpaper, 0.32);
    if (material === "jelly") return mix(palette.paper, palette.tint, 0.28);
    if (material === "pudding") return mix(palette.paper, palette.tint, 0.10);
    if (material === "honey") return mix(palette.paper, palette.tint, 0.20);
    if (material === "sorbet") return mix(palette.paper, palette.tint, 0.18);
    if (material === "knit") return mix(palette.paper, palette.tint, 0.06);
    if (material === "sticker") return mix(palette.paper, palette.tint, 0.04);
    if (material === "pearl") return mix(palette.paper, palette.tint, 0.08);
    return palette.paper;
}
// Text can appear on cards, highlighted controls, and the wallpaper-tinted
// panel. For translucent panels, check both worst-case desktop extremes.
function surfaceOpacity(options) {
    return options && Number.isFinite(options.opacityPercent)
        ? Math.max(82, Math.min(96, options.opacityPercent)) / 100 : 0.9;
}
// Native blur can show through more clearly than the legacy material opacity.
// Bound the fill to a legible 82..84%; higher user opacity still makes the
// acrylic firmer. Palette resolution checks this actual alpha as well.
function backdropOpacity(options, material) {
    if (!isTranslucent(material) || options && (options.reduceTransparency || options.highContrast)) return 1;
    return Math.max(0.82, Math.min(0.84, surfaceOpacity(options) - (material === "glass" ? 0.08 : 0.06)));
}
// One opacity contract for actual surfaces and explicit backdrop specimens.
function surfaceAlpha(material, options, backdropAvailable) {
    return backdropAvailable === true && isTranslucent(material) && !(options && options.reduceTransparency)
        ? surfaceOpacity(options) : 1;
}
function staticTextBackgrounds(palette, options) {
    var panel = mix(palette.paper, palette.wallpaper, 0.32);
    var backgrounds = [palette.paper, palette.card, palette.tint, panel];
    [undefined].concat(surfaceRoles).forEach(function (role) {
        var material = effectiveMaterial(options, role), body = surfaceTone(palette, material);
        var opacity = surfaceAlpha(material, options, true);
        backgrounds.push(body);
        if (!(options && options.reduceTransparency) && isTranslucent(material)) {
            backgrounds.push(mix("#000000", body, opacity), mix("#FFFFFF", body, opacity));
            // Stored material opacity and native acrylic can differ. Resolve
            // ink against both, including an all-black or all-white desktop.
            const nativeOpacity = backdropOpacity(options, material);
            if (nativeOpacity < opacity)
                backgrounds.push(mix("#000000", body, nativeOpacity), mix("#FFFFFF", body, nativeOpacity));
        }
    });
    return backgrounds;
}
// Only the two highlighted backgrounds depend on berry during a shade search.
// Keep their original positions and de-duplication for callers of textBackgrounds.
function textBackgroundsWithStatic(palette, fixed) {
    var backgrounds = fixed.slice(0, 4).concat(
        [mix(palette.paper, palette.berry, 0.08), mix(palette.tint, palette.berry, 0.15)], fixed.slice(4));
    return backgrounds.filter(function (colour, index) { return backgrounds.indexOf(colour) === index; });
}
function textBackgrounds(palette, options) {
    return textBackgroundsWithStatic(palette, staticTextBackgrounds(palette, options));
}
// Accent and custom colours search for readable shades against every
// surface, which takes milliseconds. The live theme and each preview ask
// again on every related change, so recent answers are kept. Results are
// shared: treat them as read-only.
var paletteCache = [];
var paletteKeys = ["colorMode", "accentMode", "customColorsEnabled", "customAccent", "customTint", "pressColorMode", "customPressColor", "highContrast", "reduceTransparency", "material", "opacityPercent", "surfaceMaterials"];
// The resolved semantic palette depends on the set of effective materials,
// not their assignment to roles, dormant colour inputs or optical decoration.
// Keep the exact-key fast path for ordinary repeated rendering; on a new raw
// key, use the same semantic result instead of repeating shade searches.
function semanticPaletteKey(base, options, dark) {
    var mode = paletteMode(options);
    function activeColor(value) { return validHex(value) ? value.toUpperCase() : null; }
    var used = [undefined].concat(surfaceRoles).map(function(role) { return effectiveMaterial(options,role); });
    used = used.filter(function(id,index) { return used.indexOf(id) === index; }).sort();
    var alpha = !options.reduceTransparency && used.some(isTranslucent) ? surfaceOpacity(options) : null;
    return JSON.stringify([base, !!dark, mode,
        mode === "palette" ? null : activeColor(options.customAccent),
        mode === "custom" ? activeColor(options.customTint) : null,
        options.pressColorMode === "custom" ? activeColor(options.customPressColor) : null,
        !!options.highContrast, used, alpha]);
}
function resolvePalette(base, options, dark) {
    options = options || {};
    var rawKey = JSON.stringify([base, !!dark, paletteKeys.map(function (name) { return options[name]; })]);
    var index;
    for (index = 0; index < paletteCache.length; ++index) {
        if (paletteCache[index].rawKey === rawKey) return paletteCache[index].value;
    }
    var key = semanticPaletteKey(base,options,dark);
    for (index = 0; index < paletteCache.length; ++index) {
        if (paletteCache[index].key === key) {
            paletteCache[index].rawKey = rawKey;
            return paletteCache[index].value;
        }
    }
    var value = computePalette(base, options, dark);
    resolveInteractionColors(value, base, options, dark);
    paletteCache.unshift({key: key, rawKey: rawKey, value: value});
    if (paletteCache.length > 24) paletteCache.length = 24;
    return value;
}
function paletteMode(options) {
    return ["palette", "accent", "custom"].indexOf(options.colorMode) >= 0 ? options.colorMode
        : options.customColorsEnabled === true ? "custom" : options.accentMode === "custom" ? "accent" : "palette";
}
function resolveInteractionColors(result, base, options, dark) {
    var minimum = options.highContrast ? 7 : 4.5;
    // Built-in palette seeds can fail on highlighted/material backgrounds.
    // Resolve the actual ink here before calculating interaction colors.
    if (!options.highContrast && paletteMode(options) === "palette") {
        var glass = [undefined].concat(surfaceRoles).some(function (role) {
            return isTranslucent(effectiveMaterial(options,role));
        });
        var accentSeed = glass ? mix(result.berry,result.ink,0.57) : result.berry;
        var secondarySeed = glass ? mix(result.secondary,result.ink,0.65) : result.secondary;
        var solidGrounds = staticTextBackgrounds(result,options);
        result.berry = readableBerry(result,solidGrounds,accentSeed,dark,minimum,100);
        var textGrounds = textBackgroundsWithStatic(result,solidGrounds);
        result.ink = readable(result.ink,textGrounds,dark,minimum);
        result.secondary = readable(secondarySeed,textGrounds,dark,minimum);
    }
    if (options.highContrast) {
        var pole = dark ? "#000000" : "#FFFFFF";
        result.paper = mix(result.paper, pole, 0.40);
        result.wallpaper = mix(result.wallpaper, pole, 0.40);
        result.tint = mix(result.paper, result.tint, 0.65);
        // Hover and tint mixes depend on berry. Check them after each adjustment.
        var accent = result.berry;
        var fixed = staticTextBackgrounds(result, options);
        result.berry = readableBerry(result, fixed, accent, dark, minimum, 100);
        var grounds = textBackgroundsWithStatic(result, fixed);
        result.ink = readable(result.ink, grounds, dark, minimum);
        result.secondary = readable(result.secondary, grounds, dark, minimum);
    }
    var customAccentActive = paletteMode(options) !== "palette";
    var seed = options.pressColorMode === "custom" && validHex(options.customPressColor) ? options.customPressColor
        : customAccentActive && validHex(options.customAccent) ? options.customAccent : base.berry;
    result.pressed = readable(mix(result.tint, seed, 0.58), [result.ink, result.secondary, result.berry], !dark, minimum);
    result.pressRippleColor = readable(seed, [result.pressed], dark, minimum);
    // Pick between two readable shades of the same hue, including when the
    // chosen colour already matches the resting button or is pure black/white.
    var edge = readable(mix(seed, result.paper, 0.65), [result.paper], dark, minimum);
    var deep = mix(readable(seed, [result.paper], dark, minimum), dark ? "#FFFFFF" : "#000000", 0.48);
    result.pressedStrong = contrast(edge, result.berry) > contrast(deep, result.berry) ? edge : deep;
}
function computePalette(base, options, dark) {
    var result = Object.assign({}, base);
    if (!options) return result;
    var mode = paletteMode(options);
    if (mode === "palette") return result;
    if (mode === "accent") return resolveAccentPalette(base, options, dark);
    var accent = validHex(options.customAccent) ? options.customAccent.toUpperCase() : "#A34F70";
    var tint = validHex(options.customTint) ? options.customTint.toUpperCase() : "#F5CEDB";
    // Keep backgrounds inside the light/dark tonal family even for black,
    // white, or saturated custom colours. This keeps all combinations readable.
    result.paper = mix(dark ? "#18141D" : "#FFFFFF", tint, dark ? 0.07 : 0.06);
    result.card = mix(dark ? "#241D2B" : "#FFFFFF", tint, dark ? 0.09 : 0.14);
    result.tint = mix(dark ? "#302637" : "#FFFFFF", tint, dark ? 0.14 : 0.26);
    result.wallpaper = mix(dark ? "#211A28" : "#FFFFFF", tint, dark ? 0.10 : 0.34);
    // Pressed backgrounds include the accent, so evaluate them for each shade.
    var fixed = staticTextBackgrounds(result, options);
    result.berry = readableBerry(result, fixed, accent, dark, 4.5, 100);
    var backgrounds = textBackgroundsWithStatic(result, fixed);
    result.ink = readable(base.ink, backgrounds, dark);
    result.secondary = readable(base.secondary, backgrounds, dark);
    return result;
}

// Keep the legacy accent-only choice: paper, card and wallpaper remain the
// selected flavour. Its tint and readable accent use all live material surfaces.
function resolveAccentPalette(base, options, dark) {
    var result = Object.assign({}, base);
    var accent = validHex(options.customAccent) ? options.customAccent.toUpperCase() : "#934358";
    result.tint = mix(base.paper, accent, luminance(base.paper) < 0.35 ? 0.20 : 0.16);
    var fixed = staticTextBackgrounds(result, options);
    result.berry = readableBerry(result, fixed, accent, dark, 4.5, 255);
    var backgrounds = textBackgroundsWithStatic(result, fixed);
    result.ink = readable(base.ink, backgrounds, dark);
    result.secondary = readable(base.secondary, backgrounds, dark);
    return result;
}

function contrastReport(palette,options) {
    var grounds = textBackgrounds(palette,options);
    var target = options && options.highContrast ? 7 : 4.5;
    var rows = [
        {id:"ink",label:"본문",ratio:Math.min.apply(null,grounds.map(function(bg){return contrast(palette.ink,bg);}))},
        {id:"secondary",label:"보조 글자",ratio:Math.min.apply(null,grounds.map(function(bg){return contrast(palette.secondary,bg);}))},
        {id:"berry",label:"강조·선택",ratio:Math.min.apply(null,grounds.map(function(bg){return contrast(palette.berry,bg);}))},
        {id:"pressed",label:"눌린 상태",ratio:Math.min(contrast(palette.ink,palette.pressed),
            contrast(palette.secondary,palette.pressed),contrast(palette.berry,palette.pressed))},
        {id:"strong",label:"강한 버튼",ratio:Math.min(contrast(palette.paper,palette.berry),
            contrast(palette.paper,palette.pressedStrong))},
        {id:"ripple",label:"눌림 표시",ratio:contrast(palette.pressRippleColor,palette.pressed)}
    ];
    var minimum = Math.min.apply(null,rows.map(function(row){return row.ratio;}));
    return {target:target,minimum:minimum,pass:minimum >= target,rows:rows};
}
