# SPDX-License-Identifier: MIT
"""The sticky keys and bounce keys helper: what it reads, the only bytes it
edits in compositor.toml, and how a change is checked, reloaded or put back.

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
spec = importlib.util.spec_from_file_location("keyboard_access_settings", STANDALONE / "keyboard_access_settings.py")
ka = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ka)

INSTALLED = """# Marshmallow
terminal = "foot"

[input]
tap_to_click = true

# 화면 낭독기와 키보드 도움
[accessibility]
keyboard_monitor = "launched"   # 낭독기만
screen_reader = ["orca"]
sticky_keys = false   # 고정 키
bounce_keys_ms = 0

[[window_rule]]
app_id = "sticky_keys = true"
"""
OFF = {"sticky_keys": False, "bounce_keys_ms": 0, "slow_keys_ms": 0, "mouse_keys": False, "right_alt_hangul": False}


def said(source, **other):
    """Where each setting was read from: `source`, but for the ones named."""
    return dict({setting: source for setting in ka.KEYS}, **other)


class FakeCompositor:
    """--check-config and msg reload, without a compositor."""

    def __init__(self, accepts=True, reload="confirmed"):
        self.accepts, self.result = accepts, reload
        self.checked, self.reloads = [], 0

    def check(self, fd):
        text = os.pread(fd, ka.base.MAX_CONFIG_BYTES, 0).decode("utf-8")
        self.checked.append(text)
        return self.accepts(text) if callable(self.accepts) else self.accepts

    def reload(self):
        self.reloads += 1
        result = self.result.pop(0) if isinstance(self.result, list) else self.result
        if isinstance(result, Exception):
            raise result
        return result


class TextTests(unittest.TestCase):
    def refused(self, text, changes=None):
        with self.assertRaises(ka.SettingsError) as error:
            ka.edit_text(text, changes or {"sticky_keys": True, "bounce_keys_ms": 300})
        return error.exception.code

    def test_an_empty_file_reads_as_both_off_by_default(self):
        values, sources = ka.read_settings("")
        self.assertEqual(values, OFF)
        self.assertEqual(sources, said("default"))
        self.assertEqual(ka.read_settings("[accessibility]\nscreen_reader = [\"orca\"]\n"), (values, sources))

    def test_values_are_read_only_from_their_own_table(self):
        text = INSTALLED.replace("sticky_keys = false ", "sticky_keys = true ").replace(
            "bounce_keys_ms = 0", "bounce_keys_ms = 300") + "\n[other]\nsticky_keys = false\nbounce_keys_ms = 50\n"
        values, sources = ka.read_settings(text)
        self.assertEqual(values, dict(OFF, sticky_keys=True, bounce_keys_ms=300))
        self.assertEqual(sources, said("config", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="default"))
        # The same names before the table, in another table or inside a string are not ours.
        elsewhere = "sticky_keys = true\n[input]\nbounce_keys_ms = 300\n[accessibility]\nscreen_reader = [\"sticky_keys = true\"]\n"
        self.assertEqual(ka.read_settings(elsewhere), (OFF, said("default")))

    def test_a_value_the_compositor_would_refuse_is_reported_not_used(self):
        for line in ("sticky_keys = 1", 'sticky_keys = "true"', "sticky_keys = True", "bounce_keys_ms = 2001",
                     "bounce_keys_ms = -1", "bounce_keys_ms = 1.5", 'bounce_keys_ms = "fast"', "bounce_keys_ms = true",
                     "bounce_keys_ms = 007", "bounce_keys_ms = 1__0", "bounce_keys_ms = 0x", "bounce_keys_ms = 3e2"):
            with self.subTest(line):
                key = line.split(" ", 1)[0]
                values, sources = ka.read_settings("[accessibility]\n" + line + "\n")
                self.assertEqual((values[key], sources[key]), (OFF[key], "invalid"))

    def test_intervals_are_read_in_every_way_toml_writes_an_integer(self):
        for token, value in (("0", 0), ("2000", 2000), ("+250", 250), ("-0", 0), ("1_000", 1000),
                             ("0x64", 100), ("0o17", 15), ("0b101", 5), ("75", 75)):
            with self.subTest(token):
                values, sources = ka.read_settings("[accessibility]\nbounce_keys_ms = %s # ms\n" % token)
                self.assertEqual((values["bounce_keys_ms"], sources["bounce_keys_ms"]), (value, "config"))
                self.assertIs(type(values["bounce_keys_ms"]), int)

    def test_slow_keys_are_read_and_bounded_like_the_other_interval(self):
        for token, value in (("0", 0), ("2000", 2000), ("300", 300), ("0x64", 100), ("1_000", 1000)):
            with self.subTest(token):
                values, sources = ka.read_settings("[accessibility]\nslow_keys_ms = %s # 느린 키\n" % token)
                self.assertEqual(values, dict(OFF, slow_keys_ms=value))
                self.assertEqual(sources, said("default", slow_keys_ms="config"))
                self.assertIs(type(values["slow_keys_ms"]), int)
        for line in ("slow_keys_ms = 2001", "slow_keys_ms = -1", "slow_keys_ms = 1.5", 'slow_keys_ms = "slow"',
                     "slow_keys_ms = true", "slow_keys_ms = 007"):
            with self.subTest(line):
                values, sources = ka.read_settings("[accessibility]\n" + line + "\n")
                self.assertEqual((values, sources["slow_keys_ms"]), (OFF, "invalid"))

    def test_mouse_keys_are_read_as_a_switch_and_join_an_older_table(self):
        for token, value in (("true", True), ("false", False)):
            with self.subTest(token):
                values, sources = ka.read_settings("[accessibility]\nmouse_keys = %s # 마우스 키\n" % token)
                self.assertEqual(values, dict(OFF, mouse_keys=value))
                self.assertEqual(sources, said("default", mouse_keys="config"))
                self.assertIs(type(values["mouse_keys"]), bool)
        for line in ("mouse_keys = 1", "mouse_keys = 0", 'mouse_keys = "true"', "mouse_keys = True", "mouse_keys = on"):
            with self.subTest(line):
                values, sources = ka.read_settings("[accessibility]\n" + line + "\n")
                self.assertEqual((values, sources["mouse_keys"]), (OFF, "invalid"))
        # INSTALLED was written before the key existed: it goes after the table's last key.
        edited = ka.edit_text(INSTALLED, {"mouse_keys": True})
        self.assertEqual(edited, INSTALLED.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nmouse_keys = true\n"))
        self.assertEqual(ka.read_settings(edited), (dict(OFF, mouse_keys=True), said("config", slow_keys_ms="default", right_alt_hangul="default")))
        # Then only its value changes, and off is not added where it is already meant.
        self.assertEqual(ka.edit_text(edited, {"mouse_keys": False}),
                         edited.replace("mouse_keys = true\n", "mouse_keys = false\n"))
        self.assertEqual(ka.edit_text(INSTALLED, {"mouse_keys": False}), INSTALLED)
        # Together with slow keys both are added in the helper's order.
        both = ka.edit_text(INSTALLED, {"mouse_keys": True, "slow_keys_ms": 300})
        self.assertEqual(both, INSTALLED.replace("bounce_keys_ms = 0\n",
                                                 "bounce_keys_ms = 0\nslow_keys_ms = 300\nmouse_keys = true\n"))
        # The same name in another table is not ours.
        elsewhere = INSTALLED + "\n[other]\nmouse_keys = true\n"
        self.assertEqual(ka.read_settings(elsewhere)[0], OFF)

    def test_the_hangul_key_switch_lives_in_the_keyboard_table(self):
        self.assertEqual(ka.OTHER_TABLE, {"right_alt_hangul": "keyboard"})
        self.assertEqual(ka.TABLES, ["accessibility", "keyboard"])
        for token, value in (("true", True), ("false", False)):
            with self.subTest(token):
                values, sources = ka.read_settings("[keyboard]\nright_alt_hangul = %s # 한/영\n" % token)
                self.assertEqual(values, dict(OFF, right_alt_hangul=value))
                self.assertEqual(sources, said("default", right_alt_hangul="config"))
                self.assertIs(type(values["right_alt_hangul"]), bool)
        for line in ("right_alt_hangul = 1", 'right_alt_hangul = "true"', "right_alt_hangul = True"):
            with self.subTest(line):
                values, sources = ka.read_settings("[keyboard]\n" + line + "\n")
                self.assertEqual((values, sources["right_alt_hangul"]), (OFF, "invalid"))
        # The same name under [accessibility] is not this setting, and the
        # other settings are not read from [keyboard].
        self.assertEqual(ka.read_settings("[accessibility]\nright_alt_hangul = true\n"), (OFF, said("default")))
        self.assertEqual(ka.read_settings("[keyboard]\nsticky_keys = true\nmouse_keys = true\n"), (OFF, said("default")))

        # A file without [keyboard] gets one at the end; [accessibility] is not touched.
        edited = ka.edit_text(INSTALLED, {"right_alt_hangul": True})
        self.assertEqual(edited, INSTALLED + "\n[keyboard]\nright_alt_hangul = true\n")
        self.assertEqual(ka.read_settings(edited)[0], dict(OFF, right_alt_hangul=True))
        # An existing [keyboard] keeps its layout, options and comments; the key goes after its last one.
        keyboard = INSTALLED + '\n[keyboard]\nlayout = "kr"   # 한국어\noptions = "ctrl:nocaps"\n# repeat_delay = 200\n\n[cursor]\nsize = 24\n'
        edited = ka.edit_text(keyboard, {"right_alt_hangul": True})
        self.assertEqual(edited, keyboard.replace('options = "ctrl:nocaps"\n', 'options = "ctrl:nocaps"\nright_alt_hangul = true\n'))
        # Then only its value changes, and off is not added where it is already meant.
        self.assertEqual(ka.edit_text(edited, {"right_alt_hangul": False}),
                         edited.replace("right_alt_hangul = true\n", "right_alt_hangul = false\n"))
        self.assertEqual(ka.edit_text(keyboard, {"right_alt_hangul": False}), keyboard)
        # One request can change both tables: each key lands in its own.
        both = ka.edit_text(keyboard, {"right_alt_hangul": True, "mouse_keys": True})
        self.assertEqual(both, keyboard.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nmouse_keys = true\n")
                         .replace('options = "ctrl:nocaps"\n', 'options = "ctrl:nocaps"\nright_alt_hangul = true\n'))
        self.assertEqual(ka.read_settings(both)[0], dict(OFF, right_alt_hangul=True, mouse_keys=True))
        # In an empty file, with no [accessibility] to add.
        self.assertEqual(ka.edit_text("", {"right_alt_hangul": True}), "[keyboard]\nright_alt_hangul = true\n")

    def test_a_keyboard_table_it_cannot_edit_exactly_is_refused(self):
        for text in ("keyboard = { layout = \"kr\" }\n",                     # an inline table
                     "keyboard.layout = \"kr\"\n",                           # dotted keys at the top
                     "[keyboard]\nlayout = \"kr\"\n[keyboard]\n",             # twice
                     "[[keyboard]]\nlayout = \"kr\"\n",                      # an array of tables
                     "[keyboard.extra]\nvalue = 1\n",                        # a table below it
                     "[keyboard]\nright_alt_hangul = false\nright_alt_hangul = true\n",
                     "[keyboard]\nright_alt_hangul = [\n  true,\n]\n"):
            with self.subTest(text):
                self.refused(text, {"right_alt_hangul": True})

    def test_a_keyboard_table_it_cannot_edit_leaves_the_other_settings_working(self):
        inline = 'keyboard = { layout = "kr" }\n' + INSTALLED
        # Only the Hangul key switch is unknown; the rest reads as before.
        values, sources = ka.read_settings(inline)
        self.assertEqual(values, OFF)
        self.assertEqual(sources, said("config", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="unknown"))
        # The accessibility keys are still edited, and [keyboard] is not looked at for them.
        edited = ka.edit_text(inline, {"sticky_keys": True, "mouse_keys": True})
        self.assertEqual(edited, inline.replace("sticky_keys = false ", "sticky_keys = true ")
                         .replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nmouse_keys = true\n"))
        # Asked for by name, the switch is refused, alone or with another setting: nothing is half done.
        self.refused(inline, {"right_alt_hangul": True})
        self.refused(inline, {"right_alt_hangul": False})
        self.refused(inline, {"sticky_keys": True, "right_alt_hangul": True})
        # `reset` and the writability probe name every setting and may leave this one out.
        on = inline.replace("sticky_keys = false ", "sticky_keys = true ")
        self.assertEqual(ka.edit_text(on, dict(ka.DEFAULTS), optional=tuple(ka.OTHER_TABLE)), inline)
        self.refused(on, dict(ka.DEFAULTS))
        # Only a setting outside [accessibility] can be left out that way.
        broken = "accessibility = { sticky_keys = true }\n"
        with self.assertRaises(ka.SettingsError):
            ka.read_settings(broken)
        with self.assertRaises(ka.SettingsError):
            ka.edit_text(broken, dict(ka.DEFAULTS), optional=tuple(ka.KEYS))

    def test_slow_keys_join_a_table_written_before_they_existed(self):
        # INSTALLED has no slow_keys_ms line: the key goes after the table's last key.
        edited = ka.edit_text(INSTALLED, {"slow_keys_ms": 300})
        self.assertEqual(edited, INSTALLED.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nslow_keys_ms = 300\n"))
        self.assertEqual(ka.read_settings(edited), (dict(OFF, slow_keys_ms=300), said("config", mouse_keys="default", right_alt_hangul="default")))
        # Changed in place from there on, and off again without leaving the line out.
        self.assertEqual(ka.edit_text(edited, {"slow_keys_ms": 150}),
                         edited.replace("slow_keys_ms = 300\n", "slow_keys_ms = 150\n"))
        self.assertEqual(ka.edit_text(edited, {"slow_keys_ms": 0}),
                         edited.replace("slow_keys_ms = 300\n", "slow_keys_ms = 0\n"))
        # Asking for off where the file never said anything adds nothing.
        self.assertEqual(ka.edit_text(INSTALLED, {"slow_keys_ms": 0}), INSTALLED)
        # A value the compositor would refuse is replaced where it stands.
        self.assertEqual(ka.edit_text("[accessibility]\nslow_keys_ms = 9000 # too long\n", {"slow_keys_ms": 500}),
                         "[accessibility]\nslow_keys_ms = 500 # too long\n")

    def test_existing_values_are_replaced_in_place(self):
        edited = ka.edit_text(INSTALLED, {"sticky_keys": True, "bounce_keys_ms": 300})
        self.assertEqual(edited, INSTALLED.replace("sticky_keys = false ", "sticky_keys = true ")
                         .replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 300\n"))
        self.assertIn("sticky_keys = true   # 고정 키\n", edited)
        self.assertIn('app_id = "sticky_keys = true"\n', edited)
        # One at a time, and back again to the very same bytes.
        only = ka.edit_text(INSTALLED, {"bounce_keys_ms": 50})
        self.assertEqual(only, INSTALLED.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 50\n"))
        self.assertEqual(ka.edit_text(edited, OFF), INSTALLED)

    def test_a_missing_key_joins_the_table_and_nothing_else_moves(self):
        text = '[accessibility]\nkeyboard_monitor = "launched"\nscreen_reader = [\n  "orca",\n]\n\n# pointer\n[input]\nleft_handed = false\n'
        edited = ka.edit_text(text, {"sticky_keys": True, "bounce_keys_ms": 300})
        self.assertEqual(edited, text.replace("]\n\n# pointer", "]\nsticky_keys = true\nbounce_keys_ms = 300\n\n# pointer"))
        self.assertEqual(ka.read_settings(edited), (dict(OFF, sticky_keys=True, bounce_keys_ms=300),
                                                    said("config", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="default")))
        # A table with nothing in it, and one that ends the file without a newline.
        self.assertEqual(ka.edit_text("[accessibility]\n[input]\n", {"sticky_keys": True}),
                         "[accessibility]\nsticky_keys = true\n[input]\n")
        self.assertEqual(ka.edit_text("[accessibility]", {"bounce_keys_ms": 100}),
                         "[accessibility]\nbounce_keys_ms = 100\n")
        self.assertEqual(ka.edit_text('[accessibility]\nscreen_reader = ["orca"]', {"sticky_keys": True}),
                         '[accessibility]\nscreen_reader = ["orca"]\nsticky_keys = true\n')

    def test_a_file_without_the_table_gets_one_at_the_end(self):
        self.assertEqual(ka.edit_text("", {"sticky_keys": True}), "[accessibility]\nsticky_keys = true\n")
        text = 'terminal = "foot"\n\n[[bind]]\nkey = "Super+T"'
        edited = ka.edit_text(text, {"sticky_keys": True, "bounce_keys_ms": 300})
        self.assertEqual(edited, text + "\n\n[accessibility]\nsticky_keys = true\nbounce_keys_ms = 300\n")
        commented = "# [accessibility]\n# sticky_keys = true\n"
        self.assertEqual(ka.edit_text(commented, {"bounce_keys_ms": 50}),
                         commented + "\n[accessibility]\nbounce_keys_ms = 50\n")

    def test_an_absent_key_that_already_means_the_wanted_value_is_not_added(self):
        text = 'terminal = "foot"\n'
        self.assertEqual(ka.edit_text(text, OFF), text)
        self.assertEqual(ka.edit_text("", OFF), "")
        self.assertEqual(ka.edit_text(text, {"sticky_keys": True, "bounce_keys_ms": 0}),
                         text + "\n[accessibility]\nsticky_keys = true\n")
        # Once a key is in the file it is kept and only its value changes.
        self.assertEqual(ka.edit_text("[accessibility]\nsticky_keys = true\n", OFF), "[accessibility]\nsticky_keys = false\n")
        # Asked for explicitly, both are written out.
        self.assertEqual(ka.edit_text("", OFF, explicit=True),
                         "[accessibility]\nsticky_keys = false\nbounce_keys_ms = 0\nslow_keys_ms = 0\nmouse_keys = false\n"
                         "\n[keyboard]\nright_alt_hangul = false\n")

    def test_line_endings_and_indentation_are_kept(self):
        text = "[accessibility]\r\n  sticky_keys = false\r\n"
        self.assertEqual(ka.edit_text(text, {"sticky_keys": True, "bounce_keys_ms": 250}),
                         "[accessibility]\r\n  sticky_keys = true\r\n  bounce_keys_ms = 250\r\n")
        self.assertEqual(ka.edit_text('terminal = "foot"\r\n', {"sticky_keys": True}),
                         'terminal = "foot"\r\n\r\n[accessibility]\r\nsticky_keys = true\r\n')

    def test_an_invalid_value_is_replaced_by_a_valid_one(self):
        text = "[accessibility]\nbounce_keys_ms = 5000 # too long\nsticky_keys = 1\n"
        self.assertEqual(ka.read_settings(text)[1], said("invalid", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="default"))
        self.assertEqual(ka.edit_text(text, {"sticky_keys": True, "bounce_keys_ms": 2000}),
                         "[accessibility]\nbounce_keys_ms = 2000 # too long\nsticky_keys = true\n")
        # The other, still invalid, value is not touched by a change to one of them.
        self.assertEqual(ka.edit_text(text, {"sticky_keys": False}),
                         "[accessibility]\nbounce_keys_ms = 5000 # too long\nsticky_keys = false\n")

    def test_nothing_to_change_returns_the_same_text(self):
        self.assertIs(ka.edit_text(INSTALLED, {}), INSTALLED)

    def test_layouts_it_cannot_edit_exactly_are_refused(self):
        cases = {
            "inline table": "accessibility = { sticky_keys = true }\n",
            "dotted key": "accessibility.sticky_keys = true\n",
            "dotted key in the table": "[accessibility]\nsticky_keys.on = true\n",
            "array of tables": "[[accessibility]]\nsticky_keys = true\n",
            "table below it": "[accessibility.keys]\nsticky_keys = true\n",
            "table written twice": "[accessibility]\nsticky_keys = true\n[output]\n[accessibility]\nbounce_keys_ms = 5\n",
            "key written twice": "[accessibility]\nsticky_keys = true\nsticky_keys = false\n",
            "value over several lines": '[accessibility]\nbounce_keys_ms = """\n300"""\n',
            "value that is a list": "[accessibility]\nbounce_keys_ms = [300]\n",
            "not TOML": "[accessibility\nsticky_keys = true\n",
            "not TOML elsewhere": 'terminal = "foot" extra\n',
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertEqual(self.refused(text), "unsupported-layout")

    def test_text_that_only_looks_like_a_setting_is_left_alone(self):
        text = 'note = """\n[accessibility]\nsticky_keys = true\n"""\nlist = [\n  "bounce_keys_ms = 500",\n]\n'
        self.assertEqual(ka.read_settings(text)[1]["sticky_keys"], "default")
        self.assertEqual(ka.edit_text(text, {"sticky_keys": True}), text + "\n[accessibility]\nsticky_keys = true\n")

    def test_a_quoted_table_or_key_name_is_still_the_same_table_and_key(self):
        text = '["accessibility"]\n"sticky_keys" = false\n'
        self.assertEqual(ka.edit_text(text, {"sticky_keys": True}), '["accessibility"]\n"sticky_keys" = true\n')


class RuleTests(unittest.TestCase):
    def test_requests_are_checked_before_anything_is_read(self):
        self.assertEqual(ka.validated({"sticky_keys": True, "bounce_keys_ms": 300}),
                         {"sticky_keys": True, "bounce_keys_ms": 300})
        self.assertEqual(ka.validated({"bounce_keys_ms": ka.MAX_BOUNCE_MS}), {"bounce_keys_ms": 2000})
        self.assertEqual(ka.validated({"bounce_keys_ms": 0}), {"bounce_keys_ms": 0})
        self.assertEqual(ka.validated({"slow_keys_ms": ka.MAX_SLOW_MS, "sticky_keys": False}),
                         {"slow_keys_ms": 2000, "sticky_keys": False})
        self.assertEqual(ka.validated({"mouse_keys": True, "slow_keys_ms": 0}), {"mouse_keys": True, "slow_keys_ms": 0})
        for bad in ({"slow_keys_ms": ka.MAX_SLOW_MS + 1}, {"slow_keys_ms": -1}, {"slow_keys_ms": True},
                    {"slow_keys_ms": 300.0}, {"slow_keys_ms": "300"}, {"slow_keys": 300},
                    {"mouse_keys": 1}, {"mouse_keys": "true"}, {"mouse_keys": None}, {"mousekeys": True}):
            with self.subTest(bad):
                with self.assertRaises(ka.SettingsError):
                    ka.validated(bad)
        refused = {
            "invalid-request": [None, [], {}, "sticky_keys"],
            "unknown-setting": [{"slow_keys": True}, {"accessibility": {}}, {"screen_reader": ["orca"]}],
            "invalid-value": [{"sticky_keys": 1}, {"sticky_keys": "true"}, {"sticky_keys": None},
                              {"bounce_keys_ms": True}, {"bounce_keys_ms": 300.0}, {"bounce_keys_ms": "300"},
                              {"bounce_keys_ms": -1}, {"bounce_keys_ms": ka.MAX_BOUNCE_MS + 1}, {"bounce_keys_ms": None}],
        }
        for code, requests in refused.items():
            for request in requests:
                with self.subTest(request=repr(request)):
                    with self.assertRaises(ka.SettingsError) as error:
                        ka.validated(request)
                    self.assertEqual(error.exception.code, code)

    def test_the_command_line_takes_only_its_three_forms(self):
        revision = "a" * 64
        self.assertEqual(ka.parse_arguments(["get"]), ("get", None, None))
        self.assertEqual(ka.parse_arguments(["set", '{"sticky_keys": true, "bounce_keys_ms": 300}', "--expected", revision]),
                         ("set", {"sticky_keys": True, "bounce_keys_ms": 300}, revision))
        self.assertEqual(ka.parse_arguments(["set", '{"bounce_keys_ms": 50}']), ("set", {"bounce_keys_ms": 50}, None))
        self.assertEqual(ka.parse_arguments(["reset", "--expected", "missing"]), ("reset", OFF, "missing"))
        self.assertEqual(ka.parse_arguments(["reset"]), ("reset", ka.DEFAULTS, None))
        for argv in ([], ["get", "--expected", "missing"], ["get", "now"], ["set"], ["set", "{}"],
                     ["set", '{"sticky_keys": true, "sticky_keys": false}'], ["set", '{"bounce_keys_ms": NaN}'],
                     ["set", "not json"], ["reset", "now"], ["set", '{"sticky_keys": true}', "--interactive"],
                     ["set", '{"sticky_keys": true}', "--expected", "latest"],
                     ["set", '{"sticky_keys": true}', "--expected"],
                     ["set", '{"sticky_keys": true' + " " * ka.MAX_REQUEST_CHARS + "}"]):
            with self.subTest(argv=argv):
                with self.assertRaises(ka.SettingsError) as error:
                    ka.parse_arguments(argv)
                self.assertEqual(error.exception.code, "invalid-request")
        with self.assertRaises(ka.SettingsError) as error:
            ka.parse_arguments(["set", '{"slow_keys": 1}'])
        self.assertEqual(error.exception.code, "unknown-setting")
        with self.assertRaises(ka.SettingsError) as error:
            ka.parse_arguments(["set", '{"bounce_keys_ms": 2001}'])
        self.assertEqual(error.exception.code, "invalid-value")


class SourceTests(unittest.TestCase):
    """The helper repeats a few facts of other files; they must not drift."""

    def test_limits_and_names_match_the_compositor(self):
        keys = (ROOT / "compositor" / "src" / "a11y_keys.rs").read_text(encoding="utf-8")
        limit = re.search(r"^pub const MAX_BOUNCE_MS: u32 = ([0-9_]+);$", keys, re.MULTILINE).group(1)
        self.assertEqual(int(limit.replace("_", "")), ka.MAX_BOUNCE_MS)
        slow = (ROOT / "compositor" / "src" / "a11y_slow_keys.rs").read_text(encoding="utf-8")
        limit = re.search(r"^pub const MAX_SLOW_MS: u32 = ([0-9_]+);$", slow, re.MULTILINE).group(1)
        self.assertEqual(int(limit.replace("_", "")), ka.MAX_SLOW_MS)
        self.assertEqual(ka.LIMITS, {"bounce_keys_ms": ka.MAX_BOUNCE_MS, "slow_keys_ms": ka.MAX_SLOW_MS})
        self.assertEqual(set(ka.LIMITS), {setting for setting, kind in ka.KEYS.items() if kind == "interval"})
        config = (ROOT / "compositor" / "src" / "config.rs").read_text(encoding="utf-8")
        self.assertRegex(config, r"\n\s*%s: RawAccessibilityConfig,\n" % ka.TABLE)
        raw = config.split("struct RawAccessibilityConfig {", 1)[1].split("\n}\n", 1)[0]
        # Both are optional in the file, and absent they are off.
        self.assertRegex(raw, r"#\[serde\(default\)\]\n\s*sticky_keys: bool,(\n|$)")
        self.assertRegex(raw, r"#\[serde\(default\)\]\n\s*bounce_keys_ms: u32,(\n|$)")
        self.assertIn("raw.bounce_keys_ms > crate::a11y_keys::MAX_BOUNCE_MS", config)
        self.assertRegex(raw, r"#\[serde\(default\)\]\n\s*slow_keys_ms: u32,(\n|$)")
        self.assertIn("raw.slow_keys_ms > crate::a11y_slow_keys::MAX_SLOW_MS", config)
        self.assertIn("slow_keys_ms: raw.slow_keys_ms,", config)
        self.assertIn("Settings { sticky: raw.sticky_keys, bounce_ms: raw.bounce_keys_ms }", config)
        self.assertRegex(raw, r"#\[serde\(default\)\]\n\s*mouse_keys: bool,(\n|$)")
        self.assertIn("mouse_keys: raw.mouse_keys,", config)
        # The Hangul key switch is a key of [keyboard], off while absent, and
        # stands for the xkb option the example config names.
        keyboard = config.split("pub struct KeyboardConfig {", 1)[1].split("\n}\n", 1)[0]
        self.assertRegex(keyboard, r"\n\s*pub right_alt_hangul: bool,\n")
        self.assertRegex(config, r"#\[serde\(default, deny_unknown_fields\)\]\npub struct KeyboardConfig \{")
        self.assertRegex(config, r"\n\s*%s: KeyboardConfig,\n" % ka.OTHER_TABLE["right_alt_hangul"])
        self.assertIn('pub const RIGHT_ALT_HANGUL: &str = "korean:ralt_hangul";', config)
        self.assertEqual(list(ka.KEYS), ["sticky_keys", "bounce_keys_ms", "slow_keys_ms", "mouse_keys", "right_alt_hangul"])
        self.assertEqual(ka.DEFAULTS, OFF)
        self.assertEqual(ka.validated(ka.DEFAULTS), ka.DEFAULTS)

    def test_the_example_config_reads_as_the_defaults_and_can_be_edited(self):
        example = (ROOT / "compositor" / "compositor.example.toml").read_text(encoding="utf-8")
        self.assertEqual(ka.read_settings(example), (OFF, said("config")))
        edited = ka.edit_text(example, {"sticky_keys": True, "bounce_keys_ms": 300})
        self.assertEqual(edited, example.replace("\nsticky_keys = false\n", "\nsticky_keys = true\n")
                         .replace("\nbounce_keys_ms = 0\n", "\nbounce_keys_ms = 300\n"))
        self.assertEqual(len(edited), len(example) + 1)

    def test_only_unchanged_primitives_of_the_pointer_helper_are_used(self):
        source = (STANDALONE / "keyboard_access_settings.py").read_text(encoding="utf-8")
        used = set(re.findall(r"\bbase\.([A-Za-z_][A-Za-z0-9_]*)", source))
        # Shared with pointer_settings.py; that file belongs to the pointer settings.
        shared = {"config_path", "Compositor", "_open_directory", "_read_at", "_decode", "_revision", "_lines",
                  "_body", "_statements", "_key_path", "_equals", "_scalar", "PointerError"}
        self.assertEqual(used, shared)
        for name in sorted(shared | {"_Events", "MAX_CONFIG_BYTES"}):
            self.assertTrue(hasattr(ka.base, name), name)
        self.assertIs(ka.SettingsError, ka.base.PointerError)
        for method in ("find", "check", "reload"):
            self.assertTrue(callable(getattr(ka.base.Compositor, method)), method)
        self.assertEqual(Path(ka.base.__file__).resolve(), (STANDALONE / "pointer_settings.py").resolve())

    def test_the_file_is_the_one_the_compositor_reads(self):
        self.assertEqual(ka.base.config_path({"XDG_CONFIG_HOME": "/c", "HOME": "/h"}),
                         Path("/c/marshmallow/compositor.toml"))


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

    def run_change(self, changes, compositor=None, expected=None, environ=None):
        compositor = compositor or FakeCompositor()
        out = io.StringIO()
        status = ka.change(ka.validated(changes), expected, environ=environ or self.environ,
                           compositor=compositor, out=out)
        events = [json.loads(line) for line in out.getvalue().splitlines()]
        return status, events, compositor

    def leftovers(self):
        return sorted(entry.name for entry in self.path.parent.iterdir() if entry.name != self.path.name)

    def test_a_missing_file_can_be_changed_and_reads_as_off(self):
        reply = ka.current(self.environ, FakeCompositor())
        self.assertEqual(reply["ok"], True)
        self.assertEqual((reply["writable"], reply["reason"], reply["revision"], reply["accepted"]),
                         (True, "", "missing", True))
        self.assertEqual(reply["values"], OFF)
        self.assertEqual(reply["sources"], said("default"))
        self.assertEqual(reply["path"], str(self.path))
        self.assertFalse(self.path.parent.exists(), "looking creates nothing")

    def test_reading_says_what_the_file_holds_and_whether_the_compositor_takes_it(self):
        text = INSTALLED.replace("bounce_keys_ms = 0", "bounce_keys_ms = 75")
        self.write(text)
        compositor = FakeCompositor()
        reply = ka.current(self.environ, compositor)
        self.assertEqual((reply["writable"], reply["accepted"]), (True, True))
        self.assertEqual(compositor.checked, [text])
        self.assertEqual(reply["revision"], ka.base._revision(text.encode()))
        self.assertEqual(reply["values"], dict(OFF, bounce_keys_ms=75))
        self.assertEqual(reply["sources"], said("config", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="default"))
        self.assertEqual(ka.current(self.environ, FakeCompositor(accepts=False))["accepted"], False)
        self.assertIsNone(ka.current(self.environ, None)["accepted"], "no compositor to ask")
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)

    def test_reading_explains_why_a_file_cannot_be_changed_here(self):
        self.write("accessibility = { sticky_keys = true }\n")
        reply = ka.current(self.environ, FakeCompositor())
        self.assertEqual((reply["writable"], reply["reason"], reply["revision"]), (False, "unsupported-layout", ""))
        self.assertEqual(set(reply["sources"].values()), {"unknown"})
        self.assertEqual(reply["values"], OFF)

        self.write(INSTALLED.replace("sticky_keys = false ", "sticky_keys = true "))
        safe = ka.current(dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"), FakeCompositor())
        self.assertEqual((safe["writable"], safe["reason"]), (False, "safe-mode"))
        self.assertEqual(safe["values"]["sticky_keys"], True, "the file is still shown")

        self.path.unlink()
        target = self.home / "elsewhere.toml"
        target.write_text(INSTALLED, encoding="utf-8")
        self.path.symlink_to(target)
        linked = ka.current(self.environ, FakeCompositor())
        self.assertEqual((linked["writable"], linked["reason"]), (False, "symlink"))

        self.path.unlink()
        self.path.write_bytes(b"[accessibility]\nsticky_keys = \xff\n")
        self.assertEqual(ka.current(self.environ, FakeCompositor())["reason"], "unsupported-file")

    def test_a_change_is_checked_written_and_reloaded(self):
        self.write(INSTALLED, mode=0o640)
        revision = ka.base._revision(INSTALLED.encode())
        status, events, compositor = self.run_change({"sticky_keys": True, "bounce_keys_ms": 300}, expected=revision)
        expected = INSTALLED.replace("sticky_keys = false ", "sticky_keys = true ").replace(
            "bounce_keys_ms = 0\n", "bounce_keys_ms = 300\n")
        self.assertEqual(status, 0)
        self.assertEqual(len(events), 1)
        self.assertEqual((events[0]["ok"], events[0]["event"], events[0]["reload"]), (True, "applied", "confirmed"))
        self.assertEqual(events[0]["values"], dict(OFF, sticky_keys=True, bounce_keys_ms=300))
        self.assertEqual(events[0]["sources"], said("config", slow_keys_ms="default", mouse_keys="default", right_alt_hangul="default"))
        self.assertEqual(events[0]["revision"], ka.base._revision(expected.encode()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), expected)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640, "the file keeps its mode")
        self.assertEqual(compositor.checked, [expected], "the staged file is checked before it replaces the old one")
        self.assertEqual(compositor.reloads, 1)
        self.assertEqual(self.leftovers(), [])

    def test_every_other_byte_of_the_file_stays(self):
        text = INSTALLED.replace("\n", "\r\n")
        self.path.parent.mkdir(mode=0o700)
        self.path.write_bytes(text.encode("utf-8"))
        status, events, _ = self.run_change({"bounce_keys_ms": 1000})
        self.assertEqual(status, 0)
        self.assertEqual(self.path.read_bytes(), text.replace("bounce_keys_ms = 0\r\n", "bounce_keys_ms = 1000\r\n").encode("utf-8"))

    def test_the_first_change_creates_a_private_file(self):
        status, events, compositor = self.run_change({"sticky_keys": True}, expected="missing")
        self.assertEqual((status, events[0]["event"], events[0]["reload"]), (0, "applied", "confirmed"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[accessibility]\nsticky_keys = true\n")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(events[0]["sources"], said("default", sticky_keys="config"))
        self.assertEqual(compositor.reloads, 1)

    def test_nothing_is_written_or_reloaded_when_the_file_already_says_so(self):
        status, events, compositor = self.run_change(OFF, expected="missing")
        self.assertEqual((status, events[0]["event"], events[0]["reload"], events[0]["revision"]),
                         (0, "applied", "unchanged", "missing"))
        self.assertFalse(self.path.exists(), "the defaults need no file")
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))

        self.write(INSTALLED)
        before = self.path.stat()
        status, events, compositor = self.run_change(OFF)
        self.assertEqual((status, events[0]["reload"], events[0]["values"]), (0, "unchanged", OFF))
        self.assertEqual(events[0]["revision"], ka.base._revision(INSTALLED.encode()))
        after = self.path.stat()
        self.assertEqual((before.st_ino, before.st_mtime_ns), (after.st_ino, after.st_mtime_ns))
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))
        self.assertEqual(self.leftovers(), [])

    def test_a_file_that_changed_since_it_was_read_is_left_alone(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"sticky_keys": True}, expected="missing")
        self.assertEqual((status, events), (1, [{"ok": False, "event": "failed", "error": "conflict"}]))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))

        # Edited by someone else between the check and the rename.
        def meddle(text):
            self.path.write_text(INSTALLED + "# edited\n", encoding="utf-8")
            return True
        status, events, compositor = self.run_change({"sticky_keys": True}, FakeCompositor(accepts=meddle))
        self.assertEqual((status, events[-1]["error"]), (1, "conflict"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED + "# edited\n")
        self.assertEqual(compositor.reloads, 0)
        self.assertEqual(self.leftovers(), [])

    def test_a_config_the_compositor_refuses_never_replaces_the_file(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"sticky_keys": True}, FakeCompositor(accepts=False))
        self.assertEqual((status, events[-1]["error"]), (1, "config-rejected"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual(compositor.reloads, 0)
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_that_fails_puts_the_old_file_back(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"sticky_keys": True},
                                                     FakeCompositor(reload=ka.SettingsError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual(compositor.reloads, 1)
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_that_fails_on_a_new_file_removes_it_again(self):
        status, events, _ = self.run_change({"sticky_keys": True},
                                            FakeCompositor(reload=ka.SettingsError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        self.assertFalse(self.path.exists())
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_nobody_confirmed_puts_the_old_file_back_and_reloads_again(self):
        self.write(INSTALLED)
        compositor = FakeCompositor(reload=[ka.SettingsError("reload-timeout"), "confirmed"])
        status, events, _ = self.run_change({"sticky_keys": True, "bounce_keys_ms": 300}, compositor)
        self.assertEqual((status, events[-1]["error"]), (1, "reload-timeout"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        self.assertEqual(compositor.reloads, 2)
        self.assertEqual(self.leftovers(), [])

        # A file that did not exist is not reloaded at all, so the earlier
        # values stay behind as explicit keys the compositor can apply again.
        self.path.unlink()
        compositor = FakeCompositor(reload=[ka.SettingsError("reload-timeout"), ka.SettingsError("reload-timeout")])
        status, events, _ = self.run_change({"sticky_keys": True}, compositor)
        self.assertEqual((status, events[-1]["error"]), (1, "reload-timeout"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "[accessibility]\nsticky_keys = false\n")
        self.assertEqual(compositor.reloads, 2)

    def test_a_file_that_cannot_be_put_back_says_so(self):
        self.write(INSTALLED)

        class Meddling(FakeCompositor):
            def reload(inner):
                self.path.write_text(INSTALLED + "# edited\n", encoding="utf-8")
                raise ka.SettingsError("reload-failed")
        status, events, _ = self.run_change({"sticky_keys": True}, Meddling())
        self.assertEqual((status, events[-1]["error"]), (1, "restore-failed"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED + "# edited\n")
        self.assertEqual(self.leftovers(), [])

    def test_reset_turns_both_off_and_keeps_the_rest_of_the_table(self):
        text = INSTALLED.replace("sticky_keys = false ", "sticky_keys = true ").replace(
            "bounce_keys_ms = 0\n", "bounce_keys_ms = 450\n")
        self.write(text)
        out = io.StringIO()
        verb, changes, expected = ka.parse_arguments(["reset", "--expected", ka.base._revision(text.encode())])
        self.assertEqual(ka.change(changes, expected, environ=self.environ, compositor=FakeCompositor(), out=out), 0)
        reply = json.loads(out.getvalue())
        self.assertEqual((verb, reply["event"], reply["values"]), ("reset", "applied", OFF))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_slow_keys_are_changed_and_reset_like_the_others(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"slow_keys_ms": 300}, expected=ka.base._revision(INSTALLED.encode()))
        self.assertEqual((status, events[0]["event"], events[0]["reload"]), (0, "applied", "confirmed"))
        self.assertEqual(events[0]["values"], dict(OFF, slow_keys_ms=300))
        self.assertEqual(events[0]["sources"], said("config", mouse_keys="default", right_alt_hangul="default"))
        written = self.path.read_text(encoding="utf-8")
        self.assertEqual(written, INSTALLED.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nslow_keys_ms = 300\n"))
        self.assertEqual(compositor.checked, [written])
        self.assertEqual(ka.current(self.environ, FakeCompositor())["values"], dict(OFF, slow_keys_ms=300))
        # `reset` turns it off again where it stands.
        out = io.StringIO()
        _, changes, expected = ka.parse_arguments(["reset", "--expected", ka.base._revision(written.encode())])
        self.assertEqual(ka.change(changes, expected, environ=self.environ, compositor=FakeCompositor(), out=out), 0)
        self.assertEqual(json.loads(out.getvalue())["values"], OFF)
        self.assertEqual(self.path.read_text(encoding="utf-8"), written.replace("slow_keys_ms = 300\n", "slow_keys_ms = 0\n"))
        self.assertEqual(self.leftovers(), [])

    def test_mouse_keys_are_changed_and_reset_like_the_others(self):
        self.write(INSTALLED)
        status, events, compositor = self.run_change({"mouse_keys": True}, expected=ka.base._revision(INSTALLED.encode()))
        self.assertEqual((status, events[0]["event"], events[0]["reload"]), (0, "applied", "confirmed"))
        self.assertEqual(events[0]["values"], dict(OFF, mouse_keys=True))
        self.assertEqual(events[0]["sources"], said("config", slow_keys_ms="default", right_alt_hangul="default"))
        written = self.path.read_text(encoding="utf-8")
        self.assertEqual(written, INSTALLED.replace("bounce_keys_ms = 0\n", "bounce_keys_ms = 0\nmouse_keys = true\n"))
        self.assertEqual(compositor.checked, [written])
        self.assertEqual(ka.current(self.environ, FakeCompositor())["values"], dict(OFF, mouse_keys=True))
        # A compositor from before mouse keys refuses the key: nothing is written.
        self.write(INSTALLED)
        status, events, _ = self.run_change({"mouse_keys": True}, compositor=FakeCompositor(accepts=False))
        self.assertEqual((status, events[-1]["error"]), (1, "config-rejected"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)
        # `reset` turns it off again where it stands.
        self.write(written)
        out = io.StringIO()
        _, changes, expected = ka.parse_arguments(["reset", "--expected", ka.base._revision(written.encode())])
        self.assertEqual(ka.change(changes, expected, environ=self.environ, compositor=FakeCompositor(), out=out), 0)
        self.assertEqual(json.loads(out.getvalue())["values"], OFF)
        self.assertEqual(self.path.read_text(encoding="utf-8"), written.replace("mouse_keys = true\n", "mouse_keys = false\n"))
        self.assertEqual(self.leftovers(), [])

    def test_the_hangul_key_switch_is_changed_and_reset_like_the_others(self):
        keyboard = INSTALLED + '\n[keyboard]\nlayout = "kr"\noptions = "ctrl:nocaps"\n'
        self.write(keyboard)
        status, events, compositor = self.run_change({"right_alt_hangul": True}, expected=ka.base._revision(keyboard.encode()))
        self.assertEqual((status, events[0]["event"], events[0]["reload"]), (0, "applied", "confirmed"))
        self.assertEqual(events[0]["values"], dict(OFF, right_alt_hangul=True))
        self.assertEqual(events[0]["sources"], said("config", slow_keys_ms="default", mouse_keys="default"))
        written = self.path.read_text(encoding="utf-8")
        self.assertEqual(written, keyboard + "right_alt_hangul = true\n")
        self.assertEqual(compositor.checked, [written])
        self.assertEqual(compositor.reloads, 1)
        # A compositor from before the key refuses it: nothing is written.
        self.write(keyboard)
        status, events, _ = self.run_change({"right_alt_hangul": True}, compositor=FakeCompositor(accepts=False))
        self.assertEqual((status, events[-1]["error"]), (1, "config-rejected"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), keyboard)
        # A keymap the compositor cannot build fails the reload: the old file comes back.
        status, events, _ = self.run_change({"right_alt_hangul": True},
                                            compositor=FakeCompositor(reload=ka.SettingsError("reload-failed")))
        self.assertEqual((status, events[-1]["error"]), (1, "reload-failed"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), keyboard)
        # `reset` turns it off again where it stands, and leaves the layout and options alone.
        self.write(written)
        out = io.StringIO()
        _, changes, expected = ka.parse_arguments(["reset", "--expected", ka.base._revision(written.encode())])
        self.assertEqual(ka.change(changes, expected, environ=self.environ, compositor=FakeCompositor(), out=out), 0)
        self.assertEqual(json.loads(out.getvalue())["values"], OFF)
        self.assertEqual(self.path.read_text(encoding="utf-8"), keyboard + "right_alt_hangul = false\n")
        self.assertEqual(self.leftovers(), [])

    def test_a_keyboard_table_written_another_way_keeps_the_card_usable(self):
        inline = 'keyboard = { layout = "kr" }\n' + INSTALLED.replace("sticky_keys = false ", "sticky_keys = true ")
        self.write(inline)
        reply = ka.current(self.environ, FakeCompositor())
        self.assertEqual((reply["ok"], reply["writable"], reply["reason"]), (True, True, ""))
        self.assertEqual(reply["values"], dict(OFF, sticky_keys=True))
        self.assertEqual(reply["sources"]["right_alt_hangul"], "unknown")
        self.assertEqual(reply["sources"]["sticky_keys"], "config")
        # The switch itself cannot be changed in such a file, and nothing is written.
        status, events, compositor = self.run_change({"right_alt_hangul": True})
        self.assertEqual((status, events[-1]["error"]), (1, "unsupported-layout"))
        self.assertEqual((self.path.read_text(encoding="utf-8"), compositor.reloads), (inline, 0))
        # The command's `reset` still resets the accessibility keys and leaves [keyboard] alone.
        out = io.StringIO()
        with mock.patch.object(ka.base.Compositor, "find", return_value=FakeCompositor()), \
                mock.patch.dict(os.environ, self.environ), redirect_stdout(out):
            os.environ.pop("MARSHMALLOW_SESSION_SAFE_MODE", None)
            self.assertEqual(ka.main(["reset", "--expected", ka.base._revision(inline.encode())]), 0)
        reply = json.loads(out.getvalue())
        self.assertEqual((reply["event"], reply["values"], reply["sources"]["right_alt_hangul"]), ("applied", OFF, "unknown"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), 'keyboard = { layout = "kr" }\n' + INSTALLED)
        self.assertEqual(self.leftovers(), [])

    def test_safe_mode_and_a_second_writer_are_refused(self):
        self.write(INSTALLED)
        status, events, _ = self.run_change({"sticky_keys": True},
                                            environ=dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"))
        self.assertEqual((status, events[-1]["error"]), (1, "safe-mode"))
        holder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status, events, _ = self.run_change({"sticky_keys": True})
            self.assertEqual((status, events[-1]["error"]), (1, "busy"))
        finally:
            os.close(holder)
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_a_file_that_is_not_plainly_the_users_is_refused(self):
        target = self.home / "elsewhere.toml"
        target.write_text(INSTALLED, encoding="utf-8")
        self.path.parent.mkdir()
        self.path.symlink_to(target)
        status, events, _ = self.run_change({"sticky_keys": True})
        self.assertEqual((status, events[-1]["error"]), (1, "symlink"))
        self.assertEqual(target.read_text(encoding="utf-8"), INSTALLED)
        self.path.unlink()
        self.write(INSTALLED)
        os.link(self.path, self.home / "second-name.toml")
        status, events, _ = self.run_change({"sticky_keys": True})
        self.assertEqual((status, events[-1]["error"]), (1, "unsupported-file"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_a_layout_it_cannot_verify_is_refused_before_anything_is_written(self):
        text = "[accessibility]\nsticky_keys = true\nsticky_keys = false\n"
        self.write(text)
        status, events, compositor = self.run_change({"sticky_keys": True})
        self.assertEqual((status, events[-1]["error"]), (1, "unsupported-layout"))
        self.assertEqual(self.path.read_text(encoding="utf-8"), text)
        self.assertEqual((compositor.checked, compositor.reloads), ([], 0))

    def test_the_command_prints_one_json_line(self):
        self.write(INSTALLED)
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ka.base.Compositor, "find",
                side_effect=ka.SettingsError("compositor-unavailable")), redirect_stdout(out):
            self.assertEqual(ka.main(["get"]), 0)
            self.assertEqual(ka.main(["set", "{}"]), 2)
            # Without a compositor nothing is written.
            self.assertEqual(ka.main(["set", '{"sticky_keys": true}']), 1)
            self.assertEqual(ka.main(["reset"]), 1)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 4)
        self.assertEqual((lines[0]["ok"], lines[0]["writable"], lines[0]["accepted"]), (True, True, None))
        self.assertEqual(lines[0]["values"], OFF)
        self.assertEqual(lines[1], {"ok": False, "event": "failed", "error": "invalid-request"})
        self.assertEqual(lines[2], {"ok": False, "event": "failed", "error": "compositor-unavailable"})
        self.assertEqual(lines[3], lines[2])
        self.assertEqual(self.path.read_text(encoding="utf-8"), INSTALLED)

    def test_the_script_runs_as_a_command(self):
        import subprocess
        result = subprocess.run([sys.executable, "-B", str(STANDALONE / "keyboard_access_settings.py"), "get"],
                                env={"XDG_CONFIG_HOME": str(self.home), "HOME": str(self.home), "PATH": "/nonexistent"},
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        reply = json.loads(result.stdout)
        self.assertEqual((reply["ok"], reply["revision"], reply["values"]), (True, "missing", OFF))
        self.assertEqual(result.stdout.count("\n"), 1)


if __name__ == "__main__":
    unittest.main()
