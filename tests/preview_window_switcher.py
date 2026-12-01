#!/usr/bin/env python3
"""KWin의 창 전환기 설정 미리보기를 독립 Wayland 세션에서 확인합니다."""

import argparse
from itertools import combinations
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


SWITCHER = "org.marshmallow.switcher"
WIDTH, HEIGHT = 1024, 720


def wait_for(check, description):
    deadline = time.monotonic() + 12
    while not check():
        if time.monotonic() > deadline:
            raise RuntimeError(f"{description} 대기 시간이 지났습니다.")
        time.sleep(0.1)


def stop_child(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def has_four_previews(pixels):
    """Check distinct picture interiors across the KCM's four-column sample scene."""
    if len(pixels) != WIDTH * HEIGHT:
        return False
    patches = []
    patch_width, patch_height = 72, 60
    for column in range(4):
        x = WIDTH * (2 * column + 1) // 8 - patch_width // 2
        y = (HEIGHT - patch_height) // 2
        rows = [pixels[(y+i)*WIDTH+x:(y+i)*WIDTH+x+patch_width] for i in range(patch_height)]
        # A window image contains detail in both directions; a flat card
        # or a single row of text can change only a small part of this region.
        horizontal = sum(abs(a-b) > 7 for row in rows for a, b in zip(row, row[1:]))
        vertical = sum(abs(a-b) > 7 for top, bottom in zip(rows, rows[1:]) for a, b in zip(top, bottom))
        if min(horizontal, vertical) < 150:
            return False
        patches.append(b"".join(rows))
    return all(sum(abs(a-b) for a, b in zip(first, second)) > len(first) * 6
               for first, second in combinations(patches, 2))


def run_preview(work_dir, helper, package):
    with tempfile.TemporaryDirectory(dir=work_dir, prefix="kwin-preview-") as folder, ExitStack() as children:
        root = Path(folder).resolve()
        for name in ("home", "data", "config", "config-dirs", "cache", "state", "runtime", "temp"):
            (root / name).mkdir(mode=0o700)
        # Linux UNIX sockets have a small path limit. This descriptor keeps the
        # socket names short, even when the chosen working directory is long.
        directory_fd = os.open(root / "runtime", os.O_PATH | os.O_DIRECTORY)
        children.callback(os.close, directory_fd)
        short = f"/proc/{os.getpid()}/fd/{directory_fd}"
        env = {
            "PATH": os.defpath, "LANG": "C.UTF-8", "HOME": str(root / "home"),
            "XDG_CONFIG_HOME": str(root / "config"), "XDG_CONFIG_DIRS": str(root / "config-dirs"),
            "XDG_DATA_HOME": str(root / "data"), "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
            "XDG_STATE_HOME": str(root / "state"), "XDG_CACHE_HOME": str(root / "cache"),
            "XDG_RUNTIME_DIR": short, "TMPDIR": str(root / "temp"),
            "XDG_SESSION_TYPE": "wayland", "XDG_CURRENT_DESKTOP": "KDE", "KDE_SESSION_VERSION": "6",
            "DBUS_SESSION_BUS_ADDRESS": f"unix:path={short}/bus",
            "DBUS_SYSTEM_BUS_ADDRESS": f"unix:path={short}/unused-system",
            "WAYLAND_DISPLAY": "wayland-preview", "LIBGL_ALWAYS_SOFTWARE": "1",
        }
        (root / "config/spectaclerc").write_text("[General]\nConfigVersion=2\n")
        installed = root / "data/kwin/tabbox" / SWITCHER
        shutil.copytree(package / "data/kwin/tabbox" / SWITCHER, installed)

        def run(args, **kwargs):
            return subprocess.run(args, env=env, cwd=root, timeout=12, **kwargs)

        def start(args, logfile):
            log = children.enter_context((root / logfile).open("wb"))
            child = subprocess.Popen(args, cwd=root, env=env, stdout=log, stderr=log)
            children.callback(stop_child, child)
            return child

        def capture(name):
            path = root / (name + ".png")
            run(["spectacle", "--background", "--nonotify", "--fullscreen", "--output", str(path)],
                check=True, capture_output=True)
            return path

        start(["dbus-daemon", "--session", "--nofork", "--nopidfile",
               "--address=" + env["DBUS_SESSION_BUS_ADDRESS"]], "bus.log")
        wait_for(lambda: (root / "runtime/bus").is_socket(), "전용 D-Bus")
        run(["kpackagetool6", "--type", "KWin/WindowSwitcher", "--show", SWITCHER],
            check=True, capture_output=True)
        compositor = start(["kwin_wayland", "--virtual", "--width", str(WIDTH), "--height", str(HEIGHT),
                            "--socket", env["WAYLAND_DISPLAY"], "--no-lockscreen",
                            "--no-global-shortcuts"], "kwin.log")
        env["QT_QPA_PLATFORM"] = "wayland"
        wait_for(lambda: (root / "runtime" / env["WAYLAND_DISPLAY"]).is_socket(), "가상 Wayland 출력")

        def compositor_ready():
            if compositor.poll() is not None:
                raise RuntimeError((root / "kwin.log").read_text(errors="replace"))
            args = ["qdbus6", "org.kde.KWin", "/KWin", "org.kde.KWin.supportInformation"]
            return run(args, capture_output=True).returncode == 0

        wait_for(compositor_ready, "가상 KWin")
        baseline = capture("before")
        # The KWin settings module sets this for the preview helper on Wayland.
        env["QT_WAYLAND_DISABLE_FIXED_POSITIONS"] = "1"
        preview = start([helper, str(installed / "contents/ui/main.qml")], "preview.log")

        def panel_visible():
            if preview.poll() is not None:
                raise RuntimeError((root / "preview.log").read_text(errors="replace"))
            current = capture("panel")
            diff = run(["magick", "compare", "-metric", "AE", str(baseline), str(current), "null:"],
                       capture_output=True, text=True)
            if diff.returncode not in (0, 1):
                raise RuntimeError(diff.stderr.strip())
            # A visible list changes many more pixels than the compositor cursor.
            if preview.poll() is not None or float(diff.stderr.split()[0]) <= 48 * 48:
                return False
            gray = run(["magick", str(current), "-colorspace", "Gray", "-depth", "8", "gray:-"],
                       check=True, capture_output=True).stdout
            return has_four_previews(gray)

        wait_for(panel_visible, "서로 다른 네 창의 미리보기 렌더링")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("work_dir", type=Path, help="임시 프로필을 만들 작업 디렉터리")
    parser.add_argument("--preview-program", type=Path, help="배포판의 kwin-tabbox-preview 경로")
    args = parser.parse_args()
    if not args.work_dir.is_dir():
        parser.error("작업 디렉터리가 있어야 합니다.")
    candidates = [Path("/usr/lib/kwin-tabbox-preview"), Path("/usr/libexec/kwin-tabbox-preview"),
                  *Path("/usr/lib").glob("*/libexec/kwin-tabbox-preview")]
    if location := shutil.which("kwin-tabbox-preview"):
        candidates.insert(0, Path(location))
    helper = args.preview_program or next((p for p in candidates if os.access(p, os.X_OK)), None)
    if not helper or not os.access(helper, os.X_OK):
        parser.error("KWin 설정 미리보기 실행 파일의 위치를 --preview-program으로 지정해 주세요.")
    for command in ("kwin_wayland", "qdbus6", "spectacle", "kpackagetool6", "dbus-daemon", "magick"):
        if not shutil.which(command, path=os.defpath):
            parser.error(f"실행 파일이 필요합니다. {command}")
    package = Path(__file__).resolve().parents[1]
    try:
        run_preview(args.work_dir, str(helper.resolve()), package)
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(str(error))
    print("KWin 패키지 검색과 공식 설정의 네 창 미리보기 동시 렌더링을 확인했습니다.")


if __name__ == "__main__":
    main()
