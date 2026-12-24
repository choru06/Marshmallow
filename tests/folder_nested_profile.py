# SPDX-License-Identifier: MIT
"""An isolated Exec-only directory default that forwards to the actual bundled Files."""
import os
from pathlib import Path
import shlex


def configure_manager(work, env, bundle):
    """Use only the disposable profile. Never change the invoking user's defaults."""
    work = work.resolve()
    data = Path(env["XDG_DATA_HOME"]).resolve()
    config = Path(env["XDG_CONFIG_HOME"]).resolve()
    if any(work not in path.parents for path in (data, config, Path(env["HOME"]).resolve())):
        raise ValueError("the folder test needs private HOME and XDG roots")
    tools = work / "manager-bin"
    tools.mkdir()
    witness = tools / "mm-folder-witness"
    # One NUL-framed record per call, including argc. Desktop %f supplies
    # a local path, not a shell fragment or a URI, even for a non-ASCII HOME.
    witness.write_text(
        "#!/bin/sh\nset -eu\n"
        f"printf '%s\\0' \"$#\" \"$@\" >> {shlex.quote(str(work / 'manager.argv'))}\n"
        f"cd -- {shlex.quote(str(bundle.resolve()))}\n"
        'exec python3 -E -s -B -m apps.native files -- "$@"\n', encoding="utf-8")
    witness.chmod(0o700)
    env["PATH"] = str(tools) + os.pathsep + env["PATH"]
    entry = "org.example.FolderWitness.desktop"
    apps = data / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    config.mkdir(parents=True, exist_ok=True)
    with (apps / entry).open("x", encoding="utf-8") as desktop:
        desktop.write("[Desktop Entry]\nType=Application\nName=Configured Files\n"
                      "MimeType=inode/directory;\nExec=mm-folder-witness %f\n")
    with (config / "mimeapps.list").open("x", encoding="utf-8") as mime:
        mime.write(f"[Default Applications]\ninode/directory={entry};\n")


def check_receipt(work, env, *, configured=True):
    log = work / "manager.argv"
    if configured:
        expected = b"1\0" + os.fsencode(Path(env["HOME"]).resolve()) + b"\0"
        if not log.is_file() or log.read_bytes() != expected:
            raise ValueError("expected exactly one configured manager call with HOME")
    elif log.exists():
        raise ValueError("the fallback unexpectedly ran the configured manager")
