"""Share local files with a matching app or an approved Bluetooth device.

Read-only by default. ``targets`` lists installed desktop apps whose MimeType
covers every chosen file, and paired, trusted Bluetooth devices that offer
OBEX Object Push. ``send`` without ``--confirm`` prints the plan (what goes
where) and changes nothing. With ``--confirm`` each file is checked again
(inode, size, mtime) immediately before it is handed over, and the send stops
when anything changed. Apps start through GLib's ``gio launch``, the same tool
the shell uses. Device transfers use bluez-obexd's session-bus API; obexd ends
a session (and its transfers) when the connection that created it closes, and
only that connection may cancel a transfer. One-shot ``gdbus call`` or
``busctl call`` processes therefore cannot send: the sender keeps one GDBus
connection (PyGObject's Gio, as the shell bridge uses) until its transfers
finish, ``cancel`` asks that sender to stop, and ``status`` reads the public
transfer properties with ``busctl``. No command runs through a shell.
"""
import argparse
import concurrent.futures
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import time
import unicodedata

MAX_FILES = 100
MAX_ENTRY = 1 << 20
MAX_LIST = 1 << 20
MAX_DEPTH = 8
MAX_APPS = 100
MAX_DEVICES = 32
MAX_NAME = 80
TOOL_TIMEOUT = 4
OCTET = "application/octet-stream"
OPP_UUID = "00001105-0000-1000-8000-00805f9b34fb"
OBEX = "org.bluez.obex"
OBEX_CLIENT = "org.bluez.obex.Client1"
OBEX_PUSH = "org.bluez.obex.ObjectPush1"
OBEX_TRANSFER = "org.bluez.obex.Transfer1"
SESSION_PATH = re.compile(r"/org/bluez/obex/client/session[0-9]{1,9}")
TRANSFER_PATH = re.compile(r"/org/bluez/obex/client/session[0-9]{1,9}/transfer[0-9]{1,9}")
MAC = re.compile(r"[0-9A-Fa-f]{2}(?::[0-9A-Fa-f]{2}){5}")
DESKTOP_ID = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.+-]{0,247}\.desktop")
PLAN_ID = re.compile(r"[0-9a-f]{32}")
# Control and bidi code points would let a name pretend to be another one in
# the confirmation text; the same set the file browser refuses to open.
UNSAFE_PATH = re.compile(r"[\x00-\x1f\x7f-\x9f؜‎‏‪-‮⁦-⁩]")
ENCODINGS = {"gzip": "application/gzip", "bzip2": "application/x-bzip2", "xz": "application/x-xz",
             "compress": "application/x-compress", "br": "application/x-brotli"}
# A transfer waits for the receiver to accept, then must keep moving.
QUEUE_LIMIT = 120.0
STALL_LIMIT = 60.0
POLL_SECONDS = 0.5


class ShareError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def display(text):
    """Plain, bounded text for a label."""
    text = "".join(" " if unicodedata.category(c)[0] == "C" else c for c in str(text))
    return " ".join(text.split())[:MAX_NAME]


# ---- files ------------------------------------------------------------------------

def identity(info):
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)


def resolve_file(raw):
    """The real path of one readable regular file, with its identity."""
    if not isinstance(raw, str) or not raw or UNSAFE_PATH.search(raw):
        raise ShareError("invalid-path", "파일 경로를 확인하세요.")
    try:
        path = Path(os.path.abspath(raw)).resolve(strict=True)
        info = os.stat(path, follow_symlinks=False)
    except (OSError, RuntimeError, ValueError) as error:
        raise ShareError("missing-file", "파일을 찾을 수 없습니다.") from error
    text = str(path)
    try:
        # Paths travel as UTF-8 JSON and D-Bus strings.
        text.encode("utf-8")
    except UnicodeEncodeError as error:
        raise ShareError("invalid-path", "파일 이름의 문자 인코딩을 확인하세요.") from error
    if UNSAFE_PATH.search(text):
        raise ShareError("invalid-path", "파일 경로를 확인하세요.")
    if stat.S_ISDIR(info.st_mode):
        raise ShareError("directory", "폴더는 보낼 수 없습니다. 파일을 선택하세요.")
    if not stat.S_ISREG(info.st_mode):
        raise ShareError("not-regular", "일반 파일만 보낼 수 있습니다.")
    if not os.access(text, os.R_OK):
        raise ShareError("unreadable", "읽을 수 없는 파일입니다.")
    return {"path": text, "name": display(path.name) or "?", "size": info.st_size,
            "mime": guess_mime(path.name), "identity": identity(info)}


def resolve_files(raws):
    if not raws or len(raws) > MAX_FILES:
        raise ShareError("file-count", f"파일을 1~{MAX_FILES}개 선택하세요.")
    refs, seen = [], set()
    for raw in raws:
        ref = resolve_file(raw)
        if ref["identity"][:2] in seen:
            raise ShareError("duplicate-file", "같은 파일을 두 번 선택했습니다.")
        seen.add(ref["identity"][:2])
        refs.append(ref)
    return refs


def unchanged(ref):
    """The path still names the same regular file with the same contents stamp."""
    try:
        info = os.stat(ref["path"], follow_symlinks=False)
    except OSError:
        return False
    return stat.S_ISREG(info.st_mode) and identity(info) == ref["identity"]


def check_unchanged(refs):
    for ref in refs:
        if not unchanged(ref):
            raise ShareError("file-changed", f"‘{ref['name']}’ 파일이 바뀌었습니다. 다시 선택하세요.")


def public_file(ref):
    return {"path": ref["path"], "name": ref["name"], "size": ref["size"], "mime": ref["mime"]}


# ---- MIME types -------------------------------------------------------------------

def guess_mime(name):
    kind, encoding = mimetypes.guess_type(name, strict=False)
    if encoding:
        return ENCODINGS.get(encoding, OCTET)
    return kind.lower() if kind and "/" in kind else OCTET


def parse_subclasses(text):
    """shared-mime-info ``subclasses``: one ``child parent`` pair a line."""
    parents = {}
    for line in text.splitlines():
        fields = line.split()
        if len(fields) == 2 and not line.startswith("#") and all("/" in field for field in fields):
            parents.setdefault(fields[0].lower(), []).append(fields[1].lower())
    return parents


def mime_family(mime, parents):
    """The type and every type it may be handled as, most specific first."""
    order, queue = [], [(mime.lower(), 0)]
    while queue:
        current, depth = queue.pop(0)
        if current in order:
            continue
        order.append(current)
        if depth < MAX_DEPTH:
            queue.extend((parent, depth + 1) for parent in parents.get(current, ()))
    for kind in list(order):
        if kind.startswith("text/") and "text/plain" not in order:
            order.append("text/plain")
    # A media family (image/*) lets a viewer take a PNG and a JPEG together.
    for kind in list(order):
        family = kind.split("/", 1)[0] + "/*"
        if family not in order and not kind.startswith(("application/", "inode/")):
            order.append(family)
    if not mime.startswith("inode/") and OCTET not in order:
        order.append(OCTET)
    return order


def common_types(families):
    """Types every file can be handled as, in the first file's order."""
    shared = set(families[0]).intersection(*families[1:])
    return [kind for kind in families[0] if kind in shared]


def _wildcard_match(pattern, kind):
    return pattern == kind or (pattern.endswith("/*") and kind.startswith(pattern[:-1]) and kind != OCTET)


# ---- desktop entries --------------------------------------------------------------

def _unescape(value):
    out, chars = [], iter(value)
    for char in chars:
        if char != "\\":
            out.append(char)
            continue
        nxt = next(chars, "")
        out.append({"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}.get(nxt, "\\" + nxt))
    return "".join(out)


def split_list(value):
    """A ``;`` list of unescaped items; ``\\;`` stays inside an item."""
    items, current, chars = [], [], iter(value)
    for char in chars:
        if char == "\\":
            nxt = next(chars, "")
            current.append(";" if nxt == ";" else "\\" + nxt)
        elif char == ";":
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    return [_unescape(item) for item in items if item]


def parse_desktop_entry(text):
    """Keys of the ``[Desktop Entry]`` group, or None for a malformed file."""
    keys, started, inside = {}, False, False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                return None
            inside = line == "[Desktop Entry]"
            if not started and not inside:
                return None
            started = True
            continue
        if not started:
            return None
        if inside:
            key, sep, value = line.partition("=")
            if not sep or not key.strip():
                return None
            keys.setdefault(key.strip(), value.strip())
    return keys if started else None


def exec_program(command):
    """First word of an Exec line, honouring double quotes."""
    command = command.strip()
    if command.startswith('"'):
        end, index = None, 1
        while index < len(command):
            if command[index] == "\\":
                index += 2
                continue
            if command[index] == '"':
                end = index
                break
            index += 1
        if end is None:
            return None
        return re.sub(r'\\(["`$\\])', r"\1", command[1:end]) or None
    word = command.split(None, 1)[0] if command else ""
    return word or None


def field_codes(command):
    """``multiple``, ``single`` or None from the Exec field codes."""
    command = command.replace("%%", "")
    if "%F" in command or "%U" in command:
        return "multiple"
    if "%f" in command or "%u" in command:
        return "single"
    return None


def locale_names(language):
    """Name[...] keys to try, most specific first, per the desktop entry spec."""
    names = []
    for locale in (part for part in language.split(":") if part and part not in ("C", "POSIX")):
        rest, _, modifier = locale.partition("@")
        rest = rest.partition(".")[0]
        lang, _, country = rest.partition("_")
        for candidate in (f"{lang}_{country}@{modifier}" if country and modifier else "",
                          f"{lang}_{country}" if country else "",
                          f"{lang}@{modifier}" if modifier else "", lang):
            if candidate and candidate not in names:
                names.append(candidate)
    return names


def _shown_here(keys, desktops):
    def named(key):
        if key not in keys:
            return None
        listed = split_list(keys[key])
        return next((index for index, name in enumerate(desktops) if name in listed), -1)
    only, never = named("OnlyShowIn"), named("NotShowIn")
    if only is not None:
        return only >= 0 and (never is None or never < 0 or only <= never)
    return never is None or never < 0


def _true(keys, key):
    return keys.get(key, "").strip() in ("true", "1")


def desktop_app(keys, desktop_id, *, languages=(), desktops=(), installed=None):
    """``hidden`` for an entry that hides its ID, None when unusable, else the app."""
    if keys is None:
        return None
    if keys.get("Type") != "Application":
        return None
    if _true(keys, "Hidden") or _true(keys, "NoDisplay") or not _shown_here(keys, list(desktops)):
        return "hidden"
    command = _unescape(keys.get("Exec", ""))
    program = exec_program(command) if command else None
    mode = field_codes(command)
    try_exec = _unescape(keys.get("TryExec", ""))
    check = installed or _installed
    if not program or not mode or (try_exec and not check(try_exec)) or not check(program):
        return None
    name = next((keys[f"Name[{locale}]"] for locale in languages if f"Name[{locale}]" in keys),
                keys.get("Name", ""))
    return {"id": desktop_id, "name": display(_unescape(name)) or desktop_id,
            "multiple": mode == "multiple", "types": [kind.lower() for kind in split_list(keys.get("MimeType", ""))]}


def _installed(program):
    if "/" in program:
        return os.path.isabs(program) and os.path.isfile(program) and os.access(program, os.X_OK)
    return shutil.which(program) is not None


def desktop_files(data_dirs):
    """{desktop ID: [paths, most important first]} below each applications folder."""
    found = {}

    def scan(folder, prefix, depth):
        try:
            entries = sorted(os.scandir(folder), key=lambda entry: entry.name)
        except OSError:
            return
        for entry in entries:
            name = entry.name
            try:
                if name.endswith(".desktop") and entry.is_file():
                    found.setdefault(prefix + name, []).append(entry.path)
                elif depth < MAX_DEPTH and entry.is_dir(follow_symlinks=False):
                    scan(entry.path, f"{prefix}{name}-", depth + 1)
            except OSError:
                continue

    for directory in data_dirs:
        if os.path.isabs(directory):
            scan(os.path.join(directory, "applications"), "", 0)
    return found


def _read_bounded(path, limit):
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        with os.fdopen(fd, "rb", closefd=False) as source:
            raw = source.read(limit + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    if len(raw) > limit:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return None


def installed_apps(data_dirs, *, languages=(), desktops=(), installed=None):
    """{ID: app}; the first readable entry decides, so a user's Hidden copy wins."""
    apps = {}
    for desktop_id, paths in desktop_files(data_dirs).items():
        if not DESKTOP_ID.fullmatch(desktop_id):
            continue
        for path in paths:
            text = _read_bounded(path, MAX_ENTRY)
            keys = parse_desktop_entry(text) if text is not None else None
            if keys is None:
                continue
            app = desktop_app(keys, desktop_id, languages=languages, desktops=desktops, installed=installed)
            if isinstance(app, dict):
                app["path"] = path
                apps[desktop_id] = app
            break
    return apps


# ---- mimeapps.list ----------------------------------------------------------------

def parse_mimeapps(text):
    groups = {"Default Applications": {}, "Added Associations": {}, "Removed Associations": {}}
    current = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("[") and line.endswith("]"):
            current = groups.get(line[1:-1])
            continue
        key, sep, value = line.partition("=")
        if current is not None and sep and "/" in key:
            current.setdefault(key.strip().lower(), split_list(value.strip()))
    return {"default": groups["Default Applications"], "added": groups["Added Associations"],
            "removed": groups["Removed Associations"]}


def merge_mimeapps(lists):
    """Most important list first: its removals hide later additions and defaults."""
    merged = {"default": {}, "added": {}, "removed": {}}
    for data in lists:
        for kind, ids in data["default"].items():
            merged["default"].setdefault(kind, [])
            merged["default"][kind] += [i for i in ids if i not in merged["removed"].get(kind, ())]
        for kind, ids in data["added"].items():
            merged["added"].setdefault(kind, [])
            merged["added"][kind] += [i for i in ids if i not in merged["removed"].get(kind, ())]
        for kind, ids in data["removed"].items():
            merged["removed"].setdefault(kind, [])
            merged["removed"][kind] += [i for i in ids if i not in merged["added"].get(kind, ())]
    return merged


def mimeapps_paths(env):
    home = env.get("HOME", "")
    config = env.get("XDG_CONFIG_HOME") or (os.path.join(home, ".config") if home else "")
    config_dirs = (env.get("XDG_CONFIG_DIRS") or "/etc/xdg").split(":")
    desktops = [name.lower() for name in env.get("XDG_CURRENT_DESKTOP", "").split(":") if name]
    paths = []
    for folder in [config, *config_dirs]:
        if os.path.isabs(folder):
            paths += [os.path.join(folder, f"{name}-mimeapps.list") for name in desktops]
            paths.append(os.path.join(folder, "mimeapps.list"))
    for folder in data_dirs(env):
        paths.append(os.path.join(folder, "applications", "mimeapps.list"))
    return paths


def data_dirs(env):
    home = env.get("HOME", "")
    own = env.get("XDG_DATA_HOME") or (os.path.join(home, ".local/share") if home else "")
    shared = (env.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":")
    return [folder for folder in [own, *shared] if os.path.isabs(folder)]


def _file_match(desktop_id, app, family, associations):
    """(rank, kind) of the most specific type in one file's family this app
    takes, or None. A removal for the file's own type drops the app for it;
    a default or an added association offers an installed app for that type
    even when its MimeType omits it."""
    removed = associations["removed"]
    if desktop_id in removed.get(family[0], ()):
        return None
    for rank, kind in enumerate(family):
        if desktop_id in removed.get(kind, ()):
            continue
        listed = (*associations["default"].get(kind, ()), *associations["added"].get(kind, ()))
        if desktop_id in listed or any(_wildcard_match(pattern, kind) for pattern in app["types"]):
            return rank, kind
    return None


def _default_for(family, associations, offered):
    removed = associations["removed"]
    for kind in family:
        for desktop_id in associations["default"].get(kind, ()):
            if desktop_id in offered and desktop_id not in removed.get(kind, ()):
                return desktop_id
    return None


def app_targets(apps, families, associations, count):
    """Apps that take every file: the shared default first, then the most specific.

    ``families`` holds one type family (see ``mime_family``) per file. An app
    qualifies when it matches some type of every file, so a viewer listing
    image/png and image/jpeg is offered for a PNG and a JPEG together.
    """
    rows = {}
    for desktop_id, app in apps.items():
        matches = [_file_match(desktop_id, app, family, associations) for family in families]
        if families and all(matches):
            rows[desktop_id] = matches
    defaults = {_default_for(family, associations, rows) for family in families}
    default = next(iter(defaults)) if len(defaults) == 1 else None
    result = []
    for desktop_id, matches in rows.items():
        app = apps[desktop_id]
        if any(kind == OCTET for _, kind in matches):
            match, order = "fallback", 2
        elif all(rank == 0 for rank, _ in matches):
            match, order = "exact", 0
        else:
            match, order = "related", 1
        result.append({"id": desktop_id, "name": app["name"], "multiple": app["multiple"],
                       "default": desktop_id == default, "match": match,
                       "ready": count == 1 or app["multiple"],
                       "_order": (order, sum(rank for rank, _ in matches))})
    result.sort(key=lambda row: (not row["default"], row["_order"], row["name"].casefold(), row["id"]))
    for row in result:
        del row["_order"]
    return result[:MAX_APPS]


def _languages(env):
    value = next((env.get(name) for name in ("LANGUAGE", "LC_ALL", "LC_MESSAGES", "LANG") if env.get(name)), "")
    return locale_names(value)


def find_apps(refs, env=None):
    """Matching apps for these files, with every installed app record by ID."""
    env = os.environ if env is None else env
    folders = data_dirs(env)
    parents = {}
    for folder in reversed(folders):
        text = _read_bounded(os.path.join(folder, "mime", "subclasses"), MAX_LIST)
        if text:
            for child, items in parse_subclasses(text).items():
                parents[child] = items
    families = [mime_family(ref["mime"], parents) for ref in refs]
    lists = [parse_mimeapps(text) for text in (_read_bounded(p, MAX_LIST) for p in mimeapps_paths(env)) if text]
    desktops = [name for name in env.get("XDG_CURRENT_DESKTOP", "").split(":") if name]
    apps = installed_apps(folders, languages=_languages(env), desktops=desktops)
    return common_types(families), app_targets(apps, families, merge_mimeapps(lists), len(refs)), apps


# ---- Bluetooth ----------------------------------------------------------------------

def _tool(args, timeout=TOOL_TIMEOUT):
    """(returncode, stdout) in the C locale; None when the tool cannot run."""
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                timeout=timeout, env={**os.environ, "LC_ALL": "C"})
    except (OSError, subprocess.SubprocessError):
        return None
    return result.returncode, result.stdout.decode("utf-8", errors="replace")


ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|\x01|\x02")


def plain(text):
    """bluetoothctl output without colour codes or prompt markers."""
    return ANSI.sub("", text)


def parse_bt_show(text):
    """``ready``, ``off`` or None (no controller) from ``bluetoothctl show``."""
    text = plain(text)
    powered = re.search(r"^\s*Powered:\s*(yes|no)\s*$", text, re.MULTILINE)
    if not powered or not re.search(r"^Controller [0-9A-Fa-f:]{17}\b", text, re.MULTILINE):
        return None
    return "ready" if powered.group(1) == "yes" else "off"


def parse_bt_devices(text):
    """Addresses from ``bluetoothctl devices`` lines, in order, once each."""
    found = []
    for line in plain(text).splitlines():
        fields = line.split(None, 2)
        if len(fields) >= 2 and fields[0] == "Device" and MAC.fullmatch(fields[1]):
            address = fields[1].upper()
            if address not in found:
                found.append(address)
    return found


def parse_bt_info(text, address):
    """The facts sharing needs from ``bluetoothctl info``; None if not this device."""
    lines = plain(text).splitlines()
    head = next((line for line in lines if line.startswith("Device ")), "")
    fields = head.split()
    if len(fields) < 2 or fields[1].upper() != address.upper():
        return None
    facts, uuids = {}, set()
    for line in lines:
        if not line[:1].isspace():
            continue
        key, sep, value = line.strip().partition(":")
        if not sep:
            continue
        value = value.strip()
        if key == "UUID":
            match = re.search(r"\(([0-9A-Fa-f-]{36})\)\s*$", value)
            if match:
                uuids.add(match.group(1).lower())
        else:
            facts.setdefault(key, value)
    name = display(facts.get("Alias") or facts.get("Name") or "")
    if name.replace("-", ":").upper() == address.upper():
        name = ""
    return {"address": address.upper(), "name": name or address.upper(), "icon": facts.get("Icon", ""),
            "paired": facts.get("Paired") == "yes", "trusted": facts.get("Trusted") == "yes",
            "blocked": facts.get("Blocked") == "yes", "push": OPP_UUID in uuids}


UNKNOWN_REASONS = {"tool-missing": "bluetoothctl이 없습니다.", "powered-off": "블루투스가 꺼져 있습니다.",
                   "no-controller": "블루투스 어댑터를 찾지 못했습니다.", None: "블루투스 서비스가 응답하지 않습니다."}


def approved(device):
    return bool(device) and device["paired"] and device["trusted"] and not device["blocked"] and device["push"]


def bluetooth_targets(run=_tool, which=shutil.which):
    """{state, reason, devices}: ``unknown`` when the tool or service cannot answer."""
    if not which("bluetoothctl"):
        return {"state": "unknown", "reason": "tool-missing", "devices": []}
    shown = run(["bluetoothctl", "show"])
    if shown is None:
        return {"state": "unknown", "reason": "service-unavailable", "devices": []}
    state = parse_bt_show(shown[1]) if shown[0] == 0 else None
    if state is None:
        return {"state": "unknown", "reason": "no-controller", "devices": []}
    if state == "off":
        return {"state": "off", "reason": "powered-off", "devices": []}
    # ``devices Paired`` needs BlueZ 5.65; older releases spell it ``paired-devices``.
    # Every row is checked again with ``info``, so either list is only a hint.
    listed = run(["bluetoothctl", "devices", "Paired"])
    if listed is None or listed[0] != 0:
        listed = run(["bluetoothctl", "paired-devices"])
    if listed is None or listed[0] != 0:
        return {"state": "unknown", "reason": "service-unavailable", "devices": []}
    addresses = parse_bt_devices(listed[1])[:MAX_DEVICES]

    def info(address):
        reply = run(["bluetoothctl", "info", address])
        return parse_bt_info(reply[1], address) if reply and reply[0] == 0 else None

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(info, addresses))
    devices = [{"address": row["address"], "name": row["name"], "icon": row["icon"]} for row in rows if approved(row)]
    devices.sort(key=lambda row: (row["name"].casefold(), row["address"]))
    return {"state": "ready", "reason": None, "devices": devices}


# ---- plans ------------------------------------------------------------------------

def plan_id(target, refs):
    """A digest of the target and each file's identity, to confirm exactly this plan."""
    body = json.dumps({"target": target, "files": [[ref["path"], *ref["identity"]] for ref in refs]},
                      sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(body.encode("utf-8", errors="surrogateescape")).hexdigest()[:32]


def plan(target, refs):
    return {"confirmed": False, "planId": plan_id(target, refs), "target": target,
            "files": [public_file(ref) for ref in refs]}


def _check_expected(expected, target, refs):
    if expected is not None and expected != plan_id(target, refs):
        raise ShareError("plan-changed", "보낼 파일이나 대상이 바뀌었습니다. 계획을 다시 확인하세요.")


def app_send(desktop_id, refs, *, confirm, expected=None, env=None, run=None):
    if not DESKTOP_ID.fullmatch(desktop_id or ""):
        raise ShareError("invalid-app", "앱을 다시 선택하세요.")
    _, rows, apps = find_apps(refs, env)
    row = next((row for row in rows if row["id"] == desktop_id), None)
    if row is None:
        raise ShareError("app-not-offered", "이 파일 형식에 맞는 앱이 아닙니다.")
    if not row["ready"]:
        raise ShareError("single-file-app", "이 앱은 한 번에 파일 하나만 받습니다.")
    target = {"kind": "app", "id": row["id"], "name": row["name"], "multiple": row["multiple"]}
    if not confirm:
        return plan(target, refs)
    _check_expected(expected, target, refs)
    gio = shutil.which("gio")
    if not gio:
        raise ShareError("unavailable", "앱 실행에는 GIO 도구(gio)가 필요합니다.")
    # The last check before the files leave this process.
    check_unchanged(refs)
    # Absolute real paths never look like an option to gio.
    command = [gio, "launch", apps[desktop_id]["path"], *(ref["path"] for ref in refs)]
    try:
        result = (run or subprocess.run)(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL, timeout=15)
    except (OSError, subprocess.SubprocessError) as error:
        raise ShareError("launch-failed", "앱을 실행하지 못했습니다.") from error
    if result.returncode != 0:
        raise ShareError("launch-failed", "앱을 실행하지 못했습니다.")
    return {"confirmed": True, "target": target, "files": [public_file(ref) for ref in refs], "launched": True}


# ---- OBEX transfers ---------------------------------------------------------------

def transfer_step(state, props, now):
    """Advance a transfer watch: ``wait`` or a final ``complete``/``error``/``stalled``."""
    status = props.get("Status", state.get("status"))
    moved = props.get("Transferred", state.get("transferred"))
    if status != state.get("status") or moved != state.get("transferred"):
        state.update(status=status, transferred=moved, changed=now)
    state.setdefault("changed", now)
    if status in ("complete", "error"):
        return status
    limit = QUEUE_LIMIT if status in (None, "queued") else STALL_LIMIT
    return "stalled" if now - state["changed"] >= limit else "wait"


def parse_busctl_props(text):
    """``busctl --json=short`` GetAll reply of Transfer1 as plain values."""
    record = json.loads(text)
    if not isinstance(record, dict) or record.get("type") != "a{sv}" or not isinstance(record.get("data"), list):
        raise ValueError("unexpected reply")
    values = record["data"][0] if record["data"] else {}
    if not isinstance(values, dict):
        raise ValueError("unexpected reply")
    result = {}
    for key, value in values.items():
        if isinstance(value, dict) and "data" in value:
            result[key] = value["data"]
    return result


def public_transfer(props):
    status = props.get("Status")
    return {"status": status if status in ("queued", "active", "suspended", "complete", "error") else "unknown",
            "transferred": props.get("Transferred") if isinstance(props.get("Transferred"), int) else None,
            "size": props.get("Size") if isinstance(props.get("Size"), int) else None,
            "name": display(props.get("Name", "")) if isinstance(props.get("Name"), str) else None}


def transfer_status(path, run=_tool, which=shutil.which):
    if not isinstance(path, str) or not TRANSFER_PATH.fullmatch(path):
        raise ShareError("invalid-transfer", "전송을 다시 선택하세요.")
    if not which("busctl"):
        raise ShareError("unavailable", "전송 상태 확인에는 busctl이 필요합니다.")
    reply = run(["busctl", "--user", "--auto-start=no", "--json=short", "--timeout=3s", "call", OBEX, path,
                 "org.freedesktop.DBus.Properties", "GetAll", "s", OBEX_TRANSFER])
    if reply is None or reply[0] != 0:
        raise ShareError("transfer-gone", "전송이 끝났거나 상태를 확인할 수 없습니다.")
    try:
        props = parse_busctl_props(reply[1])
    except (ValueError, IndexError) as error:
        raise ShareError("transfer-gone", "전송 상태를 확인할 수 없습니다.") from error
    return dict(public_transfer(props), transfer=path)


def _runtime_folder(env=None, create=False):
    env = os.environ if env is None else env
    runtime = env.get("XDG_RUNTIME_DIR", "")
    if not os.path.isabs(runtime):
        return None
    folder = os.path.join(runtime, "marshmallow-share")
    if create:
        try:
            os.mkdir(folder, 0o700)
        except FileExistsError:
            pass
        except OSError:
            return None
    try:
        info = os.lstat(folder)
    except OSError:
        return None
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        return None
    return folder


def _record_name(transfer):
    return hashlib.sha256(transfer.encode("ascii")).hexdigest()[:40] + ".json"


def register_sender(transfer, pid, start_ticks, env=None):
    """Name this process as the owner ``cancel`` should ask; best effort."""
    folder = _runtime_folder(env, create=True)
    if folder is None:
        return None
    path = os.path.join(folder, _record_name(transfer))
    temporary = f"{path}.{pid}.tmp"
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as sink:
            json.dump({"transfer": transfer, "pid": pid, "startTicks": start_ticks}, sink)
        os.replace(temporary, path)
    except OSError:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        return None
    return path


def unregister_sender(record):
    if record:
        try:
            os.unlink(record)
        except OSError:
            pass


def read_sender(transfer, env=None):
    folder = _runtime_folder(env)
    if folder is None:
        return None
    path = os.path.join(folder, _record_name(transfer))
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_size > 4096:
            return None
        with os.fdopen(fd, "rb", closefd=False) as source:
            record = json.loads(source.read(4097).decode("utf-8"))
    except (OSError, ValueError):
        return None
    finally:
        os.close(fd)
    if (not isinstance(record, dict) or record.get("transfer") != transfer
            or type(record.get("pid")) is not int or type(record.get("startTicks")) is not int):
        return None
    return record


def cancel_transfer(path, env=None):
    """Ask the process that owns this transfer to cancel it."""
    if not isinstance(path, str) or not TRANSFER_PATH.fullmatch(path):
        raise ShareError("invalid-transfer", "전송을 다시 선택하세요.")
    record = read_sender(path, env)
    if record is None:
        raise ShareError("transfer-not-found", "이 도구로 시작한 진행 중인 전송을 찾지 못했습니다.")
    from .process_stop import read_identity
    try:
        fd = os.pidfd_open(record["pid"], 0)
    except (AttributeError, OSError) as error:
        raise ShareError("transfer-not-found", "전송이 이미 끝났습니다.") from error
    try:
        # Pin the process first, then prove it is still the registered sender.
        current = read_identity(record["pid"])
        if current["uid"] != os.getuid() or current["startTicks"] != record["startTicks"]:
            raise ShareError("transfer-not-found", "전송이 이미 끝났습니다.")
        signal.pidfd_send_signal(fd, signal.SIGTERM)
    except ShareError:
        raise
    except (OSError, ValueError, KeyError) as error:
        raise ShareError("transfer-not-found", "전송이 이미 끝났습니다.") from error
    finally:
        os.close(fd)
    return {"transfer": path, "requested": True}


class GioObex:
    """One session-bus connection that owns the OBEX session for its lifetime."""

    def __init__(self, env=None):
        env = os.environ if env is None else env
        address = env.get("DBUS_SESSION_BUS_ADDRESS")
        if not address:
            raise ShareError("unavailable", "세션 D-Bus에 연결할 수 없습니다.")
        try:
            from gi.repository import Gio, GLib
        except (ImportError, ValueError) as error:
            raise ShareError("unavailable", "블루투스 파일 전송에는 PyGObject(Gio)가 필요합니다.") from error
        self._gio, self._glib = Gio, GLib
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION
        try:
            self._bus = Gio.DBusConnection.new_for_address_sync(address, flags, None, None)
        except GLib.Error as error:
            raise ShareError("unavailable", "세션 D-Bus에 연결할 수 없습니다.") from error
        self.error = GLib.Error
        self._seen, self._subscriptions = {}, []

    def _call(self, path, interface, method, signature, args, reply, timeout_ms):
        GLib = self._glib
        value = self._bus.call_sync(OBEX, path, interface, method,
                                    GLib.Variant(signature, args) if signature else None,
                                    GLib.VariantType.new(reply), self._gio.DBusCallFlags.NONE, timeout_ms, None)
        return value.unpack()

    def create_session(self, address):
        target = {"Target": self._glib.Variant("s", "opp")}
        return self._call("/org/bluez/obex", OBEX_CLIENT, "CreateSession", "(sa{sv})", (address, target), "(o)",
                          60000)[0]

    def send_file(self, session, path):
        return self._call(session, OBEX_PUSH, "SendFile", "(s)", (path,), "(oa{sv})", 30000)

    def watch(self, session):
        """Keep what obexd announces for this session's transfers, from before the
        first one starts; obexd drops a finished transfer object."""
        prefix = session + "/"

        def changed(_bus, _sender, path, _interface, _signal, parameters, *_):
            interface, values, _ = parameters.unpack()
            if path.startswith(prefix) and interface == OBEX_TRANSFER and isinstance(values, dict):
                self._seen.setdefault(path, {}).update(values)

        self._subscriptions.append(self._bus.signal_subscribe(
            OBEX, "org.freedesktop.DBus.Properties", "PropertiesChanged", None, None,
            self._gio.DBusSignalFlags.NONE, changed))

    def last(self, transfer):
        """The transfer's announced properties, after delivering pending signals."""
        context = self._glib.MainContext.default()
        while context.pending():
            context.iteration(False)
        return dict(self._seen.get(transfer, {}))

    def properties(self, transfer):
        return self._call(transfer, "org.freedesktop.DBus.Properties", "GetAll", "(s)", (OBEX_TRANSFER,),
                          "(a{sv})", 3000)[0]

    def cancel(self, transfer):
        self._call(transfer, OBEX_TRANSFER, "Cancel", None, None, "()", 3000)

    def remove_session(self, session):
        self._call("/org/bluez/obex", OBEX_CLIENT, "RemoveSession", "(o)", (session,), "()", 3000)

    def close(self):
        for subscription in self._subscriptions:
            self._bus.signal_unsubscribe(subscription)
        try:
            self._bus.close_sync(None)
        except self._glib.Error:
            pass


def _own_start_ticks():
    from .process_stop import read_identity
    try:
        return read_identity(os.getpid())["startTicks"]
    except (OSError, ValueError, KeyError):
        return None


def run_device_transfers(bus, address, refs, *, emit, stopping, clock=time.monotonic, sleep=time.sleep,
                         register=register_sender, unregister=unregister_sender, start_ticks=None):
    """Send each file in one OBEX session; stop at the first change, error or cancel."""
    results, session = [], None
    try:
        session = bus.create_session(address)
        if not isinstance(session, str) or not SESSION_PATH.fullmatch(session):
            raise ShareError("send-failed", "기기와 전송 세션을 만들지 못했습니다.")
        bus.watch(session)
        emit({"event": "session", "session": session})
        for ref in refs:
            if stopping():
                results.append({"file": ref["name"], "transfer": None, "result": "cancelled"})
                break
            if not unchanged(ref):
                results.append({"file": ref["name"], "transfer": None, "result": "changed-before-send"})
                break
            transfer, props = bus.send_file(session, ref["path"])
            if not isinstance(transfer, str) or not TRANSFER_PATH.fullmatch(transfer):
                raise ShareError("send-failed", "전송을 시작하지 못했습니다.")
            record = register(transfer, os.getpid(), start_ticks) if start_ticks is not None else None
            emit({"event": "transfer", "transfer": transfer, "file": ref["name"]})
            try:
                outcome = _watch(bus, transfer, dict(props or {}), emit=emit, stopping=stopping,
                                 clock=clock, sleep=sleep)
            finally:
                unregister(record)
            if outcome == "complete" and not unchanged(ref):
                outcome = "changed-during-transfer"
            results.append({"file": ref["name"], "transfer": transfer, "result": outcome})
            if outcome != "complete":
                break
    except bus.error as error:
        raise ShareError("send-failed", "기기로 보내지 못했습니다. 기기가 켜져 있고 받을 준비가 되었는지 확인하세요.") from error
    finally:
        if session:
            try:
                bus.remove_session(session)
            except bus.error:
                pass
    return results


def _watch(bus, transfer, props, *, emit, stopping, clock, sleep):
    state, reported, misses = {}, None, 0
    while True:
        outcome = transfer_step(state, props, clock())
        progress = (state.get("status"), state.get("transferred"))
        if progress != reported:
            reported = progress
            emit(dict(public_transfer(dict(props, Status=state.get("status"))), event="progress", transfer=transfer))
        if outcome in ("complete", "error"):
            return outcome
        if stopping() or outcome == "stalled":
            try:
                bus.cancel(transfer)
            except bus.error:
                pass
            return "cancelled" if outcome != "stalled" else "stalled"
        sleep(POLL_SECONDS)
        announced = bus.last(transfer)
        if announced.get("Status") in ("complete", "error"):
            props = dict(props, **announced)
            continue
        try:
            props = bus.properties(transfer)
            misses = 0
        except bus.error:
            # obexd drops a finished transfer object. Without its announced
            # final status the result cannot be confirmed.
            misses += 1
            if misses >= 3:
                return "unconfirmed"


def device_send(address, refs, *, confirm, expected=None, emit=None, bluetooth=None, bus_factory=GioObex):
    if not isinstance(address, str) or not MAC.fullmatch(address):
        raise ShareError("invalid-device", "블루투스 기기 주소를 확인하세요.")
    address = address.upper()
    found = (bluetooth or bluetooth_targets)()
    if found["state"] != "ready":
        raise ShareError("device-unavailable", "기기 확인 불가: " + UNKNOWN_REASONS.get(found["reason"], UNKNOWN_REASONS[None]))
    device = next((row for row in found["devices"] if row["address"] == address), None)
    if device is None:
        raise ShareError("device-not-approved", "페어링되고 신뢰한, 파일 받기를 지원하는 기기만 선택할 수 있습니다.")
    target = {"kind": "device", "address": address, "name": device["name"]}
    if not confirm:
        return plan(target, refs)
    _check_expected(expected, target, refs)
    check_unchanged(refs)
    bus = bus_factory()
    flag = {"stop": False}

    def stop(*_):
        flag["stop"] = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    try:
        results = run_device_transfers(bus, address, refs, emit=emit or (lambda event: None),
                                       stopping=lambda: flag["stop"], start_ticks=_own_start_ticks())
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
        bus.close()
    sent = len(results) == len(refs) and all(row["result"] == "complete" for row in results)
    return {"confirmed": True, "target": target, "files": [public_file(ref) for ref in refs],
            "results": results, "sent": sent}


OUTCOMES = {
    "cancelled": ("cancelled", "전송을 취소했습니다."),
    "stalled": ("timeout", "기기가 응답하지 않아 전송을 취소했습니다."),
    "error": ("send-failed", "기기가 파일을 받지 못했습니다."),
    "unconfirmed": ("unconfirmed", "전송 결과를 확인하지 못했습니다. 기기에서 확인하세요."),
    "changed-before-send": ("file-changed", "보내기 전에 파일이 바뀌어 멈췄습니다. 다시 선택하세요."),
    "changed-during-transfer": ("file-changed", "전송 중 파일이 바뀌었습니다. 받은 파일을 확인하세요."),
}


def unsent_error(value):
    """The envelope for a confirmed device send that did not deliver every file."""
    failed = next((row["result"] for row in value["results"] if row["result"] != "complete"), "cancelled")
    code, message = OUTCOMES.get(failed, OUTCOMES["error"])
    return {"ok": False, "error": code, "message": message, "results": value["results"]}


# ---- CLI ----------------------------------------------------------------------------

def _print(value):
    print(json.dumps(value, ensure_ascii=False), flush=True)


def _human_targets(value):
    lines = [f"형식: {value['commonType']}"]
    for app in value["apps"]:
        notes = [note for note, on in (("기본", app["default"]), ("여러 파일", app["multiple"])) if on]
        lines.append(f"앱  {app['id']}  {app['name']}" + (f" ({', '.join(notes)})" if notes else ""))
    if not value["apps"]:
        lines.append("앱: 이 형식을 여는 앱 없음")
    bt = value["bluetooth"]
    if bt["state"] != "ready":
        lines.append("기기 확인 불가: " + UNKNOWN_REASONS.get(bt["reason"], UNKNOWN_REASONS[None]))
    for device in bt["devices"]:
        lines.append(f"기기 {device['address']}  {device['name']}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python3 -m apps.native.share_targets", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="action", required=True)
    targets = sub.add_parser("targets", help="list matching apps and approved devices")
    targets.add_argument("--json", action="store_true")
    targets.add_argument("files", nargs="+")
    send = sub.add_parser("send", help="show the plan, or send with --confirm")
    where = send.add_mutually_exclusive_group(required=True)
    where.add_argument("--app", metavar="DESKTOP_ID")
    where.add_argument("--device", metavar="MAC")
    send.add_argument("--confirm", action="store_true")
    send.add_argument("--expect", metavar="PLAN_ID")
    send.add_argument("files", nargs="+")
    for name in ("status", "cancel"):
        sub.add_parser(name).add_argument("transfer", metavar="TRANSFER_PATH")
    args = parser.parse_args(argv)
    if os.getuid() == 0 or os.getuid() != os.geteuid():
        _print({"ok": False, "error": "user-required", "message": "관리자가 아닌 데스크톱 사용자로 실행해 주세요."})
        return 1
    try:
        if args.action == "status":
            value = transfer_status(args.transfer)
        elif args.action == "cancel":
            value = cancel_transfer(args.transfer)
        else:
            refs = resolve_files(args.files)
            if args.action == "targets":
                types, apps, _ = find_apps(refs)
                value = {"files": [public_file(ref) for ref in refs], "commonType": types[0] if types else OCTET,
                         "types": types, "apps": apps, "bluetooth": bluetooth_targets()}
                if not args.json:
                    print(_human_targets(value))
                    return 0
            else:
                if args.expect is not None and not PLAN_ID.fullmatch(args.expect):
                    raise ShareError("plan-changed", "계획을 다시 확인하세요.")
                if args.app:
                    value = app_send(args.app, refs, confirm=args.confirm, expected=args.expect)
                else:
                    value = device_send(args.device, refs, confirm=args.confirm, expected=args.expect,
                                        emit=_print)
    except ShareError as error:
        if args.action == "targets" and not args.json:
            print(error.message, file=sys.stderr)
        else:
            _print({"ok": False, "error": error.code, "message": error.message})
        return 1
    if value.get("sent") is False:
        _print(unsent_error(value))
        return 1
    _print({"ok": True, "value": value})
    return 0


if __name__ == "__main__":
    sys.exit(main())
