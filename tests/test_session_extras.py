"""Pure helper regressions; no real power, clipboard or D-Bus operations."""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import cam16_hct as hct
from cam16_hct import hct_from_rgb, solve_hct

SPEC = importlib.util.spec_from_file_location("session_extras", Path(__file__).resolve().parents[1] / "companion-shell/session_extras.py")
extras = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(extras)


class SessionExtrasTests(unittest.TestCase):
    def test_palette_picker_uses_session_appropriate_dialog(self):
        selected = Path("/tmp/photo with spaces.png")
        for standalone in ("1", "0"):
            with patch.dict(os.environ, {"MARSHMALLOW_STANDALONE": standalone}, clear=True), \
                 patch.object(extras, "command", return_value=str(selected) + "\n") as run, \
                 patch.object(extras, "pick_image", return_value=selected) as pick, \
                 patch.object(extras, "image_palette", return_value={"accent": "#112233"}) as palette:
                self.assertEqual(extras.main(["palette-pick"]), {"accent": "#112233"})
                if standalone == "1":
                    pick.assert_called_once_with("palette")
                    run.assert_not_called()
                else:
                    pick.assert_not_called()
                    self.assertEqual(run.call_args.args[0][0], "kdialog")
                    self.assertEqual(run.call_args.kwargs["timeout"], 100)
                palette.assert_called_once_with(selected)

    def test_palette_cancel_and_invalid_path_never_retry_or_read(self):
        with patch.dict(os.environ, {"MARSHMALLOW_STANDALONE": "1"}, clear=True), \
             patch.object(extras, "image_palette") as palette:
            for error in (ValueError("invalid selection"), subprocess.CalledProcessError(1, ["zenity"])):
                with patch.object(extras, "pick_image", side_effect=error) as pick, \
                     patch.object(extras, "command") as run, self.assertRaises(type(error)):
                    extras.main(["palette-pick"])
                pick.assert_called_once_with("palette")
                run.assert_not_called()
            palette.assert_not_called()
        with patch.dict(os.environ, {}, clear=True), patch.object(extras, "image_palette") as palette:
            for reply in ("", "relative.png", "https://example.com/photo.png"):
                with patch.object(extras, "command", return_value=reply) as run, self.assertRaises(ValueError):
                    extras.main(["palette-pick"])
                run.assert_called_once()
            palette.assert_not_called()

    def test_profiles_are_allowlisted_and_current(self):
        self.assertEqual(extras.parse_profiles("* balanced:\n  Driver: x\n power-saver:\n unknown:\n", "balanced\n"),
                         {"profiles": ["power-saver", "balanced"], "active": "balanced"})
        with self.assertRaises(ValueError):
            extras.parse_profiles("balanced:", "performance")

    def test_invalid_profile_never_written(self):
        with patch.object(extras, "power_status", return_value={"profiles": ["balanced"], "active": "balanced"}), \
                patch.object(extras, "command") as command:
            with self.assertRaises(ValueError):
                extras.set_power("performance")
            command.assert_not_called()

    def test_power_status_uses_one_marked_listing(self):
        listing = "Available power profiles (* = active):\n  performance:\n* balanced:\n  power-saver:\n"
        with patch.object(extras.shutil, "which", return_value="/bin/powerprofilesctl"), \
                patch.object(extras, "command", side_effect=[listing, "balanced\n"]) as run:
            self.assertEqual(extras.power_status(), {"profiles": list(extras.PROFILES), "active": "balanced"})
            run.assert_called_once_with(["powerprofilesctl", "list"])

    def test_power_status_falls_back_only_for_unmarked_listing(self):
        with patch.object(extras.shutil, "which", return_value="/bin/powerprofilesctl"), \
                patch.object(extras, "command", side_effect=["balanced:\n power-saver:\n", "power-saver\n"]) as run:
            self.assertEqual(extras.power_status(), {"profiles": ["power-saver", "balanced"], "active": "power-saver"})
            self.assertEqual([call.args[0][-1] for call in run.call_args_list], ["list", "get"])
        for listing in ("* balanced:\n* performance:\n", "* unknown:\n balanced:\n", "* balanced:\n* unknown:\n", ""):
            with self.subTest(listing=listing), \
                    patch.object(extras.shutil, "which", return_value="/bin/powerprofilesctl"), \
                    patch.object(extras, "command", return_value=listing) as run:
                with self.assertRaises(ValueError):
                    extras.power_status()
                run.assert_called_once_with(["powerprofilesctl", "list"])
        with patch.object(extras.shutil, "which", return_value=None), patch.object(extras, "command") as run:
            self.assertEqual(extras.power_status(), {"profiles": [], "active": ""})
            run.assert_not_called()

    def test_power_set_rechecks_active_profile_with_three_commands(self):
        before = "* balanced:\n power-saver:\n"
        for after, success in (("balanced:\n* power-saver:\n", True), (before, False)):
            def response(args):
                if args[1] == "list":
                    return after if written else before
                if args[1] == "get":
                    return "power-saver" if written and success else "balanced"
                self.assertEqual(args, ["powerprofilesctl", "set", "power-saver"])
                written.append(True)
                return ""

            written = []
            with self.subTest(success=success), \
                    patch.object(extras.shutil, "which", return_value="/bin/powerprofilesctl"), \
                    patch.object(extras, "command", side_effect=response) as run:
                if success:
                    self.assertEqual(extras.set_power("power-saver")["active"], "power-saver")
                else:
                    with self.assertRaises(ValueError):
                        extras.set_power("power-saver")
                self.assertEqual([call.args[0] for call in run.call_args_list],
                                 [["powerprofilesctl", "list"], ["powerprofilesctl", "set", "power-saver"],
                                  ["powerprofilesctl", "list"]])

    @patch.object(extras.time, "time_ns", return_value=123_000_000_000)
    @patch.object(extras.time, "clock_gettime_ns", return_value=42_000_000_000)
    def test_paste_refuses_wrong_focus_and_invalid_wayland_id(self, _boot, _wall):
        with patch.dict(extras.os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=True), \
                patch.object(extras, "command", return_value="999\n") as command:
            with self.assertRaises(ValueError):
                extras.paste_key("42", "123000")
            command.assert_called_once_with(["xdotool", "getwindowfocus"], timeout=1)
        with patch.dict(extras.os.environ, {"WAYLAND_DISPLAY": "wayland-0"}, clear=True), \
                patch.object(extras, "command") as command:
            with self.assertRaises(ValueError):
                extras.paste_key("invalid", "123000")
            command.assert_not_called()

    def test_local_image_only(self):
        self.assertEqual(extras.local_path("file:///tmp/my%20cover.png"), Path("/tmp/my cover.png"))
        for url in ["https://example.org/x.png", "file://other/tmp/x.png", "file:relative.png", "file:///tmp/x?y"]:
            with self.subTest(url=url), self.assertRaises(ValueError):
                extras.local_path(url)

    def test_solver_prepares_hue_and_tone_once(self):
        with patch.object(hct.math, 'radians', wraps=hct.math.radians) as radians, \
                patch.object(hct, 'y_from_tone', wraps=hct.y_from_tone) as tone:
            result = hct.solve_hct(282, 150, 92)
        self.assertTrue(all(0 <= channel <= 255 for channel in result))
        radians.assert_called_once_with(282)
        tone.assert_called_once_with(92)

    def test_integer_channels_reuse_exact_linear_table(self):
        self.assertTrue(hasattr(hct, "_LINEAR_8BIT"))
        table = hct._LINEAR_8BIT
        self.assertEqual(len(table), 256)
        for channel in range(256):
            self.assertEqual(hct.linear(channel), table[channel])
        with patch.object(hct, '_linear', wraps=hct._linear) as calculate:
            hct.hct_from_rgb((255, 127, 0))
            calculate.assert_not_called()
            self.assertEqual(hct.linear(127.5), calculate(127.5))

    def test_cam16_reference_primaries(self):
        # Reference values from Material Color Utilities hct_test.ts.
        for rgb, expected in (((255, 0, 0), (27.408, 113.358, 53.233)),
                              ((0, 255, 0), (142.140, 108.410, 87.737)),
                              ((0, 0, 255), (282.788, 87.231, 32.302))):
            with self.subTest(rgb=rgb):
                for actual, reference in zip(hct_from_rgb(rgb), expected):
                    self.assertAlmostEqual(actual, reference, delta=.02)

    def test_hct_solver_preserves_tone_and_hue_in_gamut(self):
        for hue in (0, 30, 90, 142, 200, 282, 350):
            for tone in (40, 60, 92):
                rgb = solve_hct(hue, 48, tone)
                actual_hue, chroma, actual_tone = hct_from_rgb(rgb)
                self.assertTrue(all(0 <= value <= 255 for value in rgb))
                self.assertAlmostEqual(actual_tone, tone, delta=.6)
                if chroma > 8:
                    self.assertLess(min(abs(actual_hue - hue), 360 - abs(actual_hue - hue)), 5)
                self.assertLessEqual(chroma, 51)

    def test_palette_downsamples_before_orientation_and_preserves_color(self):
        try:
            from PIL import Image, ImageOps
        except ImportError:
            self.skipTest("optional Pillow image decoder unavailable")
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "photo.jpg"
            with Image.new("RGB", (1600, 1200), (220, 35, 65)) as source:
                exif = source.getexif()
                exif[274] = 6  # rotate 90 degrees clockwise
                source.save(path, exif=exif, quality=95)
            original = ImageOps.exif_transpose
            sizes = []
            oriented_sizes = []

            def observe(image, *args, **kwargs):
                sizes.append(image.size)
                oriented = original(image, *args, **kwargs)
                oriented_sizes.append(oriented.size)
                return oriented

            with patch.object(ImageOps, "exif_transpose", side_effect=observe), \
                    patch.object(extras, "palette_from_pixels", wraps=extras.palette_from_pixels) as palette:
                result = extras.image_palette(path)
                self.assertEqual(sizes, [(64, 48)])
                self.assertEqual(oriented_sizes, [(48, 64)])
                pixels = list(palette.call_args.args[0])
                self.assertEqual(len(pixels), 64 * 48)
                self.assertEqual(result, extras.palette_from_pixels(pixels))
                self.assertGreater(int(result["accent"][1:3], 16), int(result["accent"][5:7], 16))

    def test_palette_small_transparent_png_and_original_size_limit(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow image decoder unavailable")
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.png"
            pixels = [(0, 0, 255, 0)] * 12 + [(220, 35, 65, 255)] * 4
            with Image.new("RGBA", (4, 4)) as source:
                source.putdata(pixels)
                source.save(path)
            self.assertEqual(extras.image_palette(path), extras.palette_from_pixels(pixels))
            # The original dimensions are checked before any downsampling.
            with patch.object(Image, "open") as open_image:
                oversized = open_image.return_value.__enter__.return_value
                oversized.width, oversized.height = 5000, 4001
                with self.assertRaises(ValueError):
                    extras.image_palette(path)
                oversized.thumbnail.assert_not_called()

    def test_palette_ignores_transparent_pixels(self):
        result = extras.palette_from_pixels([(0, 0, 255, 0)] * 100 + [(220, 35, 65, 255)] * 20)
        self.assertRegex(result["accent"], r"^#[0-9A-F]{6}$")
        self.assertRegex(result["tint"], r"^#[0-9A-F]{6}$")
        self.assertGreater(int(result["accent"][1:3], 16), int(result["accent"][5:7], 16))
        with self.assertRaises(ValueError):
            extras.palette_from_pixels([(0, 0, 0, 0)])

    def test_palette_reuses_rgb_conversion_across_alpha_levels(self):
        colors = [(245, 30, 45), (20, 170, 60), (30, 70, 240), (127, 127, 127)]
        pixels = [(*rgb, alpha) for alpha in range(160, 256) for rgb in colors]
        pixels += [(255, 255, 0, 159), (0, 0, 0, 0)]
        with patch.object(extras, "hct_from_rgb", wraps=hct_from_rgb) as convert:
            first = extras.palette_from_pixels(pixels)
            self.assertEqual([call.args[0] for call in convert.call_args_list], colors)
            convert.reset_mock()
            self.assertEqual(extras.palette_from_pixels(pixels), first)
            # No cross-image cache; the same RGB values are evaluated anew.
            self.assertEqual([call.args[0] for call in convert.call_args_list], colors)
        self.assertEqual(len(first["alternatives"]), 3)
        for pair in first["alternatives"]:
            def lum(color):
                return extras.relative_luminance(tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            self.assertGreaterEqual((lum(pair["tint"]) + .05) / (lum(pair["accent"]) + .05), 4.5)

    def test_palette_has_distinct_options_and_contrast(self):
        pixels = [(245, 30, 45, 255)] * 100 + [(20, 170, 60, 255)] * 80 + [(30, 70, 240, 255)] * 70
        value = extras.palette_from_pixels(pixels)
        alternatives = value["alternatives"]
        self.assertEqual(len(alternatives), 3)
        self.assertEqual(len({x["accent"] for x in alternatives}), 3)
        self.assertEqual(value["accent"], alternatives[0]["accent"])
        for pair in alternatives + [extras.pastel_pair(.16, .65)]:
            def lum(color):
                return extras.relative_luminance(tuple(int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)))
            self.assertGreaterEqual((lum(pair["tint"]) + .05) / (lum(pair["accent"]) + .05), 4.5)
        neutral = extras.palette_from_pixels([(127, 127, 127, 255)] * 10)
        self.assertEqual(len(neutral["alternatives"]), 1)
        self.assertEqual(neutral["accent"][1:3], neutral["accent"][3:5])

    def test_only_relevant_power_signals_trigger_refresh(self):
        for service, _ in extras.POWER_SERVICES:
            self.assertTrue(extras.power_signal_relevant(service, {"ActiveProfile": "balanced"}, []))
            self.assertTrue(extras.power_signal_relevant(service, {}, ["Profiles"]))
            self.assertFalse(extras.power_signal_relevant(service, {"Unrelated": 1}, []))
        self.assertFalse(extras.power_signal_relevant("org.example.Other", {"ActiveProfile": "balanced"}, []))

    def test_invalid_clipboard_duration_does_not_start_child(self):
        with patch.object(extras, "parent_guard") as guard:
            for minutes in (-1, 1, 999):
                with self.assertRaises(ValueError):
                    extras.watch_clipboard(minutes)
            guard.assert_not_called()

    def test_invalid_lease_does_not_touch_bus(self):
        with patch.object(extras, "parent_guard") as guard:
            for minutes in (-1, 1, 999):
                with self.assertRaises(ValueError):
                    extras.keep_awake(minutes)
            guard.assert_not_called()

    def test_lightweight_clipboard_cli_preserves_event_contract(self):
        helper = Path(extras.__file__).with_name("clipboard_event.py")
        legacy = [str(Path(extras.__file__)), "clipboard-event"]
        text = "한글 clipboard\n"
        cases = [
            ("data", text.encode(), {"text": text}),
            ("data", b"x" * 32768, {"text": "x" * 32768}),
            ("data", b"x" * 32769, None),
            ("data", b"\xff", None),
            ("data", b"\x00", None),
            ("data", b" \n", None),
            ("sensitive", b"private", None),
            ("nil", b"ignored", None),
            ("clear", b"ignored", None),
            ("unknown", b"ignored", None),
        ]
        for state, payload, expected in cases:
            with self.subTest(state=state, size=len(payload)):
                env = dict(os.environ, CLIPBOARD_STATE=state)
                for args in ([str(helper)], legacy):
                    result = subprocess.run([sys.executable, "-B", *args], input=payload,
                                            capture_output=True, env=env, timeout=5, check=True)
                    self.assertEqual(json.loads(result.stdout) if result.stdout else None, expected)
                    self.assertEqual(result.stderr, b"")

    def test_sensitive_clipboard_not_read(self):
        with patch.dict(extras.os.environ, {"CLIPBOARD_STATE": "sensitive"}), patch.object(extras.sys, "stdin") as stdin:
            extras.clipboard_event()
            stdin.buffer.read.assert_not_called()



class InstalledTreeTests(unittest.TestCase):
    def test_shell_never_launches_python_helpers_that_write_bytecode(self):
        # A __pycache__ in the installed copy makes the installer refuse to update.
        shell = Path(__file__).resolve().parents[1] / "companion-shell"
        offenders = []
        # session_extras.py imports a sibling module, so only its launches (and the
        # other session-comfort helpers) can leave a cache without the flag.
        for path in (shell / name for name in ("SessionExtras.qml", "ClipboardPasteGate.qml",
                                               "PalettePicker.qml", "ImeState.qml")):
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if '"python3"' in line and '"python3", "-B"' not in line and '"python3","-B"' not in line:
                    offenders.append(f"{path.relative_to(shell)}:{number}")
        self.assertEqual(offenders, [])
        self.assertIn("export PYTHONDONTWRITEBYTECODE=1", (shell / "start.sh").read_text(encoding="utf-8"))

class PaletteIdentityTests(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow image decoder unavailable")
        self.Image = Image
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.path = self.root / 'sample.png'
        self.other = self.root / 'other.png'
        for path, color in ((self.path, 'red'), (self.other, 'blue')):
            with Image.new('RGB', (8, 8), color) as image:
                image.save(path)

    def test_special_files_and_size_rejected_before_read_open(self):
        fifo = self.root / 'fifo'
        os.mkfifo(fifo)
        large = self.root / 'large.png'
        with large.open('wb') as stream:
            stream.truncate(64 * 1024 * 1024 + 1)
        for path in (fifo, self.root, large):
            with self.subTest(path=path), patch.object(extras.os, 'open', wraps=os.open) as opened, \
                    patch.object(self.Image, 'open') as decode:
                with self.assertRaises(ValueError):
                    extras.image_palette(path)
                opened.assert_called_once_with(path, os.O_PATH | os.O_CLOEXEC)
                decode.assert_not_called()

    def test_change_between_pin_and_read_rejected_before_decode(self):
        real_open = os.open
        def opened(path, flags, *args, **kwargs):
            if str(path).startswith('/proc/self/fd/'):
                self.path.write_bytes(self.other.read_bytes())
            return real_open(path, flags, *args, **kwargs)
        before = len(os.listdir('/proc/self/fd'))
        with patch.object(extras.os, 'open', side_effect=opened), patch.object(self.Image, 'open', wraps=self.Image.open) as decode:
            with self.assertRaises(ValueError):
                extras.image_palette(self.path)
            decode.assert_not_called()
        self.assertEqual(len(os.listdir('/proc/self/fd')), before)

    def test_same_size_change_restoring_mtime_during_scoring(self):
        def change(pixels):
            before = self.path.stat()
            with self.path.open('r+b') as stream:
                stream.seek(-1, os.SEEK_END)
                stream.write(b'x')
            # Some filesystems report ctime at clock-tick granularity.
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                os.utime(self.path, ns=(before.st_atime_ns, before.st_mtime_ns))
                if self.path.stat().st_ctime_ns != before.st_ctime_ns:
                    return {'accent': '#123456'}
                time.sleep(0.001)
            self.fail('the test filesystem did not report a changed ctime')
        with patch.object(extras, 'palette_from_pixels', side_effect=change):
            with self.assertRaises(ValueError):
                extras.image_palette(self.path)

    def test_path_replacement_or_alias_retarget_during_scoring(self):
        for alias in (False, True):
            with self.subTest(alias=alias):
                path = self.root / ('alias.png' if alias else 'copy.png')
                if alias:
                    path.symlink_to(self.path)
                else:
                    path.write_bytes(self.path.read_bytes())
                def change(pixels):
                    path.unlink()
                    path.symlink_to(self.other)
                    return {'accent': '#123456'}
                with patch.object(extras, 'palette_from_pixels', side_effect=change):
                    with self.assertRaises(ValueError):
                        extras.image_palette(path)
                self.assertEqual(path.resolve(), self.other)

    def test_stable_alias_and_regular_file_remain_equivalent(self):
        alias = self.root / 'alias.png'
        alias.symlink_to(self.path)
        self.assertEqual(extras.image_palette(alias), extras.image_palette(self.path))


class PasteLeaseTests(unittest.TestCase):
    issued = 1700000000000
    key = "12345678-1234-1234-1234-123456789abc"

    def invoke(self, key=None, issued=None):
        return extras.main(["paste-key", key or self.key, str(self.issued if issued is None else issued)])

    def test_missing_lease_never_dispatches(self):
        with patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}, clear=True), \
                patch.object(extras, "command") as run:
            with self.assertRaises(ValueError):
                extras.main(["paste-key", self.key])
            run.assert_not_called()

    def test_expired_future_or_malformed_lease_never_dispatches(self):
        for issued in (self.issued - 2000, self.issued - 60000, self.issued + 1, "nan", "0", "1e3"):
            with self.subTest(issued=issued), \
                    patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}, clear=True), \
                    patch.object(time, "time_ns", return_value=self.issued * 1000000), \
                    patch.object(time, "clock_gettime_ns", return_value=10000000000), \
                    patch.object(extras, "command") as run:
                with self.assertRaises(ValueError):
                    self.invoke(issued=issued)
                run.assert_not_called()

    def test_helper_startup_and_x11_focus_lookup_consume_same_lease(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=True), \
                patch.object(time, "time_ns", side_effect=[(self.issued + n) * 1000000 for n in (1000, 1100, 2000)]), \
                patch.object(time, "clock_gettime_ns", side_effect=[10000000000, 10100000000, 11000000000]), \
                patch.object(extras, "command", return_value="123") as run:
            with self.assertRaises(ValueError):
                self.invoke(key="123")
            run.assert_called_once_with(["xdotool", "getwindowfocus"], timeout=0.9)

    def test_suspend_during_focus_lookup_cannot_revive_lease_with_wall_rollback(self):
        with patch.dict(os.environ, {"XDG_SESSION_TYPE": "x11"}, clear=True), \
                patch.object(time, "time_ns", side_effect=[(self.issued + n) * 1000000 for n in (100, 200, 300)]), \
                patch.object(time, "clock_gettime_ns", side_effect=[10000000000, 10100000000, 60000000000]), \
                patch.object(extras, "command", return_value="123") as run:
            with self.assertRaises(ValueError):
                self.invoke(key="123")
            run.assert_called_once_with(["xdotool", "getwindowfocus"], timeout=1)

    def test_normal_wayland_and_x11_dispatch_keep_bounded_timeout(self):
        for env, key, count in (({"WAYLAND_DISPLAY": "wayland-1"}, self.key, 1),
                                ({"XDG_SESSION_TYPE": "x11"}, "123", 2)):
            with self.subTest(env=env), patch.dict(os.environ, env, clear=True), \
                    patch.object(time, "time_ns", return_value=(self.issued + 1750) * 1000000), \
                    patch.object(time, "clock_gettime_ns", return_value=10000000000), \
                    patch.object(extras, "command", return_value="123") as run:
                self.assertEqual(self.invoke(key=key), {"sent": True})
                self.assertEqual(run.call_count, count)
                self.assertTrue(all(call.kwargs['timeout'] == 0.25 for call in run.call_args_list))


if __name__ == "__main__":
    unittest.main()
