"""Check the distributable and its installer using a disposable user profile."""
import configparser
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
import zlib

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
FLAVOURS = ("Strawberry", "Cream", "Lavender", "Mint")
SYSTEM_RESOURCES = ("kwin/tabbox/org.marshmallow.switcher",
                    "plasma/wallpapers/org.marshmallow.lockscreen")
DARK_SCHEMES = tuple(f"color-schemes/Marshmallow{name}Dark.colors" for name in FLAVOURS)
DARK_STYLES = tuple(key for name in FLAVOURS for key in (
    f"aurorae/themes/MarshmallowTouch{name}Dark",
    f"plasma/look-and-feel/org.marshmallow.{name.lower()}.dark"))


def luminance(color):
    rgb = [float(channel) / 255 for channel in color.split(",")]
    values = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in rgb]
    return sum(weight * value for weight, value in zip((0.2126, 0.7152, 0.0722), values))


def png_image(path):
    stream = io.BytesIO(path.read_bytes())
    if stream.read(8) != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Invalid PNG signature: {path}")
    size = None
    compressed = bytearray()
    chunks = []
    while True:
        header = stream.read(8)
        if len(header) != 8:
            raise ValueError(f"Truncated PNG: {path}")
        length, kind = struct.unpack(">I4s", header)
        data, checksum = stream.read(length), stream.read(4)
        if len(data) != length or checksum != struct.pack(">I", zlib.crc32(kind + data)):
            raise ValueError(f"Incomplete or corrupt {kind!r} chunk: {path}")
        if size is None:
            if kind != b"IHDR" or length != 13:
                raise ValueError(f"Missing PNG image header: {path}")
            size = struct.unpack(">II", data[:8])
        if kind == b"IDAT":
            compressed.extend(data)
        elif kind != b"IEND":
            chunks.append((kind, data))
        if kind == b"IEND":
            if length or not compressed or stream.read(1):
                raise ValueError(f"Invalid PNG image ending: {path}")
            decoder = zlib.decompressobj()
            pixels = decoder.decompress(compressed) + decoder.flush()
            if not decoder.eof or decoder.unused_data:
                raise ValueError(f"Invalid PNG image data: {path}")
            return size, chunks, hashlib.sha256(pixels).digest()


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="marshmallow-test-")
        self.addCleanup(temporary.cleanup)
        self.profile = Path(temporary.name)
        self.share = self.profile / "data"
        runtime, temp = self.profile / "runtime", self.profile / "tmp"
        runtime.mkdir(mode=0o700)
        temp.mkdir()
        self.env = {
            "PATH": os.defpath, "LC_ALL": "C.UTF-8", "HOME": str(self.profile),
            "XDG_DATA_HOME": str(self.share), "XDG_CONFIG_HOME": str(self.profile / "config"),
            "XDG_STATE_HOME": str(self.profile / "state"), "XDG_CACHE_HOME": str(self.profile / "cache"),
            "XDG_RUNTIME_DIR": str(runtime), "TMPDIR": str(temp), "PYTHONDONTWRITEBYTECODE": "1",
        }

    def python(self, *args, code=0):
        result = subprocess.run([sys.executable, *args], env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, code, result.stderr + result.stdout)
        return result

    def manage(self, *args, code=0):
        return self.python(str(ROOT / "manage.py"), *args, code=code)

    def test_packages_and_contrast(self):
        for name, suffix in itertools.product(FLAVOURS, ("", "Dark")):
            wallpaper_id = "org.marshmallow." + name.lower() + ".wallpaper"
            ident = "org.marshmallow." + name.lower() + (".dark" if suffix else "")
            folder = DATA / "plasma/look-and-feel" / ident
            meta = json.loads((folder / "metadata.json").read_text())
            self.assertEqual(ident, meta["KPlugin"]["Id"])
            self.assertEqual("Plasma/LookAndFeel", meta["KPackageStructure"])
            theme = configparser.ConfigParser()
            theme.read(folder / "contents/defaults", encoding="utf-8")
            self.assertEqual("Marshmallow" + name + suffix, theme["kdeglobals][General"]["ColorScheme"])
            self.assertEqual(wallpaper_id, theme["Wallpaper"]["Image"])
            self.assertEqual("MarshmallowPaper", theme["kdeglobals][Icons"]["Theme"])
            decoration = "MarshmallowTouch" + (name + suffix if suffix or name != "Strawberry" else "")
            settings = theme["kwinrc][org.kde.kdecoration2"]
            self.assertEqual("org.kde.kwin.aurorae.v2", settings["library"])
            self.assertEqual("__aurorae__svg__" + decoration, settings["theme"])
            directory = DATA / "aurorae/themes" / decoration
            self.assertTrue((directory / (decoration + "rc")).is_file())
            metadata = configparser.ConfigParser()
            metadata.read(directory / "metadata.desktop", encoding="utf-8")
            self.assertEqual(decoration, metadata["Desktop Entry"]["X-KDE-PluginInfo-Name"])
            for w, h in ((2560, 1440), (2560, 1600), (1600, 2560)):
                png = DATA / "wallpapers" / wallpaper_id / f"contents/images/{w}x{h}.png"
                self.assertEqual((w, h), png_image(png)[0])
            scheme = configparser.ConfigParser()
            scheme.read(DATA / f"color-schemes/Marshmallow{name}{suffix}.colors", encoding="utf-8")
            for section in (s for s in scheme if s.startswith("Colors:")):
                colors = scheme[section]
                for key in ("ForegroundNormal", "ForegroundInactive", "ForegroundLink", "ForegroundActive",
                            "ForegroundVisited", "ForegroundPositive", "ForegroundNeutral", "ForegroundNegative"):
                    backgrounds = ("BackgroundNormal", "BackgroundAlternate") if suffix else ("BackgroundNormal",)
                    for bg in backgrounds:
                        light, dark = sorted((luminance(colors[bg]), luminance(colors[key])), reverse=True)
                        self.assertGreaterEqual((light + 0.05) / (dark + 0.05), 4.5, (name, suffix, section, bg, key))

    def test_frame_geometry(self):
        style = DATA / "plasma/desktoptheme/org.marshmallow.soft"
        backgrounds = {"widgets/panel-background.svg", "widgets/background.svg",
                       "widgets/tooltip.svg", "dialogs/background.svg"}
        frames = {}
        for variant in ("", "solid", "opaque", "translucent"):
            for name in backgrounds:
                states = ["", "mask", "shadow"]
                if name == "widgets/panel-background.svg":
                    states.append("floating")
                frames[style / variant / name] = states
        controls = {
            "button": ("normal", "pressed", "hover", "focus", "toolbutton-focus",
                       "toolbutton-pressed", "shadow", "mask-normal"),
            "tasks": ("", "launcher-hover", "normal", "hover", "focus", "focus-hover",
                      "minimized", "minimized-hover", "attention", "attention-hover", "progress"),
            "lineedit": ("base", "hover", "focus", "focusframe"),
            "listitem": ("normal", "pressed", "hover", "section"),
            "viewitem": ("normal", "selected", "hover", "selected+hover"),
        }
        for name, states in controls.items():
            frames[style / "widgets" / (name + ".svg")] = states
        sides = ("center", "top", "bottom", "left", "right", "topleft", "topright", "bottomleft", "bottomright")
        for path, states in frames.items():
            ids = {node.get("id") for node in ET.parse(path).iter()}
            for state in states:
                prefix = state + "-" if state else ""
                for side in sides:
                    self.assertIn(prefix + side, ids, path)
        for svg in DATA.rglob("*.svg"):
            root = ET.parse(svg).getroot()
            self.assertEqual("{http://www.w3.org/2000/svg}svg", root.tag, svg)
            ids = [node.get("id") for node in root.iter() if node.get("id")]
            self.assertEqual(len(set(ids)), len(ids), svg)

    def test_native_corner_geometry(self):
        design = json.loads((ROOT / "source/design.json").read_text())["geometry"]
        radius = design["radius"]
        corner = runpy.run_path(str(ROOT / "source/rounded_geometry.py"))["round_corner"](radius)
        start = (0, radius)
        for segment in corner.strip().split("c")[1:]:
            points = [start]
            for vector in segment.split():
                dx, dy = map(float, vector.split(","))
                points.append((start[0] + dx, start[1] + dy))
            self.assertEqual(len(points), 4)
            for i in range(33):
                t = i / 32
                weights = ((1-t)**3, 3*t*(1-t)**2, 3*t*t*(1-t), t**3)
                x, y = (sum(weight * point[axis] for weight, point in zip(weights, points))
                        for axis in (0, 1))
                self.assertAlmostEqual((1-x/radius)**4 + (1-y/radius)**4, 1, delta=.004)
            start = points[-1]
        self.assertAlmostEqual(start[0], radius, places=4)
        self.assertAlmostEqual(start[1], 0, places=4)

        for folder in sorted((DATA / "aurorae/themes").glob("MarshmallowTouch*")):
            theme = folder.name
            svg = ET.parse(folder / "decoration.svg")
            elements = {node.get("id"): node for node in svg.iter() if node.get("id")}
            for state in ("decoration", "decoration-inactive", "mask"):
                for side in ("topleft", "topright", "bottomleft", "bottomright"):
                    body = elements[f"{state}-{side}"].find("{*}path")
                    self.assertIsNotNone(body, (theme, state, side))
                    self.assertIn(corner, body.get("d"), (theme, state, side))
            for state in ("decoration-maximized", "decoration-maximized-inactive"):
                self.assertTrue(elements[state + "-center"].tag.endswith("}rect"), (theme, state))
            target = design["minimumTarget"]
            for button in (path for path in folder.glob("*.svg") if path.name != "decoration.svg"):
                for group in ET.parse(button).getroot().findall("{*}g"):
                    faces = [node for node in group.findall("{*}circle")
                             if float(node.get("cx")) == float(node.get("cy")) == target/2
                             and float(node.get("r")) == min(radius, target/2)]
                    self.assertTrue(faces, (button.name, group.get("id")))

    def test_image_files(self):
        for path in [*DATA.rglob("*.png"), *(ROOT / "art").rglob("*.png")]:
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertTrue(all(png_image(path)[0]))

    def test_png_compression_and_corruption(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        image = self.profile / "pixel.png"
        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
        start = b"\x89PNG\r\n\x1a\n" + header
        ending = chunk(b"IEND", b"")
        pixels = bytes((0, 25, 72, 95, 255))
        for level in (0, 9):
            image.write_bytes(start + chunk(b"IDAT", zlib.compress(pixels, level)) + ending)
            if level == 0:
                original = png_image(image)
            else:
                self.assertEqual(original, png_image(image))
        image.write_bytes(start + chunk(b"IDAT", zlib.compress(bytes(5))) + ending)
        self.assertNotEqual(original, png_image(image))
        for bad in (image.read_bytes()[:24], image.read_bytes()[:-1] + b"x",
                    start + chunk(b"IDAT", b"wrong stream") + ending):
            image.write_bytes(bad)
            with self.assertRaises((ValueError, zlib.error)):
                png_image(image)

    def test_generated_assets(self):
        build = self.profile / "build"
        shutil.copytree(ROOT / "source", build / "source")
        (build / "apps").mkdir()
        for name in ("Marshmallow.qss.in", "build_styles.py"):
            shutil.copy2(ROOT / "apps" / name, build / "apps" / name)
        (build / "companion-shell").mkdir()
        # build_design.py mirrors the wallpaper's weather scene into the shell.
        weather = "data/plasma/wallpapers/org.marshmallow.lockscreen/contents/ui/weather"
        shutil.copytree(ROOT / weather, build / weather)
        for generator in ("source/build_design.py", "source/build_theme.py", "source/build_aurorae.py",
                          "source/build_icons.py", "apps/build_styles.py"):
            self.python(str(build / generator))
        for folder in (build / "data", build / "apps/styles", build / "companion-shell"):
            self.assertTrue(folder.is_dir())
            for path in folder.rglob("*"):
                if path.is_file():
                    with self.subTest(asset=path.relative_to(build)):
                        original = ROOT / path.relative_to(build)
                        if path.suffix == ".png":
                            self.assertEqual(png_image(path), png_image(original))
                        else:
                            self.assertEqual(path.read_bytes(), original.read_bytes())

    def test_install_lifecycle(self):
        share = self.share
        preview = self.manage("install").stdout.splitlines()
        installing = [line.removeprefix("추가 ") for line in preview if line.startswith("추가 ")]
        self.assertEqual(34, len(installing))
        self.assertEqual(list(SYSTEM_RESOURCES + DARK_SCHEMES + DARK_STYLES), installing[20:])
        self.assertFalse(share.exists())
        self.manage("install", "--apply")
        self.manage("install", "--apply")
        payload = [src for src in DATA.rglob("*") if src.is_file()]
        for src in payload:
            installed = share / src.relative_to(DATA)
            self.assertTrue(installed.is_file(), src)
            self.assertEqual(hashlib.sha256(src.read_bytes()).digest(),
                             hashlib.sha256(installed.read_bytes()).digest(), src)
        color = share / "color-schemes/MarshmallowMint.colors"
        original = color.read_bytes()
        color.write_bytes(b"local edit")
        self.manage("remove", "--apply", code=1)
        self.assertEqual(color.read_bytes(), b"local edit")
        color.write_bytes(original)
        extra = share / "plasma/desktoptheme/org.marshmallow.soft/notes"
        extra.write_text("personal")
        self.manage("remove", "--apply", code=1)
        self.assertTrue(extra.exists())
        extra.unlink()
        preview = self.manage("remove").stdout.splitlines()
        removing = [line.removeprefix("제거 ") for line in preview if line.startswith("제거 ")]
        self.assertEqual(installing, removing)
        self.assertTrue(color.is_file())
        self.assertTrue((share / "icons/MarshmallowPaper/index.theme").is_file())
        for resource, package_type in zip(SYSTEM_RESOURCES, ("KWin/WindowSwitcher", "Plasma/Wallpaper")):
            package = share / resource
            metadata = json.loads((package / "metadata.json").read_bytes())
            self.assertEqual(package.name, metadata["KPlugin"]["Id"])
            self.assertEqual(package_type, metadata["KPackageStructure"])
            self.assertTrue((package / "contents/ui/main.qml").is_file(), resource)
        self.manage("remove", "--apply")
        for src in payload:
            self.assertFalse(os.path.lexists(share / src.relative_to(DATA)), src)
        for resource in ("icons/MarshmallowPaper", *SYSTEM_RESOURCES):
            self.assertFalse(os.path.lexists(share / resource), resource)
        color.write_bytes(b"pre-existing")
        self.manage("install", "--apply", code=1)
        self.assertEqual(b"pre-existing", color.read_bytes())
        color.unlink()
        color.symlink_to(self.profile / "missing")
        self.manage("install", "--apply", code=1)
        self.assertTrue(color.is_symlink())
        self.assertFalse((self.profile / "config").exists())

    def inject_move(self, action, callback, code):
        self.python("-c", """
import os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import manage
root = Path(os.environ["XDG_DATA_HOME"])
real = manage.move_new
""" + callback + """
manage.move_new = move
sys.argv = ["manage.py", sys.argv[2], "--apply"]
try:
    manage.run()
except (OSError, ValueError) as err:
    sys.exit(str(err))
""", str(ROOT), action, code=code)

    def interrupt(self, action):
        # Exit between atomic moves, without Python's exception cleanup.
        self.inject_move(action, """
def move(src, dst):
    real(src, dst)
    if root / manage.UNITS[0] in (src, dst):
        os._exit(73)
""", 73)

    def test_failed_install_keeps_shared_directories(self):
        personal = self.share / "aurorae/notes"
        personal.parent.mkdir(parents=True)
        personal.write_text("keep")
        self.inject_move("install", """
def move(src, dst):
    if dst == root / manage.UNITS[2]:
        raise OSError("simulated interrupted write")
    real(src, dst)
""", 1)
        self.assertEqual(personal.read_text(), "keep")
        self.assertEqual(set(self.share.rglob("*")), {personal, personal.parent})
        self.manage("install", "--apply")

    def test_receipt_edit_during_remove(self):
        self.manage("install", "--apply")
        receipt, = self.share.glob("*.receipt.json")
        original = receipt.read_bytes()
        self.inject_move("remove", """
def move(src, dst):
    if src == root / manage.RECEIPT:
        src.write_bytes(b"local note")
    real(src, dst)
""", 1)
        self.assertEqual(receipt.read_bytes(), b"local note")
        self.assertTrue((self.share / "icons/MarshmallowPaper/index.theme").is_file())
        self.assertFalse(list(self.share.glob(".marshmallow-stage-*")))
        receipt.write_bytes(original)
        self.manage("remove", "--apply")

    def test_interrupted_install_and_remove(self):
        self.interrupt("install")
        stage, = self.share.glob(".marshmallow-stage-*")
        self.manage("install", code=1)
        self.assertTrue(stage.exists())
        self.manage("install", "--apply")
        self.assertFalse(stage.exists())
        self.interrupt("remove")
        stage, = self.share.glob(".marshmallow-stage-*")
        self.manage("remove", code=1)
        self.assertTrue(stage.exists())
        self.manage("remove", "--apply")
        self.assertFalse(stage.exists())
        self.assertFalse((self.share / "aurorae/themes/MarshmallowTouch").exists())
        self.assertFalse(list(self.share.glob("*.receipt.json")))

    def test_committed_cleanup_can_resume(self):
        self.share.mkdir()
        unrelated = self.share / ".marshmallow-work-personal"
        unrelated.mkdir()
        (unrelated / "notes").write_text("keep")
        for action in ("install", "remove"):
            self.inject_move(action, """
def move(src, dst):
    real(src, dst)
    if src.name.startswith(manage.STAGE_PREFIX) and dst.name.startswith(manage.WORK_PREFIX):
        os._exit(74)
""", 74)
            work, = set(self.share.glob(".marshmallow-work-*")) - {unrelated}
            self.manage(action)
            self.assertTrue(work.exists())
            if action == "remove":
                decoration, = work.glob("*-MarshmallowTouch")
                note = decoration / "personal"
                note.write_text("keep")
                self.manage(action, "--apply")
                self.assertEqual(note.read_text(), "keep")
                note.unlink()
                (decoration / "close.svg").unlink()  # An earlier cleanup stopped within this unit.
            self.manage(action, "--apply")
            self.assertFalse(work.exists())
            self.assertEqual((unrelated / "notes").read_text(), "keep")

    def test_interrupted_remove_collision(self):
        self.manage("install", "--apply")
        self.interrupt("remove")
        occupied = self.share / "aurorae/themes/MarshmallowTouch"
        occupied.mkdir()
        note = occupied / "notes"
        note.write_text("personal")
        self.manage("remove", "--apply", code=1)
        self.assertEqual(note.read_text(), "personal")
        self.assertTrue(list(self.share.glob(".marshmallow-stage-*")))
        note.unlink()
        occupied.rmdir()
        self.manage("remove", "--apply")

    def test_legacy_stage_is_preserved(self):
        stage = self.share / ".marshmallow-stage-legacy"
        stage.mkdir(parents=True)
        note = stage / "notes"
        note.write_text("personal")
        self.manage("install", "--apply", code=1)
        self.assertEqual(note.read_text(), "personal")
        self.assertFalse((self.share / "aurorae").exists())

    def test_earlier_receipts_remove_only_their_own_units(self):
        for count in (16, 17, 20, 22, 26):
            with self.subTest(count=count):
                share = self.profile / f"previous-{count}"
                location = ["--data-home", str(share)]
                self.manage("install", "--apply", *location)
                receipt, = share.glob("*.receipt.json")
                contents = json.loads(receipt.read_bytes())
                unowned = list(contents["units"])[count:]
                for index, key in enumerate(unowned):
                    del contents["units"][key]
                    path = share / key
                    if path.is_dir():
                        shutil.rmtree(path)
                    else:
                        path.unlink()
                    if index == 0:
                        (share / key).write_text("personal file")
                    else:
                        (share / key).mkdir()
                        (share / key / "personal").write_text("personal directory")
                self.assertEqual(count, len(contents["units"]))
                receipt.write_text(json.dumps(contents), encoding="utf-8")
                self.manage("install", "--apply", *location, code=1)
                preview = self.manage("remove", *location).stdout.splitlines()
                removing = [line.removeprefix("제거 ") for line in preview if line.startswith("제거 ")]
                self.assertEqual(list(contents["units"]), removing)
                self.manage("remove", "--apply", *location)
                self.assertEqual((share / unowned[0]).read_text(), "personal file")
                for key in unowned[1:]:
                    self.assertEqual((share / key / "personal").read_text(), "personal directory")
                self.assertEqual((share / "icons/MarshmallowPaper").exists(), count == 16)
                self.assertFalse(receipt.exists())

    def test_previous_transaction_keeps_receipt_slot(self):
        # A 20-unit transaction retains its original, earlier receipt slot.
        previous = "manage.UNITS = manage.DECORATION_UNITS\n"
        interrupt_receipt = """
def move(src, dst):
    real(src, dst)
    if root / manage.RECEIPT in (src, dst):
        os._exit(73)
"""
        for action in ("install", "remove"):
            with self.subTest(action=action):
                if action == "remove":
                    self.inject_move("install", previous + "move = real\n", 0)
                self.inject_move(action, previous + interrupt_receipt, 73)
                self.manage("remove", "--apply")
                self.assertFalse(list(self.share.glob(".marshmallow-*")))
                self.assertFalse((self.share / "aurorae/themes/MarshmallowTouch").exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
