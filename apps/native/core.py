"""Pure, offline contracts: shared design tokens and bounded calculator."""
from functools import lru_cache
import json
import os
from datetime import datetime
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
ROLES = ("window", "view", "card", "tint", "accent", "ink", "muted")
MAX_INPUT = 128
MAX_DEPTH = 24
# Validate complete thousands groups before removing commas.
TOKEN = re.compile(r"\s*(?:((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]{1,3})?|([+*/()%\-]))", re.ASCII)


def _read(name):
    return json.loads((ROOT / "source" / name).read_text(encoding="utf-8"))


def _linear_channel(x):
    return x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4


# Every accepted color is #RRGGBB. Precompute the 256 possible channel
# conversions, retaining the same arithmetic and summation order.
_LINEAR_CHANNELS = tuple(_linear_channel(value / 255) for value in range(256))


def luminance(color):
    if not isinstance(color, str) or not HEX.fullmatch(color):
        raise ValueError("Invalid color")
    return sum((_LINEAR_CHANNELS[int(color[1:3], 16)] * 0.2126,
                _LINEAR_CHANNELS[int(color[3:5], 16)] * 0.7152,
                _LINEAR_CHANNELS[int(color[5:7], 16)] * 0.0722))


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)))
    return (y + 0.05) / (x + 0.05)


def accessible_palette(colors, dark, minimum=4.5):
    """Repair actual opaque native surfaces, including high-contrast fallback.

    Keep the resolved colors when they satisfy the contract. Only move a tone
    toward its semantic light/dark pole as far as needed for readable paint.
    Never discard the user's accessibility choice with a failed custom palette.
    """
    # A repair compares the same foreground/background many times. Keep a
    # bounded cache local to this snapshot, never across user palettes.
    @lru_cache(maxsize=512)
    def cached_luminance(color):
        return luminance(color)

    def ratio(a, b):
        if not isinstance(a, str) or not isinstance(b, str):
            return contrast(a, b)
        x, y = sorted((cached_luminance(a), cached_luminance(b)))
        return (y + 0.05) / (x + 0.05)

    result = dict(colors)
    backgrounds = ("window", "view", "card", "controlSurface", "tint")
    white, black = "#FFFFFF", "#000000"
    paper, ink = (black, white) if dark else (white, black)

    def best_text(background):
        return max((white, black), key=lambda c: ratio(c, background))

    def toward(color, pole, acceptable):
        if acceptable(color):
            return color
        start = [int(color[i:i+2], 16) for i in (1, 3, 5)]
        end = 255 if pole == white else 0
        def candidate(step):
            return "#" + "".join(f"{round(v + (end-v)*step/100):02X}" for v in start)

        if minimum in (4.5, 7):
            # Each channel moves monotonically toward the selected pole.
            # After the original color fails, these WCAG predicates can
            # only transition from failing to passing in that direction.
            # The repaired backgrounds share one polarity, so a readable
            # foreground cannot fit between two of them at either ratio.
            lo, hi = 1, 1
            while not acceptable(candidate(hi)):
                if hi == 100:
                    raise ValueError("No accessible tone")
                lo, hi = hi + 1, min(100, hi * 2)
            while lo < hi:
                mid = (lo + hi) // 2
                if acceptable(candidate(mid)):
                    hi = mid
                else:
                    lo = mid + 1
            tone = candidate(lo)
            if acceptable(tone):
                return tone
            raise ValueError("No accessible tone")
        # Retain the general linear search for other caller thresholds.
        for step in range(1, 101):
            tone = candidate(step)
            if acceptable(tone):
                return tone
        raise ValueError("No accessible tone")

    for role in backgrounds:
        # Reserve a common legible polarity, including on mixed custom tones.
        result[role] = toward(result[role], paper, lambda c: ratio(c, ink) >= minimum)

    def readable(color):
        return toward(color, ink, lambda c: all(
            ratio(c, result[role]) >= minimum for role in backgrounds))

    for role in ("ink", "muted", "accent"):
        result[role] = readable(result[role])
    result["onAccent"] = best_text(result["accent"])

    for color, foreground, preferred in (("pressed", "onPressed", "ink"),
                                          ("pressedStrong", "onPressedStrong", "onAccent")):
        # A custom pressed tone may sit between black and white at 7:1.
        # Move only that tone, not the user's whole palette.
        result[color] = toward(result[color], paper if color == "pressed" else ink,
                               lambda c: ratio(best_text(c), c) >= minimum)
        result[foreground] = (result[preferred] if ratio(result[preferred], result[color]) >= minimum
                              else best_text(result[color]))
    return result


def shader_pack_ready(directory=None):
    """Verify the existing compiled edge shader and its source before loading."""
    import hashlib

    directory = ROOT / "companion-shell" / "shaders" if directory is None else Path(directory)
    try:
        source = directory / "surface-glass.frag"
        binary = directory / "surface-glass.frag.qsb"
        stamp = directory / "surface-glass.frag.qsb.stamp"
        def digest(path, limit):
            with path.open("rb") as handle:
                data = handle.read(limit + 1)
            if not data or len(data) > limit:
                raise ValueError("invalid shader size")
            return hashlib.sha256(data).hexdigest()
        with stamp.open("r", encoding="ascii") as handle:
            recorded = handle.read(256).splitlines()
        return recorded == [digest(source, 256 * 1024) + "  -", digest(binary, 16 * 1024 * 1024) + "  -"]
    except (OSError, ValueError, UnicodeError):
        return False


def on_battery(power_root=Path("/sys/class/power_supply")):
    """Unknown status of an existing battery is treated conservatively."""
    try:
        for entry in power_root.iterdir():
            try:
                if (entry / "type").read_text().strip() != "Battery":
                    continue
                if (entry / "status").read_text().strip() not in ("Charging", "Full"):
                    return True
            except OSError:
                return True
    except OSError:
        return True
    return False


def effective_graphics_quality(quality, simplify_on_battery, battery):
    """Match Config.qml: the flag means simplify, not allow effects on battery."""
    if quality not in ("simple", "balanced", "detail"):
        quality = "balanced"
    return "simple" if simplify_on_battery is True and battery else quality


def material_opacity(surface, inks, limit=0.30):
    """Conservative bound against arbitrary opaque RGB decoration overlays."""
    channels = [int(surface[i:i+2], 16) for i in (1, 3, 5)]
    # Preserve the original fallback for values outside the usual RGB /
    # opacity domain. The native host always supplies a valid RGB surface
    # and a limit between zero and one.
    if not all(0 <= c <= 255 for c in channels) or not 0 <= limit <= 1:
        for step in range(round(limit * 100), -1, -1):
            alpha = step / 100
            grounds = ["#" + "".join(f"{round(c * (1-alpha) + pole * alpha):02x}" for c in channels)
                       for pole in (0, 255)]
            if all(contrast(ink, ground) >= 4.5 for ink in inks for ground in grounds):
                return alpha
        return 0.0

    @lru_cache(maxsize=32)
    def ink_luminance(ink):
        return luminance(ink)

    for step in range(round(limit * 100), -1, -1):
        alpha = step / 100
        grounds = []
        for pole in (0, 255):
            r, g, b = (round(c * (1-alpha) + pole * alpha) for c in channels)
            # Same channel rounding and sum order as luminance("#rrggbb"),
            # without creating, validating and parsing a temporary string.
            grounds.append(sum((_LINEAR_CHANNELS[r] * 0.2126,
                                _LINEAR_CHANNELS[g] * 0.7152,
                                _LINEAR_CHANNELS[b] * 0.0722)))

        def readable(ink):
            value = ink_luminance(ink) if isinstance(ink, str) else luminance(ink)
            return all((max(value, ground) + 0.05) / (min(value, ground) + 0.05) >= 4.5
                       for ground in grounds)
        if all(readable(ink) for ink in inks):
            return alpha
    return 0.0


def material_opacities(surfaces, inks):
    """Reuse the same contrast bound for identical semantic surface colors."""
    by_color = {}
    for surface in surfaces:
        if surface not in by_color:
            by_color[surface] = material_opacity(surface, inks)
    return tuple(by_color[surface] for surface in surfaces)


def shell_settings_path():
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    return (xdg if xdg.is_absolute() else Path.home() / ".config") / "marshmallow-touch.json"


def shell_preferences(path=None, *, hour=None, system_dark=False, strict=False):
    """Strict reads distinguish failed reads from valid default settings."""
    path = shell_settings_path() if path is None else Path(path)
    invalid = None if strict else {}
    try:
        with Path(path).open("rb") as source:
            raw = source.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            return invalid
        def invalid_constant(value):
            raise ValueError(value)
        data = json.loads(raw, parse_constant=invalid_constant)
        if type(data) is not dict:
            return invalid
        version = data.get("schemaVersion", 0)
        if type(version) is not int or not 0 <= version <= 5:
            return invalid
    except (OSError, ValueError, RecursionError):
        return invalid
    result = {}
    if data.get("flavour") in FLAVOURS:
        result["flavour"] = data["flavour"]
    mode = data.get("appearanceMode", "system")
    if mode in ("system", "light", "dark", "evening"):
        current = datetime.now().hour if hour is None else hour
        start, end = data.get("nightStartHour", 19), data.get("nightEndHour", 7)
        start = start if type(start) is int and 0 <= start <= 23 else 19
        end = end if type(end) is int and 0 <= end <= 23 else 7
        evening = start <= current < end if start <= end else current >= start or current < end
        result["dark"] = mode == "dark" or (mode == "evening" and evening) or (mode == "system" and system_dark)
    radius = data.get("surfaceRoundness", data.get("surfaceRadius"))
    if type(radius) is int and 8 <= radius <= 40:
        result["radius"] = radius
    if type(data.get("reducedMotion")) is bool:
        result["reduced_motion"] = data["reducedMotion"]
    motion = {key: data[key] for key in ("motionBase", "motionDessert", "motionStrength",
              "motionDistance", "speed", "animationScale", "animationsEnabled", "fades",
              "motionOverrides") if key in data}
    overrides = motion.get("motionOverrides")
    if type(overrides) is dict:
        motion["motionOverrides"] = {key: value for key, value in overrides.items()
                                     if type(value) in (str, bool, int, float)}
    else:
        motion.pop("motionOverrides", None)
    if type(motion.get("animationsEnabled")) is not bool:
        motion["animationsEnabled"] = motion.get("animationScale") != 0
    if type(motion.get("speed")) not in (int, float):
        scale = motion.get("animationScale")
        if type(scale) in (int, float) and 0 < scale <= 1e6:
            motion["speed"] = max(0.5, min(2, 1 / scale))
    result["motion_settings"] = motion
    appearance = {}
    font_choice = data.get("fontChoice")
    if font_choice not in ("rounded", "suit", "system"):
        legacy = data.get("useSystemFont")
        font_choice = ("system" if legacy else "suit") if type(legacy) is bool else "rounded"
    appearance["fontChoice"] = font_choice
    material_ids = ("milk", "wallpaper", "translucent", "pudding", "glass", "jelly",
                    "marshmallow", "porcelain", "paper", "honey", "sorbet", "knit", "sticker", "pearl")
    for key, choices in {
        "colorMode": ("palette", "accent", "custom"), "accentMode": ("palette", "custom"),
        "pressColorMode": ("auto", "custom"), "material": material_ids,
        "pressResponse": ("classic", "squish", "lift", "tilt"),
        "graphicsQuality": ("simple", "balanced", "detail"),
        "decoration": ("none", "sparkles", "pearls", "sprinkles", "hearts", "bows", "flowers", "moons", "cherries", "paws")
    }.items():
        if data.get(key) in choices:
            appearance[key] = data[key]
    for key in ("customAccent", "customTint", "customPressColor"):
        if isinstance(data.get(key), str) and HEX.fullmatch(data[key]):
            appearance[key] = data[key]
    for key in ("customColorsEnabled", "highContrast", "reduceTransparency", "graphicsOnBattery"):
        if type(data.get(key)) is bool:
            appearance[key] = data[key]
    if type(data.get("opacityPercent")) in (int, float) and -1e6 <= data["opacityPercent"] <= 1e6:
        appearance["opacityPercent"] = max(82, min(96, data["opacityPercent"]))
    if type(data.get("surfaceMaterials")) is dict:
        appearance["surfaceMaterials"] = {k: v for k, v in data["surfaceMaterials"].items()
            if k in ("panel", "dock", "widget", "control") and v in ("inherit",) + material_ids}
    if type(data.get("textScale")) in (int, float) and -1e6 <= data["textScale"] <= 1e6:
        appearance["textScale"] = max(0.9, min(1.3, data["textScale"]))
    for key in ("glossStrength", "textureStrength", "decorationStrength", "effectStrength"):
        value = data.get(key)
        if type(value) in (int, float) and -1e6 <= value <= 1e6:
            appearance[key] = round(max(0, min(100, value)))
    if type(data.get("effectLayers")) is list:
        layers = []
        for value in data["effectLayers"][:64]:
            if value in ("prism", "aurora", "sugar", "bubbles", "stitches", "foil") and value not in layers:
                layers.append(value)
        appearance["effectLayers"] = layers[:2]
    result["appearance_settings"] = appearance
    return result


def theme_snapshot(flavour="Strawberry", dark=False, radius=None, reduced_motion=False):
    if flavour not in FLAVOURS or type(dark) is not bool or type(reduced_motion) is not bool:
        raise ValueError("Invalid appearance options")
    design = _read("design.json")
    if radius is None:
        radius = design["geometry"]["radius"]
    if type(radius) is not int or not 8 <= radius <= 40:
        raise ValueError("Radius must be 8..40")
    raw = _read("dark-palettes.json" if dark else "palettes.json")[flavour]
    colors = {key: raw[key] for key in ROLES}
    for value in colors.values():
        luminance(value)
    on_accent = max(("#FFFFFF", "#000000"), key=lambda c: contrast(c, colors["accent"]))
    # Content/selected/disabled/focus states use semantic colors, not opacity on text.
    for background in ("window", "view", "card", "tint"):
        if contrast(colors["ink"], colors[background]) < 4.5:
            raise ValueError("Insufficient text contrast")
    return dict(colors, version=1, flavour=flavour, dark=dark, radius=radius,
                onAccent=on_accent, reducedMotion=reduced_motion,
                target=design["geometry"]["minimumTarget"],
                body=design["type"]["body"], caption=design["type"]["caption"],
                section=design["type"]["section"],
                pressMs=design["motion"]["pressMs"], releaseMs=design["motion"]["releaseMs"],
                spacing=design["geometry"]["spacing"])


def calculate(expression):
    """Return a tagged result. Never evaluate code, or expose an unbounded operation."""
    def error(message):
        return {"ok": False, "text": "", "error": message}

    if not isinstance(expression, str) or len(expression) > MAX_INPUT:
        return error("식은 128자까지 입력할 수 있습니다.")
    # Calculator-specific imports are not needed for other native apps.
    import unicodedata

    source = unicodedata.normalize("NFKC", expression).translate(str.maketrans("×÷−", "*/-")).strip()
    if not source or len(source) > MAX_INPUT:
        return error("계산할 식을 입력하세요.")
    tokens = []
    pos = 0
    while pos < len(source):
        match = TOKEN.match(source, pos)
        if match is None:
            return error("숫자, 천 단위 쉼표, 사칙연산, 괄호와 %를 확인하세요.")
        number, exponent, operator = match.groups()
        tokens.append(number.replace(",", "") + (exponent or "") if number is not None else operator)
        pos = match.end()
    from decimal import Decimal, DecimalException, Context, localcontext, Underflow, Subnormal

    at = 0

    def peek():
        return tokens[at] if at < len(tokens) else None

    def take():
        nonlocal at
        value = peek()
        at += 1
        return value

    def checked(value):
        if not value.is_finite() or (value and abs(value.adjusted()) > 120):
            raise ArithmeticError("range")
        return value

    def unary(depth):
        if depth > MAX_DEPTH:
            raise ValueError("depth")
        token = take()
        if token in ("+", "-"):
            value = unary(depth + 1)
            return checked(-value if token == "-" else value)
        if token == "(":
            value = total(depth + 1)
            if take() != ")":
                raise ValueError("paren")
        elif token is None or token in ("*", "/", ")", "%"):
            raise ValueError("number")
        else:
            value = checked(+Decimal(token))
        # Postfix percent is a literal ratio, not a context-dependent discount.
        # It binds to the number or parenthesized expression before arithmetic.
        if peek() == "%":
            take()
            value = checked(value / 100)
        return value

    def product(depth):
        value = unary(depth)
        while peek() in ("*", "/"):
            operation = take()
            right = unary(depth)
            if operation == "/" and not right:
                raise ZeroDivisionError()
            value = checked(value * right if operation == "*" else value / right)
        return value

    def total(depth):
        value = product(depth)
        while peek() in ("+", "-"):
            operation = take()
            right = product(depth)
            value = checked(value + right if operation == "+" else value - right)
        return value

    try:
        # Explicit bounds and traps; no caller's global decimal context.
        context = Context(prec=34, Emin=-120, Emax=120)
        context.traps[Underflow] = True
        context.traps[Subnormal] = True
        with localcontext(context):
            result = total(0)
            if at != len(tokens):
                raise ValueError("trailing")
            if not result:
                output = "0"
            else:
                result = result.normalize()
                output = format(result, "f") if -6 <= result.adjusted() <= 20 else str(result)
            return {"ok": True, "text": output, "error": ""}
    except ZeroDivisionError:
        return error("0으로 나눌 수 없습니다.")
    except (DecimalException, ArithmeticError):
        return error("계산 범위를 벗어났습니다.")
    except ValueError:
        return error("식과 괄호를 확인하세요.")
