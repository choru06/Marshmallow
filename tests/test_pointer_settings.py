# SPDX-License-Identifier: MIT
"""The mouse and touchpad settings helper: what it reads, the only bytes it
edits in compositor.toml, and how a change is checked, confirmed or put back.

No compositor runs here. Its two commands (--check-config and msg reload) are
a stand-in object; the real ones are exercised by the compositor's own tests.
"""

import fcntl
import importlib.util
import io
import json
import os
import re
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell" / "standalone"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("pointer_settings", STANDALONE / "pointer_settings.py")
ps = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ps)

INSTALLED = """# Marshmallow
touchpad_gestures = true

[input]
tap_to_click = true   # 터치패드 탭으로 클릭
natural_scroll = true # 자연스러운 스크롤 방향

[[window_rule]]
app_id = "left_handed = true"
"""


class FakeCompositor:
    """--check-config and msg reload, without a compositor."""

    def __init__(self, accepts=True, reload="confirmed"):
        self.accepts, self.result = accepts, reload
        self.checked, self.reloads = [], 0

    def check(self, fd):
        text = os.pread(fd, ps.MAX_CONFIG_BYTES, 0).decode("utf-8")
        self.checked.append(text)
        return self.accepts(text) if callable(self.accepts) else self.accepts

    def reload(self):
        self.reloads += 1
        result = self.result.pop(0) if isinstance(self.result, list) else self.result
        if isinstance(result, Exception):
            raise result
        return result


class TextTests(unittest.TestCase):
    def test_an_empty_file_shows_the_usual_values_and_says_they_are_not_set(self):
        values, sources = ps.read_settings("")
        self.assertEqual(values, ps.UNSET)
        self.assertEqual(sources["touchpad_gestures"], "default")
        self.assertEqual({sources[key] for key in ps.KEYS if key != "touchpad_gestures"}, {"device"})

    def test_values_are_read_only_from_their_own_table(self):
        values, sources = ps.read_settings(INSTALLED + "\n[other]\nleft_handed = true\naccel_speed = 0.9\n")
        self.assertEqual((values["tap_to_click"], sources["tap_to_click"]), (True, "config"))
        self.assertEqual((values["natural_scroll"], sources["natural_scroll"]), (True, "config"))
        self.assertEqual((values["touchpad_gestures"], sources["touchpad_gestures"]), (True, "config"))
        # The same names in another table, or inside a string, are not ours.
        self.assertEqual((values["left_handed"], sources["left_handed"]), (False, "device"))
        self.assertEqual((values["accel_speed"], sources["accel_speed"]), (0.0, "device"))

    def test_a_value_the_compositor_would_refuse_is_reported_not_used(self):
        text = '[input]\naccel_speed = 3\naccel_profile = "fast"\nleft_handed = "yes"\ntap_to_click = false\n'
        values, sources = ps.read_settings(text)
        for key in ("accel_speed", "accel_profile", "left_handed"):
            self.assertEqual(sources[key], "invalid", key)
            self.assertEqual(values[key], ps.UNSET[key], key)
        self.assertEqual((values["tap_to_click"], sources["tap_to_click"]), (False, "config"))

    def test_profile_names_are_read_the_way_the_compositor_reads_them(self):
        values, sources = ps.read_settings("[input]\naccel_profile = ' Flat '\n")
        self.assertEqual((values["accel_profile"], sources["accel_profile"]), ("flat", "config"))

    def test_an_existing_value_is_replaced_in_place(self):
        edited = ps.edit_text(INSTALLED, {"tap_to_click": False})
        self.assertEqual(edited, INSTALLED.replace("tap_to_click = true ", "tap_to_click = false "))
        self.assertIn("tap_to_click = false   # 터치패드 탭으로 클릭\n", edited)

    def test_a_missing_key_joins_its_table_and_nothing_else_moves(self):
        edited = ps.edit_text(INSTALLED, {"left_handed": True, "accel_speed": -0.35})
        self.assertEqual(edited, INSTALLED.replace(
            "natural_scroll = true # 자연스러운 스크롤 방향\n",
            "natural_scroll = true # 자연스러운 스크롤 방향\nleft_handed = true\naccel_speed = -0.35\n"))
        values, sources = ps.read_settings(edited)
        self.assertEqual((values["left_handed"], values["accel_speed"]), (True, -0.35))
        self.assertEqual((sources["left_handed"], sources["accel_speed"]), ("config", "config"))

    def test_a_file_without_the_table_gets_one_at_the_end(self):
        self.assertEqual(ps.edit_text("", {"natural_scroll": True}), "[input]\nnatural_scroll = true\n")
        text = 'terminal = "foot"\n\n[[bind]]\nkey = "Super+T"'
        edited = ps.edit_text(text, {"accel_profile": "flat"})
        self.assertEqual(edited, text + '\n\n[input]\naccel_profile = "flat"\n')

    def test_a_top_level_key_goes_above_the_first_table_and_its_comment(self):
        text = 'terminal = "foot"\n\n# pointer\n[input]\nleft_handed = false\n'
        edited = ps.edit_text(text, {"touchpad_gestures": False})
        self.assertEqual(edited, 'terminal = "foot"\ntouchpad_gestures = false\n\n# pointer\n[input]\nleft_handed = false\n')
        only_tables = "# pointer\n[input]\nleft_handed = false\n"
        self.assertEqual(ps.edit_text(only_tables, {"touchpad_gestures": False}),
                         "touchpad_gestures = false\n\n" + only_tables)

    def test_line_endings_and_indentation_are_kept(self):
        text = "[input]\r\n  tap_to_click = true\r\n"
        self.assertEqual(ps.edit_text(text, {"tap_to_click": False, "left_handed": True}),
                         "[input]\r\n  tap_to_click = false\r\n  left_handed = true\r\n")

    def test_speeds_are_written_with_two_decimals_and_never_as_minus_zero(self):
        self.assertEqual(ps.validated({"accel_speed": 0.333})["accel_speed"], 0.33)
        self.assertEqual(ps.edit_text("", {"accel_speed": ps.validated({"accel_speed": -0.001})["accel_speed"]}),
                         "[input]\naccel_speed = 0.0\n")
        self.assertEqual(ps.edit_text("", {"accel_speed": 1}), "[input]\naccel_speed = 1.0\n")

    def test_nothing_to_change_returns_the_same_text(self):
        self.assertIs(ps.edit_text(INSTALLED, {}), INSTALLED)

    def test_layouts_it_cannot_edit_exactly_are_refused(self):
        cases = {
            "inline table": "input = { left_handed = true }\n",
            "dotted key": "input.left_handed = true\n",
            "array of tables": "[[input]]\nleft_handed = true\n",
            "table written twice": "[input]\nleft_handed = true\n[output]\n[input]\ntap_to_click = true\n",
            "key written twice": "[input]\nleft_handed = true\nleft_handed = false\n",
            "value over several lines": 'touchpad_gestures = """\ntrue"""\n',
            "not TOML": "[input\nleft_handed = true\n",
        }
        for name, text in cases.items():
            with self.subTest(name):
                with self.assertRaises(ps.PointerError) as refused:
                    ps.edit_text(text, {"left_handed": False, "touchpad_gestures": True})
                self.assertEqual(refused.exception.code, "unsupported-layout")

    def test_text_that_only_looks_like_a_setting_is_left_alone(self):
        text = 'note = """\n[input]\nleft_handed = true\n"""\nlist = [\n  "tap_to_click = false",\n]\n'
        values, sources = ps.read_settings(text)
        self.assertEqual(sources["left_handed"], "device")
        edited = ps.edit_text(text, {"left_handed": True})
        self.assertEqual(edited, text + "\n[input]\nleft_handed = true\n")


class RuleTests(unittest.TestCase):
    def after(self, **changes):
        return dict(ps.DEFAULTS, **changes)

    def test_changes_that_can_strand_the_pointer_ask_for_confirmation(self):
        before = dict(ps.DEFAULTS)
        self.assertEqual(ps.guarded(before, self.after(left_handed=True)), ["left_handed"])
        self.assertEqual(ps.guarded(self.after(left_handed=True), before), ["left_handed"])
        self.assertEqual(ps.guarded(before, self.after(tap_to_click=False)), ["tap_to_click"])
        self.assertEqual(ps.guarded(before, self.after(accel_speed=-0.8)), ["accel_speed"])
        self.assertEqual(ps.guarded(before, self.after(accel_speed=1.0)), ["accel_speed"])
        self.assertEqual(ps.guarded(self.after(accel_speed=0.9), self.after(accel_speed=-0.9)), ["accel_speed"])
        self.assertEqual(ps.guarded(self.after(accel_speed=-0.9), self.after(accel_speed=-0.9, accel_profile="flat")),
                         ["accel_profile"])

    def test_ordinary_changes_do_not(self):
        before = dict(ps.DEFAULTS)
        for change in ({"natural_scroll": False}, {"disable_while_typing": False}, {"touchpad_gestures": False},
                       {"accel_speed": 0.75}, {"accel_speed": -0.75}, {"accel_profile": "flat"}):
            self.assertEqual(ps.guarded(before, self.after(**change)), [], change)
        # Turning tap to click on, or moving away from an extreme, is always safe.
        self.assertEqual(ps.guarded(self.after(tap_to_click=False), before), [])
        self.assertEqual(ps.guarded(self.after(accel_speed=-1.0), self.after(accel_speed=-0.9)), [])

    def test_requests_are_checked_before_anything_is_read(self):
        self.assertEqual(ps.validated({"left_handed": True, "accel_speed": 1, "accel_profile": "flat"}),
                         {"left_handed": True, "accel_speed": 1.0, "accel_profile": "flat"})
        refused = {
            "invalid-request": [None, [], {}, "left_handed"],
            "unknown-setting": [{"scroll_factor": 2}, {"input": {}}],
            "invalid-value": [{"left_handed": 1}, {"left_handed": "true"}, {"accel_speed": True},
                              {"accel_speed": 1.01}, {"accel_speed": float("nan")}, {"accel_speed": "0.5"},
                              {"accel_profile": "Flat"}, {"accel_profile": None}],
        }
        for code, requests in refused.items():
            for request in requests:
                with self.subTest(request=repr(request)):
                    with self.assertRaises(ps.PointerError) as error:
                        ps.validated(request)
                    self.assertEqual(error.exception.code, code)

    def test_the_command_line_takes_only_its_three_forms(self):
        revision = "a" * 64
        self.assertEqual(ps.parse_arguments(["get"]), ("get", None, None, False))
        self.assertEqual(ps.parse_arguments(["set", '{"left_handed": true}', "--expected", revision, "--interactive"]),
                         ("set", {"left_handed": True}, revision, True))
        self.assertEqual(ps.parse_arguments(["reset", "--expected", "missing"]),
                         ("reset", ps.DEFAULTS, "missing", False))
        for argv in ([], ["get", "--interactive"], ["get", "--expected", "missing"], ["set"],
                     ["set", "{}"], ["set", '{"left_handed": true, "left_handed": false}'],
                     ["set", '{"accel_speed": NaN}'], ["set", "not json"], ["reset", "now"],
                     ["set", '{"left_handed": true}', "--expected", "latest"],
                     ["set", '{"left_handed": true}', "--expected"],
                     ["set", '{"left_handed": true' + " " * ps.MAX_REQUEST_CHARS + "}"]):
            with self.subTest(argv=argv):
                with self.assertRaises(ps.PointerError) as error:
                    ps.parse_arguments(argv)
                self.assertEqual(error.exception.code, "invalid-request")
        with self.assertRaises(ps.PointerError) as error:
            ps.parse_arguments(["set", '{"speed": 1}'])
        self.assertEqual(error.exception.code, "unknown-setting")

    def test_only_a_keep_line_in_time_keeps_a_change(self):
        def decided(data, close=True, seconds=5):
            reader, writer = os.pipe()
            try:
                os.write(writer, data)
                if close:
                    os.close(writer)
                    writer = None
                return ps._decision(seconds, reader)
            finally:
                os.close(reader)
                if writer is not None:
                    os.close(writer)
        self.assertEqual(decided(b"KEEP\n"), "keep")
        self.assertEqual(decided(b"KEEP\r\n"), "keep")
        self.assertEqual(decided(b"REVERT\n"), "requested")
        self.assertEqual(decided(b"keep\n"), "requested")
        self.assertEqual(decided(b"KEEP"), "closed")
        self.assertEqual(decided(b""), "closed")
        self.assertEqual(decided(b"K" * 80), "requested")
        self.assertEqual(decided(b"KEEP", close=False, seconds=0.05), "timeout")

    def test_the_file_is_the_one_the_compositor_reads(self):
        self.assertEqual(ps.config_path({"XDG_CONFIG_HOME": "/c", "HOME": "/h"}), Path("/c/marshmallow/compositor.toml"))
        self.assertEqual(ps.config_path({"XDG_CONFIG_HOME": "relative", "HOME": "/h"}),
                         Path("/h/.config/marshmallow/compositor.toml"))
        self.assertEqual(ps.config_path({"HOME": "/h"}), Path("/h/.config/marshmallow/compositor.toml"))
        with self.assertRaises(ps.PointerError) as error:
            ps.config_path({"HOME": "home"})
        self.assertEqual(error.exception.code, "no-config-home")


class SourceTests(unittest.TestCase):
    """The helper repeats a few facts of other files; they must not drift."""

    def test_limits_match_the_compositor(self):
        source = (ROOT / "compositor" / "src" / "input_config.rs").read_text(encoding="utf-8")
        profiles = re.findall(r'^\s*"([a-z]+)" => Ok\(Self::[A-Za-z]+\),$', source.split("impl AccelProfile", 1)[1]
                              .split("\n}\n", 1)[0], re.MULTILINE)
        self.assertEqual(sorted(profiles), sorted(ps.ACCEL_PROFILES))
        low, high = re.search(r"!\((-?[0-9.]+)\.\.=(-?[0-9.]+)\)\.contains\(&speed\)", source).groups()
        self.assertEqual((float(low), float(high)), ps.ACCEL_SPEED_RANGE)
        for key, (table, kind) in ps.KEYS.items():
            if table == "input":
                rust = {"bool": "Option<bool>", "speed": "Option<f64>", "profile": "Option<AccelProfile>"}[kind]
                self.assertRegex(source, r"pub %s: %s," % (key, re.escape(rust)))
        config = (ROOT / "compositor" / "src" / "config.rs").read_text(encoding="utf-8")
        self.assertRegex(config, r"pub touchpad_gestures: bool,")
        self.assertRegex(config, r"\n\s*touchpad_gestures: true,")
        size = re.search(r"const MAX_CONFIG_BYTES: u64 = ([0-9 *]+);", config).group(1)
        product = 1
        for factor in size.split("*"):
            product *= int(factor)
        self.assertEqual(product, ps.MAX_CONFIG_BYTES)

    def test_defaults_are_what_a_new_install_writes(self):
        for name in ("install_compositor.py", "session_profile.py"):
            text = (STANDALONE / name).read_text(encoding="utf-8")
            for key in ("tap_to_click", "natural_scroll"):
                self.assertIn(key + " = " + ("true" if ps.DEFAULTS[key] else "false"), text, name)
        self.assertEqual(set(ps.DEFAULTS), set(ps.KEYS))
        self.assertEqual(set(ps.UNSET), set(ps.KEYS))
        self.assertEqual(ps.validated(ps.DEFAULTS), ps.DEFAULTS)


class FileTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.home = Path(self.directory.name)
        self.environ = {"XDG_CONFIG_HOME": str(self.home), "HOME": str(self.home)}
        self.path = self.home / "marshmallow" / "compositor.toml"

    def write(self, text, mode=0o600):
        self.path.parent.mkdir(mode=0o700, exist_ok=True)
        self.path.write_text(text, encoding="utf-8")
        self.path.chmod(mode)

    def run_change(self, changes, compositor=None, expected=None, interactive=False, decide=None, environ=None):
        compositor = compositor or FakeCompositor()
        out = io.StringIO()
        status = ps.change(ps.validated(changes), expected, interactive, environ=environ or self.environ,
                           compositor=compositor, out=out, decide=decide or self.fail)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        return status, events, compositor

    def leftovers(self):
        return sorted(entry.name for entry in self.path.parent.iterdir() if entry.name != self.path.name)

    def test_a_missing_file_can_be_changed_and_reads_as_unset(self):
        reply = ps.current(self.environ, FakeCompositor())
        self.assertEqual(reply["ok"], True)
        self.assertEqual((reply["writable"], reply["reason"], reply["revision"], reply["accepted"]),
                         (True, "", "missing", True))
        self.assertEqual(reply["values"], ps.UNSET)
        self.assertEqual(reply["path"], str(self.path))
        self.assertFalse(self.path.parent.exists(), "looking creates nothing")

    def test_reading_says_what_the_file_holds_and_whether_the_compositor_takes_it(self):
        self.write(INSTALLED)
        compositor = FakeCompositor()
        reply = ps.current(self.environ, compositor)
        self.assertEqual((reply["writable"], reply["accepted"]), (True, True))
        self.assertEqual(compositor.checked, [INSTALLED])
        self.assertEqual(reply["revision"], ps._revision(INSTALLED.encode()))
        self.assertEqual(reply["sources"]["tap_to_click"], "config")
        self.assertEqual(ps.current(self.environ, FakeCompositor(accepts=False))["accepted"], False)
        self.assertIsNone(ps.current(self.environ, None)["accepted"], "no compositor to ask")
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_reading_explains_why_a_file_cannot_be_changed_here(self):
        self.write("input = { left_handed = true }\n")
        reply = ps.current(self.environ, FakeCompositor())
        self.assertEqual((reply["writable"], reply["reason"], reply["revision"]), (False, "unsupported-layout", ""))
        self.assertEqual(set(reply["sources"].values()), {"unknown"})

        self.write(INSTALLED)
        safe = ps.current(dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"), FakeCompositor())
        self.assertEqual((safe["writable"], safe["reason"]), (False, "safe-mode"))
        self.assertEqual(safe["values"]["tap_to_click"], True, "the file is still shown")

        self.path.unlink()
        target = self.home / "elsewhere.toml"
        target.write_text(INSTALLED, encoding="utf-8")
        self.path.symlink_to(target)
        linked = ps.current(self.environ, FakeCompositor())
        self.assertEqual((linked["writable"], linked["reason"]), (False, "symlink"))

        self.path.unlink()
        self.path.write_bytes(b"[input]\nleft_handed = \xff\n")
        self.assertEqual(ps.current(self.environ, FakeCompositor())["reason"], "unsupported-file")

    def test_a_plain_change_is_checked_written_and_reloaded(self):
        self.write(INSTALLED, mode=0o640)
        revision = ps._revision(INSTALLED.encode())
        status, events, compositor = self.run_change({"natural_scroll": False}, expected=revision)
        expected = INSTALLED.replace("natural_scroll = true ", "natural_scroll = false ")
        self.assertEqual(status, 0)
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["ok"], events[0]["event"], events[0]["reload"]), (True, "applied", "confirmed"))
        self.assertEqual(events[0]["values"]["natural_scroll"], False)
        self.assertEqual(events[0]["revision"], ps._revision(expected.encode()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), expected)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640, "the file keeps its mode")
        self.assertEqual(compositor.checked, [expected], "the staged file is checked before it replaces the old one")
        self.assertEqual(compositor.reloads, 1)
        self.assertEqual(self.leftovers(), [])

    def test_the_first_change_creates_a_private_file(self):
        status, events, _ = self.run_change({"natural_scroll": True}, expected="missing")
        self.assertEqual((status, events[0]["event"]), (0, "applied"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[input]\nnatural_scroll = true\n")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_file_that_changed_since_it_was_read_is_left_alone(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"natural_scroll": False}, expected="missing")
        self.assertEqual((status, events), (1, [{"ok": False, "event": "failed", "error": "conflict"}]))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))

    def test_a_config_the_compositor_refuses_never_replaces_the_file(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"natural_scroll": False}, FakeCompositor(accepts=False))
        self.assertEqual((status, events[-1]["error"]), (1, "config-rejected"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual(compositor.reloads, 0)
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_that_fails_puts_the_old_file_back(self):
        self.write(INSTALLED)
        status, events, _ = self.run_change({"natural_scroll": False},
                                            FakeCompositor(reload=ps.PointerError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_that_fails_on_a_new_file_removes_it_again(self):
        status, events, _ = self.run_change({"natural_scroll": True},
                                            FakeCompositor(reload=ps.PointerError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        self.assertFalse(self.path.exists())
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_nobody_confirmed_leaves_values_the_compositor_can_apply_again(self):
        self.write(INSTALLED)
        compositor = FakeCompositor(reload=[ps.PointerError("reload-timeout"), "confirmed"])
        status, events, _ = self.run_change({"left_handed": True, "natural_scroll": False}, compositor,
                                            interactive=True)
        self.assertEqual((status, events[-1]["error"]), (1, "reload-timeout"))
        text = self.path.read_text(encoding="utf-8")
        values, sources = ps.read_settings(text)
        # The earlier values, written out: an absent key would leave a device as the failed reload left it.
        self.assertEqual((values["left_handed"], sources["left_handed"]), (False, "config"))
        self.assertEqual((values["natural_scroll"], sources["natural_scroll"]), (True, "config"))
        self.assertEqual(compositor.reloads, 2)

    def test_a_risky_change_is_refused_without_a_way_to_confirm_it(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"left_handed": True})
        self.assertEqual((status, events), (1, [{"ok": False, "event": "failed", "error": "confirm-required"}]))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))

    def test_a_risky_change_stays_only_when_it_is_kept(self):
        self.write(INSTALLED)
        asked = []
        status, events, compositor = self.run_change({"left_handed": True}, interactive=True,
                                                     decide=lambda seconds: asked.append(seconds) or "keep")
        self.assertEqual(status, 0)
        self.assertEqual([event["event"] for event in events], ["pending", "kept"])
        self.assertEqual((events[0]["seconds"], events[0]["guard"], asked), (ps.CONFIRM_SECONDS, ["left_handed"], [10]))
        self.assertEqual(events[0]["values"]["left_handed"], True)
        self.assertEqual(events[1]["revision"], events[0]["revision"])
        self.assertEqual(ps.read_settings(self.path.read_text(encoding="utf-8"))[0]["left_handed"], True)
        self.assertEqual(compositor.reloads, 1)

    def test_a_risky_change_goes_back_by_itself(self):
        self.write(INSTALLED)
        for cause in ("timeout", "closed", "requested"):
            with self.subTest(cause):
                self.write(INSTALLED)
                status, events, compositor = self.run_change({"left_handed": True, "accel_speed": 0.9},
                                                             interactive=True, decide=lambda seconds: cause)
                self.assertEqual(status, 0)
                self.assertEqual([event["event"] for event in events], ["pending", "reverted"])
                self.assertEqual(events[0]["guard"], ["left_handed", "accel_speed"])
                self.assertEqual(events[1]["cause"], cause)
                self.assertEqual((events[1]["values"]["left_handed"], events[1]["values"]["accel_speed"]), (False, 0.0))
                text = self.path.read_text(encoding="utf-8")
                self.assertEqual(events[1]["revision"], ps._revision(text.encode()))
                # Written out, so the reload really moves the devices back.
                self.assertIn("left_handed = false\n", text)
                self.assertIn("accel_speed = 0.0\n", text)
                self.assertIn("tap_to_click = true   # 터치패드 탭으로 클릭\n", text)
                self.assertEqual(compositor.reloads, 2)
                self.assertEqual(self.leftovers(), [])

    def test_a_revert_that_cannot_reload_says_so(self):
        self.write(INSTALLED)
        compositor = FakeCompositor(reload=["confirmed", ps.PointerError("reload-failed")])
        status, events, _ = self.run_change({"tap_to_click": False}, compositor, interactive=True,
                                            decide=lambda seconds: "timeout")
        self.assertEqual(status, 1)
        self.assertEqual([event["event"] for event in events], ["pending", "failed"])
        self.assertEqual(events[1]["error"], "revert-failed")
        self.assertEqual(ps.read_settings(self.path.read_text(encoding="utf-8"))[0]["tap_to_click"], True,
                         "the file itself is back")

    def test_reset_writes_every_default(self):
        self.write('[input]\nleft_handed = true\naccel_speed = -0.5\naccel_profile = "flat"\n')
        status, events, _ = self.run_change(ps.DEFAULTS, interactive=True, decide=lambda seconds: "keep")
        self.assertEqual(status, 0)
        self.assertEqual(events[0]["guard"], ["left_handed"])
        values, sources = ps.read_settings(self.path.read_text(encoding="utf-8"))
        self.assertEqual(values, ps.DEFAULTS)
        self.assertEqual(set(sources.values()), {"config"})

    def test_safe_mode_and_a_second_writer_are_refused(self):
        self.write(INSTALLED)
        status, events, _ = self.run_change({"natural_scroll": False},
                                            environ=dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"))
        self.assertEqual((status, events[-1]["error"]), (1, "safe-mode"))
        holder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status, events, _ = self.run_change({"natural_scroll": False})
            self.assertEqual((status, events[-1]["error"]), (1, "busy"))
        finally:
            os.close(holder)
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_a_file_that_is_not_plainly_the_users_is_refused(self):
        target = self.home / "elsewhere.toml"
        target.write_text(INSTALLED, encoding="utf-8")
        self.path.parent.mkdir()
        self.path.symlink_to(target)
        status, events, _ = self.run_change({"natural_scroll": False})
        self.assertEqual((status, events[-1]["error"]), (1, "symlink"))
        self.assertEqual(target.read_text(encoding="utf-8"), INSTALLED)
        self.path.unlink()
        self.write(INSTALLED)
        os.link(self.path, self.home / "second-name.toml")
        status, events, _ = self.run_change({"natural_scroll": False})
        self.assertEqual((status, events[-1]["error"]), (1, "unsupported-file"))

    def test_the_command_prints_one_json_line(self):
        self.write(INSTALLED)
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ps.Compositor, "find",
                side_effect=ps.PointerError("compositor-unavailable")), redirect_stdout(out):
            self.assertEqual(ps.main(["get"]), 0)
            self.assertEqual(ps.main(["set", "{}"]), 2)
            # Without a compositor nothing is written.
            self.assertEqual(ps.main(["set", '{"natural_scroll": false}']), 1)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 3)
        self.assertEqual((lines[0]["ok"], lines[0]["writable"], lines[0]["accepted"]), (True, True, None))
        self.assertEqual(lines[1], {"ok": False, "event": "failed", "error": "invalid-request"})
        self.assertEqual(lines[2], {"ok": False, "event": "failed", "error": "compositor-unavailable"})
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)


if __name__ == "__main__":
    unittest.main()
