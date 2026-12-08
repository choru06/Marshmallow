"""Check the optional system surfaces without starting a graphical session."""
import os
import runpy
import struct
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


BLUR = runpy.run_path(str(ROOT / "companion-shell/blur-capability.py"))
CORNER = runpy.run_path(str(ROOT / "source/rounded_geometry.py"))["round_corner"]
UINT = struct.Struct("=I")
HEADER = struct.Struct("=II")
PROTOCOL = BLUR["PROTOCOL"]


def message(sender, opcode, payload=b""):
    return HEADER.pack(sender, ((8 + len(payload)) << 16) | opcode) + payload


def global_event(name, interface=PROTOCOL, version=1):
    padded = interface.ljust((len(interface) + 3) & ~3, b"\0")
    return message(2, 0, HEADER.pack(name, len(interface)) + padded + UINT.pack(version))


class FakeWayland:
    def __init__(self, chunks):
        self.chunks = iter(chunks)
        self.requests = []
        self.timeout = None

    def settimeout(self, timeout):
        self.timeout = timeout

    def recv(self, _size):
        return next(self.chunks, b"")

    def sendall(self, data):
        self.requests.append(data)


registry_done = message(3, 0, UINT.pack(1))


class BlurProtocolTests(unittest.TestCase):
    def test_no_global_and_unsupported_version(self):
        connection = FakeWayland([global_event(10, b"wl_compositor\0", 6),
                                  global_event(11, version=0)])
        emitted = []
        with self.assertRaisesRegex(ValueError, "Invalid or oversized Wayland registry"):
            BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0])
        self.assertEqual(connection.requests,
                         [message(1, 1, UINT.pack(2)), message(1, 0, UINT.pack(3))])

    def test_fragmented_messages_duplicate_caps_and_disconnect(self):
        data = (registry_done + global_event(42, version=5) + message(4, 0, UINT.pack(3))
                + message(4, 0, UINT.pack(1)) + message(4, 0, UINT.pack(2))
                + message(4, 0, UINT.pack(1)))
        connection = FakeWayland([data[i:i + 3] for i in range(0, len(data), 3)])
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0, 1, 0])
        bind = connection.requests[2]
        self.assertEqual(HEADER.unpack_from(bind)[0], 2)
        self.assertEqual(HEADER.unpack_from(bind, 8), (42, len(PROTOCOL)))
        self.assertEqual(HEADER.unpack_from(bind, len(bind) - 8), (1, 4))

    def test_removed_manager_rebinds_already_advertised_alternative(self):
        data = (registry_done + global_event(42) + global_event(43) + message(4, 0, UINT.pack(1))
                + message(2, 1, UINT.pack(42)) + message(4, 0, UINT.pack(1))
                + message(5, 0, UINT.pack(1)))
        connection = FakeWayland([data])
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0, 1, 0])
        self.assertEqual(connection.requests[3], message(4, 0))
        self.assertEqual(HEADER.unpack_from(connection.requests[4], 8)[0], 43)
        self.assertEqual(HEADER.unpack_from(connection.requests[4], len(connection.requests[4]) - 8), (1, 5))

    def test_removal_of_unbound_global_does_not_clear_current_manager(self):
        data = (registry_done + global_event(42) + global_event(43) + message(4, 0, UINT.pack(1))
                + message(2, 1, UINT.pack(43)))
        connection = FakeWayland([data])
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0])
        self.assertEqual(len(connection.requests), 3)

    def test_malformed_event_fails_closed(self):
        for bad in (HEADER.pack(3, 4 << 16), message(4, 0), message(2, 1),
                    message(2, 0, HEADER.pack(44, 999))):
            with self.subTest(bad=bad):
                connection = FakeWayland([registry_done + global_event(42) + message(4, 0, UINT.pack(1)) + bad])
                emitted = []
                with self.assertRaises((ValueError, struct.error)):
                    BLUR["watch_connection"](connection, emitted.append)
                self.assertEqual(emitted, [0, 1, 0])

    def test_truncated_message_fails_closed(self):
        connection = FakeWayland([registry_done + global_event(42) + message(4, 0, UINT.pack(1)) + message(4, 0, UINT.pack(0))[:9]])
        emitted = []
        with self.assertRaises(ValueError):
            BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0])

    def test_fatal_display_error_stops_processing(self):
        connection = FakeWayland([registry_done + global_event(42) + message(4, 0, UINT.pack(1))
                                  + message(1, 0) + message(4, 0, UINT.pack(1))])
        emitted = []
        BLUR["watch_connection"](connection, emitted.append)
        self.assertEqual(emitted, [0, 1, 0])


class WindowReportTests(unittest.TestCase):
    def test_window_reports_are_bounded_and_unambiguous(self):
        decode = runpy.run_path(str(ROOT / "companion-shell/window-state/windowstate.py"))["decode_report"]
        valid = '{"screens":{"DP-1":{"maximized":true,"fullscreen":false,"windows":1}}}'
        self.assertEqual(decode(valid)["screens"]["DP-1"]["windows"], 1)
        for bad in ('{"screens":{},"screens":{}}',
                    valid.replace('"windows":1', '"windows":true'),
                    valid.replace('"windows":1', '"windows":0'),
                    valid.replace('"maximized":true,"fullscreen":false,"windows":1',
                                  '"maximized":false,"fullscreen":true,"windows":0'),
                    valid.replace('"windows":1', '"windows":1,"windows":2'),
                    '{"screens":{},"unused":"' + '한' * 24000 + '"}',
                    '[' * 2000 + '0' + ']' * 2000,
                    'not json'):
            with self.subTest(length=len(bad)):
                self.assertIsNone(decode(bad))


class CornerGeometryTests(unittest.TestCase):
    def test_invalid_radii_rejected(self):
        for value in (-1, float("nan"), float("inf"), -float("inf")):
            for radii in ((value,), (10, value), (value, 10)):
                with self.subTest(radii=radii), self.assertRaises(ValueError):
                    CORNER(*radii)

    def test_degenerate_and_subpixel_radii_have_no_negative_zero(self):
        self.assertEqual(CORNER(0), "c 0,0 0,0 0,0 c 0,0 0,0 0,0")
        self.assertEqual(CORNER(0.0000001), CORNER(0))
        self.assertNotIn(",-0 ", CORNER(0, 0))


if __name__ == "__main__":
    unittest.main()
