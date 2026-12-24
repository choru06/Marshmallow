# SPDX-License-Identifier: MIT
"""The shortcut editor's helper: the one block of compositor.toml it owns, what
a move, an unbind and a reset put there, and how a change is checked,
reloaded or put back.

No compositor runs here. Its commands (--check-config, msg reload, msg binds)
are a stand-in object that merges the built-in keys below with the file the
way config.rs does; the real ones are exercised by the compositor's own tests.
"""

import fcntl
import importlib.util
import io
import json
import os
import re
import signal
import stat
import sys
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
STANDALONE = ROOT / "companion-shell" / "standalone"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("shortcut_settings", STANDALONE / "shortcut_settings.py")
ss = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ss)

SHELL = ["qs", "ipc", "--path", "/shell/shell.qml", "call", "marshmallow"]
PROFILE = """# Marshmallow
touchpad_gestures = true

[input]
tap_to_click = true   # 터치패드 탭으로 클릭

[[binding]]
keys = "Super+A"
action = "spawn"
command = ["qs", "ipc", "--path", "/shell/shell.qml", "call", "marshmallow", "toggleApps"]

[[binding]]
keys = "Super+D"
action = "spawn"
command = ["qs", "ipc", "--path", "/shell/shell.qml", "call", "marshmallow", "toggleDock"]

[[binding]]
keys = "Super+L"
action = "spawn"
command = ["loginctl", "lock-session"]
allow_when_locked = true
"""
# A few of the compositor's built-in keys (config.rs, default_bindings).
BUILT_IN = [
    ("Super+Q", "close", None),
    ("Print", "screenshot", None),
    ("Super+Shift+E", "quit", None),
    ("Super+Return", "spawn", ["kitty"]),
    ("Super+M", "minimize", None),
    ("Alt+Tab", "cycle-windows", None),
    ("Super+Tab", "cycle-windows", None),
    ("Super+Prior", "workspace-previous", None),
]


def block(*entries):
    lines = [ss.BEGIN]
    for entry in entries:
        lines += ["[[binding]]", 'keys = "%s"' % entry[0], 'action = "%s"' % entry[1]]
        lines += list(entry[2:])
    return "\n".join(lines + [ss.END]) + "\n"


def merged(text):
    """The rows ``msg binds`` would give for this file."""
    document = tomllib.loads(text)
    rows = {}
    if document.get("default_bindings", True):
        for keys, action, command in BUILT_IN:
            rows[ss.identity(keys)] = (keys, action, command, False)
    for table in document.get("binding", []):
        key = ss.identity(table["keys"])
        rows.pop(key, None)
        if table["action"] != "none":
            rows[key] = (ss.spelled(table["keys"]), table["action"], table.get("command"),
                         table.get("allow_when_locked", False))
    return [{"keys": keys, "action": action, "default": (keys, action, command) in BUILT_IN and not locked}
            for keys, action, command, locked in rows.values()]


class FakeCompositor:
    """--check-config, msg reload and msg binds, without a compositor."""

    def __init__(self, path=None, accepts=True, reload="confirmed", binds=None):
        self.path, self.accepts, self.result, self.rows = path, accepts, reload, binds
        self.checked, self.reloads, self.asked = [], 0, 0

    def check(self, fd):
        text = os.pread(fd, ss.MAX_CONFIG_BYTES, 0).decode("utf-8")
        self.checked.append(text)
        return self.accepts(text) if callable(self.accepts) else self.accepts

    def reload(self):
        self.reloads += 1
        result = self.result.pop(0) if isinstance(self.result, list) else self.result
        if isinstance(result, Exception):
            raise result
        return result

    def binds(self):
        self.asked += 1
        if self.rows is not None:
            return self.rows
        text = self.path.read_text(encoding="utf-8") if self.path and self.path.exists() else ""
        return {"ok": True, "binds": merged(text), "super_tap": None}


def bindings(text):
    return ss.Bindings(ss.Layout(text), ss.live_bindings({"ok": True, "binds": merged(text)}))


def after(text, *steps):
    """The file after each step, every one seeing what the last one left."""
    for step in steps:
        state = bindings(text)
        step(state)
        text = ss.Layout(text).edited(state.checked())
    return text


def entries(text):
    return [(entry["keys"], entry["action"]) for entry in ss.Layout(text).entries]


def code(run, *args, **kwargs):
    try:
        run(*args, **kwargs)
    except ss.Refusal as error:
        return error.code
    return ""


class KeyTests(unittest.TestCase):
    def test_a_key_is_written_one_way(self):
        for text, result in {"Super+Q": "Super+Q", "Shift+Super+q": "Super+Shift+Q", "Alt+Ctrl+Delete": "Ctrl+Alt+Delete",
                             "Super+Page_Up": "Super+Prior", "Super+Page_Down": "Super+Next", "Print": "Print",
                             "Super+space": "Super+space", "Super+Return": "Super+Return", "Super+grave": "Super+grave",
                             "XF86AudioRaiseVolume": "XF86AudioRaiseVolume", "Super+F11": "Super+F11",
                             "Super+1": "Super+1"}.items():
            self.assertEqual(ss.spelled(text), result, text)
            self.assertEqual(ss.spelled(result), result, "written once, it stays as it is")

    def test_anything_else_is_not_a_key(self):
        for text in ("", "+", "Super+", "+Q", "Hyper+Q", "super+Q", "Win+Q", "Super+Super+Q", "Super + Q", "Super+Q ",
                     "Super+Q;rm", "Super+$(x)", "Super+Q\n", "Super+\u00e9", "Super+" + "x" * 65, "x" * 200, None, 5,
                     ["Super+Q"], "Super+Q\0"):
            self.assertIsNone(ss.spelled(text), repr(text))

    def test_a_declared_key_is_compared_the_way_the_compositor_compares_it(self):
        same = ["Super+Q", "super+q", "Win+Q", "logo + q", " MOD4+Q", "Meta+q"]
        self.assertEqual({ss.identity(text) for text in same}, {ss.identity("Super+Q")})
        self.assertEqual(ss.identity("Shift+Control+Mod1+Tab"), ss.identity("Ctrl+Alt+Shift+Tab"))
        self.assertEqual(ss.identity("Super+Page_Up"), ss.identity("Super+Prior"))
        self.assertEqual(ss.identity("Super+Page_Down"), ss.identity("Super+next"))
        self.assertNotEqual(ss.identity("Super+Q"), ss.identity("Super+Shift+Q"))
        self.assertNotEqual(ss.identity("Super+Q"), ss.identity("Ctrl+Q"))
        for text in ("", "Super+", "Hyper+Q", "Super+Super+Q", "Super+Win+Q", None, 5, "Super+Q\0"):
            self.assertIsNone(ss.identity(text), repr(text))

    def test_a_key_that_types_or_moves_needs_super_ctrl_or_alt(self):
        for keys in ("Super+A", "Ctrl+Alt+Delete", "Alt+Tab", "Super+Shift+Return", "Print", "F8", "Shift+F8",
                     "XF86AudioMute", "Pause"):
            self.assertTrue(ss.usable_alone(keys), keys)
        for keys in ("A", "Shift+A", "1", "Tab", "Shift+Tab", "Return", "space", "Left", "Home", "Prior", "BackSpace",
                     "Delete", "Escape", "Shift+Escape", "grave", "KP_Enter", "Menu"):
            self.assertFalse(ss.usable_alone(keys), keys)


class TextTests(unittest.TestCase):
    def test_a_file_without_the_block_is_all_the_users(self):
        layout = ss.Layout(PROFILE)
        self.assertEqual((layout.outside, layout.entries), (PROFILE, []))
        self.assertEqual([table["keys"] for table in layout.own], ["Super+A", "Super+D", "Super+L"])
        self.assertEqual(layout.rendered([]), PROFILE)
        empty = ss.Layout("")
        self.assertEqual((empty.outside, empty.entries, empty.own), ("", [], []))

    def test_the_block_is_written_at_the_end_in_one_form(self):
        text = ss.Layout(PROFILE).edited([{"keys": "Super+W", "action": "close"}, {"keys": "Super+Q", "action": "none"}])
        self.assertEqual(text, PROFILE + "\n" + """# >>> marshmallow shortcut editor (managed block; put your own bindings above)
[[binding]]
keys = "Super+W"
action = "close"
[[binding]]
keys = "Super+Q"
action = "none"
# <<< marshmallow shortcut editor
""")
        again = ss.Layout(text)
        self.assertEqual(again.outside, PROFILE, "every byte outside the block is the user's")
        self.assertEqual(entries(text), [("Super+W", "close"), ("Super+Q", "none")])
        self.assertEqual(again.edited([]), PROFILE, "and the file is as it was once the block goes")
        # The module's own description shows the same block.
        self.assertIn(ss.BEGIN + "\n", ss.__doc__.replace("\n    ", "\n"))
        self.assertIn(ss.END + "\n", ss.__doc__.replace("\n    ", "\n"))

    def test_a_command_and_the_lock_flag_are_written_with_their_entry(self):
        entry = {"keys": "Super+Z", "action": "spawn", "command": ["sh", "-c", 'echo "a\\b"\t\u00e9 \U0001f600 \x7f', ""],
                 "allow_when_locked": True}
        text = ss.Layout(PROFILE).edited([entry])
        self.assertIn('command = ["sh", "-c", "echo \\"a\\\\b\\"\\u0009\u00e9 \U0001f600 \\u007F", ""]\n'
                      "allow_when_locked = true\n" + ss.END, text)
        self.assertEqual(ss.Layout(text).entries, [entry])
        self.assertEqual(tomllib.loads(text)["binding"][-1], entry)

    def test_the_first_block_of_a_file_needs_no_line_above_it(self):
        text = ss.Layout("").edited([{"keys": "Super+Q", "action": "none"}])
        self.assertEqual(text, block(("Super+Q", "none")))
        self.assertEqual(ss.Layout(text).outside, "")
        self.assertEqual(ss.Layout(text).edited([]), "")

    def test_line_endings_follow_the_file_and_a_last_line_is_ended(self):
        text = ss.Layout("a = 1").edited([{"keys": "Super+Q", "action": "none"}])
        self.assertEqual(text, "a = 1\n\n" + block(("Super+Q", "none")))
        self.assertEqual(ss.Layout(text).outside, "a = 1\n")
        windows = ss.Layout("a = 1\r\nb = 2\r\n").edited([{"keys": "Super+Q", "action": "none"}])
        self.assertEqual(windows, "a = 1\r\nb = 2\r\n\r\n" + block(("Super+Q", "none")).replace("\n", "\r\n"))
        self.assertEqual(ss.Layout(windows).outside, "a = 1\r\nb = 2\r\n")
        self.assertEqual(entries(windows), [("Super+Q", "none")])

    def test_blank_lines_the_user_left_stay(self):
        spaced = PROFILE + "\n\n"
        text = ss.Layout(spaced).edited([{"keys": "Super+Q", "action": "none"}])
        self.assertEqual(text, spaced + "\n" + block(("Super+Q", "none")))
        self.assertEqual(ss.Layout(text).edited([]), spaced)
        # Without the line above the block, nothing of the user's is taken for it.
        tight = PROFILE + block(("Super+Q", "none"))
        self.assertEqual(ss.Layout(tight).outside, PROFILE)
        self.assertEqual(ss.Layout(tight).edited([{"keys": "Super+M", "action": "none"}]),
                         PROFILE + "\n" + block(("Super+M", "none")))

    def test_marker_text_inside_a_value_is_not_a_marker(self):
        text = 'note = """\n' + ss.BEGIN + "\n" + ss.END + '\n"""\nlist = [\n' + ss.BEGIN + "\n]\n"
        layout = ss.Layout(text)
        self.assertEqual((layout.outside, layout.entries), (text, []))
        edited = layout.edited([{"keys": "Super+Q", "action": "none"}])
        self.assertEqual(edited, text + "\n" + block(("Super+Q", "none")))
        self.assertEqual(ss.Layout(edited).outside, text)

    def test_damaged_markers_are_refused(self):
        good = block(("Super+Q", "none"))
        cases = {
            "no end": good.replace(ss.END + "\n", ""),
            "no begin": good.replace(ss.BEGIN + "\n", ""),
            "two blocks": good + good,
            "two begins": ss.BEGIN + "\n" + good,
            "two ends": good + ss.END + "\n",
            "end first": ss.END + "\n" + ss.BEGIN + "\n",
            "begin reworded": good.replace("put your own bindings above", "mine"),
            "begin cut short": good.replace(ss.BEGIN, "# >>> marshmallow shortcut editor"),
            "end reworded": good.replace(ss.END, ss.END + " (end)"),
            "indented": good.replace(ss.BEGIN, "  " + ss.BEGIN),
        }
        for name, text in cases.items():
            self.assertEqual(code(ss.Layout, PROFILE + "\n" + text), "markers-damaged", name)

    def test_a_block_that_holds_anything_but_its_entries_is_refused(self):
        cases = {
            "a setting": block(("Super+Q", "none")).replace(ss.END, "[input]\nleft_handed = true\n" + ss.END),
            "a key before any entry": ss.BEGIN + '\nkeys = "Super+Q"\n' + ss.END + "\n",
            "an unknown field": block(("Super+Q", "none", "title = 1")),
            "none with a command": block(("Super+Q", "none", 'command = ["x"]')),
            "none with the lock flag": block(("Super+Q", "none", "allow_when_locked = true")),
            "a command on another action": block(("Super+W", "close", 'command = ["x"]')),
            "spawn without a command": block(("Super+W", "spawn")),
            "spawn with an empty command": block(("Super+W", "spawn", "command = []")),
            "a key spelled another way": block(("super+q", "none")),
            "a key that is not one": block(("Hyper+Q", "none")),
            "an action that is not text": block(("Super+Q", "none")).replace('action = "none"', "action = 3"),
            "a key twice": block(("Super+Q", "none"), ("Super+Q", "close")),
            "not toml": block(("Super+Q", "none")).replace('"none"', '"none'),
        }
        for name, text in cases.items():
            self.assertIn(code(ss.Layout, PROFILE + "\n" + text), ("block-damaged", "config-invalid"), name)
        self.assertEqual(code(ss.Layout, PROFILE + "\n" + cases["an unknown field"]), "block-damaged")
        # Notes and blank lines inside are read past; the next change writes the block afresh.
        noted = block(("Super+Q", "none")).replace("[[binding]]", "\n# mine\n[[binding]]")
        self.assertEqual(entries(PROFILE + "\n" + noted), [("Super+Q", "none")])
        self.assertEqual(ss.Layout(PROFILE + "\n" + noted).edited([{"keys": "Super+Q", "action": "none"}]),
                         PROFILE + "\n" + block(("Super+Q", "none")))

    def test_the_block_has_to_be_the_last_word_on_bindings(self):
        managed = "\n" + block(("Super+W", "close"), ("Super+Q", "none"))
        below = PROFILE + managed + '[[binding]]\nkeys = "Super+W"\naction = "quit"\n'
        self.assertEqual(code(ss.Layout, below), "block-not-last")
        # A key below the block would join its last entry.
        self.assertEqual(code(ss.Layout, PROFILE + managed + "left_handed = true\n"), "block-damaged")

    def test_other_tables_below_the_block_stay_and_the_block_moves_under_them(self):
        # The pointer settings add their table at the end of a file that has none.
        tail = "[output]\nscale = 2\n# end\n"
        text = PROFILE + "\n" + block(("Super+W", "close"), ("Super+Q", "none")) + tail
        layout = ss.Layout(text)
        self.assertEqual(layout.outside, PROFILE + tail)
        self.assertEqual(entries(text), [("Super+W", "close"), ("Super+Q", "none")])
        moved = layout.edited(layout.entries + [{"keys": "Super+M", "action": "none"}])
        self.assertEqual(moved, PROFILE + tail + "\n" + block(("Super+W", "close"), ("Super+Q", "none"), ("Super+M", "none")))
        self.assertEqual(layout.edited([]), PROFILE + tail)

    def test_a_file_that_is_not_toml_is_refused(self):
        self.assertEqual(code(ss.Layout, "a = \n"), "config-invalid")
        self.assertEqual(code(ss.Layout, "binding = 3\n"), "config-invalid")
        self.assertEqual(code(ss.Layout, 'binding = ["Super+Q"]\n'), "config-invalid")
        with mock.patch.object(ss, "tomllib", None):
            self.assertEqual(code(ss.Layout, PROFILE), "toml-unavailable")


class RuleTests(unittest.TestCase):
    def step(self, verb, *args, **kwargs):
        return lambda state: getattr(ss, verb)(state, *args, **kwargs)

    def test_a_built_in_key_moves_by_binding_the_new_one_and_unbinding_the_old(self):
        state = bindings(PROFILE)
        self.assertIsNone(ss.move(state, "Super+Q", "Super+W"))
        self.assertEqual(state.checked(), [{"keys": "Super+W", "action": "close"}, {"keys": "Super+Q", "action": "none"}])
        text = ss.Layout(PROFILE).edited(state.checked())
        rows = {row["keys"]: row["action"] for row in merged(text)}
        self.assertEqual(rows.get("Super+W"), "close")
        self.assertNotIn("Super+Q", rows)

    def test_a_binding_of_the_file_moves_with_its_command_and_lock_flag(self):
        state = bindings(PROFILE)
        ss.move(state, "Super+L", "Super+Ctrl+L")
        self.assertEqual(state.checked(), [
            {"keys": "Super+Ctrl+L", "action": "spawn", "command": ["loginctl", "lock-session"], "allow_when_locked": True},
            {"keys": "Super+L", "action": "none"}])
        state = bindings(PROFILE)
        ss.move(state, "Super+A", "Super+Z")
        self.assertEqual(state.checked()[0], {"keys": "Super+Z", "action": "spawn", "command": SHELL + ["toggleApps"]})
        # However the file spells the key.
        state = bindings('[[binding]]\nkeys = "win + q"\naction = "minimize"\n')
        ss.move(state, "Super+Q", "Super+W")
        self.assertEqual(state.checked()[0], {"keys": "Super+W", "action": "minimize"})

    def test_a_command_that_is_not_in_the_file_is_not_copied_from_anywhere(self):
        self.assertEqual(code(ss.move, bindings(PROFILE), "Super+Return", "Super+T"), "not-editable")
        # Not even when the compositor names a shell function for it.
        live = {"ok": True, "binds": [{"keys": "Super+A", "action": "spawn", "shell": "toggleApps", "default": False}]}
        state = ss.Bindings(ss.Layout(""), ss.live_bindings(live))
        self.assertEqual(code(ss.move, state, "Super+A", "Super+Z"), "not-editable")

    def test_a_move_needs_a_bound_key_another_key_and_a_safe_one(self):
        self.assertEqual(code(ss.move, bindings(PROFILE), "Super+Y", "Super+W"), "not-bound")
        self.assertEqual(code(ss.move, bindings(PROFILE), "Super+Q", "Super+Q"), "same-key")
        for target in ("W", "Shift+W", "Tab", "Return", "Left"):
            self.assertEqual(code(ss.move, bindings(PROFILE), "Super+Q", target), "unsafe-keys", target)
        state = bindings(PROFILE)
        ss.move(state, "Super+Q", "F8")
        self.assertEqual(state.checked()[0], {"keys": "F8", "action": "close"})
        # A key the user's own file unbinds is not bound, whatever is built in.
        own = '[[binding]]\nkeys = "Super+Q"\naction = "none"\n'
        self.assertEqual(code(ss.move, bindings(own), "Super+Q", "Super+W"), "not-bound")
        state = bindings(own)
        ss.move(state, "Super+M", "Super+Q")
        self.assertEqual(state.checked()[0], {"keys": "Super+Q", "action": "minimize"})

    def test_a_key_in_use_is_taken_only_when_asked(self):
        state = bindings(PROFILE)
        with self.assertRaises(ss.KeyInUse) as refused:
            ss.move(state, "Super+Q", "Super+M")
        self.assertEqual((refused.exception.code, refused.exception.holder),
                         ("key-in-use", {"keys": "Super+M", "action": "minimize"}))
        self.assertEqual(state.checked(), [], "nothing was changed on the way")
        with self.assertRaises(ss.KeyInUse) as refused:
            ss.move(bindings(PROFILE), "Super+Q", "Super+A")
        self.assertEqual(refused.exception.holder, {"keys": "Super+A", "action": "spawn"})

        self.assertEqual(ss.move(state, "Super+Q", "Super+M", take_over=True), {"keys": "Super+M", "action": "minimize"})
        self.assertEqual(state.checked(), [{"keys": "Super+M", "action": "close"}, {"keys": "Super+Q", "action": "none"}])
        rows = {row["keys"]: row["action"] for row in merged(ss.Layout(PROFILE).edited(state.checked()))}
        self.assertEqual(rows["Super+M"], "close")
        self.assertNotIn("minimize", rows.values(), "the other action has no key left")

    def test_a_second_key_of_the_same_action_is_not_a_conflict(self):
        state = bindings(PROFILE)
        self.assertIsNone(ss.move(state, "Alt+Tab", "Super+Tab"))
        self.assertEqual(state.checked(), [{"keys": "Super+Tab", "action": "cycle-windows"},
                                           {"keys": "Alt+Tab", "action": "none"}])
        # Two commands are the same only when the file shows they are.
        twice = PROFILE + '[[binding]]\nkeys = "Super+Z"\naction = "spawn"\ncommand = ["loginctl", "lock-session"]\n'
        state = bindings(twice)
        self.assertIsNone(ss.move(state, "Super+L", "Super+Z"))
        self.assertEqual(code(ss.move, bindings(twice), "Super+A", "Super+Z"), "key-in-use")

    def test_an_entry_of_the_block_is_replaced_when_it_moves_again(self):
        text = after(PROFILE, self.step("move", "Super+Q", "Super+W"), self.step("move", "Super+W", "Super+E"))
        self.assertEqual(entries(text), [("Super+E", "close"), ("Super+Q", "none")])
        # Back on its own key there is nothing left to say.
        home = after(text, self.step("move", "Super+E", "Super+Q"))
        self.assertEqual(home, PROFILE)

    def test_taking_a_key_the_editor_gave_sends_the_other_action_home(self):
        text = after(PROFILE, self.step("move", "Super+Q", "Super+W"))
        state = bindings(text)
        self.assertEqual(ss.move(state, "Super+M", "Super+W", take_over=True), {"keys": "Super+W", "action": "close"})
        self.assertEqual(state.checked(), [{"keys": "Super+W", "action": "minimize"}, {"keys": "Super+M", "action": "none"}])
        rows = {row["keys"]: row["action"] for row in merged(ss.Layout(text).edited(state.checked()))}
        self.assertEqual((rows["Super+W"], rows["Super+Q"]), ("minimize", "close"))

    def test_a_taken_key_goes_back_to_its_action_when_the_taker_moves_on(self):
        text = after(PROFILE, self.step("move", "Super+Q", "Super+M", take_over=True),
                     self.step("move", "Super+M", "Super+E"))
        self.assertEqual(entries(text), [("Super+E", "close"), ("Super+Q", "none")])
        rows = {row["keys"]: row["action"] for row in merged(text)}
        self.assertEqual((rows["Super+E"], rows["Super+M"]), ("close", "minimize"))

    def test_a_key_stays_unbound_when_the_same_action_is_bound_under_the_entry(self):
        # Alt+Tab joins Super+Tab, which the compositor binds to the same action itself.
        text = after(PROFILE, self.step("move", "Alt+Tab", "Super+Tab"), self.step("move", "Super+Tab", "Super+J"))
        self.assertEqual(entries(text), [("Super+J", "cycle-windows"), ("Alt+Tab", "none"), ("Super+Tab", "none")])
        self.assertEqual([row["keys"] for row in merged(text) if row["action"] == "cycle-windows"], ["Super+J"])
        # The same for a line of the user's own file.
        own = PROFILE + '[[binding]]\nkeys = "Super+Z"\naction = "spawn"\ncommand = ["loginctl", "lock-session"]\n'
        text = after(own, self.step("move", "Super+L", "Super+Z"), self.step("move", "Super+Z", "Super+Y"))
        self.assertEqual(entries(text), [("Super+Y", "spawn"), ("Super+L", "none"), ("Super+Z", "none")])
        # And going back to a key it left, the entry simply goes.
        text = after(PROFILE, self.step("move", "Alt+Tab", "Super+J"), self.step("move", "Super+Tab", "Super+J"),
                     self.step("move", "Super+J", "Alt+Tab"))
        self.assertEqual(entries(text), [("Super+Tab", "none")])
        self.assertEqual([row["keys"] for row in merged(text) if row["action"] == "cycle-windows"], ["Alt+Tab"])

    def test_two_actions_can_swap_keys_through_a_third(self):
        text = after(PROFILE, self.step("move", "Super+M", "Super+F9"), self.step("move", "Super+Q", "Super+M"),
                     self.step("move", "Super+F9", "Super+Q"))
        rows = {row["keys"]: row["action"] for row in merged(text)}
        self.assertEqual((rows["Super+M"], rows["Super+Q"]), ("close", "minimize"))
        self.assertNotIn("Super+F9", rows)
        self.assertEqual(entries(text), [("Super+M", "close"), ("Super+Q", "minimize")])

    def test_unbinding_leaves_the_key_to_applications(self):
        text = after(PROFILE, self.step("unbind", "Super+Q"))
        self.assertEqual(entries(text), [("Super+Q", "none")])
        self.assertNotIn("Super+Q", [row["keys"] for row in merged(text)])
        self.assertEqual(code(ss.unbind, bindings(text), "Super+Q"), "not-bound")
        self.assertEqual(code(ss.unbind, bindings(PROFILE), "Super+Y"), "not-bound")
        # An entry of the block goes, and what its move unbound stays unbound.
        text = after(PROFILE, self.step("move", "Super+Q", "Super+W"), self.step("unbind", "Super+W"))
        self.assertEqual(entries(text), [("Super+Q", "none"), ("Super+W", "none")])
        self.assertNotIn("close", [row["action"] for row in merged(text)])
        # A key unbound for its own sake is not part of a later move.
        text = after(PROFILE, self.step("unbind", "Super+Q"), self.step("move", "Super+M", "Super+W"))
        self.assertEqual(entries(text), [("Super+Q", "none"), ("Super+W", "minimize"), ("Super+M", "none")])
        self.assertEqual(entries(after(text, self.step("reset", ["Super+W"]))), [("Super+Q", "none")])

    def test_reset_forgets_what_the_block_says_about_a_key(self):
        moved = after(PROFILE, self.step("move", "Super+Q", "Super+W"), self.step("move", "Super+A", "Super+Z"))
        self.assertEqual(entries(moved), [("Super+W", "close"), ("Super+Q", "none"), ("Super+Z", "spawn"),
                                          ("Super+A", "none")])
        # By the key an action was given: the entry and the key it left.
        self.assertEqual(entries(after(moved, self.step("reset", ["Super+W"]))), [("Super+Z", "spawn"), ("Super+A", "none")])
        # By a key that was unbound: only that key comes back.
        self.assertEqual(entries(after(moved, self.step("reset", ["Super+Q"]))),
                         [("Super+W", "close"), ("Super+Z", "spawn"), ("Super+A", "none")])
        self.assertEqual(after(moved, self.step("reset", ["Super+W", "Super+Z"])), PROFILE)
        self.assertEqual(after(moved, self.step("reset", ["Super+Y"])), moved)
        self.assertEqual(after(PROFILE, self.step("reset", ["Super+Q"])), PROFILE)

    def test_the_block_counts_toward_the_compositors_limit(self):
        row = '[[binding]]\nkeys = "Super+Y"\naction = "close"\n'
        full = bindings(row * (ss.MAX_USER_BINDINGS - 2))
        ss.move(full, "Super+Q", "Super+W")
        self.assertEqual(len(full.checked()), 2)
        over = bindings(row * (ss.MAX_USER_BINDINGS - 1))
        ss.move(over, "Super+Q", "Super+W")
        self.assertEqual(code(over.checked), "too-many-bindings")
        # Taking entries away is always possible.
        ss.reset(over, ["Super+W"])
        self.assertEqual(over.checked(), [])

    def test_a_reply_that_is_not_the_live_list_is_not_used(self):
        for reply in (None, [], {"ok": False, "error": "unknown request"}, {"ok": True}, {"ok": True, "binds": {}},
                      {"ok": "true", "binds": []}, {"ok": True, "binds": [{}] * (ss.MAX_LIVE_ROWS + 1)}):
            self.assertIsNone(ss.live_bindings(reply), repr(reply)[:40])
        rows = ss.live_bindings({"ok": True, "binds": [
            {"keys": "Super+Q", "action": "close", "default": True}, None, "Super+W", {"keys": "Hyper+W", "action": "close"},
            {"keys": "Super+E", "action": "rm -rf $(x)"}, {"keys": "Super+R", "action": 3}, {"keys": 5, "action": "close"},
            {"keys": "Super+q", "action": "quit"}, {"keys": "Super+T", "action": "snap-zone-main", "default": "yes"}]})
        self.assertEqual(rows, {ss.identity("Super+Q"): ("close", True), ss.identity("Super+T"): ("snap-zone-main", False)})


class RequestTests(unittest.TestCase):
    def parse(self, *argv):
        return ss.parse_arguments(list(argv))

    def test_the_command_line_takes_only_its_forms(self):
        revision = "a" * 64
        request = self.parse("move", "--from", "Super+q", "--to", "Shift+Super+w", "--take-over", "--expected", revision)
        self.assertEqual((request.verb, request.source, request.target, request.take_over, request.expected),
                         ("move", "Super+Q", "Super+Shift+W", True, revision))
        request = self.parse("move", "--to", "Super+W", "--from", "Super+Q")
        self.assertEqual((request.source, request.target, request.take_over, request.expected),
                         ("Super+Q", "Super+W", False, None))
        self.assertEqual(self.parse("unbind", "--keys", "Super+Page_Up").keys, ["Super+Prior"])
        self.assertEqual(self.parse("reset", "--expected", "missing", "--keys", "Super+W", "Print").keys, ["Super+W", "Print"])
        self.assertEqual((self.parse("reset-all").verb, self.parse("reset-all", "--expected", "missing").expected),
                         ("reset-all", "missing"))
        self.assertEqual(self.parse("get").verb, "get")
        self.assertTrue(self.parse("move", "--from", "Super+Q", "--to", "Super+W").needs_live)
        self.assertTrue(self.parse("unbind", "--keys", "Super+Q").needs_live)
        self.assertFalse(self.parse("reset", "--keys", "Super+Q").needs_live)
        self.assertFalse(self.parse("reset-all").needs_live)

    def test_anything_else_is_refused_before_a_file_is_read(self):
        revision = "a" * 64
        for argv in ([], ["set"], ["get", "--expected", revision], ["get", "extra"], ["move"],
                     ["move", "--from", "Super+Q"], ["move", "--to", "Super+W"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "extra"],
                     ["move", "--from", "Super+Q", "Super+E", "--to", "Super+W"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "--from", "Super+E"],
                     ["move", "--from", "Super+Q", "--to", "Hyper+W"], ["move", "--from", "super+q", "--to", "Super+W"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "--keys", "Super+E"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "--expected", "abc"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "--expected"],
                     ["move", "--from", "Super+Q", "--to", "Super+W", "--take-over", "--take-over"],
                     ["move", "--from", "Super+Q", "--to", "Super+W; reboot"],
                     ["unbind"], ["unbind", "--keys"], ["unbind", "--keys", "Super+Q", "Super+W"],
                     ["unbind", "--keys", "Super+Q", "--take-over"], ["reset"], ["reset", "--keys"],
                     ["reset", "--keys", "Super+Q", "--from", "Super+W"], ["reset-all", "--keys", "Super+Q"],
                     ["reset", "--keys"] + ["Super+Q"] * ss.MAX_ARGUMENTS, ["reset", "--keys", "x" * 200], ["reset", "--keys", 5]):
            self.assertEqual(code(ss.parse_arguments, argv), "invalid-request", argv)


class SourceTests(unittest.TestCase):
    """The helper repeats a few facts of other files; they must not drift."""

    def test_the_borrowed_file_primitives_exist(self):
        import inspect
        pointer = ss.pointer_settings
        for name in ("config_path", "Compositor", "_open_directory", "_read_at", "_decode", "_revision", "_lines",
                     "_body", "_statements", "PointerError"):
            self.assertTrue(hasattr(pointer, name), name)
        for name in ("find", "check", "reload"):
            self.assertTrue(callable(getattr(pointer.Compositor, name)), name)
        self.assertTrue(issubclass(ss.Compositor, pointer.Compositor))
        self.assertEqual(list(inspect.signature(pointer._open_directory).parameters), ["path", "create"])
        self.assertEqual(list(inspect.signature(pointer._read_at).parameters), ["directory", "name"])
        self.assertEqual(pointer.PointerError("busy").code, "busy")
        self.assertEqual(pointer._revision(None), "missing")
        self.assertEqual(pointer._lines("a\r\nb"), ["a\r\n", "b"])
        self.assertEqual(pointer._body("a\r\n"), "a")
        self.assertEqual(pointer._statements(['a = """\n', "b\n", '"""\n', "c = 1\n"]), [(0, 2), (3, 3)])

    def test_keys_and_actions_are_what_the_compositor_reads(self):
        config = (ROOT / "compositor" / "src" / "config.rs").read_text(encoding="utf-8")
        combo = config.split("pub fn parse_combo(", 1)[1].split("\n}\n", 1)[0]
        fields = {"logo": "Super", "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift"}
        aliases = {}
        for names, field in re.findall(r'^\s*((?:"[a-z0-9]+"(?: \| )?)+) => &mut modifiers\.([a-z]+),$', combo, re.MULTILINE):
            for name in re.findall(r'"([a-z0-9]+)"', names):
                aliases[name] = fields[field]
        self.assertEqual(aliases, ss.MODIFIER_ALIASES)
        self.assertIn("name.to_ascii_lowercase()", combo)
        self.assertIn("text.split('+').map(str::trim)", combo)
        self.assertIn("KEYSYM_CASE_INSENSITIVE", combo)
        # The order and spelling the compositor reports keys in.
        binds = (ROOT / "compositor" / "src" / "binds.rs").read_text(encoding="utf-8")
        self.assertIn('zip(["Super", "Ctrl", "Alt", "Shift"])', binds)
        self.assertEqual(ss.MODIFIERS, ("Super", "Ctrl", "Alt", "Shift"))
        self.assertIn("if key.len() == 1 {\n        key.make_ascii_uppercase();", binds)
        self.assertIn("built_in: built_in.contains(binding)", binds)

        self.assertRegex(config, r'const UNBIND_ACTION: &str = "%s";' % ss.UNBIND)
        self.assertIn("if entry.action == UNBIND_ACTION {", config)
        self.assertIn('if raw.action != "%s" && !raw.command.is_empty() {' % ss.SPAWN, config)
        raw = config.split("struct RawBinding {", 1)[1].split("}", 1)[0]
        self.assertEqual(tuple(re.findall(r"^\s*([a-z_]+): ", raw, re.MULTILINE)), ss._ENTRY_FIELDS)
        self.assertEqual(int(re.search(r"const MAX_USER_BINDINGS: usize = ([0-9]+);", config).group(1)),
                         ss.MAX_USER_BINDINGS)
        self.assertIn("if raw.binding.len() > MAX_USER_BINDINGS {", config)
        size = re.search(r"const MAX_CONFIG_BYTES: u64 = ([0-9 *]+);", config).group(1)
        product = 1
        for factor in size.split("*"):
            product *= int(factor)
        self.assertEqual(product, ss.MAX_CONFIG_BYTES)
        self.assertEqual(ss.MAX_CONFIG_BYTES, ss.pointer_settings.MAX_CONFIG_BYTES)
        # Built-in keys never run while locked, so a moved one never needs the flag.
        defaults = config.split("fn default_bindings() -> Vec<Binding> {", 1)[1].split("\n}\n", 1)[0]
        self.assertNotIn("allow_when_locked: true", defaults)

    def test_the_documented_block_is_the_one_written(self):
        guide = (ROOT / "docs" / "COMPOSITOR.ko.md").read_text(encoding="utf-8")
        self.assertIn(ss.BEGIN + "\n", guide)
        self.assertIn(ss.END + "\n", guide)
        self.assertIn('action = "none"', guide)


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

    def read(self):
        return self.path.read_text(encoding="utf-8")

    def run_change(self, argv, compositor=None, environ=None):
        compositor = compositor or FakeCompositor(self.path)
        out = io.StringIO()
        status = ss.change(ss.parse_arguments(argv), environ=environ or self.environ, compositor=compositor, out=out)
        replies = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(replies), 1, "one line for one command")
        return status, replies[0], compositor

    def leftovers(self):
        return sorted(entry.name for entry in self.path.parent.iterdir() if entry.name != self.path.name)

    def test_a_missing_file_can_be_changed_and_holds_nothing(self):
        reply = ss.current(self.environ, FakeCompositor(self.path))
        self.assertEqual(reply, {"ok": True, "editable": True, "reason": "", "revision": "missing", "managed": [],
                                 "spawn_keys": [], "count": 0, "limit": ss.MAX_USER_BINDINGS, "accepted": True,
                                 "path": str(self.path)})
        self.assertFalse(self.path.parent.exists(), "looking creates nothing")

    def test_reading_lists_the_block_without_its_commands(self):
        text = after(PROFILE, lambda state: ss.move(state, "Super+L", "Super+Ctrl+L"))
        self.write(text)
        compositor = FakeCompositor(self.path)
        reply = ss.current(self.environ, compositor)
        self.assertEqual((reply["editable"], reply["reason"], reply["accepted"]), (True, "", True))
        self.assertEqual(reply["managed"], [{"keys": "Super+Ctrl+L", "action": "spawn"}, {"keys": "Super+L", "action": "none"}])
        # Only a key whose command is written in the file can be moved; Super+L no longer has one.
        self.assertEqual(reply["spawn_keys"], ["Super+Ctrl+l", "Super+a", "Super+d"])
        self.assertEqual((reply["count"], reply["revision"]), (5, ss._revision(text.encode())))
        self.assertNotIn("loginctl", json.dumps(reply))
        self.assertEqual((compositor.checked, compositor.asked), ([text], 0))
        self.assertEqual(ss.current(self.environ, FakeCompositor(accepts=False))["accepted"], False)
        self.assertIsNone(ss.current(self.environ, None)["accepted"], "no compositor to ask")
        self.assertEqual(self.read(), text)

    def test_reading_names_the_keys_whose_command_is_in_the_file(self):
        self.write('[[binding]]\nkeys = "mod4 + Page_Up"\naction = "spawn"\ncommand = ["a"]\n\n'
                   '[[binding]]\nkeys = "Print"\naction = "spawn"\ncommand = ["shot", "full"]\n\n'
                   '[[binding]]\nkeys = "Super+T"\naction = "spawn"\ncommand = ["term"]\n\n'
                   '[[binding]]\nkeys = "super+t"\naction = "close"\n\n'
                   '[[binding]]\nkeys = "Super+Q"\naction = "close"\n')
        reply = ss.current(self.environ, None)
        # As identity() compares keys: aliases resolved, the last declaration of a key decides.
        self.assertEqual(reply["spawn_keys"], ["Super+prior", "print"])
        self.assertNotIn("shot", json.dumps(reply))

    def test_reading_explains_why_a_file_cannot_be_changed_here(self):
        damaged = PROFILE + "\n" + block(("Super+Q", "none")).replace(ss.END + "\n", "")
        self.write(damaged)
        reply = ss.current(self.environ, FakeCompositor(self.path))
        self.assertEqual((reply["editable"], reply["reason"], reply["managed"]), (False, "markers-damaged", []))
        self.assertEqual(reply["revision"], ss._revision(damaged.encode()))
        self.write(PROFILE + "\n" + block(("Super+Q", "none")) + '[[binding]]\nkeys = "Super+Q"\naction = "quit"\n')
        self.assertEqual(ss.current(self.environ, None)["reason"], "block-not-last")
        self.write("a = \n")
        self.assertEqual(ss.current(self.environ, None)["reason"], "config-invalid")

        self.write(PROFILE)
        safe = ss.current(dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"), FakeCompositor(self.path))
        self.assertEqual((safe["editable"], safe["reason"]), (False, "safe-mode"))

        self.path.unlink()
        target = self.home / "elsewhere.toml"
        target.write_text(PROFILE, encoding="utf-8")
        self.path.symlink_to(target)
        linked = ss.current(self.environ, FakeCompositor(self.path))
        self.assertEqual((linked["editable"], linked["reason"]), (False, "symlink"))
        self.path.unlink()
        self.path.write_bytes(b"a = \"\xff\"\n")
        self.assertEqual(ss.current(self.environ, None)["reason"], "unsupported-file")

    def test_a_move_is_checked_written_and_reloaded(self):
        self.write(PROFILE, mode=0o640)
        revision = ss._revision(PROFILE.encode())
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W", "--expected", revision])
        expected = PROFILE + "\n" + block(("Super+W", "close"), ("Super+Q", "none"))
        self.assertEqual(status, 0)
        self.assertEqual(reply, {"ok": True, "event": "applied", "changed": True, "reload": "confirmed", "displaced": None,
                                 "revision": ss._revision(expected.encode()),
                                 "managed": [{"keys": "Super+W", "action": "close"}, {"keys": "Super+Q", "action": "none"}],
                                 "spawn_keys": ["Super+a", "Super+d", "Super+l"]})
        self.assertEqual(self.read(), expected)
        self.assertTrue(self.read().startswith(PROFILE), "nothing outside the block moved")
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640, "the file keeps its mode")
        self.assertEqual(compositor.checked, [expected], "the staged file is checked before it replaces the old one")
        self.assertEqual((compositor.reloads, compositor.asked), (1, 1))
        self.assertEqual(self.leftovers(), [])

    def test_changes_follow_one_another_and_reset_all_gives_the_file_back(self):
        self.write(PROFILE)
        compositor = FakeCompositor(self.path)
        for argv in (["move", "--from", "Super+Q", "--to", "Super+W"], ["move", "--from", "Super+A", "--to", "Super+Z"],
                     ["move", "--from", "Super+W", "--to", "Super+E"], ["unbind", "--keys", "Print"]):
            status, reply, _ = self.run_change(argv, compositor)
            self.assertEqual((status, reply["changed"]), (0, True), argv)
        self.assertEqual(reply["managed"], [{"keys": "Print", "action": "none"}, {"keys": "Super+Z", "action": "spawn"},
                                            {"keys": "Super+A", "action": "none"}, {"keys": "Super+E", "action": "close"},
                                            {"keys": "Super+Q", "action": "none"}])
        self.assertTrue(self.read().startswith(PROFILE + "\n" + ss.BEGIN + "\n"))
        self.assertIn('keys = "Super+Z"\naction = "spawn"\ncommand = ["qs", "ipc", "--path", "/shell/shell.qml", '
                      '"call", "marshmallow", "toggleApps"]\n', self.read())
        rows = {row["keys"]: row["action"] for row in merged(self.read())}
        self.assertEqual((rows["Super+E"], rows["Super+Z"], rows.get("Super+Q"), rows.get("Super+A"), rows.get("Print")),
                         ("close", "spawn", None, None, None))
        status, reply, _ = self.run_change(["reset", "--keys", "Super+E", "Print"], compositor)
        self.assertEqual(reply["managed"], [{"keys": "Super+Z", "action": "spawn"}, {"keys": "Super+A", "action": "none"}])
        status, reply, _ = self.run_change(["reset-all", "--expected", reply["revision"]], compositor)
        self.assertEqual((status, reply["changed"], reply["managed"]), (0, True, []))
        self.assertEqual(self.read(), PROFILE)
        self.assertEqual(reply["revision"], ss._revision(PROFILE.encode()))
        self.assertEqual(compositor.reloads, 6)

    def test_the_first_change_creates_a_private_file(self):
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W", "--expected", "missing"])
        self.assertEqual((status, reply["event"]), (0, "applied"))
        self.assertEqual(self.read(), block(("Super+W", "close"), ("Super+Q", "none")))
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        # Without its block the file is empty, not gone.
        status, reply, _ = self.run_change(["reset-all"], compositor)
        self.assertEqual((status, reply["changed"], self.read()), (0, True, ""))

    def test_a_key_in_use_is_reported_and_taken_only_when_asked(self):
        self.write(PROFILE)
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+M"])
        self.assertEqual((status, reply), (1, {"ok": False, "event": "failed", "error": "key-in-use",
                                               "holder": {"keys": "Super+M", "action": "minimize"}}))
        self.assertEqual((self.read(), compositor.checked, compositor.reloads), (PROFILE, [], 0))
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+M", "--take-over"])
        self.assertEqual((status, reply["displaced"]), (0, {"keys": "Super+M", "action": "minimize"}))
        self.assertEqual(self.read(), PROFILE + "\n" + block(("Super+M", "close"), ("Super+Q", "none")))
        # A command is never part of a reply.
        status, reply, _ = self.run_change(["move", "--from", "Super+M", "--to", "Super+L", "--take-over"])
        self.assertEqual(reply["displaced"], {"keys": "Super+L", "action": "spawn"})
        self.assertNotIn("loginctl", json.dumps(reply))

    def test_refusals_leave_the_file_alone(self):
        self.write(PROFILE)
        for argv, error in ((["move", "--from", "Super+Y", "--to", "Super+W"], "not-bound"),
                            (["move", "--from", "Super+Return", "--to", "Super+T"], "not-editable"),
                            (["move", "--from", "Super+Q", "--to", "Tab"], "unsafe-keys"),
                            (["move", "--from", "Super+Q", "--to", "Super+Q"], "same-key"),
                            (["unbind", "--keys", "Super+Y"], "not-bound")):
            status, reply, compositor = self.run_change(argv)
            self.assertEqual((status, reply), (1, {"ok": False, "event": "failed", "error": error}), argv)
            self.assertEqual((self.read(), compositor.checked, compositor.reloads), (PROFILE, [], 0))
        self.assertEqual(self.leftovers(), [])

    def test_nothing_to_change_writes_and_reloads_nothing(self):
        self.write(PROFILE)
        for argv in (["reset-all"], ["reset", "--keys", "Super+Q"]):
            status, reply, compositor = self.run_change(argv)
            self.assertEqual((status, reply), (0, {"ok": True, "event": "applied", "changed": False, "reload": "",
                                                   "displaced": None, "managed": [],
                                                   "spawn_keys": ["Super+a", "Super+d", "Super+l"],
                                                   "revision": ss._revision(PROFILE.encode())}))
            self.assertEqual((compositor.checked, compositor.reloads, compositor.asked), ([], 0, 0))
        self.path.unlink()
        status, reply, _ = self.run_change(["reset-all"])
        self.assertEqual((status, reply["changed"], reply["revision"]), (0, False, "missing"))
        self.assertFalse(self.path.exists())

    def test_a_file_that_changed_since_it_was_read_is_left_alone(self):
        self.write(PROFILE)
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W", "--expected", "missing"])
        self.assertEqual((status, reply), (1, {"ok": False, "event": "failed", "error": "conflict"}))
        self.assertEqual((self.read(), compositor.checked, compositor.reloads, compositor.asked), (PROFILE, [], 0, 0))

    def test_a_config_the_compositor_refuses_never_replaces_the_file(self):
        self.write(PROFILE)
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"],
                                                    FakeCompositor(self.path, accepts=False))
        self.assertEqual((status, reply["error"]), (1, "config-rejected"))
        self.assertEqual((self.read(), compositor.reloads, self.leftovers()), (PROFILE, 0, []))

    def test_a_reload_that_fails_puts_the_old_file_back(self):
        self.write(PROFILE)
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"],
                                           FakeCompositor(self.path, reload=ss.Refusal("reload-failed")))
        self.assertEqual((status, reply), (1, {"ok": False, "event": "failed", "error": "reload-failed"}))
        self.assertEqual((self.read(), self.leftovers()), (PROFILE, []))
        self.path.unlink()
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"],
                                           FakeCompositor(self.path, reload=ss.Refusal("reload-failed")))
        self.assertEqual((status, reply["error"]), (1, "reload-failed"))
        self.assertFalse(self.path.exists(), "a file that was not there is gone again")
        self.assertEqual(self.leftovers(), [])

    def test_a_reload_nobody_confirmed_gives_the_compositor_the_old_file_to_read(self):
        self.write(PROFILE)
        compositor = FakeCompositor(self.path, reload=[ss.Refusal("reload-timeout"), "confirmed"])
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"], compositor)
        self.assertEqual((status, reply["error"]), (1, "reload-timeout"))
        self.assertEqual((self.read(), compositor.reloads, self.leftovers()), (PROFILE, 2, []))
        # Where there was no file, an empty one says the same as none.
        self.path.unlink()
        compositor = FakeCompositor(self.path, reload=[ss.Refusal("reload-timeout"), ss.Refusal("reload-failed")])
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"], compositor)
        self.assertEqual((status, reply["error"], self.read(), compositor.reloads), (1, "reload-timeout", "", 2))

    def test_the_live_keys_are_needed_to_move_but_not_to_reset(self):
        text = PROFILE + "\n" + block(("Super+W", "close"), ("Super+Q", "none"))
        self.write(text)
        deaf = FakeCompositor(self.path, binds={"ok": False, "error": "unknown request"})
        status, reply, _ = self.run_change(["move", "--from", "Super+M", "--to", "Super+E"], deaf)
        self.assertEqual((status, reply["error"], self.read()), (1, "binds-unavailable", text))
        status, reply, _ = self.run_change(["unbind", "--keys", "Super+M"], deaf)
        self.assertEqual((status, reply["error"]), (1, "binds-unavailable"))
        status, reply, _ = self.run_change(["reset", "--keys", "Super+W"], deaf)
        self.assertEqual((status, reply["changed"], self.read()), (0, True, PROFILE))

    def test_a_block_it_cannot_read_is_never_rewritten(self):
        for name, text in (("markers-damaged", PROFILE + ss.BEGIN + "\n"),
                           ("block-damaged", PROFILE + "\n" + block(("Super+Q", "none", "title = 1"))),
                           ("block-not-last", PROFILE + block(("Super+Q", "none")) + '[[binding]]\nkeys = "F8"\naction = "quit"\n'),
                           ("config-invalid", PROFILE + "a = \n")):
            self.write(text)
            for argv in (["move", "--from", "Super+M", "--to", "Super+E"], ["reset", "--keys", "Super+Q"], ["reset-all"]):
                status, reply, compositor = self.run_change(argv)
                self.assertEqual((status, reply), (1, {"ok": False, "event": "failed", "error": name}), argv)
                self.assertEqual((self.read(), compositor.checked, compositor.reloads), (text, [], 0))

    def test_the_block_moves_back_under_a_table_added_below_it(self):
        tail = "[output]\nscale = 2\n"
        self.write(PROFILE + "\n" + block(("Super+W", "close"), ("Super+Q", "none")) + tail)
        status, reply, _ = self.run_change(["move", "--from", "Super+M", "--to", "Super+E"])
        self.assertEqual(status, 0)
        self.assertEqual(self.read(), PROFILE + tail + "\n" + block(("Super+W", "close"), ("Super+Q", "none"),
                                                                    ("Super+E", "minimize"), ("Super+M", "none")))

    def test_a_file_too_full_or_too_large_is_refused(self):
        row = '[[binding]]\nkeys = "Super+Y"\naction = "close"\n'
        self.write(row * (ss.MAX_USER_BINDINGS - 1))
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"])
        self.assertEqual((status, reply["error"], compositor.checked), (1, "too-many-bindings", []))
        self.write("#" + "x" * (ss.MAX_CONFIG_BYTES - 40) + "\n")
        status, reply, compositor = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"])
        self.assertEqual((status, reply["error"], compositor.checked), (1, "too-large", []))

    def test_safe_mode_and_a_second_writer_are_refused(self):
        self.write(PROFILE)
        status, reply, _ = self.run_change(["reset-all"], environ=dict(self.environ, MARSHMALLOW_SESSION_SAFE_MODE="1"))
        self.assertEqual((status, reply["error"]), (1, "safe-mode"))
        holder = os.open(self.path.parent, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"])
            self.assertEqual((status, reply["error"]), (1, "busy"))
        finally:
            os.close(holder)
        self.assertEqual(self.read(), PROFILE)

    def test_a_file_that_is_not_plainly_the_users_is_refused(self):
        target = self.home / "elsewhere.toml"
        target.write_text(PROFILE, encoding="utf-8")
        self.path.parent.mkdir()
        self.path.symlink_to(target)
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"])
        self.assertEqual((status, reply["error"]), (1, "symlink"))
        self.assertEqual(target.read_text(encoding="utf-8"), PROFILE)
        self.path.unlink()
        self.write(PROFILE)
        os.link(self.path, self.home / "second-name.toml")
        status, reply, _ = self.run_change(["move", "--from", "Super+Q", "--to", "Super+W"])
        self.assertEqual((status, reply["error"]), (1, "unsupported-file"))

    def test_the_command_prints_one_json_line(self):
        self.write(PROFILE)
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ss.Compositor, "find",
                side_effect=ss.Refusal("compositor-unavailable")), redirect_stdout(out):
            self.assertEqual(ss.main(["get"]), 0)
            self.assertEqual(ss.main(["move", "--from", "Super+Q"]), 2)
            # Without a compositor nothing is written.
            self.assertEqual(ss.main(["move", "--from", "Super+Q", "--to", "Super+W"]), 1)
        lines = [json.loads(line) for line in out.getvalue().splitlines()]
        self.assertEqual(len(lines), 3)
        self.assertEqual((lines[0]["ok"], lines[0]["editable"], lines[0]["accepted"]), (True, True, None))
        self.assertEqual(lines[1], {"ok": False, "event": "failed", "error": "invalid-request"})
        self.assertEqual(lines[2], {"ok": False, "event": "failed", "error": "compositor-unavailable"})
        self.assertEqual(self.read(), PROFILE)

    def test_a_change_that_began_is_not_cut_short_when_the_guide_goes_away(self):
        before = [signal.getsignal(number) for number in ss.STOP_SIGNALS]
        during = []

        def fake(request):
            during.extend(signal.getsignal(number) for number in ss.STOP_SIGNALS)
            return 0

        with mock.patch.object(ss, "change", fake):
            self.assertEqual(ss.main(["reset-all"]), 0)
        self.assertEqual(ss.STOP_SIGNALS, (signal.SIGTERM, signal.SIGHUP, signal.SIGINT))
        self.assertEqual(during, [ss._hold] * 3, "asked to stop, it finishes or puts back first")
        self.assertEqual([signal.getsignal(number) for number in ss.STOP_SIGNALS], before)
        # Reading changes nothing and may be stopped at any time.
        out = io.StringIO()
        with mock.patch.dict(os.environ, self.environ), mock.patch.object(ss.Compositor, "find",
                side_effect=ss.Refusal("compositor-unavailable")), redirect_stdout(out), \
                mock.patch.object(signal, "signal") as installed:
            self.assertEqual(ss.main(["get"]), 0)
        installed.assert_not_called()

    def test_the_live_keys_are_asked_through_the_documented_request(self):
        with mock.patch.object(ss.compositor_ipc, "query", return_value={"ok": True, "binds": []}) as query:
            self.assertEqual(ss.Compositor("/bin/true").binds(), {"ok": True, "binds": []})
        query.assert_called_once_with(["binds"], timeout=ss.IPC_TIMEOUT)


if __name__ == "__main__":
    unittest.main()
