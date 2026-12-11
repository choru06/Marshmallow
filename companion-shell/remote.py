#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Native Wayland HiDPI Windows RDP launcher and HDR glare compensation helper.

Runs FreeRDP 3 (sdl-freerdp3) on Wayland with native fractional scaling, full
keyboard shortcut forwarding, and optional per-output brightness compensation
for Windows HDR hosts viewed on non-HDR screens. Passwords are never written to
disk by this helper; they are read from stdin or stored via libsecret.
"""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import stat
import subprocess
import sys
import uuid
import threading
import time

sys.dont_write_bytecode = True

ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
OUTPUT_HEADER = re.compile(r"^Output:\s+\d+\s+([A-Za-z0-9._-]+)(?:[ \t]+([A-Za-z0-9._:-]{1,128})(?=[ \t]*$))?(?=[ \t]|$)")
ACTIVE_MODE = re.compile(r"\b(\d{3,5})x(\d{3,5})@[0-9.]+\*")
GEOMETRY_RE = re.compile(r"Geometry:\s*(-?\d+),(-?\d+)\s+(\d+)x(\d+)")
SCALE_RE = re.compile(r"Scale:\s*([0-9]+(?:\.[0-9]+)?)")
PRIORITY_RE = re.compile(r"priority\s+(\d+)")
HDR_RE = re.compile(r"HDR:\s*([A-Za-z]+)")
BRIGHTNESS_RE = re.compile(r"Brightness control:\s*supported,\s*set to\s*(\d+)%")
SDL_MONITOR_RE = re.compile(r"^\s*(\*)?\s*\[(\d+)\]\s*\[([^\]]+)\]\s*(\d+)x(\d+)\s+([+-]\d+)([+-]\d+)")

OUTPUT_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,40}\Z")
PROFILE_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}\Z")
HOST_PART_RE = re.compile(r"^(?:\[[0-9a-fA-F:]+\]|[A-Za-z0-9](?:[A-Za-z0-9._-]{0,251}[A-Za-z0-9])?)\Z")
VALID_CODECS = ("rfx", "avc444", "bpp32")
MAX_PROFILES = 12
MAX_PROFILE_BYTES = 1024 * 1024
MIN_BRIGHTNESS = 20
MAX_BRIGHTNESS = 100

STOP_REQUESTED = False


class RemoteError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def config_path():
    xdg = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(xdg) if xdg.startswith("/") else Path.home() / ".config"
    return base / "marshmallow-touch-remote.json"


def emit(payload):
    sys.stdout.write(json.dumps(payload, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def validate_server(raw):
    value = str(raw or "").strip()
    if not value or len(value) > 255 or value.startswith(("-", "/")):
        raise RemoteError("invalid-server", "올바른 서버 주소(예: 192.168.0.10 또는 호스트:3389)를 입력하세요.")
    if any(ord(ch) < 32 or ch.isspace() for ch in value):
        raise RemoteError("invalid-server", "서버 주소에 공백이나 제어 문자를 넣을 수 없습니다.")
    host = value
    port = None
    if value.startswith("["):
        end = value.find("]")
        if end < 0:
            raise RemoteError("invalid-server", "IPv6 주소 형식이 올바르지 않습니다.")
        host = value[: end + 1]
        rest = value[end + 1 :]
        if rest:
            if not rest.startswith(":"):
                raise RemoteError("invalid-server", "포트 형식이 올바르지 않습니다.")
            port = rest[1:]
    elif ":" in value:
        parts = value.rsplit(":", 1)
        if ":" in parts[0]:
            raise RemoteError("invalid-server", "IPv6 주소는 대괄호([::1]:3389)로 감싸세요.")
        host, port = parts[0], parts[1]
    if not HOST_PART_RE.match(host):
        raise RemoteError("invalid-server", "서버 주소 형식이 올바르지 않습니다.")
    if port is not None:
        if not port.isascii() or not port.isdecimal() or not (1 <= int(port) <= 65535):
            raise RemoteError("invalid-server", "포트 번호는 1~65535 사이여야 합니다.")
        return f"{host}:{int(port)}"
    return host


def validate_username(raw):
    value = str(raw or "").strip()
    if len(value) > 128:
        raise RemoteError("invalid-user", "사용자 이름은 128자 이하로 입력하세요.")
    if value.startswith("/") or any(ord(ch) < 32 for ch in value):
        raise RemoteError("invalid-user", "사용자 이름에 사용할 수 없는 문자가 들어 있습니다.")
    return value


def recommended_dpi(scale):
    try:
        factor = float(scale)
    except (TypeError, ValueError, OverflowError):
        return 100
    if not 0 < factor < float("inf"):
        return 100
    if factor <= 1.05:
        return 100
    if factor <= 1.35:
        return 125
    if factor <= 1.62:
        return 150
    if factor <= 1.87:
        return 175
    return 200


def sanitize_profile(raw):
    if not isinstance(raw, dict):
        raise RemoteError("invalid-profile", "프로필 형식이 올바르지 않습니다.")
    server = validate_server(raw.get("server", ""))
    username = validate_username(raw.get("username", ""))
    name = str(raw.get("name", "")).strip()[:60] or server
    profile_id = str(raw.get("id", "")).strip()
    if not profile_id or not PROFILE_ID_RE.match(profile_id):
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", server).strip("-")[:48] or "host"
        profile_id = f"rdp-{slug}"
    monitor = str(raw.get("monitor", "")).strip()
    if monitor and not OUTPUT_NAME_RE.match(monitor):
        monitor = ""
    codec = str(raw.get("codec", "rfx")).strip().lower()
    if codec not in VALID_CODECS:
        codec = "rfx"
    try:
        dpi = int(raw.get("dpiScale", 0))
    except (TypeError, ValueError, OverflowError):
        dpi = 0
    if dpi != 0:
        dpi = max(100, min(300, dpi))
    try:
        hdr_brightness = int(raw.get("hdrBrightness", 65))
    except (TypeError, ValueError, OverflowError):
        hdr_brightness = 65
    hdr_brightness = max(MIN_BRIGHTNESS, min(MAX_BRIGHTNESS, hdr_brightness))
    return {
        "id": profile_id,
        "name": name,
        "server": server,
        "username": username,
        "monitor": monitor,
        "fullscreen": bool(raw.get("fullscreen", True)),
        "dpiScale": dpi,
        "codec": codec,
        "hdrCompensate": bool(raw.get("hdrCompensate", True)),
        "hdrBrightness": hdr_brightness,
        "multitouch": bool(raw.get("multitouch", True)),
        "grabKeyboard": bool(raw.get("grabKeyboard", True)),
        "clipboard": bool(raw.get("clipboard", True)),
        "audio": bool(raw.get("audio", True)),
    }


def _unique_json_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate JSON key')
        value[key] = item
    return value


def _invalid_json_constant(value):
    raise ValueError('nonstandard JSON constant')


def _parse_json(raw):
    return json.loads(raw, object_pairs_hook=_unique_json_object, parse_constant=_invalid_json_constant)


def load_profiles():
    path = config_path()
    try:
        pinned = os.open(path, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC)
    except FileNotFoundError:
        return []
    except OSError as error:
        raise RemoteError("profile-read-failed", "프로필 파일을 읽지 못했습니다. 기존 파일을 확인하세요.") from error
    try:
        try:
            info = os.fstat(pinned)
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PROFILE_BYTES:
                raise ValueError('invalid profile file')
            stamp = _profile_stamp(info)
            fd = os.open(f'/proc/self/fd/{pinned}', os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
            with os.fdopen(fd, 'rb') as stream:
                if _profile_stamp(os.fstat(fd)) != stamp:
                    raise ValueError('profile file changed')
                raw = stream.read(info.st_size + 1)
                if (len(raw) != info.st_size or _profile_stamp(os.fstat(fd)) != stamp
                        or _profile_stamp(path.lstat()) != stamp):
                    raise ValueError('profile file changed')
        finally:
            os.close(pinned)
        data = _parse_json(raw.decode("utf-8"))
        if (not isinstance(data, dict) or type(data.get("version", 1)) is not int
                or data.get("version", 1) != 1 or not isinstance(data.get("profiles"), list)
                or len(data["profiles"]) > MAX_PROFILES):
            raise ValueError("invalid profile catalog")
        result = []
        seen = set()
        for entry in data["profiles"]:
            clean = sanitize_profile(entry)
            if clean["id"] in seen:
                raise ValueError("duplicate profile ID")
            seen.add(clean["id"])
            result.append(clean)
        return result
    except (OSError, ValueError, RecursionError, RemoteError) as error:
        # Do not let a failed read become an empty or partial catalog that a
        # subsequent save/delete could publish over the original file.
        raise RemoteError("profile-read-failed", "프로필 파일을 읽지 못했습니다. 기존 파일을 확인하세요.") from error


@contextmanager
def profile_transaction():
    """Serialize cooperating catalog and keyring mutations, not read-only probes."""
    path = config_path()
    fd = None
    try:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(path.with_name(path.name + '.lock'),
                         os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_nlink != 1 or info.st_mode & 0o077):
                raise ValueError('unsafe profile lock')
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RemoteError('profile-busy', '다른 프로필 변경 작업이 진행 중입니다. 다시 시도하세요.') from error
        except (OSError, ValueError) as error:
            raise RemoteError('profile-write-failed', '프로필 변경 잠금을 확인하지 못했습니다.') from error
        yield
    finally:
        if fd is not None:
            os.close(fd)


def _profile_stamp(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def write_profiles(profiles):
    if len(profiles) > MAX_PROFILES:
        raise RemoteError('profile-limit', '프로필은 최대 12개입니다. 기존 프로필을 삭제한 뒤 추가하세요.')
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = (json.dumps({'version': 1, 'profiles': profiles}, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(payload) > MAX_PROFILE_BYTES:
        raise RemoteError('profile-limit', '프로필 파일 용량 한도를 초과했습니다.')
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    temporary = '.marshmallow-remote-' + uuid.uuid4().hex + '.tmp'
    fd = None
    published = False
    try:
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        with os.fdopen(fd, 'wb', closefd=False) as handle:
            handle.write(payload)
            handle.flush()
            written = _profile_stamp(os.fstat(fd))
            os.fsync(fd)
        if (not os.path.samestat(os.fstat(directory), path.parent.stat())
                or _profile_stamp(os.fstat(fd)) != written
                or _profile_stamp(os.stat(temporary, dir_fd=directory, follow_symlinks=False)) != written):
            raise OSError('profile staging changed')
        os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
        published = True
        committed = _profile_stamp(os.fstat(fd))
        # Rename can change ctime, but must not change the written data.
        os.fsync(directory)
        if (committed[:-1] != written[:-1] or _profile_stamp(os.fstat(fd)) != committed
                or _profile_stamp(os.stat(path.name, dir_fd=directory, follow_symlinks=False)) != committed
                or not os.path.samestat(os.fstat(directory), path.parent.stat())):
            raise OSError('published profile changed')
    finally:
        try:
            if fd is not None:
                try:
                    if not published:
                        try:
                            if os.path.samestat(os.fstat(fd), os.stat(temporary, dir_fd=directory, follow_symlinks=False)):
                                os.unlink(temporary, dir_fd=directory)
                        except FileNotFoundError:
                            pass
                finally:
                    os.close(fd)
        finally:
            os.close(directory)


def parse_kscreen_outputs(text):
    clean = ANSI_ESCAPE.sub("", text or "")
    outputs = []
    current = None
    for line in clean.splitlines():
        header = OUTPUT_HEADER.match(line)
        if header:
            if current and current["enabled"]:
                outputs.append(current)
            name = header.group(1)
            current = {
                "output": name,
                "outputIdentity": header.group(2) or "",
                "label": name,
                "enabled": False,
                "connected": False,
                "primary": False,
                "priority": 99,
                "internal": name.lower().startswith("edp"),
                "width": 1920,
                "height": 1080,
                "logicalWidth": 1920,
                "logicalHeight": 1080,
                "x": 0,
                "y": 0,
                "scale": 1.0,
                "hdr": "incapable",
                "brightness": None,
                "sdlId": "",
                "recommendedDpi": 100,
            }
            continue
        if current is None:
            continue
        stripped = line.strip()
        if stripped == "enabled":
            current["enabled"] = True
        elif stripped == "connected":
            current["connected"] = True
        elif stripped == "Panel":
            current["internal"] = True
        elif stripped.startswith("priority "):
            m = PRIORITY_RE.search(stripped)
            if m:
                current["priority"] = int(m.group(1))
                current["primary"] = current["priority"] == 1
        elif stripped.startswith("Modes:"):
            m = ACTIVE_MODE.search(stripped)
            if m:
                current["width"] = int(m.group(1))
                current["height"] = int(m.group(2))
        elif stripped.startswith("Geometry:"):
            m = GEOMETRY_RE.search(stripped)
            if m:
                current["x"] = int(m.group(1))
                current["y"] = int(m.group(2))
                current["logicalWidth"] = int(m.group(3))
                current["logicalHeight"] = int(m.group(4))
        elif stripped.startswith("Scale:"):
            m = SCALE_RE.search(stripped)
            if m:
                current["scale"] = float(m.group(1))
                current["recommendedDpi"] = recommended_dpi(current["scale"])
        elif stripped.startswith("HDR:"):
            m = HDR_RE.search(stripped)
            if m:
                current["hdr"] = m.group(1).lower()
        elif stripped.startswith("Brightness control:"):
            m = BRIGHTNESS_RE.search(stripped)
            if m:
                value = int(m.group(1))
                current["brightness"] = value if 0 <= value <= 100 else None
    if current and current["enabled"]:
        outputs.append(current)
    outputs.sort(key=lambda item: (0 if item["primary"] else 1, item["priority"], item["output"]))
    return outputs


def parse_sdl_monitors(text):
    monitors = []
    for line in (text or "").splitlines():
        m = SDL_MONITOR_RE.match(line)
        if not m:
            continue
        monitors.append({
            "primary": bool(m.group(1)),
            "sdlId": m.group(2),
            "label": m.group(3).strip(),
            "logicalWidth": int(m.group(4)),
            "logicalHeight": int(m.group(5)),
            "x": int(m.group(6)),
            "y": int(m.group(7)),
        })
    return monitors


def merge_monitors(kscreen_list, sdl_list):
    if not kscreen_list:
        return [
            {
                "output": f"monitor-{item['sdlId']}",
                "label": item["label"],
                "enabled": True,
                "connected": True,
                "primary": item["primary"],
                "priority": 1 if item["primary"] else 2,
                "internal": item["primary"],
                "width": item["logicalWidth"],
                "height": item["logicalHeight"],
                "logicalWidth": item["logicalWidth"],
                "logicalHeight": item["logicalHeight"],
                "x": item["x"],
                "y": item["y"],
                "scale": 1.0,
                "hdr": "incapable",
                "brightness": None,
                "sdlId": item["sdlId"],
                "recommendedDpi": 100,
            }
            for item in sdl_list
        ]
    remaining = list(sdl_list)
    for out in kscreen_list:
        matched = None
        for candidate in remaining:
            if (candidate["x"] == out["x"] and candidate["y"] == out["y"]
                    and candidate["logicalWidth"] == out["logicalWidth"]
                    and candidate["logicalHeight"] == out["logicalHeight"]):
                matched = candidate
                break
        if matched is None:
            for candidate in remaining:
                if candidate["primary"] == out["primary"]:
                    matched = candidate
                    break
        if matched is not None:
            out["sdlId"] = matched["sdlId"]
            out["label"] = matched["label"]
            remaining.remove(matched)
        elif out["internal"]:
            out["label"] = "내장 화면"
    return kscreen_list


def run_cmd_stdout(args, *, env=None, timeout=4):
    try:
        result = subprocess.run(
            args, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=env, timeout=timeout, check=False,
        )
        return result.stdout if result.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def read_kscreen_outputs():
    doctor = shutil.which("kscreen-doctor")
    if not doctor:
        return []
    return parse_kscreen_outputs(run_cmd_stdout(
        [doctor, "-o"], env={**os.environ, "LC_ALL": "C"}, timeout=4,
    ))


def detect_monitors():
    if not shutil.which("sdl-freerdp3"):
        return merge_monitors(read_kscreen_outputs(), [])
    # The providers are independent read-only probes. Keep the existing
    # per-command timeout and merge/fallback rules, but overlap their waits.
    sdl_env = {**os.environ, "SDL_VIDEODRIVER": "wayland"}
    with ThreadPoolExecutor(max_workers=1) as pool:
        kscreen = pool.submit(read_kscreen_outputs)
        sdl_out = run_cmd_stdout(["sdl-freerdp3", "/list:monitor"], env=sdl_env, timeout=4)
        return merge_monitors(kscreen.result(), parse_sdl_monitors(sdl_out))


def secret_lookup(server, field, app_name):
    """Return empty for a missing item, None for an unavailable lookup."""
    tool = shutil.which("secret-tool")
    if not tool:
        return None
    try:
        result = subprocess.run(
            [tool, "lookup", "app", app_name, "server", server, "field", field],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=3, check=False,
        )
        if result.returncode == 0:
            return result.stdout or None
        if result.returncode == 1 and not result.stderr and not result.stdout:
            return ""
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def secret_credentials(server):
    """Read one account pair; never combine fields from different stores."""
    record = secret_lookup(server, "credentials-v2", "marshmallow-rdp")
    if record is None:
        return "", ""
    if record:
        try:
            pair = json.loads(record)
            user, password = pair["username"], pair["password"]
            if isinstance(user, str) and isinstance(password, str) and user and password:
                return user, password
        except (ValueError, TypeError, KeyError):
            pass
        return "", ""
    # Compatibility with both historical keyring namespaces. A partial or
    # unavailable pair in the newer namespace must not fall through to an old one.
    for app_name in ("marshmallow-rdp", "win-rdp"):
        user = secret_lookup(server, "user", app_name)
        password = secret_lookup(server, "pass", app_name)
        if user == "" and password == "":
            continue
        if user and password:
            return user, password
        break
    return "", ""


def validate_password(password):
    # FreeRDP reads credentials from a newly created, empty stdin pipe.
    # Bound the UTF-8 record (including its newline) to PIPE_BUF: the sole
    # writer can deliver it even if the child has not started reading yet.
    # A larger blocking write would prevent the stop/brightness cleanup loop.
    try:
        if len(password) >= select.PIPE_BUF or len(password.encode("utf-8")) >= select.PIPE_BUF:
            raise ValueError("password too long")
    except (UnicodeError, ValueError):
        raise RemoteError("invalid-password", "비밀번호가 너무 길거나 인코딩할 수 없습니다.") from None


def secret_store(server, username, password):
    tool = shutil.which("secret-tool")
    if not tool:
        raise RemoteError("no-keyring", "비밀번호 저장에 secret-tool(libsecret)이 필요합니다.")
    if not username or not password:
        raise RemoteError("missing-credentials", "Windows 사용자 이름과 비밀번호를 입력하세요.")
    validate_password(password)
    # A single keyring write prevents a new username from becoming paired
    # with an old password if the second of two writes fails.
    subprocess.run(
        [tool, "store", f"--label=Marshmallow RDP Credentials ({server})",
         "app", "marshmallow-rdp", "server", server, "field", "credentials-v2"],
        input=json.dumps({"username": username, "password": password}, ensure_ascii=False),
        text=True, encoding="utf-8", capture_output=True, timeout=4, check=True,
    )


def secret_clear(server):
    tool = shutil.which("secret-tool")
    if not tool:
        raise RemoteError("no-keyring", "저장된 비밀번호를 지우려면 키링을 확인하세요.")
    # Remove legacy fields first so a failed clear cannot expose them as a
    # fallback by removing the newer pair first.
    for app_name, field in [(app, field) for app in ("marshmallow-rdp", "win-rdp")
                            for field in ("user", "pass")] + [("marshmallow-rdp", "credentials-v2")]:
        try:
            result = subprocess.run(
                [tool, "clear", "app", app_name, "server", server, "field", field],
                capture_output=True, timeout=3, check=False,
            )
            if result.returncode == 0 or (result.returncode == 1 and not result.stderr and not result.stdout):
                continue
        except (OSError, subprocess.SubprocessError):
            pass
        raise RemoteError("keyring-clear-failed", "저장된 비밀번호를 지우지 못했습니다. 키링을 확인하세요.")


def set_output_brightness(output_name, percent):
    if not output_name or not OUTPUT_NAME_RE.match(output_name):
        return False
    doctor = shutil.which("kscreen-doctor")
    if not doctor:
        return False
    clamped = max(MIN_BRIGHTNESS, min(MAX_BRIGHTNESS, int(percent)))
    try:
        result = subprocess.run(
            [doctor, f"output.{output_name}.brightness.{clamped}"],
            capture_output=True, timeout=4, check=False,
        )
        return result.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def choose_monitor(monitors, wanted_output):
    if not monitors:
        return None
    if wanted_output:
        for item in monitors:
            if item["output"] == wanted_output:
                return item
    for item in monitors:
        if item["primary"]:
            return item
    return monitors[0]


def build_freerdp_command(executable, profile, target_monitor):
    dpi = profile["dpiScale"]
    if dpi == 0:
        dpi = target_monitor["recommendedDpi"] if target_monitor else 100
    cmd = [executable, f"/v:{profile['server']}"]
    codec = profile["codec"]
    if codec == "rfx":
        cmd.append("/gfx:RFX")
    elif codec == "avc444":
        cmd.append("/gfx:AVC444")
    cmd.extend([
        "/bpp:32",
        "+fonts",
        "/network:auto",
        "+dynamic-resolution",
        f"/scale-desktop:{dpi}",
        "/scale-device:100",
        "+grab-keyboard" if profile["grabKeyboard"] else "-grab-keyboard",
        "+clipboard" if profile["clipboard"] else "-clipboard",
        "+auto-reconnect",
        "/cert:tofu",
        "/floatbar:sticky:off,default:hidden,show:fullscreen",
        "/wm-class:marshmallow-rdp",
    ])
    if profile["multitouch"]:
        cmd.extend(["+multitouch", "-gestures"])
    else:
        cmd.append("-multitouch")
    if profile["audio"]:
        cmd.append("/sound:sys:pulse")
    if profile["fullscreen"]:
        cmd.append("+f")
        if target_monitor and target_monitor.get("sdlId"):
            cmd.append(f"/monitors:{target_monitor['sdlId']}")
    else:
        logical_w = target_monitor["logicalWidth"] if target_monitor else 1440
        logical_h = target_monitor["logicalHeight"] if target_monitor else 900
        win_w = max(800, int(logical_w * 0.9))
        win_h = max(600, int(logical_h * 0.9))
        cmd.extend([f"/w:{win_w}", f"/h:{win_h}"])
    return cmd, dpi


def explain_exit(exit_code, stderr_text):
    lower = (stderr_text or "").lower()
    if "logon_failure" in lower or "authentication_failed" in lower or "status_logon_failure" in lower:
        return False, "auth-failed", "로그인에 실패했습니다. 사용자 이름과 비밀번호를 확인하세요."
    if "dns_name_not_found" in lower or "connect_failed" in lower or "connection refused" in lower or "timed out" in lower:
        return False, "connect-failed", "원격 PC에 연결하지 못했습니다. 주소·포트와 네트워크를 확인하세요."
    if "certificate" in lower and ("failed" in lower or "mismatch" in lower or "changed" in lower):
        return False, "cert-failed", "원격 PC 인증서 확인에 실패했습니다."
    if exit_code in (0, 12, 130, 143, -15, -2):
        return True, "closed", "원격 연결을 마쳤습니다."
    return False, "rdp-exit", f"원격 연결이 종료되었습니다 (코드 {exit_code})."


def drain_stderr(stream, tail):
    """Drain continuously so a verbose child cannot block on a full pipe."""
    try:
        with stream:
            while True:
                chunk = stream.read(4096)
                if not chunk:
                    break
                tail.append(chunk)
    except (OSError, ValueError):
        pass


def stop_child(process):
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=2)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=2)


def probe_profiles(profiles, has_keyring):
    enriched = []
    # Keyring records are keyed by server, not profile ID. Share only the
    # observed account name within this reply; never cache a password or
    # reuse the observation for a connection or a later probe.
    stored_users = {}
    for item in profiles:
        entry = dict(item)
        server = item["server"]
        if server not in stored_users:
            user, password = secret_credentials(server) if has_keyring else ("", "")
            stored_users[server] = user if password else ""
            del password
        stored_user = stored_users[server]
        entry["hasStoredSecret"] = bool(stored_user)
        entry["hasSecret"] = bool(stored_user and stored_user == item["username"])
        enriched.append(entry)
    return enriched


def cmd_probe():
    profiles = load_profiles()
    has_keyring = bool(shutil.which("secret-tool"))
    if has_keyring and profiles:
        # Monitor discovery and account lookup are independent. Keep all
        # keyring calls serial on the caller thread, including legacy lookup.
        with ThreadPoolExecutor(max_workers=1) as pool:
            monitor_probe = pool.submit(detect_monitors)
            enriched = probe_profiles(profiles, has_keyring)
            monitors = monitor_probe.result()
    else:
        monitors = detect_monitors()
        enriched = probe_profiles(profiles, has_keyring)
    return {
        "available": bool(shutil.which("sdl-freerdp3")),
        "keyringAvailable": has_keyring,
        "brightnessAvailable": bool(shutil.which("kscreen-doctor")),
        "monitors": monitors,
        "profiles": enriched,
    }


def current_brightness_output(target):
    """Read the same enabled, connected output; never guess by connector alone."""
    identity = target.get("outputIdentity")
    name = target.get("output")
    if not identity or not name or not OUTPUT_NAME_RE.fullmatch(name):
        return None
    matches = [out for out in read_kscreen_outputs() if out["output"] == name]
    if len(matches) != 1:
        return None
    current = matches[0]
    if (current.get("outputIdentity") != identity or not current.get("connected")
            or not current.get("enabled") or current.get("brightness") is None):
        return None
    return current


def apply_brightness(target, wanted):
    """Only acquire brightness ownership after a fresh read and successful write."""
    current = current_brightness_output(target)
    if current is None or current.get("hdr") == "enabled":
        return None
    original = current["brightness"]
    if wanted >= original or not set_output_brightness(target["output"], wanted):
        return None
    return original


def restore_brightness(target, original, applied):
    """Best-effort compare before restore; no atomic compare-and-set in KScreen."""
    current = current_brightness_output(target)
    if current is None:
        return "unverified"
    if current["brightness"] != applied:
        return "changed"
    return "restored" if set_output_brightness(target["output"], original) else "failed"


def read_stdin_json():
    raw = os.environ.pop("MARSHMALLOW_RDP_PAYLOAD", "")
    try:
        if len(raw) > MAX_PROFILE_BYTES:
            raise ValueError('oversized request')
        if not raw.strip() and not sys.stdin.isatty():
            raw = sys.stdin.read(MAX_PROFILE_BYTES + 1)
        if len(raw) > MAX_PROFILE_BYTES or len(raw.encode('utf-8')) > MAX_PROFILE_BYTES:
            raise ValueError('oversized request')
        if not raw.strip():
            return {}
        data = _parse_json(raw)
        if not isinstance(data, dict):
            raise ValueError('invalid request object')
        return data
    except (ValueError, RecursionError) as exc:
        raise RemoteError("invalid-json", "요청 형식이 올바르지 않습니다.") from exc


def cmd_save_profile():
    body = read_stdin_json()
    raw_profile = body.get("profile", body)
    profile = sanitize_profile(raw_profile)
    password = str(body.get("password", ""))
    save_password = bool(body.get("savePassword", False))
    if save_password and password and not profile["username"]:
        raise RemoteError("missing-credentials", "Windows 사용자 이름과 비밀번호를 입력하세요.")
    if save_password and password:
        validate_password(password)
    with profile_transaction():
        profiles = load_profiles()
        if not PROFILE_ID_RE.match(str(raw_profile.get("id", "")).strip()):
            existing = next((item for item in profiles if item["server"] == profile["server"]), None)
            if existing:
                profile["id"] = existing["id"]
            else:
                used_ids = {item["id"] for item in profiles}
                base_id = profile["id"]
                suffix = 2
                while profile["id"] in used_ids:
                    profile["id"] = f"{base_id}-{suffix}"
                    suffix += 1
        profiles = [item for item in profiles if item["id"] != profile["id"]]
        profiles.insert(0, profile)
        try:
            write_profiles(profiles)
        except OSError as error:
            raise RemoteError('profile-write-failed', '프로필 저장 완료를 확인하지 못했습니다. 목록을 새로 확인하세요.') from error
        if save_password and password:
            secret_store(profile["server"], profile["username"], password)
    return {**cmd_probe(), "savedId": profile["id"]}


def cmd_delete_profile(profile_id):
    if not PROFILE_ID_RE.match(profile_id or ""):
        raise RemoteError("invalid-profile", "삭제할 프로필을 확인하지 못했습니다.")
    with profile_transaction():
        profiles = load_profiles()
        target = next((item for item in profiles if item["id"] == profile_id), None)
        if target is None:
            raise RemoteError("invalid-profile", "삭제할 프로필을 확인하지 못했습니다.")
        remaining = [item for item in profiles if item["id"] != profile_id]
        shared = any(other["server"] == target["server"] for other in remaining)
        # Keep the last profile as the retry path until all keyring items are
        # removed. Deleting the profile first can orphan a saved password.
        if not shared:
            secret_clear(target["server"])
        try:
            write_profiles(remaining)
        except OSError as error:
            message = ("프로필을 삭제하지 못했습니다. 다시 시도하세요." if shared else
                       "저장된 비밀번호는 삭제했지만 프로필을 지우지 못했습니다. 다시 시도하세요.")
            raise RemoteError("profile-delete-failed", message) from error
    return cmd_probe()


def cmd_clear_secret(server_raw):
    server = validate_server(server_raw)
    if not shutil.which("secret-tool"):
        raise RemoteError("no-keyring", "저장된 비밀번호를 지우려면 키링을 확인하세요.")
    with profile_transaction():
        secret_clear(server)
    return cmd_probe()


def server_endpoint(server):
    """Split a validated server string into (host, port)."""
    if server.startswith("["):
        host, _, rest = server[1:].partition("]")
        return host, int(rest[1:]) if rest.startswith(":") else 3389
    host, separator, port = server.rpartition(":")
    return (host, int(port)) if separator else (server, 3389)


_REACHABILITY_PROBE = """\
import signal
import socket
import sys

host, port, timeout = sys.argv[1:]
timeout = float(timeout)
signal.signal(signal.SIGALRM, signal.SIG_DFL)
signal.setitimer(signal.ITIMER_REAL, timeout)
with socket.create_connection((host, int(port)), timeout=timeout):
    pass
"""


def require_reachable(server, timeout=5):
    """Bound the entire DNS and TCP preflight, before FreeRDP or dimming."""
    try:
        host, port = server_endpoint(server)
        # A socket timeout alone does not cover getaddrinfo(), and each
        # resolved address can consume another full connection timeout.
        # A disposable process gives the caller an aggregate deadline. Its
        # own real-time alarm also prevents orphaning a stuck resolver if
        # this launcher disappears before subprocess.run can reap it.
        subprocess.run([sys.executable, "-I", "-B", "-c", _REACHABILITY_PROBE,
                        host, str(port), str(timeout)],
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, timeout=timeout, check=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        raise RemoteError("connect-failed",
                          "원격 PC에 연결하지 못했습니다. 주소·포트와 네트워크를 확인하세요.") from error


def finish_connection(exit_code, stderr_text, original_brightness, brightness_restore_status):
    if STOP_REQUESTED:
        ok, code, message = True, "disconnected", "원격 연결을 종료했습니다."
    else:
        ok, code, message = explain_exit(exit_code, stderr_text)
    brightness_restored = brightness_restore_status == "restored"
    if brightness_restored:
        message = f"{message} 화면 밝기를 {original_brightness}%로 복원했습니다."
    elif brightness_restore_status == "changed":
        message = f"{message} 변경된 화면 밝기는 유지했습니다."
    elif brightness_restore_status in ("unverified", "failed"):
        message = f"{message} 화면 밝기를 복원하지 못했습니다. 밝기 설정을 확인하세요."
    emit({
        "event": "finished",
        "ok": ok,
        "code": code,
        "message": message,
        "brightnessRestored": brightness_restored,
        "brightnessRestoreStatus": brightness_restore_status,
    })
    return 0 if ok else 1


def cmd_connect():
    def cancelled():
        return finish_connection(-1, "", None, "not-applied")

    if STOP_REQUESTED:
        return cancelled()
    executable = shutil.which("sdl-freerdp3")
    if not executable:
        raise RemoteError("unavailable", "FreeRDP 3(sdl-freerdp3)을 설치한 뒤 다시 시도하세요.")
    body = read_stdin_json()
    if STOP_REQUESTED:
        return cancelled()
    profile = sanitize_profile(body.get("profile", body))
    password = str(body.get("password", ""))
    save_password = bool(body.get("savePassword", False))
    username = profile["username"]
    if not password:
        saved_user, saved_password = secret_credentials(profile["server"])
        if username and username == saved_user:
            password = saved_password
    if STOP_REQUESTED:
        return cancelled()
    if not username or not password:
        raise RemoteError("missing-credentials", "Windows 사용자 이름과 비밀번호를 입력하세요.")
    validate_password(password)
    if save_password:
        try:
            secret_store(profile["server"], username, password)
        except (RemoteError, subprocess.SubprocessError):
            pass

    if STOP_REQUESTED:
        return cancelled()
    require_reachable(profile["server"])
    if STOP_REQUESTED:
        return cancelled()

    monitors = detect_monitors()
    if STOP_REQUESTED:
        return cancelled()
    target = choose_monitor(monitors, profile["monitor"])
    cmd, dpi = build_freerdp_command(executable, profile, target)
    cmd.extend([f"/u:{username}", "/d:", "/from-stdin"])

    env = dict(os.environ)
    env["SDL_VIDEODRIVER"] = "wayland"
    env.pop("SDL_ALLOW_ALT_TAB_WHILE_GRABBED", None)

    if STOP_REQUESTED:
        return cancelled()
    original_brightness = None
    applied_brightness = None
    target_output = target["output"] if target else ""

    process = None
    stderr_chunks = deque(maxlen=16)
    stderr_reader = None
    brightness_restore_status = "not-applied"
    exit_code = -1
    try:
        if (profile["hdrCompensate"] and target and target.get("hdr") != "enabled"
                and target.get("brightness") is not None):
            wanted_brightness = int(profile["hdrBrightness"])
            original_brightness = apply_brightness(target, wanted_brightness)
            if original_brightness is not None:
                applied_brightness = wanted_brightness
        if not STOP_REQUESTED:
            emit({
                "event": "connecting",
                "server": profile["server"],
                "monitor": target["label"] if target else "",
                "output": target_output,
                "dpi": dpi,
                "codec": profile["codec"],
                "brightnessApplied": applied_brightness,
                "originalBrightness": original_brightness,
            })
        # Cancellation can arrive while the connecting event is written.
        if not STOP_REQUESTED:
            process = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                env=env,
                start_new_session=True,
            )
            if process.stderr is not None:
                stderr_reader = threading.Thread(target=drain_stderr,
                                                 args=(process.stderr, stderr_chunks), daemon=True)
                stderr_reader.start()
            try:
                # A stop observed during Popen must not send credentials.
                if not STOP_REQUESTED:
                    process.stdin.write(password + "\n")
                    process.stdin.flush()
            except BrokenPipeError:
                pass
            finally:
                try:
                    process.stdin.close()
                except OSError:
                    pass

            started_at = time.monotonic()
            announced_running = False
            while True:
                if STOP_REQUESTED:
                    stop_child(process)
                    break
                code = process.poll()
                if code is not None:
                    break
                # A live process can still be waiting on the first certificate
                # or authentication. This event reports liveness, never readiness.
                if not announced_running and (time.monotonic() - started_at) >= 1.5:
                    announced_running = True
                    emit({
                        "event": "client-running",
                        "server": profile["server"],
                        "monitor": target["label"] if target else "",
                        "dpi": dpi,
                        "codec": profile["codec"],
                        "brightnessApplied": applied_brightness,
                    })
                time.sleep(0.15)

            exit_code = process.wait(timeout=2) if process.poll() is None else process.returncode
    finally:
        try:
            stop_child(process)
        finally:
            if original_brightness is not None and target_output:
                brightness_restore_status = restore_brightness(target, original_brightness, applied_brightness)
            if stderr_reader is not None:
                # A descendant might retain the pipe; cleanup must stay bounded.
                stderr_reader.join(timeout=2)

    stderr_text = "".join(stderr_chunks.copy())
    return finish_connection(exit_code, stderr_text, original_brightness, brightness_restore_status)


def handle_stop(_signum, _frame):
    global STOP_REQUESTED
    STOP_REQUESTED = True


def main(argv=None):
    signal.signal(signal.SIGTERM, handle_stop)
    signal.signal(signal.SIGINT, handle_stop)
    args = sys.argv[1:] if argv is None else list(argv)
    try:
        if args == ["probe"]:
            emit({"ok": True, "value": cmd_probe()})
            return 0
        if args == ["save-profile"]:
            emit({"ok": True, "value": cmd_save_profile()})
            return 0
        if len(args) == 2 and args[0] == "delete-profile":
            emit({"ok": True, "value": cmd_delete_profile(args[1])})
            return 0
        if len(args) == 2 and args[0] == "clear-secret":
            emit({"ok": True, "value": cmd_clear_secret(args[1])})
            return 0
        if args == ["connect"]:
            return cmd_connect()
        raise RemoteError("invalid-command", "지원하지 않는 원격 데스크톱 명령입니다.")
    except RemoteError as error:
        if args == ["connect"]:
            emit({"event": "finished", "ok": False, "code": error.code, "message": str(error), "brightnessRestored": False})
        else:
            emit({"ok": False, "error": error.code, "message": str(error)})
        return 1
    except Exception:
        if args == ["connect"]:
            emit({"event": "finished", "ok": False, "code": "unexpected", "message": "원격 데스크톱 실행 중 오류가 발생했습니다.", "brightnessRestored": False})
        else:
            emit({"ok": False, "error": "unexpected", "message": "원격 데스크톱 상태를 확인하지 못했습니다."})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
