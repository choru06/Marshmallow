#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Sticky keys, bounce keys, slow keys and mouse keys of the native Marshmallow session.

The compositor reads them from the ``[accessibility]`` table of the user's
``compositor.toml``. This helper changes only ``sticky_keys``,
``bounce_keys_ms``, ``slow_keys_ms`` and ``mouse_keys`` there, in place: the
other keys of that table, comments and every other byte of the file stay as
they were. A file it cannot edit that way is refused, never rewritten.

    keyboard_access_settings.py get
    keyboard_access_settings.py set '{"sticky_keys": true, "bounce_keys_ms": 300}' [--expected REVISION]
    keyboard_access_settings.py reset [--expected REVISION]

Every reply is one JSON object on one line. A change is staged beside the
file, checked with ``marshmallow-compositor --check-config``, renamed into
place and followed by ``msg reload``; when the reload fails the previous file
comes back. None of the settings can leave the keyboard or pointer unusable
(slow keys at its longest still types a key that is held for two seconds, the
pointer and the on-screen keyboard are never delayed, and mouse keys take
only the numeric keypad, never the mouse or the rest of the keyboard), so
there is no confirm-or-revert step.

Reading the TOML text and the file itself is done with the primitives of
pointer_settings.py, used unchanged.
"""
import fcntl
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid

try:  # Python 3.11+: a second, independent reading of every edit.
    import tomllib
except ImportError:  # pragma: no cover - Python 3.9 and 3.10
    tomllib = None

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pointer_settings as base  # noqa: E402

# a11y_keys.rs, MAX_BOUNCE_MS: the compositor refuses a longer interval.
# tests/test_keyboard_access_settings.py reads it from the compositor source
# so the two cannot drift.
MAX_BOUNCE_MS = 2000
# a11y_slow_keys.rs, MAX_SLOW_MS, kept in step the same way.
MAX_SLOW_MS = 2000
MAX_REQUEST_CHARS = 4096
TABLE = "accessibility"
# setting -> kind
KEYS = {"sticky_keys": "bool", "bounce_keys_ms": "interval", "slow_keys_ms": "interval", "mouse_keys": "bool"}
# What the compositor uses while a key is absent, and what `reset` asks for.
DEFAULTS = {"sticky_keys": False, "bounce_keys_ms": 0, "slow_keys_ms": 0, "mouse_keys": False}
# The longest interval the compositor accepts for each "interval" setting.
LIMITS = {"bounce_keys_ms": MAX_BOUNCE_MS, "slow_keys_ms": MAX_SLOW_MS}

SettingsError = base.PointerError

_HEADER = re.compile(r"^[ \t]*(\[\[|\[)[ \t]*(.*?)[ \t]*(\]\]|\])[ \t]*(?:#.*)?$")
# A TOML integer: decimal with an optional sign, or hexadecimal, octal, binary.
_INTEGER = re.compile(r"[+-]?(?:0|[1-9](?:_?[0-9])*)|0x[0-9A-Fa-f](?:_?[0-9A-Fa-f])*"
                      r"|0o[0-7](?:_?[0-7])*|0b[01](?:_?[01])*")
_REVISION = re.compile(r"missing|[0-9a-f]{64}")
_INVALID = object()


# --- Reading and editing the TOML text -------------------------------------

def _parse(setting, token):
    if KEYS[setting] == "bool":
        return {"true": True, "false": False}.get(token, _INVALID)
    if not _INTEGER.fullmatch(token):
        return _INVALID
    value = int(token.replace("_", ""), 0)
    return value if 0 <= value <= LIMITS[setting] else _INVALID


def _render(kind, value):
    if kind == "bool":
        return "true" if value else "false"
    return str(value)


class _Layout:
    """Where the settings are, or could be added, in one config text."""

    def __init__(self, text):
        self.lines = base._lines(text)
        self.newline = "\r\n" if self.lines and self.lines[0].endswith("\r\n") else "\n"
        # Line of the [accessibility] header.
        self.header = None
        # (first, last) of every statement in that table.
        self.statements = []
        # setting -> (line, value start, value end)
        self.found = {}
        table = ""
        for first, last in base._statements(self.lines):
            body = base._body(self.lines[first])
            stripped = body.lstrip(" \t")
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.startswith("["):
                table = self._header(body, first, last)
                continue
            if table is None:
                continue
            equals = base._equals(body)
            path = base._key_path(body[:equals]) if equals >= 0 else None
            if path is None:
                raise SettingsError("unsupported-layout")
            if table == "":
                # `accessibility = {...}` or `accessibility.sticky_keys = true`
                # define the table another way.
                if path[0] == TABLE:
                    raise SettingsError("unsupported-layout")
                continue
            self.statements.append((first, last))
            self._key(path, body, equals, first, last)

    def _header(self, body, first, last):
        match = _HEADER.match(body) if first == last else None
        path = base._key_path(match.group(2)) if match else None
        if path is None or (match.group(1), match.group(3)) not in (("[", "]"), ("[[", "]]")):
            raise SettingsError("unsupported-layout")
        if path[0] != TABLE:
            return None
        # A second [accessibility], an [[accessibility]] array or a table
        # below it is not something to edit.
        if len(path) != 1 or match.group(1) == "[[" or self.header is not None:
            raise SettingsError("unsupported-layout")
        self.header = first
        return TABLE

    def _key(self, path, body, equals, first, last):
        setting = path[0]
        if setting not in KEYS:
            return
        value = base._scalar(body, equals) if first == last and len(path) == 1 else None
        if value is None or setting in self.found:
            raise SettingsError("unsupported-layout")
        self.found[setting] = (first, value[0], value[1])

    def read(self):
        values = dict(DEFAULTS)
        sources = {setting: "default" for setting in KEYS}
        for setting, (line, start, end) in self.found.items():
            value = _parse(setting, base._body(self.lines[line])[start:end])
            if value is _INVALID:
                sources[setting] = "invalid"
            else:
                values[setting], sources[setting] = value, "config"
        return values, sources

    def written(self, changes, explicit):
        """The settings of ``changes`` that end up as keys in the file.

        A key that is absent already means the compositor's default, so it is
        added only for another value, or when ``explicit``.
        """
        return {setting: value for setting, value in changes.items()
                if setting in self.found or explicit or value != DEFAULTS[setting]}

    def edited(self, changes, explicit=False):
        lines = list(self.lines)
        added = []
        for setting, kind in KEYS.items():
            if setting not in self.written(changes, explicit):
                continue
            text = _render(kind, changes[setting])
            if setting in self.found:
                line, start, end = self.found[setting]
                body = base._body(lines[line])
                lines[line] = body[:start] + text + body[end:] + lines[line][len(body):]
            else:
                added.append(setting + " = " + text)
        if not added:
            return "".join(lines)
        if self.header is None:
            # No such table yet: a new one at the end of the file.
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += self.newline
            if lines and base._body(lines[-1]).strip(" \t"):
                lines.append(self.newline)
            lines.append("[" + TABLE + "]" + self.newline)
            lines.extend(line + self.newline for line in added)
            return "".join(lines)
        at, indent = self._slot()
        if not lines[at - 1].endswith("\n"):
            lines[at - 1] += self.newline
        lines[at:at] = [indent + line + self.newline for line in added]
        return "".join(lines)

    def _slot(self):
        """``(line to insert before, indentation)`` for a new key of the table."""
        if not self.statements:
            return self.header + 1, ""
        first, last = self.statements[-1]
        body = base._body(self.lines[first])
        return last + 1, body[:len(body) - len(body.lstrip(" \t"))]


def read_settings(text):
    """``(values, sources)`` of every setting in ``text``."""
    return _Layout(text).read()


def edit_text(text, changes, explicit=False):
    """``text`` with only the given settings changed; refuses what it cannot verify."""
    if not changes:
        return text
    layout = _Layout(text)
    written = layout.written(changes, explicit)
    edited = layout.edited(changes, explicit)
    before = layout.read()
    values, sources = read_settings(edited)
    for setting in KEYS:
        if setting in changes:
            source = "config" if setting in written else "default"
            if type(values[setting]) is not type(changes[setting]) or values[setting] != changes[setting] \
                    or sources[setting] != source:
                raise SettingsError("unsupported-layout")
        elif (values[setting], sources[setting]) != (before[0][setting], before[1][setting]):
            raise SettingsError("unsupported-layout")
    if tomllib is not None and not _same_document(text, edited, written):
        raise SettingsError("unsupported-layout")
    return edited


def _same_document(text, edited, written):
    """True when a TOML parser sees exactly the requested difference."""
    try:
        expected, actual = tomllib.loads(text), tomllib.loads(edited)
    except (tomllib.TOMLDecodeError, RecursionError):
        return False
    if written:
        target = expected.setdefault(TABLE, {})
        if not isinstance(target, dict):
            return False
        target.update(written)
    return _identical(actual, expected)


def _identical(left, right):
    """Equal, and of the same types: to Python ``True == 1``."""
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(_identical(left[key], right[key]) for key in left)
    if isinstance(left, list):
        return len(left) == len(right) and all(_identical(a, b) for a, b in zip(left, right))
    # NaN is the one value that is not equal to itself.
    return left == right or (left != left and right != right)


def validated(request):
    """The request as settings in canonical form, or SettingsError."""
    if not isinstance(request, dict) or not request:
        raise SettingsError("invalid-request")
    changes = {}
    for setting, value in request.items():
        if setting not in KEYS:
            raise SettingsError("unknown-setting")
        if KEYS[setting] == "bool":
            if type(value) is not bool:
                raise SettingsError("invalid-value")
        elif type(value) is not int or not 0 <= value <= LIMITS[setting]:
            raise SettingsError("invalid-value")
        changes[setting] = value
    return changes


# --- The file ----------------------------------------------------------------

def _stamp(info):
    return None if info is None else (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def _stat_at(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _snapshot(data):
    values, sources = read_settings(base._decode(data))
    return {"values": values, "sources": sources, "revision": base._revision(data)}


class _File:
    """compositor.toml in its locked directory: staged writes that can be put back."""

    def __init__(self, path, compositor):
        self.path, self.compositor = Path(path), compositor
        self.directory = base._open_directory(self.path, create=True)
        if self.directory is None:
            raise SettingsError("unsupported-file")
        self.mode = 0o600
        self.published = None

    def close(self):
        if self.directory is not None:
            os.close(self.directory)
            self.directory = None

    def lock(self):
        try:
            # Held until close(): one writer at a time.
            fcntl.flock(self.directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise SettingsError("busy") from error

    def read(self):
        data, info = base._read_at(self.directory, self.path.name)
        self.mode = stat.S_IMODE(info.st_mode) if info else 0o600
        self.published = _stamp(info)
        return data

    def publish(self, data, check):
        """Stage beside the file, verify, then rename over it."""
        name = self.path.name
        temporary = "." + name + "." + uuid.uuid4().hex + ".tmp"
        try:
            fd = os.open(temporary, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                         0o600, dir_fd=self.directory)
        except OSError as error:
            raise SettingsError("write-failed") from error
        try:
            try:
                view = memoryview(data)
                while view:
                    view = view[os.write(fd, view):]
                os.fchmod(fd, self.mode)
                os.fsync(fd)
            except OSError as error:
                raise SettingsError("write-failed") from error
            if check and not self.compositor.check(fd):
                raise SettingsError("config-rejected")
            # Someone else's edit since the read is never overwritten.
            if _stamp(_stat_at(self.directory, name)) != self.published:
                raise SettingsError("conflict")
            try:
                os.replace(temporary, name, src_dir_fd=self.directory, dst_dir_fd=self.directory)
                temporary = None
                os.fsync(self.directory)
            except OSError as error:
                raise SettingsError("write-failed") from error
            self.published = _stamp(os.fstat(fd))
        finally:
            os.close(fd)
            if temporary is not None:
                try:
                    os.unlink(temporary, dir_fd=self.directory)
                except OSError:
                    pass

    def remove(self):
        if _stamp(_stat_at(self.directory, self.path.name)) != self.published:
            raise SettingsError("conflict")
        os.unlink(self.path.name, dir_fd=self.directory)
        os.fsync(self.directory)


def apply(path, compositor, changes, expected=None):
    """Write ``changes`` and reload; returns ``(snapshot, reload)``."""
    work = _File(path, compositor)
    try:
        work.lock()
        data = work.read()
        if expected is not None and expected != base._revision(data):
            raise SettingsError("conflict")
        text = base._decode(data)
        written = edit_text(text, changes).encode("utf-8")
        if written == (data or b""):
            # The file already says so, or it is absent and the compositor's
            # defaults are what was asked for: nothing to write or reload.
            return _snapshot(data), "unchanged"
        work.publish(written, check=True)
        try:
            reload = compositor.reload()
        except SettingsError as error:
            _restore(work, data, changes, exact=error.code == "reload-failed")
            raise
        return _snapshot(written), reload
    finally:
        work.close()


def _restore(work, data, changes, exact):
    """Put the earlier file back after a reload that did not confirm."""
    try:
        if exact:
            # The compositor never took the request: exactly what was there.
            if data is None:
                work.remove()
            else:
                work.publish(data, check=False)
            return
        # The compositor may still apply the new file, and a missing file is
        # not reloaded at all: then the earlier values go back as explicit keys.
        undo = data
        if data is None:
            undo = edit_text("", {setting: DEFAULTS[setting] for setting in changes}, explicit=True).encode("utf-8")
        work.publish(undo, check=False)
        try:
            work.compositor.reload()
        except SettingsError:
            pass
    except (SettingsError, OSError) as error:
        raise SettingsError("restore-failed") from error


def current(environ=None, compositor=None):
    """The ``get`` reply: what the file says and whether it can be changed here."""
    environ = os.environ if environ is None else environ
    path = base.config_path(environ)
    reply = {"ok": True, "values": dict(DEFAULTS), "path": str(path), "writable": False, "reason": "",
             "sources": {setting: "unknown" for setting in KEYS}, "revision": "", "accepted": None}
    directory = None
    try:
        directory = base._open_directory(path, create=False)
        data = base._read_at(directory, path.name)[0] if directory is not None else None
        reply.update(_snapshot(data))
        # Safe mode runs on built-in defaults and never reads this file.
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            reply["reason"] = "safe-mode"
            return reply
        edit_text(base._decode(data), dict(DEFAULTS), explicit=True)
        reply["writable"] = True
        if data is None:
            reply["accepted"] = True
        elif compositor is not None:
            fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=directory)
            try:
                reply["accepted"] = compositor.check(fd)
            finally:
                os.close(fd)
    except SettingsError as error:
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
    """``(verb, changes, expected)`` or SettingsError("invalid-request")."""
    args = list(argv)
    expected = None
    if "--expected" in args:
        at = args.index("--expected")
        if at + 1 >= len(args) or not _REVISION.fullmatch(args[at + 1]):
            raise SettingsError("invalid-request")
        expected = args[at + 1]
        del args[at:at + 2]
    if args == ["get"] and expected is None:
        return "get", None, None
    if args == ["reset"]:
        return "reset", dict(DEFAULTS), expected
    if len(args) == 2 and args[0] == "set" and len(args[1]) <= MAX_REQUEST_CHARS:
        try:
            request = json.loads(args[1], parse_constant=_reject_constant, object_pairs_hook=_unique)
        except (ValueError, RecursionError) as error:
            raise SettingsError("invalid-request") from error
        return "set", validated(request), expected
    raise SettingsError("invalid-request")


def change(changes, expected, environ=None, compositor=None, out=None):
    """Run ``set`` or ``reset``; prints its reply and returns the exit status."""
    environ = os.environ if environ is None else environ
    try:
        if environ.get("MARSHMALLOW_SESSION_SAFE_MODE") == "1":
            raise SettingsError("safe-mode")
        snapshot, reload = apply(base.config_path(environ), compositor or base.Compositor.find(), changes, expected)
        _emit(dict(snapshot, ok=True, event="applied", reload=reload), out)
        return 0
    except SettingsError as error:
        _emit({"ok": False, "event": "failed", "error": error.code}, out)
        return 1
    except OSError:
        _emit({"ok": False, "event": "failed", "error": "write-failed"}, out)
        return 1


def main(argv=None):
    try:
        verb, changes, expected = parse_arguments(sys.argv[1:] if argv is None else argv)
    except SettingsError as error:
        _emit({"ok": False, "event": "failed", "error": error.code})
        return 2
    if verb == "get":
        try:
            try:
                compositor = base.Compositor.find()
            except SettingsError:
                compositor = None
            _emit(current(compositor=compositor))
            return 0
        except SettingsError as error:
            _emit({"ok": False, "error": error.code})
            return 1
    return change(changes, expected)


if __name__ == "__main__":
    sys.exit(main())
