"""Pure, offline contracts: shared design tokens and bounded calculator."""
from decimal import Decimal, DecimalException, Context, localcontext
import json
import os
import math
from datetime import datetime
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[2]
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
ROLES = ("window", "view", "card", "tint", "accent", "ink", "muted")
MAX_INPUT = 128
MAX_DEPTH = 24
TOKEN = re.compile(r"\s*(?:(\d+(?:\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?|([+*/()\-]))", re.ASCII)


def _read(name):
    return json.loads((ROOT / "source" / name).read_text(encoding="utf-8"))


def luminance(color):
    if not isinstance(color, str) or not HEX.fullmatch(color):
        raise ValueError("Invalid color")
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
    return sum(x * w for x, w in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(a, b):
    x, y = sorted((luminance(a), luminance(b)))
    return (y + 0.05) / (x + 0.05)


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
    mode = data.get("appearanceMode")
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
        if type(scale) in (int, float) and math.isfinite(scale) and scale > 0:
            motion["speed"] = max(0.5, min(2, 1 / scale))
    result["motion_settings"] = motion
    appearance = {}
    material_ids = ("milk", "wallpaper", "translucent", "pudding", "glass", "jelly",
                    "marshmallow", "porcelain", "paper", "honey", "sorbet", "knit", "sticker", "pearl")
    for key, choices in {
        "colorMode": ("palette", "accent", "custom"), "accentMode": ("palette", "custom"),
        "pressColorMode": ("palette", "custom"), "material": material_ids
    }.items():
        if data.get(key) in choices:
            appearance[key] = data[key]
    for key in ("customAccent", "customTint", "customPressColor"):
        if isinstance(data.get(key), str) and HEX.fullmatch(data[key]):
            appearance[key] = data[key]
    for key in ("customColorsEnabled", "highContrast", "reduceTransparency"):
        if type(data.get(key)) is bool:
            appearance[key] = data[key]
    if type(data.get("opacityPercent")) in (int, float) and math.isfinite(data["opacityPercent"]):
        appearance["opacityPercent"] = max(82, min(96, data["opacityPercent"]))
    if type(data.get("surfaceMaterials")) is dict:
        appearance["surfaceMaterials"] = {k: v for k, v in data["surfaceMaterials"].items()
            if k in ("panel", "dock", "widget", "control") and v in ("inherit",) + material_ids}
    if type(data.get("textScale")) in (int, float) and math.isfinite(data["textScale"]):
        appearance["textScale"] = max(0.9, min(1.3, data["textScale"]))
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
    source = unicodedata.normalize("NFKC", expression).translate(str.maketrans("×÷−", "*/-")).strip()
    if not source or len(source) > MAX_INPUT:
        return error("계산할 식을 입력하세요.")
    tokens = []
    pos = 0
    while pos < len(source):
        match = TOKEN.match(source, pos)
        if match is None:
            return error("숫자, 사칙연산과 괄호만 사용할 수 있습니다.")
        number, exponent, operator = match.groups()
        tokens.append(number + (exponent or "") if number is not None else operator)
        pos = match.end()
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
            return value
        if token is None or token in ("*", "/", ")"):
            raise ValueError("number")
        return checked(+Decimal(token))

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
        from decimal import Underflow, Subnormal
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
