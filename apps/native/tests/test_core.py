import unittest
import tempfile
import json
from pathlib import Path
from apps.native.core import calculate, theme_snapshot, FLAVOURS, contrast, shell_preferences, shader_pack_ready, material_opacity, on_battery, effective_graphics_quality, accessible_palette



class NativeLoadingColourTests(unittest.TestCase):
    def test_background_repair_preserves_first_acceptable_step(self):
        import random
        rng = random.Random(17421)
        white, black = "#FFFFFF", "#000000"
        roles = ("window", "view", "card", "controlSurface", "tint")
        for i in range(256):
            gray = f"#{i:02X}{i:02X}{i:02X}"
            mixed = f"#{rng.randrange(1 << 24):06X}"
            for dark in (False, True):
                for minimum in (4.5, 7):
                    pole, ink = (0, white) if dark else (255, black)
                    colors = dict.fromkeys((*roles, "ink", "muted", "accent", "pressed", "pressedStrong"), ink)
                    colors.update(window=gray, view=mixed)
                    actual = accessible_palette(colors, dark, minimum)
                    for role in ("window", "view"):
                        initial = colors[role]
                        values = [int(initial[j:j+2], 16) for j in (1, 3, 5)]
                        expected = initial
                        if contrast(initial, ink) < minimum:
                            expected = next(
                                value for step in range(1, 101)
                                if contrast(value := "#" + "".join(
                                    f"{round(v + (pole-v)*step/100):02X}" for v in values), ink) >= minimum)
                        self.assertEqual(actual[role], expected)

    def test_material_opacity_exact_reference_and_iteration_fallback(self):
        import random
        rng = random.Random(17421)
        def reference(surface, inks, limit):
            channels = [int(surface[i:i+2], 16) for i in (1, 3, 5)]
            for step in range(round(limit * 100), -1, -1):
                alpha = step / 100
                grounds = ["#" + "".join(f"{round(c * (1-alpha) + pole * alpha):02x}" for c in channels)
                           for pole in (0, 255)]
                if all(contrast(ink, ground) >= 4.5 for ink in inks for ground in grounds):
                    return alpha
            return 0.0
        for i in range(1500):
            surface = f"#{rng.randrange(1 << 24):06X}"
            inks = tuple(f"#{rng.randrange(1 << 24):06X}" for _ in range(i % 4))
            limit = (.30, .01, .50, 1, 0, .255)[i % 6]
            self.assertEqual(material_opacity(surface, inks, limit), reference(surface, inks, limit))
            if i < 20:
                self.assertEqual(material_opacity(surface, iter(inks), limit),
                                 reference(surface, iter(inks), limit))

class ShaderPackReadTests(unittest.TestCase):
    def setUp(self):
        import hashlib
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.source = self.root / 'surface-glass.frag'
        self.binary = self.root / 'surface-glass.frag.qsb'
        self.stamp = self.root / 'surface-glass.frag.qsb.stamp'
        self.source.write_bytes(b'source')
        self.binary.write_bytes(b'binary')
        self.stamp.write_text(hashlib.sha256(b'source').hexdigest() + '  -\n'
                              + hashlib.sha256(b'binary').hexdigest() + '  -\n')

    def test_each_fifo_is_rejected_without_blocking(self):
        import os
        import subprocess
        import sys
        code = ('import sys; from apps.native.core import shader_pack_ready; '
                'assert not shader_pack_ready(sys.argv[1])')
        for path in (self.stamp, self.source, self.binary):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                path.unlink()
                os.mkfifo(path)
                try:
                    subprocess.run([sys.executable, '-B', '-c', code, str(self.root)],
                                   cwd=Path(__file__).resolve().parents[3], check=True, timeout=2)
                finally:
                    path.unlink()
                    path.write_bytes(original)
        self.assertTrue(shader_pack_ready(self.root))

    def test_size_limits_and_symlinks(self):
        import hashlib
        self.assertTrue(shader_pack_ready(self.root))
        original = self.binary.read_bytes()
        target = self.root / 'linked-binary'
        self.binary.rename(target)
        self.binary.symlink_to(target)
        self.assertTrue(shader_pack_ready(self.root))
        self.binary.unlink()
        self.binary.write_bytes(original)
        for path, limit in ((self.stamp, 256), (self.source, 256 * 1024),
                            (self.binary, 16 * 1024 * 1024)):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                with path.open('wb') as stream:
                    stream.truncate(limit + 1)
                self.assertFalse(shader_pack_ready(self.root))
                path.write_bytes(original)
        data = b'x' * (16 * 1024 * 1024)
        self.binary.write_bytes(data)
        self.stamp.write_text(hashlib.sha256(b'source').hexdigest() + '  -\n'
                              + hashlib.sha256(data).hexdigest() + '  -\n')
        self.assertTrue(shader_pack_ready(self.root))

    def test_mutated_earlier_member_rejects_entire_pack(self):
        from unittest.mock import patch
        from apps.native import core
        original = core._read_shader_file

        def change(path, *args, **kwargs):
            result = original(path, *args, **kwargs)
            if path == self.binary:
                self.source.write_bytes(b'changed')
            return result

        with patch.object(core, '_read_shader_file', side_effect=change):
            self.assertFalse(shader_pack_ready(self.root))
        self.source.write_bytes(b'source')
        self.assertTrue(shader_pack_ready(self.root))

class NativeBatteryPolicyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def supply(self, name, **properties):
        entry = self.root / name
        entry.mkdir()
        for key, value in properties.items():
            (entry / key).write_text(value + '\n', encoding='ascii')
        return entry

    def test_peripheral_battery_does_not_simplify_desktop_graphics(self):
        self.supply('mouse', type='Battery', scope='Device', status='Discharging', present='1')
        # Some peripheral drivers do not expose status at all.
        self.supply('keyboard', type='Battery', scope='Device')
        self.supply('AC', type='Mains', online='1')
        self.assertFalse(on_battery(self.root))
        self.assertEqual(effective_graphics_quality('detail', True, on_battery(self.root)), 'detail')

    def test_absent_system_battery_is_not_a_power_source(self):
        self.supply('BAT0', type='Battery', scope='System', present='0')
        self.assertFalse(on_battery(self.root))
        self.supply('BAT1', type='Battery', scope='System', present='1', status='Charging')
        self.assertFalse(on_battery(self.root))

    def test_real_system_discharge_still_simplifies(self):
        self.supply('mouse', type='Battery', scope='Device', status='Full')
        first = self.supply('BAT0', type='Battery', scope='System', present='1', status='Charging')
        second = self.supply('BAT1', type='Battery', scope='System', present='1', status='Discharging')
        self.assertTrue(on_battery(self.root))
        self.assertEqual(effective_graphics_quality('detail', True, on_battery(self.root)), 'simple')
        self.assertEqual(effective_graphics_quality('detail', False, on_battery(self.root)), 'detail')
        (second / 'status').write_text('Full')
        self.assertFalse(on_battery(self.root))
        (first / 'status').write_text('Unknown')
        self.assertTrue(on_battery(self.root))

    def test_legacy_and_unknown_scope_keep_status_fallback(self):
        battery = self.supply('BAT0', type='Battery', status='Discharging')
        self.assertTrue(on_battery(self.root))
        (battery / 'status').write_text('Charging')
        self.assertFalse(on_battery(self.root))
        (battery / 'scope').write_text('Unknown')
        self.assertFalse(on_battery(self.root))
        (battery / 'present').write_text('0')
        (battery / 'status').unlink()
        self.assertFalse(on_battery(self.root))
        (battery / 'present').write_text('1')
        self.assertTrue(on_battery(self.root))

    def test_unknown_or_failed_system_observation_remains_conservative(self):
        from unittest.mock import patch
        self.assertFalse(on_battery(self.root))
        self.assertTrue(on_battery(self.root / 'missing'))
        battery = self.supply('BAT0', type='Battery', scope='System', present='1', status='Full')
        original = Path.read_text
        for name in ('type', 'scope', 'present', 'status'):
            with self.subTest(name=name):
                def read(path, *args, **kwargs):
                    if path == battery / name:
                        raise PermissionError('unreadable fixture')
                    return original(path, *args, **kwargs)
                with patch.object(Path, 'read_text', read):
                    self.assertTrue(on_battery(self.root))
        (battery / 'present').write_text('invalid')
        self.assertTrue(on_battery(self.root))
        (battery / 'present').write_text('1')
        (battery / 'scope').write_text('invalid')
        self.assertTrue(on_battery(self.root))


class CalculatorTests(unittest.TestCase):
    def test_arithmetic(self):
        for expression, expected in [
            ("1+2*3", "7"), ("(1+2)*3", "9"), ("0.1+0.2", "0.3"),
            ("−２×３", "-6"), ("3/-2", "-1.5"), ("2--3", "5"),
            ("2026-12-03", "2011"), ("  4  /  2  ", "2"), ("1e3+1", "1001"),
            ("-0", "0"), ("0.0000001", "1E-7"), ("1e30", "1E+30"),
        ]:
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), dict(ok=True, text=expected, error=""))

    def test_compatibility_digits_are_not_silently_reinterpreted(self):
        for expression in ["2²", "2³", "①2", "₁₂", "⑩+1", "1⁰", "𝟚+1", "½"]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")

    def test_fullwidth_arithmetic_and_unicode_spaces(self):
        for expression, expected in [
            ("（１２＋３）×２", "30"), ("１．５Ｅ＋２", "150"),
            ("１，０００÷２", "500"), ("１　＋　２", "3"),
            ("1\u00a0+\u202f2", "3"), ("２５％", "0.25"),
        ]:
            with self.subTest(expression=expression):
                self.assertEqual(calculate(expression), dict(ok=True, text=expected, error=""))

    def test_rejects_unsafe_or_invalid(self):
        for expression in ["", " ", "1/0", "0/0", "1+", "()", "(2", "2 3", "2(3)",
                           "1; import os", "__import__('os')", "Infinity", "NaN", "2**3",
                           "1e999", "1e-999", "1e120*10", "1e-120/10", "1e120*1e120/1e120",
                           "(" * 25 + "1" + ")" * 25, "-" * 25 + "1", "1" * 129, None]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])

    def test_result_can_be_reused(self):
        for expression in ["1/3", "1e30", "1e-30", "-0.001"]:
            first = calculate(expression)
            self.assertTrue(first["ok"])
            self.assertEqual(calculate(first["text"]), first)


    def test_grouped_number_literals(self):
        for expression, expected in [
            ("1,920 × 1,080", "2073600"), ("1,234.5 + 0.5", "1235"),
            ("−１，０００÷２", "-500"), ("(2,000+500)%", "25"),
            ("1,234e-2", "12.34"), ("12,345,678", "12345678"),
            ("1,000.", "1000"), (".5+1,000", "1000.5"),
        ]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertEqual(result, dict(ok=True, text=expected, error=""))
                self.assertEqual(calculate(result["text"]), result)

    def test_invalid_grouping_is_never_silently_removed(self):
        for expression in ["1,2", "12,34", "1,2345", "1234,567",
                           "1,,000", ",123", "1,", "1, 000", "1 ,000",
                           "1.2,345", "1e1,000", "1,000,00", "1,000 2",
                           "1,000(2)", "1,000; import os", "1,000/0",
                           "1,000e120", "1,000%%", "1,000" + " " * 124]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])

    def test_percent_postfix(self):
        for expression, expected in [
            ("10%", "0.1"), ("200×10%", "20"), ("200×(1-15%)", "170"),
            ("200+10%", "200.1"), ("(20+5)%", "0.25"), ("-25%", "-0.25"),
            ("50%+25%", "0.75"), ("1/50%", "2"), ("２５％", "0.25"),
            ("1e2%", "1"), ("0%", "0"), ("100%×100%", "1"),
            ("1e-118%", "1E-120"), ("1e120%", "1E+118"),
        ]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertEqual(result, dict(ok=True, text=expected, error=""))
                self.assertEqual(calculate(result["text"]), result)

    def test_percent_rejects_invalid_and_out_of_range(self):
        for expression in ["%", "%10", "10%%", "10%2", "10%(2)", "1+%", "1/0%",
                           "1e-119%", "1e121%", "(1e120*10)%", "10%" + " " * 126]:
            with self.subTest(expression=expression):
                result = calculate(expression)
                self.assertFalse(result["ok"])
                self.assertEqual(result["text"], "")
                self.assertTrue(result["error"])
        self.assertEqual(calculate("1/0%")['error'], "0으로 나눌 수 없습니다.")
        self.assertEqual(calculate("1e-119%")['error'], "계산 범위를 벗어났습니다.")


def reference_luminance(color):
    # The original sRGB formula, evaluated directly rather than through a table.
    channels = [int(color[i:i+2], 16) / 255 for i in (1, 3, 5)]
    linear = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in channels]
    return sum(x * w for x, w in zip(linear, (0.2126, 0.7152, 0.0722)))


class ShellPreferenceReadTests(unittest.TestCase):
    def setUp(self):
        import os
        self.os = os
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / 'settings.json'
        self.path.write_text('{"schemaVersion":5,"flavour":"Mint"}')

    def test_fifo_settings_never_block_native_app(self):
        import subprocess
        import sys
        self.path.unlink()
        self.os.mkfifo(self.path)
        # A real FIFO with no writer. Isolate the old blocking read so a
        # regression fails rather than hanging the entire test suite.
        code = ('import sys; from apps.native.core import shell_preferences; '
                'assert shell_preferences(sys.argv[1], strict=True) is None; '
                'assert shell_preferences(sys.argv[1]) == {}')
        subprocess.run([sys.executable, '-B', '-c', code, str(self.path)],
                       cwd=Path(__file__).resolve().parents[3], check=True, timeout=2)

    def test_regular_symlink_still_follows_theme(self):
        link = self.root / 'linked.json'
        link.symlink_to(self.path)
        self.assertEqual(shell_preferences(link, strict=True), shell_preferences(self.path, strict=True))
        self.assertEqual(shell_preferences(link)['flavour'], 'Mint')
        self.path.unlink()
        self.assertIsNone(shell_preferences(link, strict=True))

    def test_changed_read_is_rejected_without_parsing(self):
        from contextlib import contextmanager
        from unittest.mock import Mock, patch
        from apps.native import core
        path_open, fdopen = Path.open, self.os.fdopen
        original = self.path.read_bytes()

        @contextmanager
        def changing(stream):
            with stream as source:
                def read(size):
                    raw = source.read(size)
                    # The old bytes are valid JSON but no longer current.
                    # Change size as well as contents, without relying on mtime resolution.
                    with path_open(self.path, 'wb') as writer:
                        writer.write(original.replace(b'Mint', b'Lavender'))
                    return raw
                wrapper = Mock(wraps=source)
                wrapper.read.side_effect = read
                yield wrapper

        with patch.object(Path, 'open', lambda path, *a, **kw: changing(path_open(path, *a, **kw))), \
                patch.object(self.os, 'fdopen', lambda fd, *a, **kw: changing(fdopen(fd, *a, **kw))), \
                patch.object(core.json, 'loads', wraps=json.loads) as parse:
            self.assertIsNone(shell_preferences(self.path, strict=True))
            parse.assert_not_called()
        self.assertEqual(shell_preferences(self.path, strict=True)['flavour'], 'Lavender')

    def test_oversized_file_never_opened_for_reading(self):
        from unittest.mock import patch
        with self.path.open('wb') as stream:
            stream.truncate(1024 * 1024 + 1)
        with patch.object(Path, 'open', side_effect=AssertionError('content opened')), \
                patch.object(self.os, 'fdopen', side_effect=AssertionError('content opened')):
            self.assertIsNone(shell_preferences(self.path, strict=True))

    def test_repointed_symlink_is_rejected_then_reloads(self):
        from contextlib import contextmanager
        from unittest.mock import Mock, patch
        other = self.root / 'other.json'
        other.write_text('{"schemaVersion":5,"flavour":"Cream"}')
        link = self.root / 'linked.json'
        link.symlink_to(self.path)
        path_open, fdopen = Path.open, self.os.fdopen

        @contextmanager
        def changing(stream):
            with stream as source:
                def read(size):
                    raw = source.read(size)
                    link.unlink()
                    link.symlink_to(other)
                    return raw
                wrapper = Mock(wraps=source)
                wrapper.read.side_effect = read
                yield wrapper

        with patch.object(Path, 'open', lambda path, *a, **kw: changing(path_open(path, *a, **kw))), \
                patch.object(self.os, 'fdopen', lambda fd, *a, **kw: changing(fdopen(fd, *a, **kw))):
            self.assertIsNone(shell_preferences(link, strict=True))
        self.assertEqual(shell_preferences(link, strict=True)['flavour'], 'Cream')


class ThemeTests(unittest.TestCase):
    def test_luminance_matches_direct_formula_exactly(self):
        import random
        from apps.native.core import luminance
        for value in range(256):
            for color in (f"#{value:02x}0000", f"#00{value:02x}00", f"#0000{value:02x}",
                          "#" + f"{value:02X}" * 3):
                self.assertEqual(luminance(color), reference_luminance(color))
        rng = random.Random(42)
        for _ in range(10000):
            color = f"#{rng.randrange(1 << 24):06x}"
            self.assertEqual(luminance(color), reference_luminance(color))
        for color in (None, [], {}, "#123", "#1234567", "red", "#ABCDEF\n", "#zzzzzz"):
            with self.assertRaises(ValueError):
                luminance(color)

    def test_palette_and_material_match_direct_formula(self):
        import random
        from unittest.mock import patch
        from apps.native import core
        rng = random.Random(42)
        roles = ("window", "view", "card", "controlSurface", "tint", "ink",
                 "muted", "accent", "pressed", "pressedStrong")
        for _ in range(16):
            palette = {role: f"#{rng.randrange(1 << 24):06x}" for role in roles}
            for dark in (False, True):
                for minimum in (4.5, 7):
                    def resolve():
                        colors = accessible_palette(palette, dark, minimum)
                        opacity = [material_opacity(colors[role], (colors["ink"], colors["muted"]))
                                   for role in ("window", "card", "controlSurface")]
                        return colors, opacity
                    with patch.object(core, "luminance", reference_luminance):
                        expected = resolve()
                    self.assertEqual(resolve(), expected)

    def test_palette_reuses_luminance_within_one_resolution(self):
        from unittest.mock import patch
        from apps.native import core
        roles = ("window", "view", "card", "controlSurface", "tint", "ink",
                 "muted", "accent", "pressed", "pressedStrong")
        palette = dict.fromkeys(roles, "#777777")
        with patch.object(core, "luminance", wraps=core.luminance) as measure:
            first = core.accessible_palette(palette, False, 7)
            calls = [call.args[0] for call in measure.call_args_list]
            self.assertEqual(calls.count("#FFFFFF"), 1)
            self.assertEqual(calls.count("#000000"), 1)
            measure.reset_mock()
            self.assertEqual(core.accessible_palette(palette, False, 7), first)
            self.assertGreater(measure.call_count, 0, "cache must not survive a resolution")
        for invalid in ([], {}, None, "red"):
            with self.assertRaises(ValueError):
                core.accessible_palette(dict(palette, window=invalid), False, 7)

    def test_opacity_reuses_ink_luminance_without_changing_result(self):
        from unittest.mock import patch
        from apps.native import core
        with patch.object(core, "luminance", wraps=core.luminance) as measure:
            result = core.material_opacity("#FFFFFF", ("#777777", "#000000"))
            self.assertEqual(result, 0.0)
            self.assertEqual(sum(call.args[0] == "#777777" for call in measure.call_args_list), 1)
        with self.assertRaises(ValueError):
            core.material_opacity("#FFFFFF", ([],))

    def test_shell_preferences_are_read_only_and_whitelisted(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            data = dict(schemaVersion=5, flavour="Mint", appearanceMode="evening",
                        nightStartHour=19, nightEndHour=7, surfaceRoundness=28,
                        reducedMotion=True, motionDessert="jelly", speed=1.5,
                        motionOverrides={"stretch": 1.5, "unknown": {"secret": "private"}},
                        memo="private", weatherLatitude=1, colorMode="custom", customAccent="#00FF00",
                        material="glass", surfaceMaterials={"widget": "jelly", "unknown": "private"},
                        highContrast=True, reduceTransparency=True, textScale=1.2)
            raw = json.dumps(data)
            path.write_text(raw)
            prefs = shell_preferences(path, hour=22)
            self.assertEqual(prefs["flavour"], "Mint")
            self.assertTrue(prefs["dark"])
            self.assertTrue(prefs["reduced_motion"])
            self.assertEqual(prefs["radius"], 28)
            self.assertEqual(prefs["motion_settings"]["motionOverrides"], {"stretch": 1.5})
            self.assertNotIn("private", json.dumps(prefs))
            self.assertEqual(prefs["appearance_settings"]["surfaceMaterials"], {"widget": "jelly"})
            self.assertEqual(prefs["appearance_settings"]["customAccent"], "#00FF00")
            self.assertTrue(prefs["appearance_settings"]["highContrast"])
            self.assertEqual(path.read_text(), raw)
            self.assertFalse(shell_preferences(path, hour=12)["dark"])
            path.write_text('{"schemaVersion": 999}')
            self.assertEqual(shell_preferences(path), {})
            self.assertIsNone(shell_preferences(path, strict=True))
            path.write_text('{"speed": NaN}')
            self.assertEqual(shell_preferences(path), {})

    def test_shell_font_press_and_power_contract(self):
        self.assertEqual(effective_graphics_quality("detail", True, True), "simple")
        self.assertEqual(effective_graphics_quality("detail", False, True), "detail")
        self.assertEqual(effective_graphics_quality("detail", True, False), "detail")
        self.assertEqual(effective_graphics_quality("invalid", False, True), "balanced")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "settings.json"
            path.write_text(json.dumps(dict(useSystemFont=False, pressResponse="tilt",
                pressColorMode="auto", graphicsOnBattery=True)), encoding="utf-8")
            prefs = shell_preferences(path, system_dark=True)
            self.assertTrue(prefs["dark"])
            appearance = prefs["appearance_settings"]
            self.assertEqual(appearance["fontChoice"], "suit")
            self.assertEqual(appearance["pressResponse"], "tilt")
            self.assertEqual(appearance["pressColorMode"], "auto")
            self.assertTrue(appearance["graphicsOnBattery"])
            path.write_text(json.dumps(dict(fontChoice="rounded", useSystemFont=True)), encoding="utf-8")
            self.assertEqual(shell_preferences(path)["appearance_settings"]["fontChoice"], "rounded")

    def test_shader_digest_and_material_contrast_policy(self):
        import hashlib
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "surface-glass.frag"
            binary = root / "surface-glass.frag.qsb"
            stamp = root / "surface-glass.frag.qsb.stamp"
            source.write_bytes(b"source")
            binary.write_bytes(b"binary")
            self.assertFalse(shader_pack_ready(root))
            stamp.write_text(hashlib.sha256(b"source").hexdigest() + "  -\n"
                             + hashlib.sha256(b"binary").hexdigest() + "  -\n")
            self.assertTrue(shader_pack_ready(root))
            binary.write_bytes(b"changed")
            self.assertFalse(shader_pack_ready(root))
            battery = root / "BAT0"
            battery.mkdir()
            (battery / "type").write_text("Battery")
            (battery / "status").write_text("Discharging")
            self.assertTrue(on_battery(root))
        for flavour in FLAVOURS:
            for dark in (False, True):
                t = theme_snapshot(flavour, dark)
                for role in ("window", "card"):
                    value = material_opacity(t[role], (t["ink"], t["muted"]))
                    self.assertGreaterEqual(value, 0)
                    self.assertLessEqual(value, 0.30)
                    for pole in (0, 255):
                        painted = "#" + "".join(f"{round(int(t[role][i:i+2],16)*(1-value)+pole*value):02x}"
                                                for i in (1,3,5))
                        if value:
                            self.assertGreaterEqual(contrast(t["ink"], painted), 4.5)
                            self.assertGreaterEqual(contrast(t["muted"], painted), 4.5)

    def test_accessible_palette_repairs_mixed_tones_without_losing_high_contrast(self):
        backgrounds = ("window", "view", "card", "controlSurface", "tint")
        for flavour in FLAVOURS:
            for dark in (False, True):
                base = theme_snapshot(flavour, dark)
                base.update(controlSurface=base["card"], pressed=base["tint"], pressedStrong=base["accent"])
                for minimum in (4.5, 7):
                    for seed in ("#000000", "#FFFFFF", "#777777", "#FF0000", "#00FF00", "#0000FF"):
                        mixed = dict(base, window=seed, card="#777777", accent=seed,
                                     pressed="#777777", pressedStrong="#888888")
                        original = dict(mixed)
                        repaired = accessible_palette(mixed, dark, minimum)
                        self.assertEqual(mixed, original)
                        for foreground in ("ink", "muted", "accent"):
                            for bg in backgrounds:
                                self.assertGreaterEqual(contrast(repaired[foreground], repaired[bg]), minimum)
                        for fg, bg in (("onAccent", "accent"), ("onPressed", "pressed"),
                                       ("onPressedStrong", "pressedStrong")):
                            self.assertGreaterEqual(contrast(repaired[fg], repaired[bg]), minimum)
                        self.assertEqual(accessible_palette(repaired, dark, minimum), repaired)

    def test_accessible_palette_randomized_regression(self):
        import random
        rng = random.Random(51)
        backgrounds = ("window", "view", "card", "controlSurface", "tint")
        roles = backgrounds + ("accent", "ink", "muted", "pressed", "pressedStrong")
        for dark in (False, True):
            for minimum in (4.5, 7):
                for _ in range(64):
                    original = {key: f"#{rng.randrange(16777216):06X}" for key in roles}
                    repaired = accessible_palette(original, dark, minimum)
                    self.assertEqual(accessible_palette(repaired, dark, minimum), repaired)
                    for foreground in ("ink", "muted", "accent"):
                        for background in backgrounds:
                            self.assertGreaterEqual(contrast(repaired[foreground], repaired[background]), minimum)
                    for fg, bg in (("onAccent", "accent"), ("onPressed", "pressed"),
                                   ("onPressedStrong", "pressedStrong")):
                        self.assertGreaterEqual(contrast(repaired[fg], repaired[bg]), minimum)

    def test_all_palettes(self):
        for flavour in FLAVOURS:
            for dark in (False, True):
                theme = theme_snapshot(flavour, dark)
                self.assertEqual(theme["version"], 1)
                self.assertEqual(theme["target"], 48)
                self.assertEqual(theme["radius"], 16)
                self.assertGreaterEqual(contrast(theme["onAccent"], theme["accent"]), 4.5)
                for surface in ("window", "view", "card", "tint"):
                    self.assertGreaterEqual(contrast(theme["ink"], theme[surface]), 4.5)

    def test_options_and_validation(self):
        for radius in (8, 16, 40):
            self.assertEqual(theme_snapshot(radius=radius, reduced_motion=True)["radius"], radius)
        for options in ({"radius": True}, {"radius": 41}, {"radius": 7}, {"radius": 8.5},
                        {"flavour": "unknown"}, {"dark": "true"}, {"reduced_motion": 1}):
            with self.assertRaises(ValueError):
                theme_snapshot(**options)


if __name__ == "__main__":
    unittest.main()
