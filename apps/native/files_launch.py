"""Open the standalone session's home folder without changing associations."""
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    # Qt can report success as soon as the external opener starts. Wait for
    # its actual result here, outside the shell's event loop.
    opener = shutil.which("gio")
    command = [opener, "open"] if opener else ["xdg-open"]
    try:
        result = subprocess.run([*command, str(Path.home())], stdin=subprocess.DEVNULL)
    except OSError:
        pass
    else:
        if result.returncode == 0:
            return 0

    # A direct Files launch never delegates back to the desktop handler.
    from .__main__ import main as run_native
    return run_native(["files"])


if __name__ == "__main__":
    sys.exit(main())
