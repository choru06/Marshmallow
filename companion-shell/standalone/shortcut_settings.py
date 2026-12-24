#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Keyboard shortcuts of the native Marshmallow session, changed from the guide.

The compositor matches its built-in keys plus the ``[[binding]]`` entries of
the user's ``compositor.toml``; a key declared again takes its last
declaration, and ``action = "none"`` takes a key away. This helper owns one
marked block at the end of that file and writes only there:

    # >>> marshmallow shortcut editor (managed block; put your own bindings above)
    [[binding]]
    keys = "Super+W"
    action = "close"
    [[binding]]
    keys = "Super+Q"
    action = "none"
    # <<< marshmallow shortcut editor

Every byte outside the block stays as it was (a last line without a line
ending gets one). The block is the last thing in the file that declares a
binding, so what it says wins. An entry that binds a key is followed by the
keys its move took the action away from; resetting the entry drops those too.

    shortcut_settings.py get
    shortcut_settings.py move --from "Super+Q" --to "Super+W" [--take-over] [--expected REVISION]
    shortcut_settings.py unbind --keys "Super+Q" [--expected REVISION]
    shortcut_settings.py reset --keys "Super+W" ["Super+E" ...] [--expected REVISION]
    shortcut_settings.py reset-all [--expected REVISION]

Every reply is one JSON object on one line. A change is staged beside the
file, checked with ``marshmallow-compositor --check-config``, renamed into
place and followed by ``msg reload``; when the reload fails the previous file
comes back. Commands of ``spawn`` bindings are copied only from the file
itself and are never printed.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import uuid

try:  # Python 3.11+. Without it the file is read by nobody here and never changed.
    import tomllib
except ImportError:  # pragma: no cover - Python 3.9 and 3.10
    tomllib = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compositor_ipc  # noqa: E402
import pointer_settings  # noqa: E402

# The same file, read and replaced with the same care as the pointer settings.
Refusal = pointer_settings.PointerError
config_path = pointer_settings.config_path
_open_directory = pointer_settings._open_directory
_read_at = pointer_settings._read_at
_decode = pointer_settings._decode
_revision = pointer_settings._revision
_lines = pointer_settings._lines
_body = pointer_settings._body
_statements = pointer_settings._statements

# The compositor's own limits (config.rs, MAX_CONFIG_BYTES and MAX_USER_BINDINGS).
MAX_CONFIG_BYTES = 1024 * 1024
MAX_USER_BINDINGS = 1024
IPC_TIMEOUT = 2.0
MAX_ARGUMENTS = 24
MAX_ARGUMENT_CHARS = 128
MAX_LIVE_ROWS = 4096

BEGIN = "# >>> marshmallow shortcut editor (managed block; put your own bindings above)"
END = "# <<< marshmallow shortcut editor"
_BEGIN_START = "# >>> marshmallow shortcut editor"
_END_START = "# <<< marshmallow shortcut editor"

# What config.rs (parse_combo) reads. tests/test_shortcut_settings.py compares
# these with the compositor's source.
MODIFIERS = ("Super", "Ctrl", "Alt", "Shift")
MODIFIER_ALIASES = {
    "super": "Super", "logo": "Super", "mod4": "Super", "meta": "Super", "win": "Super",
    "ctrl": "Ctrl", "control": "Ctrl",
    "alt": "Alt", "mod1": "Alt",
    "shift": "Shift",
}
# `action = "none"` binds nothing; only `spawn` takes a command.
UNBIND = "none"
SPAWN = "spawn"
# Two names of one key. The compositor reports the first of each pair.
KEY_ALIASES = {"page_up": "prior", "page_down": "next", "kp_page_up": "kp_prior", "kp_page_down": "kp_next",
               "quoteleft": "grave", "quoteright": "apostrophe"}
_REPORTED = {"prior": "Prior", "next": "Next"}

_KEY_NAME = re.compile(r"[A-Za-z0-9_]{1,64}")
_LIVE_ACTION = re.compile(r"[A-Za-z0-9_-]{1,96}")
_REVISION = re.compile(r"missing|[0-9a-f]{64}")
# Pressed alone, these do nothing an application waits for.
_ALONE = re.compile(r"f[0-9]{1,2}|xf86[a-z0-9_]+|print|pause|scroll_lock|sys_req|help")
_ENTRY_FIELDS = ("keys", "action", "command", "allow_when_locked")


class KeyInUse(Refusal):
    """The key already runs something else; ``holder`` says what."""

    def __init__(self, holder):
        super().__init__("key-in-use")
        self.holder = holder


# --- Key combinations ---------------------------------------------------------

def identity(text):
    """What the compositor compares for a declared key, or None.

    Follows parse_combo: modifier aliases and ASCII case do not matter, and
    neither does the order the modifiers are written in.
    """
    if not isinstance(text, str) or "\0" in text:
        return None
    parts = [part.strip() for part in text.split("+")]
    key = parts[-1]
    if not key:
        return None
    held = set()
    for name in parts[:-1]:
        modifier = MODIFIER_ALIASES.get(name.lower()) if name.isascii() else None
        if modifier is None or modifier in held:
            return None
        held.add(modifier)
    name = key.casefold()
    return frozenset(held), KEY_ALIASES.get(name, name)


def spelled(text):
    """The one spelling this helper writes for a strictly written key, or None.

    Only ``Super``, ``Ctrl``, ``Alt`` and ``Shift`` joined by ``+`` and one key
    name are taken; the result has them in that order, as the compositor
    reports keys.
    """
    if not isinstance(text, str) or len(text) > MAX_ARGUMENT_CHARS:
        return None
    parts = text.split("+")
    key = parts[-1]
    if not _KEY_NAME.fullmatch(key):
        return None
    held = parts[:-1]
    if len(set(held)) != len(held) or any(name not in MODIFIERS for name in held):
        return None
    if len(key) == 1:
        key = key.upper()
    key = _REPORTED.get(KEY_ALIASES.get(key.casefold(), ""), key)
    return "+".join([name for name in MODIFIERS if name in held] + [key])


def usable_alone(keys):
    """False for a key that would be taken away from typing or moving around.

    A letter, a digit, Tab, Return, an arrow and the like are given to a
    shortcut only together with Super, Ctrl or Alt; Shift alone still types.
    """
    held, key = identity(keys)
    return bool(held & {"Super", "Ctrl", "Alt"}) or _ALONE.fullmatch(key) is not None


# --- The file as text -----------------------------------------------------------

def _quoted(text):
    """A TOML basic string."""
    out = ['"']
    for char in text:
        code = ord(char)
        if char in '"\\':
            out.append("\\" + char)
        elif code < 0x20 or code == 0x7f:
            out.append("\\u%04X" % code)
        else:
            out.append(char)
    out.append('"')
    return "".join(out)


def _loaded(text, code):
    try:
        return tomllib.loads(text)
    except (tomllib.TOMLDecodeError, RecursionError) as error:
        raise Refusal(code) from error


def _declared(document, code):
    """The ``[[binding]]`` tables of a parsed file, in order."""
    value = document.get("binding", [])
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise Refusal(code)
    return value


def _rest(document):
    return {name: value for name, value in document.items() if name != "binding"}


def _plain(text, limit=256):
    return isinstance(text, str) and 0 < len(text) <= limit and "\0" not in text


def _entry(table):
    """One table of the managed block as this helper writes it, or None."""
    if any(name not in _ENTRY_FIELDS for name in table):
        return None
    keys, action = table.get("keys"), table.get("action")
    if spelled(keys) != keys or not _plain(action):
        return None
    entry = {"keys": keys, "action": action}
    command = table.get("command")
    if action == SPAWN:
        if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
            return None
        entry["command"] = list(command)
    elif command is not None:
        return None
    locked = table.get("allow_when_locked", False)
    if not isinstance(locked, bool) or (locked and action == UNBIND):
        return None
    if locked:
        entry["allow_when_locked"] = True
    return entry


def _marker(body):
    text = body.strip(" \t")
    if text.startswith(_BEGIN_START):
        return "begin" if body.rstrip(" \t") == BEGIN else "damaged"
    if text.startswith(_END_START):
        return "end" if body.rstrip(" \t") == END else "damaged"
    return ""


class Layout:
    """One config text: what is outside the managed block, and the block's entries."""

    def __init__(self, text):
        if tomllib is None:
            raise Refusal("toml-unavailable")
        whole = _loaded(text, "config-invalid")
        lines = _lines(text)
        self.newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"
        begins, ends = [], []
        # A line inside a multi-line string or array is part of a longer
        # statement and is never taken for a marker.
        for first, last in _statements(lines):
            kind = _marker(_body(lines[first])) if first == last else ""
            if kind == "damaged":
                raise Refusal("markers-damaged")
            if kind:
                (begins if kind == "begin" else ends).append(first)
        if not begins and not ends:
            self.outside, self.entries = text, []
            self.document = whole
            self.own = _declared(whole, "config-invalid")
            return
        if len(begins) != 1 or len(ends) != 1 or begins[0] > ends[0]:
            raise Refusal("markers-damaged")
        begin, end = begins[0], ends[0]
        # The empty line this helper puts above the block belongs to the block.
        above = begin - 1 if begin > 0 and _body(lines[begin - 1]) == "" else begin
        before, after = "".join(lines[:above]), "".join(lines[end + 1:])
        self.outside = before + after
        self.document = _loaded(self.outside, "unsupported-layout")
        self.own = _declared(self.document, "config-invalid")
        # A binding declared below the block would win over it; moving the
        # block under it would change what the user's own line does.
        if len(_declared(_loaded(before, "unsupported-layout"), "config-invalid")) != len(self.own):
            raise Refusal("block-not-last")
        inside = _loaded("".join(lines[begin + 1:end]), "block-damaged")
        tables = inside.get("binding", [])
        if _rest(inside) or not isinstance(tables, list) or not all(isinstance(item, dict) for item in tables):
            raise Refusal("block-damaged")
        self.entries = [_entry(table) for table in tables]
        if None in self.entries or len({identity(entry["keys"]) for entry in self.entries}) != len(self.entries):
            raise Refusal("block-damaged")
        # The file as a whole says what its two parts say, and nothing else:
        # no key after the block that joins its last table, for one.
        if _rest(whole) != _rest(self.document) or _declared(whole, "config-invalid") != self.own + tables:
            raise Refusal("block-damaged")

    def rendered(self, entries):
        """The text with ``entries`` as the managed block, the last thing in it."""
        if not entries:
            return self.outside
        text = self.outside
        if text and not text.endswith("\n"):
            text += self.newline
        if text:
            text += self.newline
        lines = [BEGIN]
        for entry in entries:
            lines.append("[[binding]]")
            lines.append("keys = " + _quoted(entry["keys"]))
            lines.append("action = " + _quoted(entry["action"]))
            if "command" in entry:
                lines.append("command = [" + ", ".join(_quoted(part) for part in entry["command"]) + "]")
            if entry.get("allow_when_locked"):
                lines.append("allow_when_locked = true")
        lines.append(END)
        return text + self.newline.join(lines) + self.newline

    def edited(self, entries):
        """``rendered`` once a second reading agrees with it."""
        text = self.rendered(entries)
        again = Layout(text)
        document = _loaded(text, "unsupported-layout")
        outside = self.outside
        if entries and outside and not outside.endswith("\n"):
            outside += self.newline
        if (again.outside != outside or again.entries != entries or _rest(document) != _rest(self.document)
                or _declared(document, "unsupported-layout") != self.own + entries):
            raise Refusal("unsupported-layout")
        return text


# --- What the block holds -------------------------------------------------------

class Block:
    """The managed entries by what they are for.

    ``loose`` are keys unbound for their own sake. Each group is one entry
    that binds a key and the keys that binding was moved away from.
    """

    def __init__(self, entries):
        self.loose, self.groups = [], []
        for entry in entries:
            if entry["action"] != UNBIND:
                self.groups.append((entry, []))
            elif self.groups:
                self.groups[-1][1].append(entry["keys"])
            else:
                self.loose.append(entry["keys"])

    def entries(self):
        result = [{"keys": keys, "action": UNBIND} for keys in self.loose]
        for head, away in self.groups:
            result.append(head)
            result.extend({"keys": keys, "action": UNBIND} for keys in away)
        return result

    def head(self, key):
        """The group whose entry binds ``key``, or None."""
        for group in self.groups:
            if identity(group[0]["keys"]) == key:
                return group
        return None

    def at(self, key):
        """The entry that declares ``key``, or None."""
        for entry in self.entries():
            if identity(entry["keys"]) == key:
                return entry
        return None

    def drop(self, key, keep=False):
        """Forget what the block says about ``key``.

        An entry that binds the key goes with the keys its move unbound,
        unless ``keep`` leaves those unbound.
        """
        self.loose = [keys for keys in self.loose if identity(keys) != key]
        groups = []
        for head, away in self.groups:
            if identity(head["keys"]) == key:
                if keep:
                    self.loose.extend(away)
                continue
            groups.append((head, [keys for keys in away if identity(keys) != key]))
        self.groups = groups


def live_bindings(reply):
    """``{key: (action, built-in)}`` of the compositor's ``binds`` reply, or None."""
    if not isinstance(reply, dict) or reply.get("ok") is not True:
        return None
    rows = reply.get("binds")
    if not isinstance(rows, list) or len(rows) > MAX_LIVE_ROWS:
        return None
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        keys, action = row.get("keys"), row.get("action")
        key = identity(keys)
        if key is None or not isinstance(action, str) or not _LIVE_ACTION.fullmatch(action):
            continue
        result.setdefault(key, (action, row.get("default") is True))
    return result


def _named(binding):
    action = binding.get("action")
    return action if _plain(action, 96) else ""


class Bindings:
    """Who has which key: the block, then the user's own lines, then the compositor."""

    def __init__(self, layout, live):
        self.block = Block(layout.entries)
        self.own = {}
        for table in layout.own:
            key = identity(table.get("keys"))
            if key is not None:
                self.own[key] = table
        self.live = live
        self.count = len(layout.own)

    def holder(self, key):
        """``(binding, known)`` of what ``key`` runs now, or None.

        ``known`` is False for a binding only the compositor reported: its
        action has a name, but a command would not be readable.
        """
        entry = self.block.at(key)
        if entry is not None:
            return None if entry["action"] == UNBIND else (entry, True)
        table = self.own.get(key)
        if table is not None:
            return None if table.get("action") == UNBIND else (table, True)
        row = self.live.get(key)
        return None if row is None else ({"action": row[0]}, False)

    def beneath(self, key, entry):
        """True when ``key`` would still run what ``entry`` runs without the block.

        The user's own line is read from the file. A built-in key is known
        only through the compositor, which says whether the binding it
        matches now equals the built-in one.
        """
        table = self.own.get(key)
        if table is not None:
            return table.get("action") != UNBIND and self.same((table, True), entry)
        row = self.live.get(key)
        return row is not None and row[1] and row[0] == entry["action"]

    def entry(self, holder, keys):
        """The block entry that gives ``keys`` to what ``holder`` runs."""
        binding, known = holder
        action = binding.get("action")
        entry = {"keys": keys, "action": action}
        if action == SPAWN:
            command = binding.get("command") if known else None
            # A command is copied from the file or not at all.
            if not isinstance(command, list) or not command or not all(isinstance(part, str) for part in command):
                raise Refusal("not-editable")
            entry["command"] = list(command)
        if binding.get("allow_when_locked") is True:
            entry["allow_when_locked"] = True
        if _entry(entry) != entry:
            raise Refusal("not-editable")
        return entry

    def same(self, holder, entry):
        binding = holder[0]
        if binding.get("action") != entry["action"]:
            return False
        return entry["action"] != SPAWN or (holder[1] and binding.get("command") == entry["command"])

    def checked(self):
        entries = self.block.entries()
        if self.count + len(entries) > MAX_USER_BINDINGS:
            raise Refusal("too-many-bindings")
        return entries


def move(bindings, source, target, take_over=False):
    """Give ``target`` to what ``source`` runs. Returns what lost ``target``, or None."""
    here, there = identity(source), identity(target)
    if here == there:
        raise Refusal("same-key")
    if not usable_alone(target):
        raise Refusal("unsafe-keys")
    holder = bindings.holder(here)
    if holder is None:
        raise Refusal("not-bound")
    entry = bindings.entry(holder, target)
    block = bindings.block
    other, displaced = bindings.holder(there), None
    # The keys this binding has been, and stays, moved away from.
    away = []
    if other is not None:
        if bindings.same(other, entry):
            # A second key of the same action: its history joins this one.
            away.extend((block.head(there) or (None, []))[1])
        elif not take_over:
            raise KeyInUse({"keys": target, "action": _named(other[0])})
        else:
            displaced = {"keys": target, "action": _named(other[0])}
    moved = block.head(here)
    back = False
    if moved is None:
        away.append(source)
    else:
        # An entry of the block is replaced. Its key stays unbound only when
        # the file or the compositor binds the same action there as well.
        back = any(identity(keys) == there for keys in moved[1])
        away.extend(moved[1])
        if bindings.beneath(here, entry):
            away.append(source)
    block.drop(here)
    block.drop(there)
    kept, seen = [], {there}
    for keys in away:
        if identity(keys) not in seen:
            seen.add(identity(keys))
            kept.append(keys)
    if back:
        # Its own key again: without an entry, what was bound there is back.
        block.loose.extend(kept)
    else:
        block.groups.append((entry, kept))
    return displaced


def unbind(bindings, keys):
    """Leave ``keys`` to applications."""
    key = identity(keys)
    if bindings.holder(key) is None:
        raise Refusal("not-bound")
    bindings.block.drop(key, keep=True)
    bindings.block.loose.append(keys)


def reset(bindings, keys):
    """Forget what the block says about each of ``keys``."""
    for item in keys:
        bindings.block.drop(identity(item))


# --- The running compositor ----------------------------------------------------

class Compositor(pointer_settings.Compositor):
    """``check`` and ``reload`` as for the pointer settings, and the live keys."""

    def binds(self):
        return compositor_ipc.query(["binds"], timeout=IPC_TIMEOUT)


def _stamp(info):
    return None if info is None else (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _stat_at(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _summary(entries):
    # A command stays in the file.
    return [{"keys": entry["keys"], "action": entry["action"]} for entry in entries]


def _spawn_keys(own, entries):
    """The keys whose command this helper could copy: only those can be moved.

    ``own`` are the user's bindings and ``entries`` the block's. The keys are
    named the way ``identity`` compares them (``Super+Shift+s``); the commands
    themselves are not part of any reply.
    """
    last = {}
    for table in list(own) + list(entries):
        key = identity(table.get("keys"))
        if key is not None:
            last[key] = table
    names = []
    for (held, key), table in last.items():
        command = table.get("command")
        if (table.get("action") == SPAWN and isinstance(command, list) and command
                and all(isinstance(part, str) for part in command) and _KEY_NAME.fullmatch(key)):
            names.append("+".join([name for name in MODIFIERS if name in held] + [key]))
    return sorted(names)


class Change:
    """One edit of the managed block that is put back when it cannot be applied."""

    def __init__(self, path, compositor):
        self.path, self.compositor = Path(path), compositor
        self.directory = None
        self.reload = ""

    def close(self):
        if self.directory is not None:
            os.close(self.directory)
            self.directory = None

    def apply(self, edit, expected=None):
        """Run ``edit(bindings)`` on the file and reload; returns the reply's fields."""
        self.directory = _open_directory(self.path, create=True)
        try:
            # One writer at a time, the pointer settings included.
            fcntl.flock(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise Refusal("busy") from error
        self.data, info = _read_at(self.directory, self.path.name)
        if expected is not None and expected != _revision(self.data):
            raise Refusal("conflict")
        layout = Layout(_decode(self.data))
        live = None
        if edit.needs_live:
            live = live_bindings(self.compositor.binds())
            if live is None:
                raise Refusal("binds-unavailable")
        bindings = Bindings(layout, live or {})
        displaced = edit(bindings)
        entries = bindings.checked()
        written = layout.edited(entries).encode("utf-8")
        if len(written) > MAX_CONFIG_BYTES:
            raise Refusal("too-large")
        reply = {"managed": _summary(entries), "spawn_keys": _spawn_keys(layout.own, entries),
                 "displaced": displaced, "changed": False, "revision": _revision(self.data)}
        if written == (self.data or b""):
            return reply
        self.mode = stat.S_IMODE(info.st_mode) if info else 0o600
        self.published = _stamp(info)
        self._publish(written, check=True)
        try:
            self.reload = self.compositor.reload()
        except Refusal as error:
            self._restore(exact=error.code == "reload-failed")
            raise
        return dict(reply, changed=True, revision=_revision(written))

    def _restore(self, exact):
        try:
            if not exact:
                # The compositor may still read the new file: give it the old
                # one to read instead, an empty one where there was none.
                self._publish(self.data or b"", check=False)
                try:
                    self.compositor.reload()
                except Refusal:
                    pass
            elif self.data is None:
                if _stamp(_stat_at(self.directory, self.path.name)) != self.published:
                    raise Refusal("conflict")
                os.unlink(self.path.name, dir_fd=self.directory)
                os.fsync(self.directory)
            else:
                self._publish(self.data, check=False)
        except (Refusal, OSError) as error:
            raise Refusal("restore-failed") from error

    def _publish(self, data, check):
        """Stage beside the file, verify, then rename over it."""
        name = self.path.name
        temporary = "." + name + "." + uuid.uuid4().hex + ".tmp"
        try:
            fd = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=self.directory)
        except OSError as error:
            raise Refusal("write-failed") from error
        try:
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                os.fchmod(fd, self.mode)
                os.fsync(fd)
            except OSError as error:
                raise Refusal("write-failed") from error
            if check and not self.compositor.check(fd):
                raise Refusal("config-rejected")
            # Someone else's edit since the read is never overwritten.
            if _stamp(_stat_at(self.directory, name)) != self.published:
                raise Refusal("conflict")
            try:
                os.replace(temporary, name, src_dir_fd=self.directory, dst_dir_fd=self.directory)
                temporary = None
                os.fsync(self.directory)
            except OSError as error:
                raise Refusal("write-failed") from error
            self.published = _stamp(os.fstat(fd))
        finally:
            os.close(fd)
            if temporary is not None:
                try:
                    os.unlink(temporary, dir_fd=self.directory)
                except OSError:
                    pass


def current(environ=None, compositor=None):
    """The ``get`` reply: what the block holds and whether it can be changed here."""
    environ = os.environ if environ is None else environ
    path = config_path(environ)
    reply = {"ok": True, "editable": False, "reason": "", "revision": "", "managed": [], "spawn_keys": [],
             "count": 0, "limit": MAX_USER_BINDINGS, "accepted": None, "path": str(path)}
    directory = None
    try:
        directory = _open_directory(path, create=False)
        data = _read_at(directory, path.name)[0] if directory is not None else None
        reply["revision"] = _revision(data)
        # Safe mode runs on built-in defaults and never reads this file.
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            reply["reason"] = "safe-mode"
            return reply
        layout = Layout(_decode(data))
        reply["managed"] = _summary(layout.entries)
        reply["spawn_keys"] = _spawn_keys(layout.own, layout.entries)
        reply["count"] = len(layout.own) + len(layout.entries)
        reply["editable"] = True
        if data is None:
            reply["accepted"] = True
        elif compositor is not None:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
            try:
                reply["accepted"] = compositor.check(fd)
            finally:
                os.close(fd)
    except Refusal as error:
        reply["reason"] = "" if error.code == "compositor-unavailable" else error.code
    except OSError:
        reply["reason"] = "unsupported-file"
    finally:
        if directory is not None:
            os.close(directory)
    return reply


# --- Command line ------------------------------------------------------------

def _emit(reply, out=None):
    out = sys.stdout if out is None else out
    try:
        out.write(json.dumps(reply, ensure_ascii=True) + "\n")
        out.flush()
    except (OSError, ValueError):
        pass


# verb -> the options it takes; every one of them but these two is required.
_OPTIONAL = ("--expected", "--take-over")
_VERBS = {
    "get": (),
    "move": ("--from", "--to", "--take-over", "--expected"),
    "unbind": ("--keys", "--expected"),
    "reset": ("--keys", "--expected"),
    "reset-all": ("--expected",),
}


class Request:
    """One checked command line."""

    def __init__(self, verb, options):
        self.verb = verb
        self.expected = options.get("--expected")
        self.take_over = "--take-over" in options
        self.source, self.target = options.get("--from"), options.get("--to")
        self.keys = options.get("--keys", [])
        # Resetting only forgets entries; it needs no word from the compositor.
        self.needs_live = verb in ("move", "unbind")

    def __call__(self, bindings):
        if self.verb == "move":
            return move(bindings, self.source, self.target, self.take_over)
        if self.verb == "unbind":
            unbind(bindings, self.keys[0])
        elif self.verb == "reset":
            reset(bindings, self.keys)
        else:
            bindings.block = Block([])
        return None


def parse_arguments(argv):
    """A ``Request``, or Refusal("invalid-request")."""
    args = list(argv)
    if (not args or args[0] not in _VERBS or len(args) > MAX_ARGUMENTS
            or any(not isinstance(arg, str) or len(arg) > MAX_ARGUMENT_CHARS for arg in args)):
        raise Refusal("invalid-request")
    verb, allowed, options, at = args[0], _VERBS[args[0]], {}, 1
    while at < len(args):
        name = args[at]
        at += 1
        if name not in allowed or name in options:
            raise Refusal("invalid-request")
        if name == "--take-over":
            options[name] = True
            continue
        values = []
        while at < len(args) and not args[at].startswith("--"):
            values.append(args[at])
            at += 1
        if name == "--expected":
            if len(values) != 1 or not _REVISION.fullmatch(values[0]):
                raise Refusal("invalid-request")
            options[name] = values[0]
            continue
        # Only `reset` takes more than one key.
        keys = [spelled(value) for value in values]
        if not keys or None in keys or (len(keys) > 1 and (verb, name) != ("reset", "--keys")):
            raise Refusal("invalid-request")
        options[name] = keys if name == "--keys" else keys[0]
    if any(name not in options for name in allowed if name not in _OPTIONAL):
        raise Refusal("invalid-request")
    return Request(verb, options)


def change(request, environ=None, compositor=None, out=None):
    """Run one changing command; prints its reply and returns the exit status."""
    environ = os.environ if environ is None else environ
    work = None
    try:
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            raise Refusal("safe-mode")
        work = Change(config_path(environ), compositor or Compositor.find())
        reply = work.apply(request, request.expected)
        _emit(dict(reply, ok=True, event="applied", reload=work.reload), out)
        return 0
    except KeyInUse as error:
        _emit({"ok": False, "event": "failed", "error": error.code, "holder": error.holder}, out)
        return 1
    except Refusal as error:
        _emit({"ok": False, "event": "failed", "error": error.code}, out)
        return 1
    except OSError:
        _emit({"ok": False, "event": "failed", "error": "write-failed"}, out)
        return 1
    finally:
        if work is not None:
            work.close()


STOP_SIGNALS = (signal.SIGTERM, signal.SIGHUP, signal.SIGINT)


def _hold(signum, frame):
    """Asked to stop in the middle of a change: carry on to its end."""


def main(argv=None):
    try:
        request = parse_arguments(sys.argv[1:] if argv is None else argv)
    except Refusal as error:
        _emit({"ok": False, "event": "failed", "error": error.code})
        return 2
    if request.verb != "get":
        # The guide may close while this runs. A change that has begun is
        # finished or put back all the same; every step of it is bounded.
        held = [(number, signal.signal(number, _hold)) for number in STOP_SIGNALS]
        try:
            return change(request)
        finally:
            for number, handler in held:
                signal.signal(number, handler)
    try:
        try:
            compositor = Compositor.find()
        except Refusal:
            compositor = None
        _emit(current(compositor=compositor))
        return 0
    except Refusal as error:
        _emit({"ok": False, "error": error.code})
        return 1


if __name__ == "__main__":
    sys.exit(main())
