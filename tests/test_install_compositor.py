# SPDX-License-Identifier: MIT
"""install_compositor.py 테스트. 호스트 파일을 건드리지 않고 Cargo 도 실행하지 않습니다."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
from pathlib import Path
import tempfile
import unittest
from unittest import mock

MODULE_PATH = Path(__file__).resolve().parents[1] / "companion-shell" / "standalone" / "install_compositor.py"
spec = importlib.util.spec_from_file_location("install_compositor", MODULE_PATH)
ic = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ic)


def run(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = ic.main(argv)
    return code, out.getvalue(), err.getvalue()


class ParseRustcTest(unittest.TestCase):
    def test_valid(self):
        v = ic.parse_rustc_version("rustc 1.82.0 (f6e511eec 2024-10-15)")
        self.assertEqual(v, (1, 82, 0))
        self.assertTrue(ic.rustc_ok(v))

    def test_minimum_exact(self):
        self.assertTrue(ic.rustc_ok(ic.parse_rustc_version("rustc 1.80.1 (3f5fd8dd4 2024-08-06)")))

    def test_old_rejected(self):
        self.assertFalse(ic.rustc_ok(ic.parse_rustc_version("rustc 1.79.0 (129f3b996 2024-06-10)")))

    def test_nightly_and_beta(self):
        self.assertEqual(ic.parse_rustc_version("rustc 1.83.0-nightly (abc123 2024-09-01)"), (1, 83, 0))
        self.assertEqual(ic.parse_rustc_version("rustc 1.81.0-beta.3 (def456 2024-08-20)"), (1, 81, 0))
        self.assertTrue(ic.rustc_ok((1, 83, 0)))

    def test_garbage(self):
        self.assertIsNone(ic.parse_rustc_version("no version here"))
        self.assertFalse(ic.rustc_ok(None))


class CheckTest(unittest.TestCase):
    def patched(self, command=True, rustc=(True, (1, 82, 0), "rustc 1.82.0"), pkg=True):
        return mock.patch.multiple(
            ic,
            probe_command=lambda name: command if not callable(command) else command(name),
            probe_rustc=lambda: rustc,
            probe_pkg_config=lambda module: pkg,
            probe_drm=lambda: {"card": ["card0"], "render": ["renderD128"]},
            probe_seat=lambda: ["seatd"],
        )

    def test_json_schema_all_ok(self):
        with self.patched():
            code, out, _ = run(["check", "--json"])
        self.assertEqual(code, 0)
        data = json.loads(out)
        self.assertEqual(set(data), {"version", "min_rustc", "ok", "build", "runtime", "install_hints"})
        self.assertTrue(data["ok"])
        self.assertEqual(data["min_rustc"], "1.80.1")
        names = {i["name"] for i in data["build"]}
        self.assertTrue({"cargo", "rustc", "pkg-config", "libseat", "libdrm", "gbm", "libinput",
                         "xkbcommon", "egl", "libudev"} <= names)
        runtime = {i["name"]: i for i in data["runtime"]}
        for name in ("qs", "python3", "busctl"):
            self.assertTrue(runtime[name]["required"])
        for name in ("xwayland-satellite", "grim", "gammastep/wlsunset", "fcitx5",
                     "xdg-desktop-portal-wlr", "wpctl", "brightnessctl", "playerctl"):
            self.assertFalse(runtime[name]["required"])
        for entry in data["build"] + data["runtime"]:
            self.assertEqual(set(entry), {"name", "ok", "required", "detail"})

    def test_missing_required_fails_with_hints(self):
        with self.patched(command=lambda n: n != "qs", pkg=False):
            code, out, _ = run(["check", "--json"])
        self.assertEqual(code, 1)
        data = json.loads(out)
        self.assertFalse(data["ok"])
        self.assertTrue(all(k in data["install_hints"] for k in ("arch", "fedora", "debian")))
        self.assertIn("quickshell", data["install_hints"]["arch"])
        self.assertIn("libinput-dev", data["install_hints"]["debian"])

    def test_old_rustc_fails(self):
        with self.patched(rustc=(True, (1, 79, 0), "rustc 1.79.0")):
            code, _, _ = run(["check", "--json"])
        self.assertEqual(code, 1)

    def test_missing_recommended_still_passes(self):
        required = {"cargo", "pkg-config", "qs", "python3", "busctl"}
        with self.patched(command=lambda n: n in required):
            code, out, _ = run(["check"])
        self.assertEqual(code, 0)
        self.assertIn("필수", out)
        self.assertIn("권장", out)


class InstallBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.root = root
        self.prefix = root / "prefix"
        self.xdg = root / "xdg"
        self.comp = root / "src" / "marshmallow-compositor"
        self.daemon = root / "src" / "marshmallow-daemon"
        self.comp.parent.mkdir()
        self.comp.write_bytes(b"fake-compositor")
        self.daemon.write_bytes(b"fake-daemon")
        env = mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.xdg)})
        env.start()
        self.addCleanup(env.stop)
        self.config = self.xdg / "marshmallow" / "compositor.toml"

    def install(self, *extra):
        return run(["install", "--skip-build", "--prefix", str(self.prefix),
                    "--compositor-bin", str(self.comp), "--daemon-bin", str(self.daemon), *extra])


class InstallTest(InstallBase):
    def test_install_creates_files(self):
        code, out, err = self.install()
        self.assertEqual(code, 0, err)
        bindir = self.prefix / "bin"
        for name in ("marshmallow-compositor", "marshmallow-daemon", "marshmallow-session"):
            self.assertTrue((bindir / name).is_file(), name)
        self.assertEqual((bindir / "marshmallow-compositor").read_bytes(), b"fake-compositor")
        share = self.prefix / "share" / "marshmallow-compositor"
        desktop = (share / "marshmallow.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=%s --native" % (bindir / "marshmallow-session").as_posix(), desktop)
        self.assertIn("TryExec=", desktop)
        self.assertIn("DesktopNames=marshmallow", desktop)
        manifest = json.loads((share / "install-manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"], ic.VERSION)
        self.assertTrue(manifest["timestamp"])
        self.assertEqual(len(manifest["files"]), 6)
        self.assertIn((bindir / "marshmallow-msg").as_posix(),
                      [Path(f).as_posix() for f in manifest["files"]])
        self.assertIn((share / "marshmallow-portals.conf").as_posix(),
                      [Path(f).as_posix() for f in manifest["files"]])
        self.assertIn("ScreenCast=wlr", (share / "marshmallow-portals.conf").read_text(encoding="utf-8"))
        self.assertFalse(any("compositor.toml" in f for f in manifest["files"]))
        self.assertIn("--nested", out)
        self.assertIn("--allow-active-takeover", out)
        self.assertIn("sudo install -Dm644", out)

    def test_session_wrapper_pins_shell_dir(self):
        self.install()
        text = (self.prefix / "bin" / "marshmallow-session").read_text(encoding="utf-8")
        self.assertIn("MARSHMALLOW_SHELL_DIR", text)
        self.assertIn("companion-shell", text)
        self.assertIn("marshmallow-compositor", text)

    def test_session_wrapper_exports_daemon_default(self):
        self.install()
        text = (self.prefix / "bin" / "marshmallow-session").read_text(encoding="utf-8")
        daemon = (self.prefix / "bin" / "marshmallow-daemon").as_posix()
        self.assertIn('[ -n "${MARSHMALLOW_DAEMON:-}" ] || MARSHMALLOW_DAEMON=%s' % ic.sh_quote(daemon), text)
        self.assertIn("export MARSHMALLOW_SHELL_DIR MARSHMALLOW_COMPOSITOR_BIN MARSHMALLOW_DAEMON", text)

    def test_msg_wrapper_invokes_installed_compositor(self):
        self.prefix = self.root / "prefix ' quoted"
        self.assertEqual(self.install()[0], 0)
        wrapper = self.prefix / "bin" / "marshmallow-msg"
        self.assertTrue(wrapper.is_file())
        if os.name == "posix":
            self.assertTrue(os.access(wrapper, os.X_OK))
            self.assertEqual(wrapper.stat().st_mode & 0o777, 0o755)
        text = wrapper.read_text(encoding="utf-8")
        compositor = (self.prefix / "bin" / "marshmallow-compositor").as_posix()
        self.assertTrue(text.startswith("#!/bin/sh\n"))
        self.assertIn("exec %s msg \"$@\"\n" % ic.sh_quote(compositor), text)

    def test_starter_config_wave4_defaults_are_valid_toml(self):
        import tomllib
        self.install()
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("marshmallow-msg", text)
        data = tomllib.loads(text)
        self.assertIs(data["focus_follows_mouse"], False)
        self.assertEqual(data["appearance"]["background_color"], "#1F1A24")
        self.assertEqual(data["appearance"]["inactive_opacity"], 1.0)
        self.assertEqual(data["cursor"]["size"], 24)
        self.assertNotIn("theme", data["cursor"])
        self.assertIs(data["default_bindings"], True)

    def test_starter_config_enables_modern_visual_defaults(self):
        import tomllib
        self.assertEqual(self.install()[0], 0)
        data = tomllib.loads(self.config.read_text(encoding="utf-8"))
        expected = {
            "blur_enabled": True, "blur_radius": 12, "blur_passes": 3,
            "blur_noise": 0.02, "blur_saturation": 1.12, "blur_brightness": 1.04,
            "blur_layer_surfaces": True, "inner_gap": 0, "outer_gap": 0,
            "corner_radius": 12,
            "shadow_enabled": True, "shadow_radius": 24, "shadow_offset_y": 8,
            "shadow_opacity": 0.24, "shadow_color": "#231820",
            "dim_behind_modal": True, "modal_dim_strength": 0.28,
        }
        for key, value in expected.items():
            with self.subTest(key=key):
                self.assertEqual(data["appearance"].get(key), value)
        self.assertEqual(data.get("window_animation_ms"), 160)
        self.assertEqual(data.get("workspace_animation_ms"), 220)

    def test_portal_config_seeded_only_when_absent(self):
        user = self.xdg / "xdg-desktop-portal" / "marshmallow-portals.conf"
        share = self.prefix / "share" / "marshmallow-compositor" / "marshmallow-portals.conf"
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(user.read_text(encoding="utf-8"), share.read_text(encoding="utf-8"))
        self.assertIn("[preferred]\ndefault=gtk\n", user.read_text(encoding="utf-8"))
        user.write_text("# mine\n", encoding="utf-8")
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(user.read_text(encoding="utf-8"), "# mine\n")

    @unittest.skipUnless(os.name == "posix", "requires a POSIX shell launcher")
    def test_session_exec_inherits_the_installed_daemon_outside_path(self):
        # A display manager may not include a custom prefix in PATH.
        self.prefix = self.root / "prefix ' with spaces"
        self.comp.write_text("#!/bin/sh\nprintf '%s\\n' \"$MARSHMALLOW_DAEMON\"\n", encoding="utf-8")
        self.assertEqual(self.install()[0], 0)
        launcher = self.prefix / "bin" / "marshmallow-session"
        expected = self.prefix / "bin" / "marshmallow-daemon"
        env = dict(os.environ)
        for name in ("MARSHMALLOW_DAEMON", "MARSHMALLOW_COMPOSITOR_BIN", "MARSHMALLOW_SHELL_DIR"):
            env.pop(name, None)
        env["PATH"] = "/usr/bin:/bin"
        for supplied in (None, "", str(self.root / "explicit daemon")):
            with self.subTest(supplied=supplied):
                if supplied is not None:
                    env["MARSHMALLOW_DAEMON"] = supplied
                process = subprocess.run([str(launcher), "--nested", "--no-xwayland"],
                                         env=env, capture_output=True, text=True, timeout=5)
                self.assertEqual(process.returncode, 0, process.stderr)
                self.assertEqual(process.stdout.strip(), supplied or str(expected))
        env.pop("MARSHMALLOW_DAEMON", None)
        checked = subprocess.run([str(launcher), "--check"], env=env,
                                 capture_output=True, text=True, timeout=5)
        self.assertIn("required: marshmallow-daemon: " + str(expected), checked.stdout)

    def test_starter_config_created(self):
        self.install()
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("default_bindings = true", text)
        self.assertIn("[input]", text)
        self.assertIn("tap_to_click = true", text)
        self.assertIn("[appearance]", text)
        self.assertIn("#F4B6C2", text)
        self.assertIn("super_tap_command", text)
        self.assertIn("natural_scroll = true", text)
        self.assertIn("Super+Shift+E", text)
        self.assertIn("Super+Shift+R", text)

    def test_existing_config_never_overwritten(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text("# mine\n", encoding="utf-8")
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(self.install("--with-default-config")[0], 0)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "# mine\n")

    def test_concurrent_config_creator_wins_at_publication(self):
        real_link = os.link
        def create_first(source, destination):
            self.assertEqual(Path(destination), self.config)
            self.config.write_text("# concurrent user config\n", encoding="utf-8")
            real_link(source, destination)
        with mock.patch.object(ic.os, "link", side_effect=create_first):
            code, out, err = self.install()
        self.assertEqual(code, 0, err)
        self.assertIn("기존 설정 유지", out)
        self.assertEqual(self.config.read_text(), "# concurrent user config\n")
        self.assertEqual(list(self.config.parent.glob(".compositor.toml.*")), [])

    def test_existing_dangling_config_symlink_is_not_replaced(self):
        self.config.parent.mkdir(parents=True)
        target = self.root / "not-yet-created-config"
        self.config.symlink_to(target)
        self.assertEqual(self.install()[0], 0)
        self.assertTrue(self.config.is_symlink())
        self.assertEqual(self.config.readlink(), target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.config.parent.glob(".compositor.toml.*")), [])

    def test_failed_config_publication_never_leaves_partial_file(self):
        self.config.parent.mkdir(parents=True)
        with mock.patch.object(ic.os, "link", side_effect=PermissionError("injected")):
            with self.assertRaises(PermissionError):
                ic.publish_new_config(self.config, b"complete")
        self.assertFalse(self.config.exists())
        self.assertEqual(list(self.config.parent.glob(".compositor.toml.*")), [])

    def test_missing_binary_fails_without_writing(self):
        self.comp.unlink()
        code, _, err = self.install()
        self.assertEqual(code, 1)
        self.assertIn("marshmallow-compositor", err)
        self.assertFalse(self.prefix.exists())


class UninstallTest(InstallBase):
    def test_uninstall_removes_only_manifest_files(self):
        self.install()
        self.config.write_text("# user\n", encoding="utf-8")
        unrelated = self.prefix / "bin" / "other-tool"
        unrelated.write_text("keep", encoding="utf-8")
        code, _, err = run(["uninstall", "--prefix", str(self.prefix)])
        self.assertEqual(code, 0, err)
        bindir = self.prefix / "bin"
        for name in ("marshmallow-compositor", "marshmallow-daemon", "marshmallow-session",
                     "marshmallow-msg"):
            self.assertFalse((bindir / name).exists())
        share = self.prefix / "share" / "marshmallow-compositor"
        self.assertFalse((share / "marshmallow.desktop").exists())
        self.assertFalse((share / "install-manifest.json").exists())
        self.assertTrue(unrelated.exists())
        self.assertEqual(self.config.read_text(encoding="utf-8"), "# user\n")
        self.assertFalse((share / "marshmallow-portals.conf").exists())

    def test_uninstall_preserves_user_portal_config(self):
        self.install()
        user = self.xdg / "xdg-desktop-portal" / "marshmallow-portals.conf"
        self.assertTrue(user.is_file())
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertTrue(user.is_file())

    def test_uninstall_without_manifest(self):
        code, _, err = run(["uninstall", "--prefix", str(self.prefix)])
        self.assertEqual(code, 1)
        self.assertIn("매니페스트", err)

    def test_rejects_paths_outside_prefix(self):
        self.install()
        victim = self.root / "victim.txt"
        victim.write_text("precious", encoding="utf-8")
        manifest_path = self.prefix / "share" / "marshmallow-compositor" / "install-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"].append(str(victim))
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        code, _, err = run(["uninstall", "--prefix", str(self.prefix)])
        self.assertEqual(code, 1)
        self.assertIn("prefix 밖", err)
        self.assertTrue(victim.exists())
        # 아무것도 지우기 전에 중단해야 한다.
        self.assertTrue((self.prefix / "bin" / "marshmallow-compositor").exists())

    def test_manifest_cannot_delete_unrelated_prefix_file(self):
        self.assertEqual(self.install()[0], 0)
        unrelated = self.prefix / "bin" / "other-tool"
        unrelated.write_text("keep")
        manifest_path = self.prefix / "share" / ic.SHARE_NAME / ic.MANIFEST_NAME
        manifest = json.loads(manifest_path.read_text())
        manifest["files"][0] = str(unrelated)
        manifest_path.write_text(json.dumps(manifest))
        self.assertEqual(run(["uninstall","--prefix",str(self.prefix)])[0], 1)
        self.assertEqual(unrelated.read_text(), "keep")
        self.assertTrue((self.prefix / "bin" / "marshmallow-compositor").exists())
        self.assertTrue(manifest_path.exists())

    def test_symlinked_parent_is_rejected_before_any_deletion(self):
        self.assertEqual(self.install()[0], 0)
        bindir = self.prefix / "bin"
        moved = self.prefix / "other-bin"
        bindir.rename(moved)
        bindir.symlink_to(moved, target_is_directory=True)
        manifest_path = self.prefix / "share" / ic.SHARE_NAME / ic.MANIFEST_NAME
        self.assertEqual(run(["uninstall","--prefix",str(self.prefix)])[0], 1)
        self.assertTrue((moved / "marshmallow-compositor").exists())
        self.assertTrue(manifest_path.exists())

    def test_partial_unlink_failure_preserves_manifest_and_retry(self):
        self.assertEqual(self.install()[0], 0)
        manifest_path = self.prefix / "share" / ic.SHARE_NAME / ic.MANIFEST_NAME
        before = manifest_path.read_bytes()
        real_unlink = os.unlink
        def failing(name, *args, **kwargs):
            if name == "marshmallow-daemon":
                raise PermissionError("injected")
            return real_unlink(name,*args,**kwargs)
        with mock.patch.object(ic.os,"unlink",side_effect=failing):
            code, _, _ = run(["uninstall","--prefix",str(self.prefix)])
        self.assertEqual(code,1)
        self.assertEqual(manifest_path.read_bytes(),before)
        self.assertFalse((self.prefix / "bin" / "marshmallow-compositor").exists())
        self.assertTrue((self.prefix / "bin" / "marshmallow-daemon").exists())
        self.assertEqual(run(["uninstall","--prefix",str(self.prefix)])[0],0)
        self.assertFalse(manifest_path.exists())

    def test_manifest_fifo_and_symlink_are_rejected(self):
        self.assertEqual(self.install()[0],0)
        manifest_path = self.prefix / "share" / ic.SHARE_NAME / ic.MANIFEST_NAME
        manifest_path.unlink()
        os.mkfifo(manifest_path)
        self.assertEqual(run(["uninstall","--prefix",str(self.prefix)])[0],1)
        manifest_path.unlink()
        other = self.root / "other.json"
        other.write_text("{}")
        manifest_path.symlink_to(other)
        self.assertEqual(run(["uninstall","--prefix",str(self.prefix)])[0],1)
        self.assertTrue(other.exists())
        self.assertTrue((self.prefix / "bin" / "marshmallow-compositor").exists())

    def test_rejects_dotdot_traversal(self):
        self.install()
        victim = self.root / "victim2.txt"
        victim.write_text("precious", encoding="utf-8")
        manifest_path = self.prefix / "share" / "marshmallow-compositor" / "install-manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["files"].append("../victim2.txt")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        code, _, _ = run(["uninstall", "--prefix", str(self.prefix)])
        self.assertEqual(code, 1)
        self.assertTrue(victim.exists())


if __name__ == "__main__":
    unittest.main()
