"""Check the optional system surfaces without starting a graphical session."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / "data/plasma/wallpapers/org.marshmallow.lockscreen"
SWITCHER = ROOT / "data/kwin/tabbox/org.marshmallow.switcher"


class SystemSurfaces(unittest.TestCase):
    def test_distributed_originals(self):
        for palette in ("Strawberry", "Cream", "Lavender", "Mint"):
            for direction in ("Landscape", "Portrait"):
                name = f"{palette}-{direction}.svg"
                with self.subTest(name=name):
                    self.assertEqual((ROOT / "art" / name).read_bytes(),
                                     (LOCK / "contents/images" / name).read_bytes())
        for name in ("NanumSquareRoundR.ttf", "LICENSE-NanumSquareRound.txt"):
            with self.subTest(name=name):
                self.assertEqual((ROOT / "typography/rounded" / name).read_bytes(),
                                 (SWITCHER / "contents/fonts" / name).read_bytes())

    def test_user_choices_survive_install_and_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            profile = Path(tmp)
            config = profile / "config"
            config.mkdir()
            settings = {
                "kscreenlockerrc": b"[Greeter]\nWallpaperPlugin=org.kde.image\n",
                "kwinrc": b"[TabBox]\nLayoutName=compact\n",
            }
            for name, contents in settings.items():
                (config / name).write_bytes(contents)
            env = dict(HOME=tmp, PATH=os.defpath, XDG_DATA_HOME=str(profile / "share"),
                       XDG_CONFIG_HOME=str(config), XDG_STATE_HOME=str(profile / "state"),
                       XDG_CACHE_HOME=str(profile / "cache"), TMPDIR=tmp)
            for action in ("install", "remove"):
                subprocess.run([sys.executable, "-B", str(ROOT / "manage.py"), action, "--apply"],
                               env=env, check=True, stdout=subprocess.PIPE)
                self.assertEqual({p.name: p.read_bytes() for p in config.iterdir()}, settings)


if __name__ == "__main__":
    unittest.main()
