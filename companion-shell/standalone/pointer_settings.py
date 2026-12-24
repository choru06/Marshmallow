#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Mouse and touchpad settings of the native Marshmallow session.

The compositor reads its pointer options from the ``[input]`` table of the
user's ``compositor.toml`` (and ``touchpad_gestures`` from the top level).
There is no separate shell-owned file for them, so this helper changes only
those keys, in place: every other byte of the file, comments included, stays
as it was. A file it cannot edit that way is refused, never rewritten.

    pointer_settings.py get [--device NAME]
    pointer_settings.py set '{"left_handed": true}' [--device NAME] [--expected REVISION] [--interactive]
    pointer_settings.py reset [--device NAME] [--expected REVISION] [--interactive]
    pointer_settings.py devices

Every reply is one JSON object per line. A change is staged beside the file,
checked with ``marshmallow-compositor --check-config``, renamed into place and
followed by ``msg reload``; when the reload fails the previous file comes
back. A change that can leave the pointer hard to use (swapped buttons, tap
to click off, an extreme speed) is applied only with ``--interactive``: the
helper prints ``{"event": "pending", ...}``, waits ``CONFIRM_SECONDS`` for
``KEEP`` on standard input and puts the earlier values back otherwise.

``--device NAME`` is for one device. The six ``[input]`` settings are then
read and written in the ``[[input_device]]`` entry whose ``name`` is exactly
NAME: a setting the entry states wins over ``[input]`` for that device, one it
does not state follows ``[input]``. ``set`` adds the entry at the end of the
file when there is none, ``reset`` takes the settings out of it and removes
the entry once only its ``name`` is left. ``map_to_output``, comments and
every other entry stay as they are. ``touchpad_gestures`` is not a setting of
one device. ``devices`` lists the connected touchpads and mice as the
compositor names them (``msg input-devices``).
"""
import errno
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import sys
import time
import unicodedata
import uuid

try:  # Python 3.11+: a second, independent reading of every edit.
    import tomllib
except ImportError:  # pragma: no cover - Python 3.9 and 3.10
    tomllib = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compositor_ipc  # noqa: E402

# The compositor's own limit for compositor.toml (config.rs, MAX_CONFIG_BYTES).
MAX_CONFIG_BYTES = 1024 * 1024
MAX_REQUEST_CHARS = 4096
CONFIRM_SECONDS = 10
CHECK_TIMEOUT = 5.0
IPC_TIMEOUT = 2.0
SUBSCRIBE_WAIT = 1.5
RELOAD_WAIT = 3.0
# input_config.rs: accel_speed is a finite number in -1.0..=1.0 and
# accel_profile is "flat" or "adaptive". tests/test_pointer_settings.py reads
# both from the compositor source so these cannot drift.
ACCEL_SPEED_RANGE = (-1.0, 1.0)
ACCEL_PROFILES = ("adaptive", "flat")
# At or beyond this speed a change asks for confirmation. libinput's flat
# profile multiplies motion by max(0.005, 1 + speed): -0.8 is a fifth of the
# hand's movement and -1.0 hardly moves at all.
EXTREME_SPEED = 0.8
# setting -> (table, kind); "" is the top level of the file.
KEYS = {
    "touchpad_gestures": ("", "bool"),
    "natural_scroll": ("input", "bool"),
    "tap_to_click": ("input", "bool"),
    "disable_while_typing": ("input", "bool"),
    "left_handed": ("input", "bool"),
    "accel_speed": ("input", "speed"),
    "accel_profile": ("input", "profile"),
}
# What a fresh Marshmallow install starts with: install_compositor.py writes
# the first three (session_profile.py the two under [input]), the rest are
# libinput's defaults.
DEFAULTS = {
    "touchpad_gestures": True,
    "natural_scroll": True,
    "tap_to_click": True,
    "disable_while_typing": True,
    "left_handed": False,
    "accel_speed": 0.0,
    "accel_profile": "adaptive",
}
# What usually applies while a key is absent. The compositor leaves an absent
# [input] key at the device's libinput default (source "device", so this is
# the usual value, not a measured one); touchpad_gestures is the compositor's
# own default (source "default").
UNSET = {
    "touchpad_gestures": True,
    "natural_scroll": False,
    "tap_to_click": False,
    "disable_while_typing": True,
    "left_handed": False,
    "accel_speed": 0.0,
    "accel_profile": "adaptive",
}
# The [input] settings an [[input_device]] entry can state for one device
# (input_mapping.rs, RawInputDeviceRule), in the order they are written.
DEVICE_KEYS = tuple(setting for setting, (table, _) in KEYS.items() if table == "input")
# The kinds of device `msg input-devices` reports that have pointer settings.
DEVICE_KINDS = ("touchpad", "mouse")
# input_mapping.rs: MAX_NAME_LEN bytes for a name, MAX_INPUT_DEVICE_RULES entries.
MAX_DEVICE_NAME_BYTES = 256
MAX_DEVICE_ROWS = 64
STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)

_BARE_KEY = re.compile(r"[A-Za-z0-9_-]+")
_HEADER = re.compile(r"^[ \t]*(\[\[|\[)[ \t]*(.*?)[ \t]*(\]\]|\])[ \t]*(?:#.*)?$")
_NUMBER = re.compile(r"[+-]?(?:0|[1-9](?:_?[0-9])*)(?:\.[0-9](?:_?[0-9])*)?(?:[eE][+-]?[0-9](?:_?[0-9])*)?")
_REVISION = re.compile(r"missing|[0-9a-f]{64}")
_PLAIN_ESCAPES = re.compile(r'(?:[^\\]|\\["\\])*')
_DEVICE_TABLE = "input_device"
_INVALID = object()


class PointerError(Exception):
    """A refusal or failure with a stable code for the settings page."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


class _Stopped(Exception):
    pass


# --- Reading and editing the TOML text -------------------------------------

def _lines(text):
    """Physical lines with their endings. TOML ends a line only at LF."""
    parts = text.split("\n")
    lines = [part + "\n" for part in parts[:-1]]
    if parts[-1]:
        lines.append(parts[-1])
    return lines


def _body(line):
    body = line[:-1] if line.endswith("\n") else line
    return body[:-1] if body.endswith("\r") else body


def _statements(lines):
    """``(first, last)`` line indexes of every top-level statement.

    Strings, comments and bracket depth are followed across lines, so a line
    inside a multi-line string or array is never taken for a key or a header.
    """
    statements, state, depth, start = [], None, 0, None
    for index, line in enumerate(lines):
        if start is None:
            start = index
        position, length = 0, len(line)
        while position < length:
            char = line[position]
            if state == '"""':
                if char == "\\":
                    position += 2
                elif line.startswith('"""', position):
                    state, position = None, position + 3
                else:
                    position += 1
            elif state == "'''":
                if line.startswith("'''", position):
                    state, position = None, position + 3
                else:
                    position += 1
            elif char == "#":
                break
            elif char == '"':
                if line.startswith('"""', position):
                    state, position = '"""', position + 3
                    continue
                position += 1
                while position < length and line[position] not in '"\n':
                    position += 2 if line[position] == "\\" else 1
                position += 1
            elif char == "'":
                if line.startswith("'''", position):
                    state, position = "'''", position + 3
                    continue
                end = line.find("'", position + 1)
                position = length if end < 0 else end + 1
            else:
                if char in "[{":
                    depth += 1
                elif char in "]}":
                    depth = max(0, depth - 1)
                position += 1
        if state is None and depth == 0:
            statements.append((start, index))
            start = None
    if start is not None:
        statements.append((start, len(lines) - 1))
    return statements


def _key_path(text):
    """The parts of a bare, quoted or dotted key; None when it is not one."""
    parts, position, length = [], 0, len(text)
    while True:
        while position < length and text[position] in " \t":
            position += 1
        if position >= length:
            return None
        if text[position] in "\"'":
            quote = text[position]
            end = text.find(quote, position + 1)
            # An escaped key could spell any name; it is not interpreted here.
            if end < 0 or (quote == '"' and "\\" in text[position:end]):
                return None
            parts.append(text[position + 1:end])
            position = end + 1
        else:
            match = _BARE_KEY.match(text, position)
            if not match:
                return None
            parts.append(match.group())
            position = match.end()
        while position < length and text[position] in " \t":
            position += 1
        if position >= length:
            return parts
        if text[position] != ".":
            return None
        position += 1


def _equals(body):
    """Index of the ``=`` that ends the key, or -1."""
    position, length = 0, len(body)
    while position < length:
        char = body[position]
        if char == '"':
            position += 1
            while position < length and body[position] != '"':
                position += 2 if body[position] == "\\" else 1
            position += 1
        elif char == "'":
            end = body.find("'", position + 1)
            if end < 0:
                return -1
            position = end + 1
        elif char == "=":
            return position
        elif char == "#":
            return -1
        else:
            position += 1
    return -1


def _scalar(body, equals):
    """``(start, end)`` of a one-line scalar value followed only by a comment."""
    position, length = equals + 1, len(body)
    while position < length and body[position] in " \t":
        position += 1
    start = position
    if position >= length or body[position] in "[{":
        return None
    if body[position] == '"':
        if body.startswith('"""', position):
            return None
        position += 1
        while position < length and body[position] != '"':
            position += 2 if body[position] == "\\" else 1
        if position >= length:
            return None
        position += 1
    elif body[position] == "'":
        end = -1 if body.startswith("'''", position) else body.find("'", position + 1)
        if end < 0:
            return None
        position = end + 1
    else:
        while position < length and body[position] not in " \t#":
            position += 1
    rest = body[position:].lstrip(" \t")
    if rest and not rest.startswith("#"):
        return None
    return start, position


def _parse(kind, token):
    if kind == "bool":
        return {"true": True, "false": False}.get(token, _INVALID)
    if kind == "speed":
        if not _NUMBER.fullmatch(token):
            return _INVALID
        value = float(token.replace("_", ""))
        low, high = ACCEL_SPEED_RANGE
        return value if math.isfinite(value) and low <= value <= high else _INVALID
    if len(token) < 2 or token[0] not in "\"'" or "\\" in token:
        return _INVALID
    # The compositor trims the name and ignores ASCII case.
    name = token[1:-1].strip().lower()
    return name if name in ACCEL_PROFILES else _INVALID


def _render(kind, value):
    if kind == "bool":
        return "true" if value else "false"
    if kind == "speed":
        return repr(round(float(value), 2) + 0.0)
    return '"' + value + '"'


def _string(token):
    """The text of a one-line TOML string, or None when it is not read here."""
    if len(token) >= 2 and token[0] == token[-1] == "'":
        return token[1:-1]
    if len(token) < 2 or token[0] != '"' or token[-1] != '"':
        return None
    inner = token[1:-1]
    # The two escapes this helper writes itself are read here. A TOML parser
    # reads any other; without one such a name is not guessed at.
    if _PLAIN_ESCAPES.fullmatch(inner):
        return re.sub(r'\\(["\\])', r"\1", inner)
    if tomllib is None:
        return None
    try:
        value = tomllib.loads("name = " + token)["name"]
    except (tomllib.TOMLDecodeError, RecursionError):
        return None
    return value if isinstance(value, str) else None


def _quoted(text):
    """``text`` as a TOML basic string. Control characters are refused before."""
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _device_name(name):
    """``name`` when an entry can match it exactly, or PointerError.

    The compositor trims an entry's name and refuses an empty one, one over
    MAX_NAME_LEN bytes and control characters (input_mapping.rs, checked_name);
    ``*`` is its entry for every device, which cannot carry these settings.
    """
    if (type(name) is not str or not name or name != name.strip() or name == "*"
            or any(unicodedata.category(char) in ("Cc", "Cs") for char in name)
            or len(name.encode("utf-8")) > MAX_DEVICE_NAME_BYTES):
        raise PointerError("invalid-request")
    return name


class _Entry:
    """One ``[[input_device]]`` table as the scan found it."""

    def __init__(self, header):
        self.header = header
        self.name = None
        self.name_line = None
        # (first, last) of every key in the entry, its name included
        self.statements = []
        # setting -> (line, value start, value end)
        self.found = {}
        # False once it holds a managed key that cannot be edited in place
        self.editable = True


class _Layout:
    """Where the managed keys are, or could be added, in one config text.

    With ``device`` the ``[[input_device]]`` entries are followed too and
    ``entry`` is the one whose name is exactly that device, or None.
    """

    def __init__(self, text, device=None):
        self.lines = _lines(text)
        self.newline = "\r\n" if self.lines and self.lines[0].endswith("\r\n") else "\n"
        self.first_header = None
        self.input_header = None
        # table -> statements (first, last) that belong to it
        self.statements = {"": [], "input": []}
        # setting -> (line, value start, value end)
        self.found = {}
        self.device = device
        self.entries = []
        table = ""
        for first, last in _statements(self.lines):
            body = _body(self.lines[first])
            stripped = body.lstrip(" \t")
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("["):
                table = self._header(body, first, last)
                continue
            equals = _equals(body)
            path = _key_path(body[:equals]) if equals >= 0 else None
            if table is None:
                continue
            if path is None:
                raise PointerError("unsupported-layout")
            if table == _DEVICE_TABLE:
                self._entry_key(self.entries[-1], path, body, equals, first, last)
                continue
            self.statements[table].append((first, last))
            self._key(table, path, body, equals, first, last)
        self.entry = None
        if device is not None:
            own = [entry for entry in self.entries if entry.name == device]
            # Two entries of one name, or a key that cannot be edited in
            # place: which line to change is not something to guess.
            if len(own) > 1 or (own and not own[0].editable):
                raise PointerError("unsupported-layout")
            self.entry = own[0] if own else None

    def _header(self, body, first, last):
        match = _HEADER.match(body) if first == last else None
        path = _key_path(match.group(2)) if match else None
        if path is None or (match.group(1), match.group(3)) not in (("[", "]"), ("[[", "]]")):
            raise PointerError("unsupported-layout")
        if self.first_header is None:
            self.first_header = first
        if self.device is not None and path[0] == _DEVICE_TABLE:
            # Only plain [[input_device]] entries are followed: a table of
            # that name or one inside an entry is laid out another way.
            if len(path) != 1 or match.group(1) != "[[":
                raise PointerError("unsupported-layout")
            self.entries.append(_Entry(first))
            return _DEVICE_TABLE
        if path != ["input"]:
            return None
        # A second [input] or an [[input]] array is not something to edit.
        if match.group(1) == "[[" or self.input_header is not None:
            raise PointerError("unsupported-layout")
        self.input_header = first
        return "input"

    def _key(self, table, path, body, equals, first, last):
        # `input = {...}` or `input.left_handed = true` define the table another way.
        if table == "" and path[0] == "input":
            raise PointerError("unsupported-layout")
        # So does `input_device = [...]`, once the entries are followed.
        if table == "" and path[0] == _DEVICE_TABLE and self.device is not None:
            raise PointerError("unsupported-layout")
        setting = path[0]
        if setting not in KEYS or KEYS[setting][0] != table:
            return
        value = _scalar(body, equals) if first == last and len(path) == 1 else None
        if value is None or setting in self.found:
            raise PointerError("unsupported-layout")
        self.found[setting] = (first, value[0], value[1])

    def _entry_key(self, entry, path, body, equals, first, last):
        entry.statements.append((first, last))
        setting = path[0]
        value = _scalar(body, equals) if first == last and len(path) == 1 else None
        if setting == "name":
            name = _string(body[value[0]:value[1]]) if value else None
            # An entry whose name cannot be read could be any device's.
            if name is None or entry.name_line is not None:
                raise PointerError("unsupported-layout")
            entry.name, entry.name_line = name.strip(), first
        elif setting in DEVICE_KEYS:
            if value is None or setting in entry.found:
                entry.editable = False
            else:
                entry.found[setting] = (first, value[0], value[1])

    def read(self):
        values, sources = {}, {}
        for setting, (table, kind) in KEYS.items():
            values[setting], sources[setting] = UNSET[setting], "device" if table else "default"
            if setting in self.found:
                line, start, end = self.found[setting]
                value = _parse(kind, _body(self.lines[line])[start:end])
                if value is _INVALID:
                    sources[setting] = "invalid"
                else:
                    values[setting], sources[setting] = value, "config"
        return values, sources

    def entry_values(self):
        """What the device's entry states: setting -> value, ``_INVALID`` included."""
        if self.entry is None:
            return {}
        return {setting: _parse(KEYS[setting][1], _body(self.lines[line])[start:end])
                for setting, (line, start, end) in self.entry.found.items()}

    def read_device(self):
        """``(values, sources, overrides)`` that apply to the device.

        ``overrides`` are the settings its entry states. Each other setting
        has the value and source of ``[input]``.
        """
        values, sources = self.read()
        stated = self.entry_values()
        for setting, value in stated.items():
            if value is _INVALID:
                sources[setting] = "invalid"
            else:
                values[setting], sources[setting] = value, "config"
        return values, sources, [setting for setting in DEVICE_KEYS if setting in stated]

    def edited_device(self, changes, remove=()):
        """The text with ``changes`` written to the device's entry and ``remove`` taken out."""
        lines = list(self.lines)
        entry = self.entry
        written = [(setting, _render(KEYS[setting][1], changes[setting]))
                   for setting in DEVICE_KEYS if setting in changes]
        if entry is None:
            if not written:
                return "".join(lines)
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += self.newline
            if lines and _body(lines[-1]).strip(" \t"):
                lines.append(self.newline)
            lines.append("[[input_device]]" + self.newline)
            lines.append("name = " + _quoted(self.device) + self.newline)
            lines.extend(setting + " = " + text + self.newline for setting, text in written)
            return "".join(lines)
        added, dropped = [], set()
        for setting, text in written:
            if setting in entry.found:
                line, start, end = entry.found[setting]
                body = _body(lines[line])
                lines[line] = body[:start] + text + body[end:] + lines[line][len(body):]
            else:
                added.append(setting + " = " + text + self.newline)
        for setting in remove:
            if setting in entry.found and setting not in changes:
                dropped.add(entry.found[setting][0])
        left = [first for first, _ in entry.statements if first not in dropped]
        if dropped and not written and left == [entry.name_line]:
            # Nothing but the name is left: the entry goes. When it was one
            # block of lines, so does one of the blank lines that set it apart.
            dropped.update((entry.header, entry.name_line))
            after = max(dropped) + 1
            blank = [index for index in (entry.header - 1, after)
                     if 0 <= index < len(lines) and not _body(lines[index]).strip(" \t")]
            if (dropped == set(range(entry.header, after)) and blank
                    and (len(blank) == 2 or entry.header == 0 or after >= len(lines))):
                dropped.add(blank[0])
        first, last = entry.statements[-1]
        body = _body(self.lines[first])
        indent = body[:len(body) - len(body.lstrip(" \t"))]
        result = []
        for index, line in enumerate(lines):
            if index not in dropped:
                result.append(line)
            if index == last and added:
                if result and not result[-1].endswith("\n"):
                    result[-1] += self.newline
                result.extend(indent + line for line in added)
        return "".join(result)

    def edited(self, changes):
        lines = list(self.lines)
        inserts = {}
        appended = []
        for setting, (table, kind) in KEYS.items():
            if setting not in changes:
                continue
            text = _render(kind, changes[setting])
            if setting in self.found:
                line, start, end = self.found[setting]
                body = _body(lines[line])
                lines[line] = body[:start] + text + body[end:] + lines[line][len(body):]
            elif table == "input" and self.input_header is None:
                appended.append(setting + " = " + text + self.newline)
            else:
                at, indent, gap = self._slot(table)
                inserts.setdefault(at, []).append(indent + setting + " = " + text + self.newline)
                if gap and len(inserts[at]) == 1:
                    inserts[at].insert(0, None)
        result = []
        for index in range(len(lines) + 1):
            pending = inserts.get(index, [])
            if pending and result and not result[-1].endswith("\n"):
                result[-1] += self.newline
            result.extend(line for line in pending if line is not None)
            if pending and pending[0] is None:
                result.append(self.newline)
            if index < len(lines):
                result.append(lines[index])
        if appended:
            if result and not result[-1].endswith("\n"):
                result[-1] += self.newline
            if result and _body(result[-1]).strip(" \t"):
                result.append(self.newline)
            result.append("[input]" + self.newline)
            result.extend(appended)
        return "".join(result)

    def _slot(self, table):
        """``(line to insert before, indentation, blank line after)`` for a new key."""
        statements = self.statements[table]
        if statements:
            first, last = statements[-1]
            body = _body(self.lines[first])
            return last + 1, body[:len(body) - len(body.lstrip(" \t"))], False
        if table == "input":
            return self.input_header + 1, "", False
        if self.first_header is None:
            return len(self.lines), "", False
        # Above the first table, and above a comment block that leads into it.
        at = self.first_header
        while at > 0 and _body(self.lines[at - 1]).lstrip(" \t").startswith("#"):
            at -= 1
        return at, "", True


def read_settings(text):
    """``(values, sources)`` of every managed setting in ``text``."""
    return _Layout(text).read()


def edit_text(text, changes):
    """``text`` with only the given settings changed; refuses what it cannot verify."""
    if not changes:
        return text
    layout = _Layout(text)
    edited = layout.edited(changes)
    values, sources = read_settings(edited)
    before, _ = layout.read()
    for setting in KEYS:
        if setting in changes:
            if sources[setting] != "config" or values[setting] != changes[setting]:
                raise PointerError("unsupported-layout")
        elif setting in layout.found and values[setting] != before[setting]:
            raise PointerError("unsupported-layout")
    if tomllib is not None and not _same_document(text, edited, changes):
        raise PointerError("unsupported-layout")
    return edited


def _same_document(text, edited, changes):
    """True when a TOML parser sees exactly the requested difference."""
    try:
        expected, actual = tomllib.loads(text), tomllib.loads(edited)
    except (tomllib.TOMLDecodeError, RecursionError):
        return False
    for setting, value in changes.items():
        table = KEYS[setting][0]
        target = expected.setdefault(table, {}) if table else expected
        if not isinstance(target, dict):
            return False
        target[setting] = value
    return actual == expected


def read_device_settings(text, device):
    """``(values, sources, overrides)`` of the settings that apply to ``device``."""
    return _Layout(text, device).read_device()


def edit_device_text(text, device, changes, remove=()):
    """``text`` with only the ``[[input_device]]`` entry of ``device`` changed.

    ``changes`` are written to the entry, which is added at the end when the
    file has none; the settings in ``remove`` are taken out of it, and the
    entry with them once only its name is left. Refuses what it cannot verify.
    """
    layout = _Layout(text, device)
    before = layout.entry_values()
    remove = [setting for setting in DEVICE_KEYS if setting in remove and setting not in changes]
    if not changes and not any(setting in before for setting in remove):
        return text
    edited = layout.edited_device(changes, remove)
    check = _Layout(edited, device)
    expected = dict(before, **changes)
    for setting in remove:
        expected.pop(setting, None)
    # The entry says what was asked for, and [input] and the gestures still
    # read as they did.
    if check.entry_values() != expected or check.read() != layout.read():
        raise PointerError("unsupported-layout")
    if tomllib is not None and not _same_entries(text, edited, device, changes, remove):
        raise PointerError("unsupported-layout")
    return edited


def _same_entries(text, edited, device, changes, remove):
    """True when a TOML parser sees exactly the requested difference in one entry."""
    try:
        expected, actual = tomllib.loads(text), tomllib.loads(edited)
    except (tomllib.TOMLDecodeError, RecursionError):
        return False
    entries = expected.get(_DEVICE_TABLE, [])
    if not isinstance(entries, list) or not all(isinstance(entry, dict) for entry in entries):
        return False
    own = [entry for entry in entries
           if isinstance(entry.get("name"), str) and entry["name"].strip() == device]
    if len(own) > 1:
        return False
    if own:
        own[0].update(changes)
        for setting in remove:
            own[0].pop(setting, None)
        if not changes and set(own[0]) == {"name"}:
            entries[:] = [entry for entry in entries if entry is not own[0]]
            if not entries:
                del expected[_DEVICE_TABLE]
    elif changes:
        expected.setdefault(_DEVICE_TABLE, entries).append(dict(changes, name=device))
    return actual == expected


def _device_plan(text, device, changes, missing=False):
    """``(before, after, steps, undo)`` for one change to the entry of ``device``.

    ``changes`` are the settings to write; None takes every setting out of the
    entry. ``before`` and ``after`` are the values that apply to the device.
    ``steps`` are the texts to publish in order, each followed by a reload, and
    ``undo`` the texts that put the earlier values back the same way.

    The compositor leaves a device as it is for a key that nothing states. So
    wherever a setting stops being stated (its override goes and ``[input]``
    does not state it), the value that then applies is written and loaded
    first and taken out after that.
    """
    layout = _Layout(text, device)
    stated = layout.read()[1]
    before, sources, overrides = layout.read_device()
    if changes is None:
        final = edit_device_text(text, device, {}, overrides)
        after = read_device_settings(final, device)[0]
        first = {setting: after[setting] for setting in overrides if stated[setting] != "config"}
        steps = [edit_device_text(text, device, first, overrides), final] if first else [final]
        # A first step that changes nothing is what the device already has.
        return before, after, [step for step in steps if step != text] or [final], [text]
    final = edit_device_text(text, device, changes)
    after = read_device_settings(final, device)[0]
    # Going back, the original text reaches the device only for a setting it
    # states validly, in the entry or in [input].
    explicit = {setting: before[setting] for setting in changes
                if sources[setting] == "invalid" or (setting not in overrides and stated[setting] != "config")}
    if not explicit:
        return before, after, [final], [text]
    first = edit_device_text(text, device, explicit)
    # A value that was not valid, or a file that did not exist, is not put back.
    if missing or any(setting in overrides for setting in explicit):
        return before, after, [final], [first]
    return before, after, [final], [first, text]


def guarded(before, after):
    """The changed settings that need a confirmation that reverts by itself."""
    reasons = []
    if before["left_handed"] != after["left_handed"]:
        reasons.append("left_handed")
    if before["tap_to_click"] and not after["tap_to_click"]:
        reasons.append("tap_to_click")
    old, new = before["accel_speed"], after["accel_speed"]
    if abs(new) >= EXTREME_SPEED and (abs(new) > abs(old) or (new > 0) != (old > 0)):
        reasons.append("accel_speed")
    elif before["accel_profile"] != after["accel_profile"] and new <= -EXTREME_SPEED:
        reasons.append("accel_profile")
    return reasons


def validated(request):
    """The request as settings in canonical form, or PointerError."""
    if not isinstance(request, dict) or not request:
        raise PointerError("invalid-request")
    changes = {}
    for setting, value in request.items():
        if setting not in KEYS:
            raise PointerError("unknown-setting")
        kind = KEYS[setting][1]
        if kind == "bool":
            if type(value) is not bool:
                raise PointerError("invalid-value")
        elif kind == "speed":
            low, high = ACCEL_SPEED_RANGE
            if type(value) not in (int, float) or not math.isfinite(value) or not low <= value <= high:
                raise PointerError("invalid-value")
            value = round(float(value), 2) + 0.0
        elif type(value) is not str or value not in ACCEL_PROFILES:
            raise PointerError("invalid-value")
        changes[setting] = value
    return changes


# --- The file ----------------------------------------------------------------

def config_path(environ=None):
    """The file the compositor reads by default (config.rs, default_path)."""
    environ = os.environ if environ is None else environ
    base = environ.get("XDG_CONFIG_HOME", "")
    if not os.path.isabs(base):
        home = environ.get("HOME", "")
        if not os.path.isabs(home):
            raise PointerError("no-config-home")
        base = os.path.join(home, ".config")
    return Path(base) / "marshmallow" / "compositor.toml"


def _open_directory(path, create):
    parent = path.parent
    try:
        if create:
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if stat.S_ISLNK(os.lstat(parent).st_mode):
            raise PointerError("symlink")
        return os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise PointerError("unsupported-file") from error


def _read_at(directory, name):
    """``(bytes, stat)`` of the regular file, or ``(None, None)`` when absent."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=directory)
    except FileNotFoundError:
        return None, None
    except OSError as error:
        raise PointerError("symlink" if error.errno == errno.ELOOP else "unsupported-file") from error
    with os.fdopen(fd, "rb") as handle:
        info = os.fstat(handle.fileno())
        # Replacing someone else's file or one of several hard links would
        # change more than its content.
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_nlink != 1
                or info.st_size > MAX_CONFIG_BYTES):
            raise PointerError("unsupported-file")
        data = handle.read(MAX_CONFIG_BYTES + 1)
    if len(data) > MAX_CONFIG_BYTES:
        raise PointerError("unsupported-file")
    return data, info


def _decode(data):
    if data is None:
        return ""
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as error:
        raise PointerError("unsupported-file") from error


def _stamp(info):
    return None if info is None else (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _stat_at(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _revision(data):
    return "missing" if data is None else hashlib.sha256(data).hexdigest()


def _snapshot(data, device=None):
    if device is None:
        values, sources = read_settings(_decode(data))
        return {"values": values, "sources": sources, "revision": _revision(data)}
    values, sources, overrides = read_device_settings(_decode(data), device)
    return {"values": values, "sources": sources, "revision": _revision(data),
            "device": device, "overrides": overrides}


class Compositor:
    """The running compositor, reached only through its command line."""

    def __init__(self, binary):
        self.binary = binary

    @classmethod
    def find(cls):
        binary = compositor_ipc.find_compositor_bin()
        if binary is None:
            raise PointerError("compositor-unavailable")
        return cls(binary)

    def check(self, fd):
        """True when the compositor accepts the config open at ``fd``."""
        try:
            result = subprocess.run(
                [self.binary, "--config", "/proc/self/fd/%d" % fd, "--check-config"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=CHECK_TIMEOUT, pass_fds=(fd,))
        except (OSError, subprocess.SubprocessError) as error:
            raise PointerError("compositor-unavailable") from error
        return result.returncode == 0

    def reload(self):
        """Ask for a reload; ``"confirmed"`` once the compositor says it applied it.

        ``msg reload`` only queues the request, so the answer is taken from
        the event stream. A compositor that offers no stream gives
        ``"requested"``.
        """
        watcher = None
        try:
            watcher = subprocess.Popen([self.binary, "msg", "subscribe"], stdin=subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
        except OSError:
            pass
        try:
            events = _Events(watcher.stdout.fileno()) if watcher else None
            subscribed = bool(events) and events.wait(SUBSCRIBE_WAIT, lambda line: line.get("subscribed") is True)
            if compositor_ipc.reload(timeout=IPC_TIMEOUT).get("ok") is not True:
                raise PointerError("reload-failed")
            if not subscribed:
                return "requested"
            if not events.wait(RELOAD_WAIT, lambda line: line.get("event") == "config_reloaded"):
                raise PointerError("reload-timeout")
            return "confirmed"
        finally:
            if watcher:
                watcher.stdout.close()
                watcher.kill()
                watcher.wait()

    def input_devices(self):
        """The compositor's ``input-devices`` reply, or its ``{"ok": False, ...}``."""
        return compositor_ipc.query(["input-devices"], timeout=IPC_TIMEOUT)


class _Events:
    """JSON lines from a pipe, read against a deadline."""

    def __init__(self, fd):
        self.fd, self.buffer = fd, b""

    def wait(self, seconds, accept):
        deadline = time.monotonic() + seconds
        while True:
            while b"\n" in self.buffer:
                line, self.buffer = self.buffer.split(b"\n", 1)
                try:
                    value = json.loads(line.decode("utf-8"))
                except ValueError:
                    continue
                if isinstance(value, dict) and accept(value):
                    return True
            left = deadline - time.monotonic()
            if left <= 0 or not select.select([self.fd], [], [], left)[0]:
                return False
            chunk = os.read(self.fd, 4096)
            if not chunk or len(self.buffer) + len(chunk) > 65536:
                return False
            self.buffer += chunk


class Change:
    """One edit of compositor.toml that can be put back.

    With ``device`` it is an edit of that device's ``[[input_device]]`` entry.
    """

    def __init__(self, path, compositor, device=None):
        self.path, self.compositor, self.device = Path(path), compositor, device
        self.directory = None
        self.guard = []
        self.reload = ""

    def close(self):
        if self.directory is not None:
            os.close(self.directory)
            self.directory = None

    def apply(self, changes, expected=None, interactive=False):
        """Write ``changes`` and reload; returns the snapshot now in effect."""
        self.directory = _open_directory(self.path, create=True)
        try:
            # Held until close(): one writer at a time, a pending confirmation included.
            fcntl.flock(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise PointerError("busy") from error
        name = self.path.name
        self.data, info = _read_at(self.directory, name)
        if expected is not None and expected != _revision(self.data):
            raise PointerError("conflict")
        text = _decode(self.data)
        if self.device is None:
            before, sources = read_settings(text)
            edited = edit_text(text, changes)
            after, _ = read_settings(edited)
            # Reverting must reach the devices: an absent [input] key leaves a
            # device as it is, and a missing file is not reloaded at all. Keys
            # that were not valid in the file go back as explicit values.
            explicit = {setting: before[setting] for setting in changes
                        if self.data is None or sources[setting] in ("device", "invalid")}
            steps, undo = [edited], [edit_text(text, explicit)]
        else:
            before, after, steps, undo = _device_plan(text, self.device, changes, self.data is None)
        self.guard = guarded(before, after)
        if self.guard and not interactive:
            raise PointerError("confirm-required")
        # Each step and each undo step is a whole file, loaded before the next.
        self.undo = [step.encode("utf-8") for step in undo]
        self.mode = stat.S_IMODE(info.st_mode) if info else 0o600
        self.written = self.data
        self.published = _stamp(info)
        for done, step in enumerate(steps):
            data = step.encode("utf-8")
            try:
                if data != (self.written or b""):
                    self._publish(data, check=True)
                    self.written = data
                self.reload = self.compositor.reload()
            except PointerError as error:
                if self.written != self.data:
                    # After a first step the compositor holds values the file
                    # no longer has: only loading the earlier ones undoes that.
                    self._restore(exact=error.code == "reload-failed" and done == 0)
                raise
        return _snapshot(self.written, self.device)

    def revert(self):
        """Put the earlier values back and reload; returns that snapshot."""
        try:
            self._rewind(tolerant=False)
        except (PointerError, OSError) as error:
            raise PointerError("revert-failed") from error
        return _snapshot(self.written, self.device)

    def _rewind(self, tolerant):
        for data in self.undo:
            if data != (self.written or b""):
                self._publish(data, check=False)
                self.written = data
            try:
                self.compositor.reload()
            except PointerError:
                if not tolerant:
                    raise

    def _restore(self, exact):
        try:
            if not exact:
                # The compositor may still apply the new file: leave values it can re-apply.
                self._rewind(tolerant=True)
            elif self.data is None:
                if _stamp(_stat_at(self.directory, self.path.name)) != self.published:
                    raise PointerError("conflict")
                os.unlink(self.path.name, dir_fd=self.directory)
                os.fsync(self.directory)
            else:
                self._publish(self.data, check=False)
        except (PointerError, OSError) as error:
            raise PointerError("restore-failed") from error

    def _publish(self, data, check):
        """Stage beside the file, verify, then rename over it."""
        name = self.path.name
        temporary = "." + name + "." + uuid.uuid4().hex + ".tmp"
        try:
            fd = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=self.directory)
        except OSError as error:
            raise PointerError("write-failed") from error
        try:
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                os.fchmod(fd, self.mode)
                os.fsync(fd)
            except OSError as error:
                raise PointerError("write-failed") from error
            if check and not self.compositor.check(fd):
                raise PointerError("config-rejected")
            # Someone else's edit since the read is never overwritten.
            if _stamp(_stat_at(self.directory, name)) != self.published:
                raise PointerError("conflict")
            try:
                os.replace(temporary, name, src_dir_fd=self.directory, dst_dir_fd=self.directory)
                temporary = None
                os.fsync(self.directory)
            except OSError as error:
                raise PointerError("write-failed") from error
            self.published = _stamp(os.fstat(fd))
        finally:
            os.close(fd)
            if temporary is not None:
                try:
                    os.unlink(temporary, dir_fd=self.directory)
                except OSError:
                    pass


def current(environ=None, compositor=None, device=None):
    """The ``get`` reply: what the file says and whether it can be changed here.

    With ``device`` the values are the ones that apply to that device and
    ``overrides`` names the settings its own entry states.
    """
    environ = os.environ if environ is None else environ
    path = config_path(environ)
    reply = {"ok": True, "values": dict(UNSET), "path": str(path), "writable": False, "reason": "",
             "sources": {setting: "unknown" for setting in KEYS}, "revision": "", "accepted": None}
    if device is not None:
        reply.update(device=device, overrides=[])
    directory = None
    try:
        directory = _open_directory(path, create=False)
        data = _read_at(directory, path.name)[0] if directory is not None else None
        reply.update(_snapshot(data))
        if device is not None:
            reply.update(_snapshot(data, device))
        # Safe mode runs on built-in defaults and never reads this file.
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            reply["reason"] = "safe-mode"
            return reply
        if device is None:
            edit_text(_decode(data), dict(DEFAULTS))
        else:
            edit_device_text(_decode(data), device, {setting: DEFAULTS[setting] for setting in DEVICE_KEYS})
        reply["writable"] = True
        if data is None:
            reply["accepted"] = True
        elif compositor is not None:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
            try:
                reply["accepted"] = compositor.check(fd)
            finally:
                os.close(fd)
    except PointerError as error:
        reply["reason"] = "" if error.code == "compositor-unavailable" else error.code
    except OSError:
        reply["reason"] = "unsupported-file"
    finally:
        if directory is not None:
            os.close(directory)
    return reply


def devices(environ=None, compositor=None):
    """The ``devices`` reply: the connected touchpads and mice by name.

    A compositor that cannot be asked, or one from before ``input-devices``,
    is not an error here: the list is empty and ``reason`` says why.
    """
    environ = os.environ if environ is None else environ
    reply = {"ok": True, "devices": [], "reason": ""}
    # Safe mode does not read the file, so no entry would take effect.
    if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
        reply["reason"] = "safe-mode"
        return reply
    try:
        answer = (compositor or Compositor.find()).input_devices()
    except PointerError:
        answer = None
    rows = answer.get("devices") if isinstance(answer, dict) and answer.get("ok") is True else None
    if not isinstance(rows, list):
        error = answer.get("error") if isinstance(answer, dict) else None
        unknown = isinstance(error, str) and "unknown request" in error
        reply["reason"] = "unsupported" if unknown else "unavailable"
        return reply
    names = set()
    for row in rows:
        device = _device_row(row)
        if device is not None and device["name"] not in names and len(names) < MAX_DEVICE_ROWS:
            names.add(device["name"])
            reply["devices"].append(device)
    return reply


def _device_row(row):
    """One touchpad or mouse of the compositor's list, or None for any other row."""
    if not isinstance(row, dict) or row.get("kind") not in DEVICE_KINDS:
        return None
    supports = row.get("supports")
    try:
        name = _device_name(row.get("name"))
    except PointerError:
        return None
    if not isinstance(supports, list):
        return None
    return {"name": name, "kind": row["kind"],
            "supports": [setting for setting in DEVICE_KEYS if setting in supports],
            "configured": row.get("configured") is True}


# --- Command line ------------------------------------------------------------

def _emit(reply, out=None):
    """One JSON line. A reader that went away must not stop a revert."""
    out = sys.stdout if out is None else out
    try:
        out.write(json.dumps(reply, ensure_ascii=True) + "\n")
        out.flush()
    except (OSError, ValueError):
        pass


def _reject_constant(value):
    raise ValueError(value)


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(key)
        result[key] = value
    return result


def parse_arguments(argv):
    """``(verb, changes, expected, interactive)`` or PointerError("invalid-request")."""
    args = list(argv)
    interactive = "--interactive" in args
    if interactive:
        args.remove("--interactive")
    expected = None
    if "--expected" in args:
        at = args.index("--expected")
        if at + 1 >= len(args) or not _REVISION.fullmatch(args[at + 1]):
            raise PointerError("invalid-request")
        expected = args[at + 1]
        del args[at:at + 2]
    if args == ["get"] and not interactive and expected is None:
        return "get", None, None, False
    if args == ["reset"]:
        return "reset", dict(DEFAULTS), expected, interactive
    if len(args) == 2 and args[0] == "set" and len(args[1]) <= MAX_REQUEST_CHARS:
        try:
            request = json.loads(args[1], parse_constant=_reject_constant, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as error:
            raise PointerError("invalid-request") from error
        return "set", validated(request), expected, interactive
    raise PointerError("invalid-request")


def parse_command(argv):
    """``(verb, changes, expected, interactive, device)`` or PointerError.

    ``--device NAME`` is taken out first and the rest is read by
    ``parse_arguments``. For a device ``reset`` has no changes (None): it
    removes the device's settings instead of writing the defaults.
    """
    args = list(argv)
    if args == ["devices"]:
        return "devices", None, None, False, None
    device = None
    if "--device" in args:
        at = args.index("--device")
        if at + 1 >= len(args):
            raise PointerError("invalid-request")
        device = _device_name(args[at + 1])
        del args[at:at + 2]
    verb, changes, expected, interactive = parse_arguments(args)
    if device is not None and verb == "reset":
        changes = None
    elif device is not None and verb == "set" and any(setting not in DEVICE_KEYS for setting in changes):
        raise PointerError("unknown-setting")
    return verb, changes, expected, interactive, device


def _decision(seconds, stdin=0):
    """``"keep"`` only for a ``KEEP`` line that arrives in time."""
    deadline = time.monotonic() + seconds
    buffer = b""
    while b"\n" not in buffer:
        left = deadline - time.monotonic()
        if left <= 0 or not select.select([stdin], [], [], left)[0]:
            return "timeout"
        chunk = os.read(stdin, 64)
        if not chunk:
            return "closed"
        buffer += chunk
        if len(buffer) > 64:
            return "requested"
    return "keep" if buffer.split(b"\n", 1)[0].rstrip(b"\r") == b"KEEP" else "requested"


def _stop(signum, frame):
    raise _Stopped()


def change(changes, expected, interactive, environ=None, compositor=None, out=None, decide=_decision,
           device=None):
    """Run ``set`` or ``reset``; prints its events and returns the exit status.

    With ``device`` the change is to that device's entry, and ``changes`` of
    None removes its settings.
    """
    environ = os.environ if environ is None else environ
    work = None
    try:
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            raise PointerError("safe-mode")
        work = Change(config_path(environ), compositor or Compositor.find(), device)
        snapshot = work.apply(changes, expected, interactive)
        if not work.guard:
            _emit(dict(snapshot, ok=True, event="applied", reload=work.reload), out)
            return 0
        _emit(dict(snapshot, ok=True, event="pending", seconds=CONFIRM_SECONDS, guard=work.guard,
                   reload=work.reload), out)
        try:
            cause = decide(CONFIRM_SECONDS)
        except _Stopped:
            cause = "signal"
        if cause == "keep":
            _emit(dict(snapshot, ok=True, event="kept"), out)
            return 0
        # From here on a second signal must not interrupt the revert.
        for number in STOP_SIGNALS:
            signal.signal(number, signal.SIG_IGN)
        _emit(dict(work.revert(), ok=True, event="reverted", cause=cause), out)
        return 0
    except PointerError as error:
        _emit({"ok": False, "event": "failed", "error": error.code}, out)
        return 1
    except _Stopped:
        _emit({"ok": False, "event": "failed", "error": "interrupted"}, out)
        return 1
    except OSError:
        _emit({"ok": False, "event": "failed", "error": "write-failed"}, out)
        return 1
    finally:
        if work is not None:
            work.close()


def _detached(run):
    """Run in a child of its own session, so killing this process cannot
    leave a guarded change applied but never confirmed."""
    sys.stdout.flush()
    child = os.fork()
    if child == 0:
        status = 1
        try:
            os.setsid()
            for number in STOP_SIGNALS:
                signal.signal(number, _stop)
            status = run()
        finally:
            os._exit(status)
    while True:
        try:
            _, raw = os.waitpid(child, 0)
            return os.waitstatus_to_exitcode(raw) if hasattr(os, "waitstatus_to_exitcode") else raw >> 8
        except InterruptedError:
            continue


def main(argv=None):
    try:
        verb, changes, expected, interactive, device = parse_command(sys.argv[1:] if argv is None else argv)
    except PointerError as error:
        _emit({"ok": False, "event": "failed", "error": error.code})
        return 2
    if verb == "devices":
        _emit(devices())
        return 0
    if verb == "get":
        try:
            try:
                compositor = Compositor.find()
            except PointerError:
                compositor = None
            _emit(current(compositor=compositor, device=device))
            return 0
        except PointerError as error:
            _emit({"ok": False, "error": error.code})
            return 1
    if interactive:
        return _detached(lambda: change(changes, expected, True, device=device))
    return change(changes, expected, False, device=device)


if __name__ == "__main__":
    sys.exit(main())
