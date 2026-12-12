"""Pure, offline contracts: shared design tokens and bounded calculator."""
from decimal import Decimal, DecimalException, Context, localcontext
from functools import lru_cache
import json
import math
import hashlib
import os
from datetime import datetime
from pathlib import Path
import re
import stat

ROOT = Path(__file__).resolve().parents[2]
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")
ROLES = ("window", "view", "card", "tint", "accent", "ink", "muted")
MAX_INPUT = 128
MAX_DEPTH = 24
# Normalize only supported width variants and spacing, never superscript,
# circled or styled digits: NFKC would silently turn 2² into 22.
INPUT_TRANSLATION = str.maketrans({
    **{chr(code + 0xFEE0): chr(code) for code in range(0x21, 0x7F)},
    "×": "*", "÷": "/", "−": "-",
    "\u00a0": " ", "\u2000": " ", "\u2001": " ", "\u2002": " ",
    "\u2003": " ", "\u2004": " ", "\u2005": " ", "\u2006": " ",
    "\u2007": " ", "\u2008": " ", "\u2009": " ", "\u200a": " ",
    "\u202f": " ", "\u205f": " ", "\u3000": " ",
})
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


def _contrast_checker():
    # One bounded cache per resolution, never retain a user's palette globally.
    cached = lru_cache(maxsize=256)(luminance)

    def measure(color):
        # Keep luminance's validation for non-string (including unhashable) input.
        return cached(color) if type(color) is str else luminance(color)

    def compare(a, b):
        x, y = sorted((measure(a), measure(b)))
        return (y + 0.05) / (x + 0.05)

    return compare


def accessible_palette(colors, dark, minimum=4.5):
    """Repair actual opaque native surfaces, including high-contrast fallback.

    Keep the resolved colors when they satisfy the contract. Only move a tone
    toward its semantic light/dark pole as far as needed for readable paint.
    Never discard the user's accessibility choice with a failed custom palette.
    """
    compare = _contrast_checker()
    result = dict(colors)
    backgrounds = ("window", "view", "card", "controlSurface", "tint")
    white, black = "#FFFFFF", "#000000"
    paper, ink = (black, white) if dark else (white, black)

    def best_text(background):
        return max((white, black), key=lambda c: compare(c, background))

    def toward(color, pole, acceptable, *, monotone=False):
        if acceptable(color):
            return color
        start = [int(color[i:i+2], 16) for i in (1, 3, 5)]
        end = 255 if pole == white else 0
        def at(step):
            return "#" + "".join(f"{round(v + (end-v)*step/100):02X}" for v in start)

        if monotone:
            # Only background repair uses this: moving toward the pole opposite
            # the fixed black/white ink makes WCAG contrast nondecreasing.
            # Keep the original integer steps and rounding, including plateaus.
            lo, hi = 1, 100
            while lo < hi:
                mid = (lo + hi) // 2
                if acceptable(at(mid)):
                    hi = mid
                else:
                    lo = mid + 1
            candidate = at(lo)
            if acceptable(candidate):
                return candidate
        else:
            for step in range(1, 101):
                candidate = at(step)
                if acceptable(candidate):
                    return candidate
        raise ValueError("No accessible tone")

    for role in backgrounds:
        # Reserve a common legible polarity, including on mixed custom tones.
        result[role] = toward(result[role], paper, lambda c: compare(c, ink) >= minimum, monotone=True)

    def readable(color):
        return toward(color, ink, lambda c: all(
            compare(c, result[role]) >= minimum for role in backgrounds))

    for role in ("ink", "muted", "accent"):
        result[role] = readable(result[role])
    result["onAccent"] = best_text(result["accent"])

    for color, foreground, preferred in (("pressed", "onPressed", "ink"),
                                          ("pressedStrong", "onPressedStrong", "onAccent")):
        # A custom pressed tone may sit between black and white at 7:1.
        # Move only that tone, not the user's whole palette.
        result[color] = toward(result[color], paper if color == "pressed" else ink,
                               lambda c: compare(best_text(c), c) >= minimum)
        result[foreground] = (result[preferred] if compare(result[preferred], result[color]) >= minimum
                              else best_text(result[color]))
    return result


def _read_shader_file(path, limit, *, digest=False):
    """Pin a regular file, bound its read and verify its identity at EOF."""
    pinned = os.open(path, os.O_PATH | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= limit:
            raise ValueError("invalid shader file")
        identity = _settings_stamp(info)
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        # Keep ownership even if creating the buffered stream fails.
        try:
            with os.fdopen(fd, "rb", closefd=False) as handle:
                if _settings_stamp(os.fstat(handle.fileno())) != identity:
                    raise ValueError("shader changed before read")
                if digest:
                    hasher = hashlib.sha256()
                    remaining = info.st_size
                    while remaining:
                        chunk = handle.read(min(remaining, 65536))
                        if not chunk:
                            raise ValueError("truncated shader")
                        hasher.update(chunk)
                        remaining -= len(chunk)
                    value = hasher.hexdigest()
                else:
                    value = handle.read(info.st_size)
                    if len(value) != info.st_size:
                        raise ValueError("truncated shader stamp")
                if (handle.read(1) or _settings_stamp(os.fstat(handle.fileno())) != identity
                        or _settings_stamp(path.stat()) != identity):
                    raise ValueError("shader changed during read")
        finally:
            os.close(fd)
        return value, identity
    finally:
        os.close(pinned)


def shader_pack_ready(directory=None):
    """Verify the existing compiled edge shader and its source before loading."""
    directory = ROOT / "companion-shell" / "shaders" if directory is None else Path(directory)
    try:
        source = directory / "surface-glass.frag"
        binary = directory / "surface-glass.frag.qsb"
        stamp = directory / "surface-glass.frag.qsb.stamp"
        recorded, stamp_id = _read_shader_file(stamp, 256)
        source_hash, source_id = _read_shader_file(source, 256 * 1024, digest=True)
        binary_hash, binary_id = _read_shader_file(binary, 16 * 1024 * 1024, digest=True)
        if recorded.decode("ascii").splitlines() != [source_hash + "  -", binary_hash + "  -"]:
            return False
        # A file can change while a different member of the pack is read.
        return all(_settings_stamp(path.stat()) == identity for path, identity in
                   ((stamp, stamp_id), (source, source_id), (binary, binary_id)))
    except (OSError, ValueError, UnicodeError):
        return False


def _optional_power_property(entry, name):
    try:
        return (entry / name).read_text().strip()
    except FileNotFoundError:
        # Older drivers need not expose these optional properties.
        return None


def on_battery(power_root=Path("/sys/class/power_supply")):
    """Only system batteries affect graphics; unknown state stays conservative."""
    try:
        for entry in power_root.iterdir():
            try:
                if (entry / "type").read_text().strip() != "Battery":
                    continue
                scope = _optional_power_property(entry, "scope")
                if scope == "Device":
                    continue  # Mouse, keyboard or another peripheral.
                if scope not in (None, "Unknown", "System"):
                    return True
                present = _optional_power_property(entry, "present")
                if present == "0":
                    continue  # Empty removable-battery slot.
                if present not in (None, "1"):
                    return True
                if (entry / "status").read_text().strip() not in ("Charging", "Full"):
                    return True
            except (OSError, UnicodeError):
                return True
    except (OSError, UnicodeError):
        return True
    return False


def effective_graphics_quality(quality, simplify_on_battery, battery):
    """Match Config.qml: the flag means simplify, not allow effects on battery."""
    if quality not in ("simple", "balanced", "detail"):
        quality = "balanced"
    return "simple" if simplify_on_battery is True and battery else quality


def material_opacity(surface, inks, limit=0.30):
    """Conservative bound against arbitrary opaque RGB decoration overlays."""
    if (type(surface) is str and HEX.fullmatch(surface)
            and type(inks) in (tuple, list) and len(inks) <= 8
            and all(type(ink) is str and HEX.fullmatch(ink) for ink in inks)
            and type(limit) in (int, float) and 0 <= limit <= 1):
        channels = tuple(int(surface[i:i+2], 16) for i in (1, 3, 5))
        ink_values = tuple(luminance(ink) for ink in inks)
        table = _LINEAR_CHANNELS
        for step in range(round(limit * 100), -1, -1):
            alpha = step / 100
            grounds = []
            for pole in (0, 255):
                r, g, b = (round(c * (1-alpha) + pole * alpha) for c in channels)
                # Keep luminance's exact sum order (including Python 3.12+ sum).
                grounds.append(sum((table[r] * 0.2126, table[g] * 0.7152, table[b] * 0.0722)))
            if all((max(ink, ground) + 0.05) / (min(ink, ground) + 0.05) >= 4.5
                   for ink in ink_values for ground in grounds):
                return alpha
        return 0.0
    # Preserve the historical validation and iteration semantics for other inputs.
    compare = _contrast_checker()
    channels = [int(surface[i:i+2], 16) for i in (1, 3, 5)]
    for step in range(round(limit * 100), -1, -1):
        alpha = step / 100
        grounds = ["#" + "".join(f"{round(c * (1-alpha) + pole * alpha):02x}" for c in channels)
                   for pole in (0, 255)]
        if all(compare(ink, ground) >= 4.5 for ink in inks for ground in grounds):
            return alpha
    return 0.0


def shell_settings_path():
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    return (xdg if xdg.is_absolute() else Path.home() / ".config") / "marshmallow-touch.json"


SHELL_SETTINGS_LIMIT = 1024 * 1024


def _settings_stamp(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size,
            info.st_mtime_ns, info.st_ctime_ns)


def _read_shell_settings(path):
    # Preserve regular-file symlinks, but pin the resolved object before
    # opening it for I/O. A FIFO must never block the GUI thread at open().
    pinned = os.open(path, os.O_PATH | os.O_CLOEXEC)
    try:
        info = os.fstat(pinned)
        if not stat.S_ISREG(info.st_mode) or info.st_size > SHELL_SETTINGS_LIMIT:
            raise ValueError("invalid settings file")
        stamp = _settings_stamp(info)
        fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
        # Keep ownership even if creating the buffered stream fails.
        try:
            with os.fdopen(fd, "rb", closefd=False) as source:
                if _settings_stamp(os.fstat(source.fileno())) != stamp:
                    raise ValueError("settings changed before read")
                raw = source.read(info.st_size + 1)
                if (len(raw) != info.st_size
                        or _settings_stamp(os.fstat(source.fileno())) != stamp
                        or _settings_stamp(path.stat()) != stamp):
                    raise ValueError("settings changed during read")
        finally:
            os.close(fd)
        return raw
    finally:
        os.close(pinned)


def _unique_settings_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate settings key")
        result[key] = value
    return result


def _finite_settings_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite settings number")
    return number


def normalize_surface_radii(value):
    """A fixed-role base radius override, using the shell's 8..40 range."""
    source = value if type(value) is dict else {}
    result = {}
    for role in ("panel", "dock", "widget", "control"):
        n = source.get(role)
        result[role] = math.floor(max(8, min(40, n)) + 0.5) if (
            type(n) in (int, float) and n >= 0 and (type(n) is int or math.isfinite(n))) else -1
    return result


def normalize_surface_optics(value):
    """Mirror the bounded, fixed-role shell optical schema."""
    source = value if type(value) is dict else {}
    result = {}
    for role in ("panel", "dock", "widget", "control"):
        local = source.get(role)
        local = local if type(local) is dict else {}
        result[role] = {}
        for key in ("glossStrength", "textureStrength"):
            n = local.get(key)
            result[role][key] = math.floor(min(100, n) + 0.5) if (
                type(n) in (int, float) and n >= 0 and (type(n) is int or math.isfinite(n))) else -1
    return result


def shell_preferences(path=None, *, hour=None, system_dark=False, strict=False):
    """Strict reads distinguish failed reads from valid default settings."""
    path = shell_settings_path() if path is None else Path(path)
    invalid = None if strict else {}
    try:
        raw = _read_shell_settings(path)
        def invalid_constant(value):
            raise ValueError(value)
        data = json.loads(raw, parse_constant=invalid_constant,
                          parse_float=_finite_settings_float, object_pairs_hook=_unique_settings_object)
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
    if "surfaceOptics" in data:
        appearance["surfaceOptics"] = normalize_surface_optics(data["surfaceOptics"])
    if "surfaceRadii" in data:
        appearance["surfaceRadii"] = normalize_surface_radii(data["surfaceRadii"])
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
    source = expression.translate(INPUT_TRANSLATION).strip()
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
        # Context() otherwise inherits mutable decimal.DefaultContext fields,
        # including rounding, exponent case, clamp and enabled traps.
        from decimal import (ROUND_HALF_EVEN, InvalidOperation, DivisionByZero,
                             Overflow, Underflow, Subnormal)
        context = Context(prec=34, Emin=-120, Emax=120, rounding=ROUND_HALF_EVEN,
                          capitals=1, clamp=0, flags=[],
                          traps=[InvalidOperation, DivisionByZero, Overflow, Underflow, Subnormal])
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
