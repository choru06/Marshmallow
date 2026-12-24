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


# Two more entries, as a user with a pen display and a mouse would have them.
MOUSE = "Logitech USB Optical Mouse"
PAD = "ELAN0001:00 04F3:3140 Touchpad"
ENTRIES = INSTALLED + """
# 펜은 노트북 화면에
[[input_device]]
name = "Wacom Pen"   # libinput list-devices
map_to_output = "eDP-1"

[[input_device]]
name = "*"
map_to_output = "DP-1"
"""
MOUSE_ENTRY = '\n[[input_device]]\nname = "' + MOUSE + '"\n'
# What a session without libinput devices answers.
NO_DEVICES = {"ok": True, "devices": []}


class FakeCompositor:
    """--check-config, msg reload and msg input-devices, without a compositor."""

    def __init__(self, accepts=True, reload="confirmed", devices=NO_DEVICES):
        self.accepts, self.result = accepts, reload
        self.checked, self.reloads = [], 0
        self.devices = devices

    def input_devices(self):
        if isinstance(self.devices, Exception):
            raise self.devices
        return self.devices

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


class DeviceTextTests(unittest.TestCase):
    """One device's settings live in its own [[input_device]] entry."""

    def refused(self, code, call, *args):
        with self.assertRaises(ps.PointerError) as error:
            call(*args)
        self.assertEqual(error.exception.code, code)

    def test_a_device_reads_its_entry_over_the_input_table(self):
        text = ENTRIES + MOUSE_ENTRY + "natural_scroll = false\naccel_speed = -0.5\n"
        values, sources, overrides = ps.read_device_settings(text, MOUSE)
        self.assertEqual(overrides, ["natural_scroll", "accel_speed"])
        self.assertEqual((values["natural_scroll"], sources["natural_scroll"]), (False, "config"))
        self.assertEqual((values["accel_speed"], sources["accel_speed"]), (-0.5, "config"))
        # What the entry does not state is what [input] says, or the usual value.
        self.assertEqual((values["tap_to_click"], sources["tap_to_click"]), (True, "config"))
        self.assertEqual((values["left_handed"], sources["left_handed"]), (False, "device"))
        self.assertEqual((values["touchpad_gestures"], sources["touchpad_gestures"]), (True, "config"))
        # Another device, one without an entry and the entry for every device follow [input].
        for name in ("Wacom Pen", PAD, "logitech usb optical mouse"):
            with self.subTest(name):
                values, sources, overrides = ps.read_device_settings(text, name)
                self.assertEqual(overrides, [])
                self.assertEqual((values, sources), ps.read_settings(text))
        # Reading for every device is unchanged by the entries.
        self.assertEqual(ps.read_settings(text), ps.read_settings(INSTALLED))

    def test_the_name_is_matched_the_way_the_compositor_matches_it(self):
        for line in ('name = "Mouse"', "name = 'Mouse'", 'name = "  Mouse "', '"name" = "Mouse"   # mine',
                     'name = "Mo\\u0075se"'):
            with self.subTest(line):
                text = "[[input_device]]\n" + line + "\nleft_handed = true\n"
                values, sources, overrides = ps.read_device_settings(text, "Mouse")
                self.assertEqual((values["left_handed"], overrides), (True, ["left_handed"]))
        text = '[[input_device]]\nname = "Mouse 2"\nleft_handed = true\n'
        self.assertEqual(ps.read_device_settings(text, "Mouse")[2], [])
        self.assertEqual(ps.read_device_settings(text, "Mouse 2")[2], ["left_handed"])

    def test_the_first_setting_of_a_device_adds_an_entry_at_the_end(self):
        edited = ps.edit_device_text(ENTRIES, MOUSE, {"natural_scroll": False})
        self.assertEqual(edited, ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n")
        both = ps.edit_device_text(ENTRIES, MOUSE, {"accel_profile": "flat", "left_handed": True, "accel_speed": 0.5})
        self.assertEqual(both, ENTRIES + MOUSE_ENTRY + 'left_handed = true\naccel_speed = 0.5\naccel_profile = "flat"\n')
        self.assertEqual(ps.edit_device_text("", MOUSE, {"tap_to_click": True}),
                         MOUSE_ENTRY[1:] + "tap_to_click = true\n")
        self.assertEqual(ps.edit_device_text("[input]\nleft_handed = false", MOUSE, {"left_handed": True}),
                         "[input]\nleft_handed = false\n" + MOUSE_ENTRY + "left_handed = true\n")
        self.assertEqual(ps.edit_device_text("# note\n\n", MOUSE, {"left_handed": True}),
                         "# note\n\n" + MOUSE_ENTRY[1:] + "left_handed = true\n")
        windows = "[input]\r\nleft_handed = false\r\n"
        self.assertEqual(ps.edit_device_text(windows, MOUSE, {"left_handed": True}),
                         windows + (MOUSE_ENTRY + "left_handed = true\n").replace("\n", "\r\n"))
        # [input] itself is never written for one device.
        self.assertNotIn("[input]", ps.edit_device_text("", MOUSE, {"natural_scroll": True}))

    def test_an_entry_is_edited_in_place_and_nothing_else_moves(self):
        text = ENTRIES + MOUSE_ENTRY + "  natural_scroll = false   # 휠은 그대로\n  map_to_output = \"DP-2\"\n\n[other]\nx = 1\n"
        edited = ps.edit_device_text(text, MOUSE, {"natural_scroll": True})
        self.assertEqual(edited, text.replace("natural_scroll = false   # 휠", "natural_scroll = true   # 휠"))
        # A new key goes under the entry's last key, indented like it.
        added = ps.edit_device_text(text, MOUSE, {"left_handed": True, "natural_scroll": True})
        self.assertEqual(added, edited.replace('  map_to_output = "DP-2"\n', '  map_to_output = "DP-2"\n  left_handed = true\n'))
        # The pen's entry takes a setting without losing its output or its comments.
        pen = ps.edit_device_text(ENTRIES, "Wacom Pen", {"left_handed": True})
        self.assertEqual(pen, ENTRIES.replace('map_to_output = "eDP-1"\n', 'map_to_output = "eDP-1"\nleft_handed = true\n'))
        self.assertIs(ps.edit_device_text(text, MOUSE, {}), text)
        # An entry that ends the file without a line ending.
        bare = '[[input_device]]\nname = "m"'
        self.assertEqual(ps.edit_device_text(bare, "m", {"left_handed": True}), bare + "\nleft_handed = true\n")
        # Same key names elsewhere are not this device's.
        other = '[[input_device]]\nname = "n"\nleft_handed = false\n' + MOUSE_ENTRY + "left_handed = false\n"
        self.assertEqual(ps.edit_device_text(other, MOUSE, {"left_handed": True}),
                         '[[input_device]]\nname = "n"\nleft_handed = false\n' + MOUSE_ENTRY + "left_handed = true\n")
        self.assertEqual(ps.edit_device_text(other, "n", {"left_handed": True}),
                         '[[input_device]]\nname = "n"\nleft_handed = true\n' + MOUSE_ENTRY + "left_handed = false\n")

    def test_removing_takes_the_key_and_then_the_entry(self):
        one = ENTRIES + MOUSE_ENTRY + "natural_scroll = false\nleft_handed = true\n"
        self.assertEqual(ps.edit_device_text(one, MOUSE, {}, ["left_handed"]),
                         ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n")
        # Nothing but the name left: the entry goes, and the file is what it was.
        self.assertEqual(ps.edit_device_text(one, MOUSE, {}, ps.DEVICE_KEYS), ENTRIES)
        self.assertEqual(ps.edit_device_text(ps.edit_device_text("", MOUSE, {"left_handed": True}), MOUSE, {},
                                             ["left_handed"]), "")
        # An entry that maps the device to an output stays, without the settings.
        pen = ENTRIES.replace('map_to_output = "eDP-1"\n', 'left_handed = true # 왼손\nmap_to_output = "eDP-1"\n')
        self.assertEqual(ps.edit_device_text(pen, "Wacom Pen", {}, ps.DEVICE_KEYS), ENTRIES)
        # In the middle of the file, with its neighbours left as they are.
        middle = INSTALLED + MOUSE_ENTRY + 'accel_profile = "flat"\n\n[[input_device]]\nname = "*"\nmap_to_output = "DP-1"\n'
        self.assertEqual(ps.edit_device_text(middle, MOUSE, {}, ps.DEVICE_KEYS),
                         INSTALLED + '\n[[input_device]]\nname = "*"\nmap_to_output = "DP-1"\n')
        first = MOUSE_ENTRY[1:] + "left_handed = true\n\n[input]\ntap_to_click = true\n"
        self.assertEqual(ps.edit_device_text(first, MOUSE, {}, ps.DEVICE_KEYS), "[input]\ntap_to_click = true\n")
        # A comment inside the entry is not the helper's to delete.
        noted = INSTALLED + "\n[[input_device]]\n# 사무실 마우스\nname = \"m\"\nleft_handed = true\n"
        self.assertEqual(ps.edit_device_text(noted, "m", {}, ps.DEVICE_KEYS), INSTALLED + "\n# 사무실 마우스\n")
        # Nothing to remove changes nothing, and a name alone is not removed.
        self.assertIs(ps.edit_device_text(ENTRIES, MOUSE, {}, ps.DEVICE_KEYS), ENTRIES)
        alone = ENTRIES + MOUSE_ENTRY
        self.assertIs(ps.edit_device_text(alone, MOUSE, {}, ps.DEVICE_KEYS), alone)
        # A key that is also written is kept.
        self.assertEqual(ps.edit_device_text(one, MOUSE, {"left_handed": False}, ps.DEVICE_KEYS),
                         ENTRIES + MOUSE_ENTRY + "left_handed = false\n")

    def test_names_that_need_escaping_are_written_and_found_again(self):
        for name in ('Odd "name"', "back\\slash", "it's", "a # b", "키보드 겸 마우스", "[[input_device]]", "x = 1",
                     "n" * ps.MAX_DEVICE_NAME_BYTES):
            with self.subTest(name):
                edited = ps.edit_device_text(ENTRIES, name, {"left_handed": True})
                self.assertTrue(edited.startswith(ENTRIES))
                self.assertEqual(ps.tomllib.loads(edited)["input_device"][-1], {"name": name, "left_handed": True})
                self.assertEqual(ps.read_device_settings(edited, name)[2], ["left_handed"])
                again = ps.edit_device_text(edited, name, {"left_handed": False})
                self.assertEqual(len(ps.tomllib.loads(again)["input_device"]), 3, "the same entry, not a second one")
                self.assertEqual(ps.edit_device_text(again, name, {}, ["left_handed"]), ENTRIES)
        self.assertEqual(ps._quoted('a"b\\c'), '"a\\"b\\\\c"')
        self.assertEqual(ps._string(ps._quoted('a"b\\c')), 'a"b\\c')

    def test_a_layout_it_cannot_follow_is_refused_for_that_device_only(self):
        twice = MOUSE_ENTRY + "left_handed = true\n" + MOUSE_ENTRY + "natural_scroll = true\n"
        layouts = {
            "two entries of one name": twice,
            "the name padded once": MOUSE_ENTRY + '\n[[input_device]]\nname = " ' + MOUSE + ' "\n',
            "a key stated twice": MOUSE_ENTRY + "left_handed = true\nleft_handed = false\n",
            "a value over several lines": MOUSE_ENTRY + 'accel_profile = """\nflat"""\n',
            "a dotted key": MOUSE_ENTRY + "left_handed.x = true\n",
            "a single table": '[input_device]\nname = "m"\n',
            "a table inside an entry": MOUSE_ENTRY + "[input_device.more]\nx = 1\n",
            "a name that is no string": "[[input_device]]\nname = 5\n",
            "a name over several lines": '[[input_device]]\nname = """\nm"""\n',
            "a name stated twice": '[[input_device]]\nname = "a"\nname = "b"\n',
            "a key that is not one": "[[input_device]]\n= 1\n",
        }
        layouts = {label: INSTALLED + text for label, text in layouts.items()}
        layouts["an array of entries"] = 'input_device = [{ name = "m" }]\n' + INSTALLED
        for label, text in layouts.items():
            with self.subTest(label):
                self.refused("unsupported-layout", ps.read_device_settings, text, MOUSE)
                self.refused("unsupported-layout", ps.edit_device_text, text, MOUSE, {"left_handed": True})
                # Reading the settings for every device does not depend on the entries.
                self.assertEqual(ps.read_settings(text), ps.read_settings(INSTALLED))
                try:
                    ps.tomllib.loads(text)
                except ps.tomllib.TOMLDecodeError:
                    # A file no TOML parser reads is not edited at all, as before.
                    self.refused("unsupported-layout", ps.edit_text, text, {"left_handed": True})
                else:
                    self.assertIn("\nleft_handed = true\n", ps.edit_text(text, {"left_handed": True}))
        # What is wrong with another device's entry is the compositor's to refuse.
        for text in (twice, MOUSE_ENTRY + "left_handed.x = true\n", MOUSE_ENTRY + 'accel_profile = """\nflat"""\n'):
            edited = ps.edit_device_text(INSTALLED + text, PAD, {"tap_to_click": False})
            self.assertEqual(edited, INSTALLED + text + '\n[[input_device]]\nname = "' + PAD + '"\ntap_to_click = false\n')
        # An invalid value in the entry is shown as such and can be replaced.
        wrong = INSTALLED + MOUSE_ENTRY + "accel_speed = 7\nleft_handed = \"no\"\n"
        values, sources, overrides = ps.read_device_settings(wrong, MOUSE)
        self.assertEqual((sources["accel_speed"], sources["left_handed"]), ("invalid", "invalid"))
        self.assertEqual((values["accel_speed"], values["left_handed"]), (0.0, False))
        self.assertEqual(overrides, ["left_handed", "accel_speed"])
        self.assertEqual(ps.edit_device_text(wrong, MOUSE, {"accel_speed": 0.5}),
                         INSTALLED + MOUSE_ENTRY + "accel_speed = 0.5\nleft_handed = \"no\"\n")
        self.assertEqual(ps.edit_device_text(wrong, MOUSE, {}, ps.DEVICE_KEYS), INSTALLED)

    def test_only_a_name_an_entry_can_match_is_taken(self):
        for name in ("m", MOUSE, PAD, "마우스", "a b", "n" * ps.MAX_DEVICE_NAME_BYTES, "é" * (ps.MAX_DEVICE_NAME_BYTES // 2)):
            self.assertEqual(ps._device_name(name), name)
        for name in ("", " ", " m", "m ", "m\t", "*", "a\nb", "a\x00b", "a\x7fb", "a\x85b", "\udcff",
                     "n" * (ps.MAX_DEVICE_NAME_BYTES + 1), "é" * (ps.MAX_DEVICE_NAME_BYTES // 2 + 1), None, 5, b"m"):
            with self.subTest(name=repr(name)):
                self.refused("invalid-request", ps._device_name, name)

    def test_the_command_line_names_a_device_or_lists_them(self):
        revision = "b" * 64
        self.assertEqual(ps.parse_command(["get"]), ("get", None, None, False, None))
        self.assertEqual(ps.parse_command(["get", "--device", MOUSE]), ("get", None, None, False, MOUSE))
        self.assertEqual(ps.parse_command(["--device", MOUSE, "get"]), ("get", None, None, False, MOUSE))
        self.assertEqual(ps.parse_command(["set", '{"left_handed": true}', "--expected", revision, "--interactive",
                                           "--device", MOUSE]), ("set", {"left_handed": True}, revision, True, MOUSE))
        self.assertEqual(ps.parse_command(["set", '{"left_handed": true}']), ("set", {"left_handed": True}, None, False, None))
        # For every device reset writes the defaults; for one it removes its settings.
        self.assertEqual(ps.parse_command(["reset", "--expected", "missing"]), ("reset", ps.DEFAULTS, "missing", False, None))
        self.assertEqual(ps.parse_command(["reset", "--device", MOUSE, "--interactive"]), ("reset", None, None, True, MOUSE))
        self.assertEqual(ps.parse_command(["devices"]), ("devices", None, None, False, None))
        # A device may be named like an option.
        self.assertEqual(ps.parse_command(["get", "--device", "--device"]), ("get", None, None, False, "--device"))
        self.assertEqual(ps.parse_command(["reset", "--device", "--interactive"]), ("reset", None, None, False, "--interactive"))
        for argv in ([], ["get", "--device"], ["get", "--device", ""], ["get", "--device", "*"],
                     ["get", "--device", " m"], ["get", "--device", "a\nb"], ["get", "--device", "a", "--device", "b"],
                     ["devices", "--device", "m"], ["devices", "now"], ["devices", "--interactive"],
                     ["get", "--device", "m", "--interactive"], ["set", "--device", "m"],
                     ["set", "{}", "--device", "m"], ["reset", "--device", "m", "now"]):
            with self.subTest(argv=argv):
                self.refused("invalid-request", ps.parse_command, argv)
        # The gestures belong to the session, not to one device.
        self.refused("unknown-setting", ps.parse_command, ["set", '{"touchpad_gestures": false}', "--device", "m"])
        self.refused("unknown-setting", ps.parse_command,
                     ["set", '{"left_handed": true, "touchpad_gestures": false}', "--device", "m"])
        self.assertNotIn("touchpad_gestures", ps.DEVICE_KEYS)
        self.assertEqual(len(ps.DEVICE_KEYS), 6)

    def test_a_change_is_planned_on_the_values_that_apply_to_the_device(self):
        text = '[input]\nleft_handed = true\ntap_to_click = true\n' + MOUSE_ENTRY + "left_handed = false\naccel_speed = -0.9\n"
        before, after, steps, undo = ps._device_plan(text, MOUSE, None)
        self.assertEqual((before["left_handed"], after["left_handed"]), (False, True))
        self.assertEqual((before["accel_speed"], after["accel_speed"]), (-0.9, 0.0))
        # Losing its own entry swaps the buttons of this device: that is asked about.
        self.assertEqual(ps.guarded(before, after), ["left_handed"])
        # [input] states left_handed, so the reload brings it. Nothing states the
        # speed once the entry is gone: the usual speed is loaded first.
        self.assertEqual(steps, ['[input]\nleft_handed = true\ntap_to_click = true\n' + MOUSE_ENTRY + "accel_speed = 0.0\n",
                                 '[input]\nleft_handed = true\ntap_to_click = true\n'])
        self.assertEqual(undo, [text])

        # Writing what already applies to the device is not a risky change.
        before, after, steps, undo = ps._device_plan(text, PAD, {"left_handed": True})
        self.assertEqual(ps.guarded(before, after), [])
        self.assertEqual((steps, undo), ([text + "\n[[input_device]]\nname = \"" + PAD + '"\nleft_handed = true\n'], [text]))
        before, after, steps, undo = ps._device_plan(text, PAD, {"left_handed": False, "tap_to_click": False})
        self.assertEqual(ps.guarded(before, after), ["left_handed", "tap_to_click"])
        # The mouse is slow already; slower still, or the other profile, is asked about.
        before, after, _, _ = ps._device_plan(text, MOUSE, {"accel_profile": "flat"})
        self.assertEqual(ps.guarded(before, after), ["accel_profile"])
        before, after, _, _ = ps._device_plan(text, PAD, {"accel_profile": "flat"})
        self.assertEqual(ps.guarded(before, after), [])

        # Undoing a setting nothing stated before: its earlier value is loaded, then the file is as it was.
        before, after, steps, undo = ps._device_plan(text, MOUSE, {"natural_scroll": True})
        self.assertEqual(undo, [text + "natural_scroll = false\n", text])
        # One the entry or [input] stated comes back with the file alone.
        self.assertEqual(ps._device_plan(text, MOUSE, {"accel_speed": 0.2, "tap_to_click": False})[3], [text])
        # A file that did not exist is not reloaded when it is gone again: the values stay written.
        before, after, steps, undo = ps._device_plan("", MOUSE, {"left_handed": True}, True)
        self.assertEqual((steps, undo), ([MOUSE_ENTRY[1:] + "left_handed = true\n"], [MOUSE_ENTRY[1:] + "left_handed = false\n"]))
        # An invalid value is not put back either.
        wrong = text + "accel_profile = 3\n"
        self.assertEqual(ps._device_plan(wrong, MOUSE, {"accel_profile": "flat"})[3],
                         [text + 'accel_profile = "adaptive"\n'])
        # Removing a setting equal to the usual value needs no first step.
        same = MOUSE_ENTRY[1:] + "left_handed = false\n"
        self.assertEqual(ps._device_plan(same, MOUSE, None)[2:], ([""], [same]))
        # Nothing to remove: the file is only loaded again.
        self.assertEqual(ps._device_plan(text, PAD, None)[2:], ([text], [text]))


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

    def test_device_settings_match_the_compositor(self):
        mapping = (ROOT / "compositor" / "src" / "input_mapping.rs").read_text(encoding="utf-8")
        raw = mapping.split("pub struct RawInputDeviceRule {", 1)[1].split("\n}\n", 1)[0]
        fields = dict(re.findall(r"^\s*([a-z_]+): ([A-Za-z<>0-9]+),$", raw, re.MULTILINE))
        self.assertEqual(fields.pop("name"), "String")
        self.assertEqual(fields.pop("map_to_output"), "Option<String>")
        # Every other key of an entry is one this helper writes, with the same type.
        kinds = {"bool": "Option<bool>", "speed": "Option<f64>", "profile": "Option<String>"}
        self.assertEqual(fields, {key: kinds[ps.KEYS[key][1]] for key in ps.DEVICE_KEYS})
        self.assertRegex(mapping, r"#\[serde\(deny_unknown_fields\)\]\npub struct RawInputDeviceRule \{")
        self.assertEqual(int(re.search(r"const MAX_NAME_LEN: usize = ([0-9]+);", mapping).group(1)),
                         ps.MAX_DEVICE_NAME_BYTES)
        self.assertEqual(int(re.search(r"pub const MAX_INPUT_DEVICE_RULES: usize = ([0-9]+);", mapping).group(1)),
                         ps.MAX_DEVICE_ROWS)
        # The entry for every device cannot carry them, so "*" is never a device here.
        self.assertRegex(mapping, r'if name == "\*" && !input\.is_unset\(\)')

        devices = (ROOT / "compositor" / "src" / "input_devices.rs").read_text(encoding="utf-8")
        listed = re.findall(r'"([a-z_]+)"', devices.split("pub const SETTING_KEYS: [&str; 6] = [", 1)[1].split("];", 1)[0])
        self.assertEqual(sorted(listed), sorted(ps.DEVICE_KEYS))
        kinds = re.findall(r'Self::[A-Za-z]+ => "([a-z]+)",', devices)
        self.assertEqual(kinds, ["touchpad", "mouse", "touchscreen", "tablet", "keyboard", "other"])
        self.assertLessEqual(set(ps.DEVICE_KINDS), set(kinds))
        for field in ("name", "kind", "supports", "configured"):
            self.assertIn('\\"%s\\":' % field, devices)

        ipc = (ROOT / "compositor" / "src" / "ipc.rs").read_text(encoding="utf-8")
        self.assertIn('"input-devices" => Ok(IpcRequest::InputDevices),', ipc)
        # An older compositor answers with this text; `devices` tells it apart by it.
        self.assertIn('Err("unknown request: expected ', ipc)
        self.assertIn("input-devices, reload", ipc)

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

    def run_device(self, device, changes, compositor=None, expected=None, interactive=False, decide=None):
        """``changes`` of None is ``reset --device``: the device's settings are removed."""
        compositor = compositor or FakeCompositor()
        out = io.StringIO()
        status = ps.change(None if changes is None else ps.validated(changes), expected, interactive,
                           environ=self.environ, compositor=compositor, out=out, decide=decide or self.fail,
                           device=device)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        return status, events, compositor

    def text(self):
        return self.path.read_text(encoding="utf-8")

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

    def test_reading_for_a_device_says_what_applies_to_it(self):
        self.write(ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n")
        compositor = FakeCompositor()
        reply = ps.current(self.environ, compositor, MOUSE)
        self.assertEqual((reply["ok"], reply["device"], reply["overrides"]), (True, MOUSE, ["natural_scroll"]))
        self.assertEqual((reply["writable"], reply["reason"], reply["accepted"]), (True, "", True))
        self.assertEqual((reply["values"]["natural_scroll"], reply["values"]["tap_to_click"]), (False, True))
        self.assertEqual(reply["revision"], ps._revision(self.text().encode()))
        self.assertEqual(set(reply["values"]), set(ps.KEYS))
        pad = ps.current(self.environ, compositor, PAD)
        self.assertEqual((pad["device"], pad["overrides"], pad["writable"]), (PAD, [], True))
        self.assertEqual(pad["values"], ps.current(self.environ, compositor)["values"])
        # For every device the reply is what it always was.
        self.assertEqual(set(ps.current(self.environ, compositor)),
                         {"ok", "values", "path", "writable", "reason", "sources", "revision", "accepted"})
        self.assertEqual(self.text(), ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n", "looking changes nothing")

    def test_reading_for_a_device_explains_what_stops_a_change(self):
        missing = ps.current(self.environ, FakeCompositor(), MOUSE)
        self.assertEqual((missing["writable"], missing["revision"], missing["overrides"]), (True, "missing", []))
        self.assertEqual(missing["values"], ps.UNSET)
        self.assertFalse(self.path.parent.exists())

        self.write(INSTALLED + MOUSE_ENTRY + "left_handed = true\n" + MOUSE_ENTRY + "left_handed = false\n")
        twice = ps.current(self.environ, FakeCompositor(), MOUSE)
        self.assertEqual((twice["writable"], twice["reason"], twice["overrides"]), (False, "unsupported-layout", []))
        # The settings for every device are still shown, and another device can be set.
        self.assertEqual((twice["values"]["tap_to_click"], twice["sources"]["tap_to_click"]), (True, "config"))
        self.assertEqual(ps.current(self.environ, FakeCompositor(), PAD)["writable"], True)
        self.assertEqual(ps.current(self.environ, FakeCompositor())["writable"], True)

        self.write(ENTRIES)
        safe = ps.current(dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"), FakeCompositor(), MOUSE)
        self.assertEqual((safe["writable"], safe["reason"], safe["device"]), (False, "safe-mode", MOUSE))

    def test_a_device_setting_is_written_to_its_own_entry(self):
        self.write(ENTRIES, mode=0o640)
        revision = ps._revision(ENTRIES.encode())
        status, events, compositor = self.run_device(MOUSE, {"natural_scroll": False}, expected=revision)
        expected = ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n"
        self.assertEqual((status, len(events)), (0, 1))
        self.assertEqual((events[0]["ok"], events[0]["event"], events[0]["reload"]), (True, "applied", "confirmed"))
        self.assertEqual((events[0]["device"], events[0]["overrides"]), (MOUSE, ["natural_scroll"]))
        self.assertEqual((events[0]["values"]["natural_scroll"], events[0]["values"]["tap_to_click"]), (False, True))
        self.assertEqual(events[0]["revision"], ps._revision(expected.encode()))
        self.assertEqual(self.text(), expected)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        self.assertEqual((compositor.checked, compositor.reloads), ([expected], 1))
        # The touchpad still follows [input]; a second setting joins the same entry.
        status, events, _ = self.run_device(MOUSE, {"accel_speed": 0.3}, expected=events[0]["revision"])
        self.assertEqual((status, events[0]["overrides"]), (0, ["natural_scroll", "accel_speed"]))
        self.assertEqual(self.text(), expected + "accel_speed = 0.3\n")
        self.assertEqual(ps.read_settings(self.text()), ps.read_settings(ENTRIES))
        self.assertEqual(self.leftovers(), [])

    def test_the_first_device_setting_creates_a_private_file(self):
        status, events, _ = self.run_device(MOUSE, {"natural_scroll": False}, expected="missing")
        self.assertEqual((status, events[0]["event"]), (0, "applied"))
        self.assertEqual(self.text(), MOUSE_ENTRY[1:] + "natural_scroll = false\n")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)

    def test_a_device_change_is_refused_like_any_other(self):
        self.write(ENTRIES)
        status, events, compositor = self.run_device(MOUSE, {"natural_scroll": False}, expected="missing")
        self.assertEqual((status, events), (1, [{"ok": False, "event": "failed", "error": "conflict"}]))
        status, events, compositor = self.run_device(MOUSE, {"natural_scroll": False}, FakeCompositor(accepts=False))
        self.assertEqual((status, events[-1]["error"], compositor.reloads), (1, "config-rejected", 0))
        status, events, _ = self.run_device(MOUSE, {"natural_scroll": False},
                                            FakeCompositor(reload=ps.PointerError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        status, events, compositor = self.run_device(MOUSE, {"left_handed": True})
        self.assertEqual((status, events[-1]["error"], compositor.checked), (1, "confirm-required", []))
        self.assertEqual(self.text(), ENTRIES)
        self.assertEqual(self.leftovers(), [])
        self.write(INSTALLED + MOUSE_ENTRY + MOUSE_ENTRY)
        status, events, compositor = self.run_device(MOUSE, {"natural_scroll": False})
        self.assertEqual((status, events[-1]["error"], compositor.reloads), (1, "unsupported-layout", 0))

    def test_removing_a_devices_settings_makes_it_follow_the_rest_again(self):
        # [input] states both settings, so one reload brings them back.
        own = ENTRIES + MOUSE_ENTRY + "natural_scroll = false\ntap_to_click = false\n"
        self.write(own)
        status, events, compositor = self.run_device(MOUSE, None, expected=ps._revision(own.encode()))
        self.assertEqual((status, [event["event"] for event in events]), (0, ["applied"]))
        self.assertEqual((events[0]["device"], events[0]["overrides"]), (MOUSE, []))
        self.assertEqual((events[0]["values"]["natural_scroll"], events[0]["values"]["tap_to_click"]), (True, True))
        self.assertEqual(self.text(), ENTRIES)
        self.assertEqual((compositor.checked, compositor.reloads), ([ENTRIES], 1))

    def test_a_setting_nothing_states_any_more_is_loaded_before_it_is_removed(self):
        own = ENTRIES + MOUSE_ENTRY + "natural_scroll = false\naccel_speed = 0.5\ndisable_while_typing = false\n"
        self.write(own)
        status, events, compositor = self.run_device(MOUSE, None)
        self.assertEqual((status, [event["event"] for event in events]), (0, ["applied"]))
        # An absent key leaves the device as it is, so the usual values go through a reload first.
        first = ENTRIES + MOUSE_ENTRY + "accel_speed = 0.0\ndisable_while_typing = true\n"
        self.assertEqual(compositor.checked, [first, ENTRIES])
        self.assertEqual(compositor.reloads, 2)
        self.assertEqual(self.text(), ENTRIES)
        self.assertEqual((events[0]["values"]["accel_speed"], events[0]["values"]["disable_while_typing"]), (0.0, True))
        self.assertEqual(events[0]["revision"], ps._revision(ENTRIES.encode()))
        self.assertEqual(self.leftovers(), [])

    def test_a_removal_that_fails_half_way_brings_the_devices_settings_back(self):
        own = ENTRIES + MOUSE_ENTRY + "accel_speed = 0.5\n"
        for failure in ("reload-failed", "reload-timeout"):
            with self.subTest(failure):
                self.write(own)
                compositor = FakeCompositor(reload=["confirmed", ps.PointerError(failure), "confirmed"])
                status, events, _ = self.run_device(MOUSE, None, compositor)
                self.assertEqual((status, events[-1]["error"]), (1, failure))
                # The first step was loaded, so the earlier file is loaded again as well.
                self.assertEqual(self.text(), own)
                self.assertEqual(compositor.reloads, 3)
                self.assertEqual(self.leftovers(), [])
        self.write(own)
        compositor = FakeCompositor(accepts=lambda text: "accel_speed" in text)
        status, events, _ = self.run_device(MOUSE, None, compositor)
        self.assertEqual((status, events[-1]["error"]), (1, "config-rejected"))
        self.assertEqual((self.text(), compositor.reloads), (own, 2))
        # Failing at once, nothing was loaded and the file is put back as it was.
        self.write(own)
        compositor = FakeCompositor(reload=ps.PointerError("reload-failed"))
        status, events, _ = self.run_device(MOUSE, None, compositor)
        self.assertEqual((status, events[-1]["error"], self.text(), compositor.reloads), (1, "reload-failed", own, 1))

    def test_a_risky_device_change_is_asked_about_on_its_own_values(self):
        # The mouse already has its buttons swapped; [input] does not swap them.
        own = ENTRIES + MOUSE_ENTRY + "left_handed = true\n"
        self.write(own)
        status, events, compositor = self.run_device(MOUSE, {"left_handed": True})
        self.assertEqual((status, events[0]["event"], compositor.reloads), (0, "applied", 1))
        status, events, _ = self.run_device(PAD, {"left_handed": False})
        self.assertEqual((status, events[0]["event"]), (0, "applied"))
        self.write(own)
        # Removing the mouse's own setting swaps them back: that is asked about.
        status, events, compositor = self.run_device(MOUSE, None)
        self.assertEqual((status, events[-1]["error"], compositor.checked), (1, "confirm-required", []))
        asked = []
        status, events, compositor = self.run_device(MOUSE, None, interactive=True,
                                                     decide=lambda seconds: asked.append(seconds) or "keep")
        self.assertEqual((status, [event["event"] for event in events]), (0, ["pending", "kept"]))
        self.assertEqual((events[0]["guard"], events[0]["seconds"], asked), (["left_handed"], ps.CONFIRM_SECONDS, [10]))
        self.assertEqual((events[0]["device"], events[0]["overrides"], events[0]["values"]["left_handed"]), (MOUSE, [], False))
        self.assertEqual(self.text(), ENTRIES)

    def test_a_risky_device_change_goes_back_by_itself(self):
        for cause in ("timeout", "closed", "requested"):
            with self.subTest(cause):
                self.write(ENTRIES)
                status, events, compositor = self.run_device(MOUSE, {"left_handed": True, "natural_scroll": False},
                                                             interactive=True, decide=lambda seconds: cause)
                self.assertEqual((status, [event["event"] for event in events]), (0, ["pending", "reverted"]))
                self.assertEqual((events[0]["guard"], events[0]["overrides"]), (["left_handed"], ["natural_scroll", "left_handed"]))
                self.assertEqual((events[1]["cause"], events[1]["device"], events[1]["overrides"]), (cause, MOUSE, []))
                self.assertEqual((events[1]["values"]["left_handed"], events[1]["values"]["natural_scroll"]), (False, True))
                # Nothing stated left_handed before: "false" is loaded, then the file is as it was.
                self.assertEqual(compositor.checked, [ENTRIES + MOUSE_ENTRY + "natural_scroll = false\nleft_handed = true\n"])
                self.assertEqual(compositor.reloads, 3)
                self.assertEqual(self.text(), ENTRIES)
                self.assertEqual(events[1]["revision"], ps._revision(ENTRIES.encode()))
                self.assertEqual(self.leftovers(), [])
        # A removal goes back to the entry as it was, with one reload.
        own = ENTRIES + MOUSE_ENTRY + "left_handed = true # 왼손\n"
        self.write(own)
        status, events, compositor = self.run_device(MOUSE, None, interactive=True, decide=lambda seconds: "timeout")
        self.assertEqual((status, [event["event"] for event in events]), (0, ["pending", "reverted"]))
        self.assertEqual((events[1]["overrides"], events[1]["values"]["left_handed"]), (["left_handed"], True))
        self.assertEqual((self.text(), compositor.reloads), (own, 3))
        # A revert that cannot reload says so.
        self.write(ENTRIES)
        compositor = FakeCompositor(reload=["confirmed", ps.PointerError("reload-failed")])
        status, events, _ = self.run_device(MOUSE, {"tap_to_click": False}, compositor, interactive=True,
                                            decide=lambda seconds: "timeout")
        self.assertEqual((status, [event["event"] for event in events], events[1]["error"]),
                         (1, ["pending", "failed"], "revert-failed"))

    def test_the_connected_touchpads_and_mice_are_listed(self):
        answer = {"ok": True, "devices": [
            {"name": "AT Translated Set 2 keyboard", "kind": "keyboard", "supports": [], "configured": False},
            {"name": PAD, "kind": "touchpad", "configured": True,
             "supports": ["tap_to_click", "natural_scroll", "disable_while_typing", "left_handed", "accel_speed",
                          "accel_profile"]},
            {"name": MOUSE, "kind": "mouse", "supports": ["accel_profile", "natural_scroll", "scroll_method", 7, None],
             "configured": False},
            {"name": "Wacom Pen", "kind": "tablet", "supports": ["left_handed"], "configured": False},
            {"name": "Touch Screen", "kind": "touchscreen", "supports": [], "configured": False},
            {"name": "Odd", "kind": "trackball", "supports": [], "configured": False},
            # Rows this helper could not write an entry for, or cannot read, are left out.
            {"name": "*", "kind": "mouse", "supports": [], "configured": False},
            {"name": " padded", "kind": "mouse", "supports": [], "configured": False},
            {"name": "line\nbreak", "kind": "mouse", "supports": [], "configured": False},
            {"name": 5, "kind": "mouse", "supports": [], "configured": False},
            {"name": "No list", "kind": "mouse", "supports": "left_handed", "configured": False},
            {"kind": "mouse", "supports": []},
            "mouse", None, 3,
            # The same name twice is one device to the settings.
            {"name": MOUSE, "kind": "mouse", "supports": ["left_handed"], "configured": True},
            {"name": "Second Mouse", "kind": "mouse", "supports": [], "configured": "yes"},
        ]}
        reply = ps.devices(self.environ, FakeCompositor(devices=answer))
        self.assertEqual(reply, {"ok": True, "reason": "", "devices": [
            {"name": PAD, "kind": "touchpad", "supports": list(ps.DEVICE_KEYS), "configured": True},
            {"name": MOUSE, "kind": "mouse", "supports": ["natural_scroll", "accel_profile"], "configured": False},
            {"name": "Second Mouse", "kind": "mouse", "supports": [], "configured": False},
        ]})
        self.assertEqual(ps.devices(self.environ, FakeCompositor()), {"ok": True, "devices": [], "reason": ""})
        many = {"ok": True, "devices": [{"name": "Mouse %d" % index, "kind": "mouse", "supports": [], "configured": False}
                                        for index in range(ps.MAX_DEVICE_ROWS + 9)]}
        self.assertEqual(len(ps.devices(self.environ, FakeCompositor(devices=many))["devices"]), ps.MAX_DEVICE_ROWS)

    def test_a_compositor_that_cannot_list_devices_is_not_an_error(self):
        old = {"ok": False, "error": "marshmallow-compositor: unknown request: expected status, outputs, windows, "
                                     "workspaces, binds, reload, subscribe, stats, stats reset or action <name>"}
        cases = {
            "unsupported": [old, {"ok": False, "error": "unknown request"}],
            "unavailable": [{"ok": False, "error": "could not connect"}, {"ok": False}, {"ok": True},
                            {"ok": True, "devices": {}}, {"ok": True, "devices": "none"}, {"ok": False, "error": 7},
                            {"ok": "true", "devices": []}, [], None, "ok", ps.PointerError("compositor-unavailable")],
        }
        for reason, answers in cases.items():
            for answer in answers:
                with self.subTest(answer=repr(answer)):
                    self.assertEqual(ps.devices(self.environ, FakeCompositor(devices=answer)),
                                     {"ok": True, "devices": [], "reason": reason})
        # Safe mode does not read the file, so the compositor is not even asked.
        safe = ps.devices(dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"),
                          FakeCompositor(devices=ps.PointerError("never asked")))
        self.assertEqual(safe, {"ok": True, "devices": [], "reason": "safe-mode"})
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ps.Compositor, "find",
                side_effect=ps.PointerError("compositor-unavailable")), redirect_stdout(out):
            self.assertEqual(ps.main(["devices"]), 0)
        self.assertEqual(json.loads(out.getvalue()), {"ok": True, "devices": [], "reason": "unavailable"})
        asked = []
        with mock.patch.object(ps.compositor_ipc, "query", side_effect=lambda *args, **kw: asked.append((args, kw)) or old):
            self.assertEqual(ps.devices(self.environ, ps.Compositor("/bin/true"))["reason"], "unsupported")
        self.assertEqual(asked, [((["input-devices"],), {"timeout": ps.IPC_TIMEOUT})])

    def test_the_command_reads_and_changes_one_device(self):
        self.write(ENTRIES + MOUSE_ENTRY + "natural_scroll = false\n")
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ps.Compositor, "find",
                side_effect=ps.PointerError("compositor-unavailable")), redirect_stdout(out):
            self.assertEqual(ps.main(["get", "--device", MOUSE]), 0)
            self.assertEqual(ps.main(["get", "--device", "*"]), 2)
            self.assertEqual(ps.main(["set", '{"touchpad_gestures": false}', "--device", MOUSE]), 2)
            self.assertEqual(ps.main(["reset", "--device", MOUSE]), 1)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 4)
        self.assertEqual((lines[0]["device"], lines[0]["overrides"], lines[0]["values"]["natural_scroll"]),
                         (MOUSE, ["natural_scroll"], False))
        self.assertEqual(lines[1], {"ok": False, "event": "failed", "error": "invalid-request"})
        self.assertEqual(lines[2], {"ok": False, "event": "failed", "error": "unknown-setting"})
        self.assertEqual(lines[3], {"ok": False, "event": "failed", "error": "compositor-unavailable"})
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ps.Compositor, "find",
                return_value=FakeCompositor()), redirect_stdout(io.StringIO()) as printed:
            self.assertEqual(ps.main(["set", '{"natural_scroll": true}', "--device", MOUSE]), 0)
            self.assertEqual(ps.main(["reset", "--device", MOUSE]), 0)
        events = [json.loads(line) for line in printed.getvalue().splitlines()]
        self.assertEqual([(event["event"], event["overrides"]) for event in events],
                         [("applied", ["natural_scroll"]), ("applied", [])])
        self.assertEqual(self.text(), ENTRIES)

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
