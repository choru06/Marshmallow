#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Capture with Spectacle; only reopen validated images in our screenshot folder.

Every invocation belongs to an explicit shell gesture. No captures or recent-file
index are persisted by the shell. The collision-safe private reservation follows
the earlier improvement in Marshmallow PR #1.
"""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time

MODES = {"full": "--fullscreen", "current": "--current", "region": "--region", "window": "--activewindow"}
FILENAME = re.compile(r"marshmallow-\d{8}-\d{6}-[a-zA-Z0-9_-]+\.png\Z")
PNG = b"\x89PNG\r\n\x1a\n"
CAPTURE_TIMEOUT = 120  # A region selection waits for the user's confirmation.
OPEN_HANDOFF_GRACE = 0.3  # Observe immediate errors, not the viewer's lifetime.
CANCEL_REQUESTED = False


class CaptureError(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


class CaptureCancelled(Exception):
    pass


def screenshot_folder():
    pictures = ""
    if shutil.which("xdg-user-dir"):
        try:
            result = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True,
                                    text=True, encoding="utf-8", errors="replace",
                                    timeout=4, check=True)
            pictures = result.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    # xdg-user-dir prints $HOME for a Pictures entry that user-dirs.dirs lacks;
    # Qt and Spectacle use ~/Pictures then, not ~/Screenshots.
    unset = not pictures or not Path(pictures).is_absolute() or Path(pictures) == Path.home()
    base = Path.home() / "Pictures" if unset else Path(pictures)
    return (base / "Screenshots").resolve()


def validate_image(fd):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
            or info.st_nlink != 1 or info.st_size < 24):
        raise CaptureError("invalid-image", "저장된 이미지를 확인하지 못했습니다.")
    header = os.pread(fd, 24, 0)
    if (header[:8] != PNG or header[12:16] != b"IHDR"
            or not int.from_bytes(header[16:20], "big")
            or not int.from_bytes(header[20:24], "big")):
        raise CaptureError("invalid-image", "저장된 이미지가 PNG 형식이 아닙니다.")
    return info


def image_info(path):
    """Read only the PNG header, without following a replacement symlink/FIFO."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        return validate_image(fd)
    finally:
        os.close(fd)


def stop_child(process):
    if process is None or process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=1)
    except ProcessLookupError:
        pass
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait(timeout=2)


def select_region(executable):
    """Read slurp's rectangle only; never interpolate it into a shell command."""
    process = subprocess.Popen([executable], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, start_new_session=True)
    expires = time.monotonic() + CAPTURE_TIMEOUT
    try:
        while True:
            if CANCEL_REQUESTED:
                raise CaptureCancelled()
            remaining = expires - time.monotonic()
            if remaining <= 0:
                raise CaptureError("timeout", "2분 안에 영역을 선택하지 못했습니다.")
            try:
                data, _ = process.communicate(timeout=min(0.2, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        if process.returncode != 0:
            raise CaptureCancelled()
        try:
            geometry = data.decode("ascii").strip()
        except UnicodeError as error:
            raise CaptureError("invalid-region", "선택한 영역을 확인하지 못했습니다.") from error
        if not re.fullmatch(r"-?\d{1,6},-?\d{1,6} [1-9]\d{0,5}x[1-9]\d{0,5}", geometry):
            raise CaptureError("invalid-region", "선택한 영역을 확인하지 못했습니다.")
        return geometry
    finally:
        stop_child(process)


def capture(mode, pointer, *, standalone=False, output_name=""):
    # Validate before looking up commands, creating folders, or allocating files.
    if mode not in MODES or pointer not in ("true", "false"):
        raise CaptureError("invalid-options", "캡처 범위와 포인터 설정을 다시 선택하세요.")
    if CANCEL_REQUESTED:
        raise CaptureCancelled()
    if standalone:
        if mode == "window" or (mode == "current" and (not output_name or len(output_name) > 128
                or any(ord(char) < 32 or ord(char) == 127 for char in output_name))):
            raise CaptureError("invalid-options", "독립 세션의 캡처 범위를 확인하세요.")
        executable = shutil.which("grim")
        selector = shutil.which("slurp") if mode == "region" else None
        if not executable or (mode == "region" and not selector):
            raise CaptureError("unavailable", "grim과 slurp를 설치한 뒤 다시 시도하세요.")
    else:
        executable = shutil.which("spectacle")
        if not executable:
            raise CaptureError("unavailable", "Spectacle을 설치한 뒤 다시 시도하세요.")
    folder = screenshot_folder()
    folder.mkdir(parents=True, exist_ok=True)
    with capture_stage(folder) as (directory, stage, target, name):
        capture_to_stage(mode, pointer, standalone, output_name, executable, selector if standalone else None, target)
        image_fd = os.open("capture.png", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                           dir_fd=stage)
        try:
            info = validate_image(image_fd)
            current = os.stat("capture.png", dir_fd=stage, follow_symlinks=False)
            if (capture_signature(info) != capture_signature(current)
                    or capture_signature(info) != capture_signature(os.fstat(image_fd))):
                raise CaptureError("invalid-image", "저장된 이미지가 변경되었습니다.")
            os.fchmod(image_fd, 0o600)
            written = capture_signature(os.fstat(image_fd))
            # chmod may change mode/ctime, but must not change the contents.
            validated = capture_signature(info)
            if written[:2] + written[3:7] != validated[:2] + validated[3:7]:
                raise CaptureError("invalid-image", "저장된 이미지가 변경되었습니다.")
            os.fsync(image_fd)
            if CANCEL_REQUESTED:
                raise CaptureCancelled()
            check_capture_directory(folder, directory)
            current = os.stat("capture.png", dir_fd=stage, follow_symlinks=False)
            if capture_signature(current) != written or capture_signature(os.fstat(image_fd)) != written:
                raise CaptureError("invalid-image", "저장된 이미지가 변경되었습니다.")
            # Publish the verified inode with no replacement of any existing
            # screenshot. The external tool never receives this public path.
            os.link(f"/proc/self/fd/{image_fd}", name, dst_dir_fd=directory, follow_symlinks=True)
            os.unlink("capture.png", dir_fd=stage)
            linked = capture_signature(os.fstat(image_fd))
            if linked[:4] + linked[5:7] != written[:4] + written[5:7] or linked[4] != 1:
                raise CaptureError("invalid-image", "저장된 이미지가 변경되었습니다.")
            os.fsync(directory)
            check_capture_directory(folder, directory)
            current = os.stat(name, dir_fd=directory, follow_symlinks=False)
            if capture_signature(current) != linked:
                raise CaptureError("invalid-image", "저장된 이미지가 변경되었습니다.")
        finally:
            os.close(image_fd)
        final = folder / name
        return {"file": final.name, "path": str(final), "folder": str(folder), "url": final.as_uri()}


def capture_signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_uid, info.st_nlink,
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def check_capture_directory(folder, directory):
    if not os.path.samestat(os.fstat(directory), folder.lstat()):
        raise CaptureError("invalid-image", "캡처 저장 폴더가 변경되었습니다.")


@contextmanager
def capture_stage(folder):
    # A private directory permits Spectacle to replace its own reservation
    # without exposing a partially written public PNG or touching other files.
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(folder, flags)
    try:
        path = tempfile.mkdtemp(prefix=".capture-", dir=f"/proc/self/fd/{directory}")
        stage_name = Path(path).name
        stage = os.open(stage_name, flags, dir_fd=directory)
        try:
            fd = os.open("capture.png", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC,
                         0o600, dir_fd=stage)
            os.close(fd)
            name = datetime.now().strftime("marshmallow-%Y%m%d-%H%M%S-") + stage_name[9:] + ".png"
            check_capture_directory(folder, directory)
            target = folder / stage_name / "capture.png"
            yield directory, stage, target, name
        finally:
            try:
                # Only the private tool-owned basename, never a public result
                # or any unknown sidecar. No recursive path-based deletion.
                try:
                    os.unlink("capture.png", dir_fd=stage)
                except FileNotFoundError:
                    pass
                try:
                    current = os.stat(stage_name, dir_fd=directory, follow_symlinks=False)
                    if os.path.samestat(os.fstat(stage), current):
                        os.rmdir(stage_name, dir_fd=directory)
                except FileNotFoundError:
                    pass
            finally:
                os.close(stage)
    finally:
        os.close(directory)


def capture_to_stage(mode, pointer, standalone, output_name, executable, selector, target):
    process = None
    try:
        # --new-instance keeps this job independent of an already-open Spectacle.
        # Otherwise a client can forward the request and exit before the file exists.
        if standalone:
            command = [executable]
            if pointer == "true":
                command.append("-c")
            if mode == "current":
                command.extend(["-o", output_name])
            elif mode == "region":
                command.extend(["-g", select_region(selector)])
            command.append(str(target))
        else:
            command = [executable, "--new-instance", "--background", "--nonotify", MODES[mode]]
            if pointer == "true":
                command.append("--pointer")
            command.extend(["--output", str(target)])
        if CANCEL_REQUESTED:
            raise CaptureCancelled()
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        expires = time.monotonic() + CAPTURE_TIMEOUT
        while True:
            if CANCEL_REQUESTED:
                raise CaptureCancelled()
            remaining = expires - time.monotonic()
            if remaining <= 0:
                raise CaptureError("timeout", "2분 안에 캡처를 마치지 못했습니다. 다시 시도하세요.")
            try:
                exit_code = process.wait(timeout=min(0.2, remaining))
                break
            except subprocess.TimeoutExpired:
                continue
        # A cancellation may arrive during the final successful wait().
        if CANCEL_REQUESTED:
            raise CaptureCancelled()
        if exit_code != 0:
            raise CaptureError("capture-failed", "캡처하지 못했습니다. 캡처 도구와 화면 연결을 확인하세요.")
        # Escape in Spectacle's region selector exits normally without an image.
        if mode == "region" and target.is_file() and not target.is_symlink() and target.stat().st_size == 0:
            raise CaptureCancelled()
    finally:
        stop_child(process)


def spawn_opener(command):
    """Hand an opener to its own session without owning its application lifetime.

    This command-line helper is single-threaded. fork/setsid also works with
    Python builds whose posix_spawn does not expose the setsid extension.
    """
    child = os.fork()
    if child == 0:
        try:
            os.setsid()
            stream = os.open(os.devnull, os.O_RDWR)
            for descriptor in (0, 1, 2):
                os.dup2(stream, descriptor)
                os.set_inheritable(descriptor, True)
            if stream > 2:
                os.close(stream)
            signal.signal(signal.SIGPIPE, signal.SIG_DFL)
            os.execv(command[0], command)
        except BaseException:
            # Never unwind into the caller or emit a second helper JSON reply.
            os._exit(127)
    return child


def handoff_opener(command):
    """Observe immediate rejection; do not wait for or kill the opened app."""
    child = spawn_opener(command)
    expires = time.monotonic() + OPEN_HANDOFF_GRACE
    while True:
        finished, status = os.waitpid(child, os.WNOHANG)
        if finished:
            if os.waitstatus_to_exitcode(status) != 0:
                raise OSError("The desktop opener rejected the request")
            return
        remaining = expires - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(0.02, remaining))


def open_result(kind, filename):
    if kind not in ("file", "folder") or not FILENAME.fullmatch(filename):
        raise CaptureError("invalid-file", "캡처 결과를 다시 선택하세요.")
    return open_target(kind, screenshot_folder() / filename)


def open_result_path(kind, filename):
    """Refuse a stale folder rather than opening a same-named file elsewhere."""
    target = Path(filename)
    if kind not in ("file", "folder") or not FILENAME.fullmatch(target.name):
        raise CaptureError("invalid-file", "캡처 결과를 다시 선택하세요.")
    if target.parent != screenshot_folder():
        raise CaptureError("folder-changed", "캡처 저장 폴더가 바뀌었습니다. 경로를 복사해 파일 관리자에서 열어 주세요.")
    return open_target(kind, target)


def open_target(kind, target):
    if kind == "file":
        try:
            image_info(target)
        except (OSError, CaptureError) as error:
            raise CaptureError("missing-file", "캡처 파일이 이동되었거나 삭제되었습니다.") from error
    elif not target.parent.is_dir():
        raise CaptureError("missing-folder", "캡처 저장 폴더가 이동되었거나 삭제되었습니다.")
    opener = shutil.which("xdg-open")
    if not opener:
        raise CaptureError("open-unavailable", "파일을 열려면 xdg-open이 필요합니다. 경로를 복사해 주세요.")
    destination = target if kind == "file" else target.parent
    try:
        # xdg-open may stay alive for as long as the application it launches.
        # Transfer this explicit request to an independent session and release
        # every pipe before replying, so leaving the shell does not close it.
        handoff_opener([opener, destination.as_uri()])
    except OSError as error:
        raise CaptureError("open-failed", "열지 못했습니다. 경로를 복사해 파일 관리자에서 열어 주세요.") from error
    # Success means that the request was handed off, not that a viewer finished.
    return None


def copy_image(filename):
    target = Path(filename)
    folder = screenshot_folder()
    if target.parent != folder or not FILENAME.fullmatch(target.name):
        raise CaptureError("invalid-file", "캡처 결과를 다시 선택하세요.")
    try:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        finally:
            os.close(directory)
    except OSError as error:
        raise CaptureError("missing-file", "캡처 파일이 이동되었거나 삭제되었습니다.") from error
    try:
        validate_image(fd)
        copier = shutil.which("wl-copy")
        if not copier:
            raise CaptureError("copy-unavailable", "이미지를 복사하려면 wl-copy를 설치하세요.")
        try:
            # Pass the validated descriptor so a path replacement cannot change what is copied.
            subprocess.run([copier, "--type", "image/png"], stdin=fd, stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=5, check=True)
        except (OSError, subprocess.SubprocessError) as error:
            raise CaptureError("copy-failed", "이미지를 복사하지 못했습니다. 화면 연결을 확인한 뒤 다시 시도하세요.") from error
    finally:
        os.close(fd)


EDIT_MAX_PIXELS = 16_000_000
EDIT_MAX_BYTES = 64 * 1024 * 1024
EDIT_KINDS = ("rotate-left", "rotate-right", "crop-square", "redact", "outline", "mark-preview")


def edit_signature(info):
    return (info.st_dev, info.st_ino, info.st_mode, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def mark_token(info):
    import hashlib
    return hashlib.sha256(repr(edit_signature(info)).encode("ascii")).hexdigest()


def mark_rectangle(value, size):
    if not isinstance(value, str) or not re.fullmatch(r"(?:0|[1-9][0-9]{0,7})(?:,(?:0|[1-9][0-9]{0,7})){3}", value):
        raise CaptureError("invalid-region", "가릴 영역을 다시 선택하세요.")
    left, top, right, bottom = map(int, value.split(","))
    if not (0 <= left < right <= size[0] and 0 <= top < bottom <= size[1]):
        raise CaptureError("invalid-region", "이미지 안에서 영역을 선택하세요.")
    return left, top, right, bottom


def _clean_rgba(image):
    # The caller exclusively owns this temporary image. RGBA already has
    # the required pixels; convert("RGBA") would copy the entire buffer.
    # Load first: a PNG can populate metadata while decoding its final chunks.
    if image.mode == "RGBA":
        image.load()
    else:
        image = image.convert("RGBA")
    image.info.clear()
    return image


def edit_copy(filename, kind, rectangle=None, expected=None):
    """Preview or create a new private PNG; never replace the selected capture."""
    if (kind not in EDIT_KINDS or (kind in ("redact", "outline")) != (rectangle is not None and expected is not None)
            or (kind not in ("redact", "outline") and (rectangle is not None or expected is not None))):
        raise CaptureError("invalid-options", "편집 방법을 다시 선택하세요.")
    target = Path(filename)
    folder = screenshot_folder()
    if target.parent != folder or not FILENAME.fullmatch(target.name):
        raise CaptureError("invalid-file", "캡처 결과를 다시 선택하세요.")
    if CANCEL_REQUESTED:
        raise CaptureCancelled()
    try:
        from PIL import Image, ImageDraw
    except ImportError as error:
        raise CaptureError("edit-unavailable", "이미지 편집에는 Pillow가 필요합니다.") from error
    try:
        directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except OSError as error:
        raise CaptureError("missing-folder", "캡처 저장 폴더를 확인하세요.") from error
    stage = None
    preview = None
    try:
        try:
            fd = os.open(target.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        except OSError as error:
            raise CaptureError("missing-file", "캡처 파일을 확인하세요.") from error
        with os.fdopen(fd, "rb") as stream:
            before = validate_image(stream.fileno())
            if before.st_size > EDIT_MAX_BYTES:
                raise CaptureError("edit-too-large", "이미지가 너무 큽니다. 외부 편집기를 이용하세요.")
            if kind in ("redact", "outline") and expected != mark_token(before):
                raise CaptureError("invalid-image", "캡처 파일이 변경되었습니다. 미리보기를 다시 열어 주세요.")
            try:
                with Image.open(stream, formats=["PNG"]) as image:
                    if image.width * image.height > EDIT_MAX_PIXELS:
                        raise CaptureError("edit-too-large", "이미지가 너무 큽니다. 외부 편집기를 이용하세요.")
                    if getattr(image, "n_frames", 1) != 1:
                        raise CaptureError("invalid-image", "일반 PNG 캡처만 편집할 수 있습니다.")
                    if kind == "mark-preview":
                        import base64
                        import io
                        width, height = image.size
                        image.thumbnail((320, 320))
                        clean = _clean_rgba(image)
                        data = io.BytesIO()
                        clean.save(data, format="PNG")
                        if data.tell() > 512 * 1024:
                            raise CaptureError("edit-too-large", "미리보기가 너무 큽니다.")
                        preview = {"width": width, "height": height, "png": base64.b64encode(data.getvalue()).decode("ascii"),
                                   "token": mark_token(before)}
                    else:
                        if kind == "crop-square":
                            side = min(image.size)
                            left, top = (image.width - side) // 2, (image.height - side) // 2
                            edited = image.crop((left, top, left + side, top + side))
                        elif kind in ("redact", "outline"):
                            edited = image
                        else:
                            direction = Image.Transpose.ROTATE_90 if kind == "rotate-left" else Image.Transpose.ROTATE_270
                            edited = image.transpose(direction)
                        clean = _clean_rgba(edited)
                        if kind in ("redact", "outline"):
                            box = mark_rectangle(rectangle, clean.size)
                            if kind == "redact":
                                # Replace RGB and alpha, not a translucent overlay.
                                clean.paste((0, 0, 0, 255), box)
                            else:
                                left, top, right, bottom = box
                                thickness = min(max(1, min(clean.size) // 200), max(1, min(right-left, bottom-top) // 2))
                                ImageDraw.Draw(clean).rectangle((left, top, right-1, bottom-1), outline=(255, 213, 0, 255), width=thickness)
                        token = secrets.token_hex(16)
                        name = datetime.now().strftime("marshmallow-%Y%m%d-%H%M%S-") + kind + "-" + token + ".png"
                        temporary = ".marshmallow-edit-" + token + ".tmp"
                        output_fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                                            0o600, dir_fd=directory)
                        stage = temporary
                        with os.fdopen(output_fd, "wb") as output:
                            clean.save(output, format="PNG")
                            output.flush()
                            os.fsync(output.fileno())
                            if os.fstat(output.fileno()).st_size > EDIT_MAX_BYTES:
                                raise CaptureError("edit-too-large", "편집 결과가 너무 큽니다.")
            except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as error:
                raise CaptureError("edit-failed", "이미지를 편집하지 못했습니다. 파일과 저장 공간을 확인하세요.") from error
            if CANCEL_REQUESTED:
                raise CaptureCancelled()
            current = os.stat(target.name, dir_fd=directory, follow_symlinks=False)
            if (edit_signature(before) != edit_signature(os.fstat(stream.fileno()))
                    or edit_signature(before) != edit_signature(current)):
                raise CaptureError("invalid-image", "캡처 파일이 변경되었습니다. 다시 선택하세요.")
            opened_folder, current_folder = os.fstat(directory), folder.stat()
            if (opened_folder.st_dev, opened_folder.st_ino) != (current_folder.st_dev, current_folder.st_ino):
                raise CaptureError("folder-changed", "캡처 저장 폴더가 바뀌었습니다.")
            if preview is not None:
                return preview
            # Publish complete pixels without overwriting an existing name.
            os.link(stage, name, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
            result = folder / name
            return {"file": name, "path": str(result), "folder": str(folder), "url": result.as_uri()}
    finally:
        try:
            if stage is not None:
                os.unlink(stage, dir_fd=directory)
        finally:
            os.close(directory)


def capture_portal():
    if (os.environ.get("MARSHMALLOW_STANDALONE") != "1"
            or os.environ.get("MARSHMALLOW_CAPTURE_BACKEND") != "portal"):
        raise CaptureError("invalid-options", "독립 세션의 Portal 캡처 모드를 먼저 선택하세요.")
    from portal_picker import PortalCancelled, PortalUnavailable
    from portal_capture import save_screenshot
    try:
        return save_screenshot(screenshot_folder, validate_image, lambda: CANCEL_REQUESTED)
    except PortalCancelled as error:
        raise CaptureCancelled() from error
    except PortalUnavailable as error:
        raise CaptureError("unavailable", "실행 중인 Screenshot Portal과 PyGObject를 확인하세요.") from error
    except (ValueError, OSError) as error:
        raise CaptureError("capture-failed", "Portal 캡처를 완료하지 못했습니다.") from error


def main(args):
    if args == ["capture-portal"]:
        return capture_portal()
    if len(args) == 4 and args[0] == "capture-wayland":
        return capture(args[1], args[2], standalone=True, output_name=args[3])
    if len(args) == 3 and args[0] == "capture":
        return capture(args[1], args[2])
    if len(args) == 3 and args[0] == "open":
        return open_result(args[1], args[2])
    if len(args) == 3 and args[0] == "open-path":
        return open_result_path(args[1], args[2])
    if len(args) == 3 and args[0] == "edit-copy":
        return edit_copy(args[1], args[2])
    if len(args) == 5 and args[0] == "edit-copy" and args[2] in ("redact", "outline"):
        return edit_copy(args[1], args[2], args[3], args[4])
    if len(args) == 2 and args[0] == "copy-image":
        return copy_image(args[1])
    raise CaptureError("invalid-options", "알 수 없는 캡처 요청입니다.")


def cancel_signal(_signum, _frame):
    # Never throw between Popen creating a child and returning its handle, or
    # between allocating the private file and remembering its path for cleanup.
    global CANCEL_REQUESTED
    CANCEL_REQUESTED = True


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, cancel_signal)
    signal.signal(signal.SIGINT, cancel_signal)
    try:
        reply = {"ok": True, "value": main(sys.argv[1:])}
        code = 0
    except CaptureCancelled:
        reply = {"ok": False, "cancelled": True, "error": "cancelled", "message": "캡처를 취소했습니다."}
        code = 0
    except CaptureError as error:
        reply = {"ok": False, "error": error.code, "message": str(error)}
        code = 1
    except (OSError, ValueError, subprocess.SubprocessError):
        reply = {"ok": False, "error": "io-error", "message": "저장 폴더와 권한을 확인한 뒤 다시 시도하세요."}
        code = 1
    print(json.dumps(reply, ensure_ascii=False), flush=True)
    sys.exit(code)
