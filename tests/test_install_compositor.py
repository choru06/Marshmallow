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
    def test_native_runtime_only_does_not_require_rust_but_needs_drm_and_seat(self):
        with self.patched(command=lambda name: name in ic.REQUIRED_COMMANDS, pkg=False), \
                mock.patch.object(ic, "probe_rustc", side_effect=AssertionError("no toolchain probe")):
            code, out, _ = run(["check", "--runtime-only", "--native", "--json"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(out)["build"], [])
            for cards, render, seat, missing in [
                ([], ["renderD128"], ["seatd"], "/dev/dri/card*"),
                (["card1"], [], ["systemd-logind"], "/dev/dri/renderD*"),
                (["card1"], ["renderD128"], [], "seatd/logind"),
            ]:
                with self.subTest(missing=missing), \
                        mock.patch.object(ic, "probe_drm", return_value={"card": cards, "render": render}), \
                        mock.patch.object(ic, "probe_seat", return_value=seat):
                    code, out, _ = run(["check", "--runtime-only", "--native", "--json"])
                    self.assertEqual(code, 1)
                    self.assertEqual([row["name"] for row in json.loads(out)["runtime"]
                                      if row["required"] and not row["ok"]], [missing])
                    self.assertEqual(run(["check", "--runtime-only"])[0], 0)

    def test_native_build_checks_wayland_and_pixman(self):
        with self.patched(), mock.patch.object(ic, "probe_pkg_config",
                                              side_effect=lambda name: name not in ("wayland-server", "pixman-1")):
            code, out, _ = run(["check", "--native", "--json"])
        self.assertEqual(code, 1)
        hints = json.loads(out)["install_hints"]
        self.assertIn("libwayland-dev", hints["debian"])
        self.assertIn("pixman", hints["arch"])

    def test_missing_libdrm_pc_does_not_block_the_gbm_build(self):
        with self.patched(), mock.patch.object(ic, "probe_pkg_config", side_effect=lambda name: name != "libdrm"):
            code, out, _ = run(["check", "--native", "--json"])
        self.assertEqual(code, 0)
        entry = next(i for i in json.loads(out)["build"] if i["name"] == "libdrm")
        self.assertFalse(entry["ok"])
        self.assertFalse(entry["required"])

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

    def test_missing_xwayland_explains_x11_apps(self):
        required = {"cargo", "pkg-config", "qs", "python3", "busctl"}
        with self.patched(command=lambda n: n in required):
            code, out, _ = run(["check"])
        self.assertEqual(code, 0)
        self.assertIn(ic.XWAYLAND_NOTE, out)
        self.assertIn("sudo pacman -S --needed", out)
        with self.patched():
            code, out, _ = run(["check"])
        self.assertEqual(code, 0)
        self.assertNotIn(ic.XWAYLAND_NOTE, out)

    def test_xwayland_install_lines(self):
        with mock.patch.object(ic, "probe_command", lambda name: name != "xwayland-satellite"):
            lines = ic.xwayland_install_lines()
        self.assertEqual(lines[0], ic.XWAYLAND_NOTE)
        self.assertIn("X11 전용 앱이 열리지 않습니다", lines[0])
        joined = "\n".join(lines)
        for command in ("sudo pacman -S --needed xwayland-satellite", "sudo dnf install xwayland-satellite",
                        "sudo apt install xwayland-satellite"):
            self.assertIn(command, joined)
        # Only the satellite: other missing tools must not leak into this note.
        self.assertNotIn("grim", joined)
        with mock.patch.object(ic, "probe_command", lambda name: True):
            self.assertEqual(ic.xwayland_install_lines(), [])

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
    def test_late_unowned_collision_blocks_all_publication(self):
        collision = self.prefix / "share" / ic.SHARE_NAME / ic.PORTALS_NAME
        collision.parent.mkdir(parents=True)
        collision.write_bytes(b"local portal")
        self.assertEqual(self.install()[0], 1)
        self.assertEqual(collision.read_bytes(), b"local portal")
        self.assertFalse((self.prefix / "bin" / self.comp.name).exists())
        self.assertFalse((collision.parent / ic.MANIFEST_NAME).exists())
        self.assertFalse(self.config.exists())

    def test_changed_owned_file_blocks_update_and_survives_uninstall(self):
        self.assertEqual(self.install()[0], 0)
        installed = self.prefix / "bin" / self.comp.name
        edited = self.prefix / "bin" / self.daemon.name
        original = installed.read_bytes()
        self.comp.write_bytes(b"new compositor")
        edited.write_bytes(b"local daemon")
        self.assertEqual(self.install()[0], 1)
        self.assertEqual(installed.read_bytes(), original)
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertEqual(edited.read_bytes(), b"local daemon")
        self.assertFalse(installed.exists())

    def test_same_content_replacement_is_preserved(self):
        self.assertEqual(self.install()[0], 0)
        installed = self.prefix / "bin" / self.daemon.name
        replacement = self.root / "replacement"
        replacement.write_bytes(installed.read_bytes())
        replacement.chmod(0o755)
        replacement.replace(installed)
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertTrue(installed.is_file())
        self.assertEqual(installed.read_bytes(), b"fake-daemon")

    def test_symlinked_install_directory_is_rejected(self):
        self.prefix.mkdir()
        external = self.root / "external"
        external.mkdir()
        (self.prefix / "bin").symlink_to(external, target_is_directory=True)
        self.assertEqual(self.install()[0], 1)
        self.assertEqual(list(external.iterdir()), [])

    def test_retry_failed_upgrade_with_new_source(self):
        self.assertEqual(self.install()[0], 0)
        self.comp.write_bytes(b"new compositor")
        self.daemon.write_bytes(b"new daemon")
        real_replace = os.replace

        def fail_daemon(source, target, **kwargs):
            if Path(target).name == self.daemon.name:
                raise PermissionError("injected publication failure")
            return real_replace(source, target, **kwargs)

        with mock.patch.object(ic.os, "replace", side_effect=fail_daemon):
            self.assertEqual(self.install()[0], 1)
        self.assertEqual((self.prefix / "bin" / self.comp.name).read_bytes(), b"new compositor")
        self.comp.write_bytes(b"newer compositor")
        self.assertEqual(self.install()[0], 0)
        self.assertEqual((self.prefix / "bin" / self.comp.name).read_bytes(), b"newer compositor")
        self.assertEqual((self.prefix / "bin" / self.daemon.name).read_bytes(), b"new daemon")
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)

    def test_partial_first_install_is_owned_before_retry(self):
        real_link = os.link

        def fail_daemon(source, target, **kwargs):
            if Path(target).name == self.daemon.name:
                raise PermissionError("injected publication failure")
            return real_link(source, target, **kwargs)

        with mock.patch.object(ic.os, "link", side_effect=fail_daemon):
            self.assertEqual(self.install()[0], 1)
        installed = self.prefix / "bin" / self.comp.name
        self.assertEqual(installed.read_bytes(), self.comp.read_bytes())
        self.assertEqual(self.install()[0], 0)
        self.assertEqual((self.prefix / "bin" / self.daemon.name).read_bytes(), self.daemon.read_bytes())

    def test_concurrent_creator_keeps_unowned_name_after_failed_install(self):
        destination = self.prefix / "bin" / self.daemon.name
        real_link = os.link

        def publish_first(source, target, **kwargs):
            if Path(target).name == destination.name:
                destination.write_bytes(b"fake-daemon")
                destination.chmod(0o755)
            return real_link(source, target, **kwargs)

        with mock.patch.object(ic.os, "link", side_effect=publish_first):
            self.assertEqual(self.install()[0], 1)
        self.assertEqual(self.install()[0], 1)
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertEqual(destination.read_bytes(), b"fake-daemon")

    def test_legacy_manifests_require_matching_payloads_to_migrate(self):
        for count in (5, 6):
            with self.subTest(count=count):
                self.prefix = self.root / str(count)
                self.assertEqual(self.install()[0], 0)
                manifest = self.prefix / "share" / ic.SHARE_NAME / ic.MANIFEST_NAME
                current = json.loads(manifest.read_bytes())
                legacy = {key: current[key] for key in ("version", "timestamp", "prefix", "files")}
                # Legacy installers predate the safe mode login entry.
                safe = self.prefix / "share" / ic.SHARE_NAME / ic.SAFE_DESKTOP_NAME
                legacy["files"].remove(str(safe))
                safe.unlink()
                msg = self.prefix / "bin" / "marshmallow-msg"
                if count == 5:
                    legacy["files"].remove(str(msg))
                manifest.write_text(json.dumps(legacy))
                before = manifest.read_bytes()
                if count == 5:
                    self.assertEqual(self.install()[0], 1)  # existing msg is unowned
                    msg.unlink()
                daemon = self.prefix / "bin" / self.daemon.name
                daemon.write_bytes(b"local")
                self.assertEqual(self.install()[0], 1)
                self.assertEqual(daemon.read_bytes(), b"local")
                self.assertEqual(manifest.read_bytes(), before)
                daemon.write_bytes(self.daemon.read_bytes())
                self.assertEqual(self.install()[0], 0)
                self.assertTrue(msg.exists())
                self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
                self.assertFalse(daemon.exists())

    def test_install_before_safe_mode_entry_upgrades_and_uninstalls(self):
        self.assertEqual(self.install()[0], 0)
        share = self.prefix / "share" / ic.SHARE_NAME
        manifest_path = share / ic.MANIFEST_NAME
        safe = share / ic.SAFE_DESKTOP_NAME
        manifest = json.loads(manifest_path.read_bytes())
        manifest["files"].remove(str(safe))
        del manifest["ownership"][str(safe.relative_to(self.prefix))]
        manifest_path.write_text(json.dumps(manifest))
        safe.unlink()
        # A format-2 manifest without the safe mode entry is still owned.
        self.assertEqual(self.install()[0], 0)
        self.assertTrue(safe.is_file())
        self.assertIn(str(safe), json.loads(manifest_path.read_bytes())["files"])
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertFalse(safe.exists())
        # Uninstalling such an older install directly also works.
        self.assertEqual(self.install()[0], 0)
        manifest = json.loads(manifest_path.read_bytes())
        manifest["files"].remove(str(safe))
        del manifest["ownership"][str(safe.relative_to(self.prefix))]
        manifest_path.write_text(json.dumps(manifest))
        safe.unlink()
        self.assertEqual(run(["uninstall", "--prefix", str(self.prefix)])[0], 0)
        self.assertFalse(manifest_path.exists())
        self.assertFalse((self.prefix / "bin" / self.comp.name).exists())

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
        self.assertEqual(len(manifest["files"]), 7)
        safe = (share / "marshmallow-safe-mode.desktop").read_text(encoding="utf-8")
        self.assertIn("Exec=%s --native --safe-mode" % (bindir / "marshmallow-session").as_posix(), safe)
        self.assertIn("Name[ko]=Marshmallow (안전 모드)", safe)
        self.assertEqual(ic.session_entry_problems(safe, self.prefix, safe_mode=True), [])
        self.assertIn((share / "marshmallow-safe-mode.desktop").as_posix(),
                      [Path(f).as_posix() for f in manifest["files"]])
        self.assertIn(ic.WAYLAND_SESSION_SAFE_DESKTOP, out)
        self.assertIn((bindir / "marshmallow-msg").as_posix(),
                      [Path(f).as_posix() for f in manifest["files"]])
        self.assertIn((share / "marshmallow-portals.conf").as_posix(),
                      [Path(f).as_posix() for f in manifest["files"]])
        self.assertIn("ScreenCast=wlr", (share / "marshmallow-portals.conf").read_text(encoding="utf-8"))
        self.assertFalse(any("compositor.toml" in f for f in manifest["files"]))
        self.assertIn("--nested", out)
        # Taking over the console's display is the compositor default.
        self.assertIn("marshmallow-session --native\n", out)
        self.assertNotIn("--allow-active-takeover", out)
        self.assertIn("sudo install -Dm644", out)

    def test_session_wrapper_pins_shell_dir(self):
        self.install()
        text = (self.prefix / "bin" / "marshmallow-session").read_text(encoding="utf-8")
        self.assertIn("MARSHMALLOW_SHELL_DIR", text)
        self.assertIn("companion-shell", text)
        self.assertIn("marshmallow-compositor", text)

    def test_install_mentions_missing_xwayland_only_when_missing(self):
        for present in (False, True):
            with self.subTest(present=present):
                with mock.patch.object(ic, "probe_command",
                                       lambda name: present or name != "xwayland-satellite"):
                    code, out, err = self.install()
                self.assertEqual(code, 0, err)
                self.assertEqual(ic.XWAYLAND_NOTE in out, not present)
                self.assertEqual("sudo dnf install xwayland-satellite" in out, not present)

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
        code, output, _ = self.install()
        self.assertEqual(code, 0)
        text = self.config.read_text(encoding="utf-8")
        self.assertIn("default_bindings = true", text)
        self.assertIn("[input]", text)
        self.assertIn("tap_to_click = true", text)
        self.assertIn("[appearance]", text)
        self.assertIn("#F4B6C2", text)
        self.assertIn("super_tap_command", text)
        self.assertIn("natural_scroll = true", text)
        for notice in (text, output):
            self.assertRegex(notice, r"Super\+Shift\+E[^\n]*로그아웃 확인")
            self.assertRegex(notice, r"Super\+Ctrl\+Alt\+Escape[^\n]*비상 종료")
        self.assertIn("Super+Shift+R", text)

    def test_existing_config_never_overwritten(self):
        self.config.parent.mkdir(parents=True)
        self.config.write_text("# mine\n", encoding="utf-8")
        self.assertEqual(self.install()[0], 0)
        self.assertEqual(self.install("--with-default-config")[0], 0)
        self.assertEqual(self.config.read_text(encoding="utf-8"), "# mine\n")

    def test_concurrent_config_creator_wins_at_publication(self):
        real_link = os.link
        def create_first(source, destination, **kwargs):
            if (Path(destination) == self.config or (destination == self.config.name
                    and kwargs.get('dst_dir_fd') is not None
                    and os.path.samestat(os.fstat(kwargs['dst_dir_fd']), self.config.parent.stat()))):
                self.config.write_text("# concurrent user config\n", encoding="utf-8")
            real_link(source, destination, **kwargs)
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


class LegacyUninstallTest(InstallBase):
    def setUp(self):
        super().setUp()
        self.repo = self.root / "checkout"
        launcher = Path("companion-shell/standalone/marshmallow-session.sh")
        (self.repo / launcher).parent.mkdir(parents=True)
        (self.repo / launcher).write_bytes((ic.REPO / launcher).read_bytes())
        self.enterContext(mock.patch.object(ic, "REPO", self.repo))
        self.build = self.repo / "build/compositor-install"
        for sub, binary in (("compositor", self.comp), ("daemon", self.daemon)):
            artifact = self.build / sub / "release" / binary.name
            artifact.parent.mkdir(parents=True)
            artifact.write_bytes(binary.read_bytes())
        self.bin = self.prefix / "bin"
        self.share = self.prefix / "share" / ic.SHARE_NAME
        self.manifest = self.share / ic.MANIFEST_NAME

    def legacy_install(self, count=6):
        self.assertEqual(self.install()[0], 0)
        current = json.loads(self.manifest.read_bytes())
        manifest = {key: current[key] for key in ("version", "timestamp", "prefix", "files")}
        # Legacy installers predate the safe mode login entry.
        manifest["files"].remove(str(self.share / ic.SAFE_DESKTOP_NAME))
        (self.share / ic.SAFE_DESKTOP_NAME).unlink()
        if count == 5:
            manifest["files"].remove(str(self.bin / "marshmallow-msg"))
        self.manifest.write_text(json.dumps(manifest))

    def uninstall(self, *args):
        return run(["uninstall", "--prefix", str(self.prefix), *args])

    def test_direct_uninstall_compares_artifacts_and_lists_unproven_paths(self):
        self.legacy_install(5)
        (self.bin / self.daemon.name).chmod(0o700)
        (self.share / ic.DESKTOP_NAME).write_bytes(b"user desktop")
        launcher = self.bin / "marshmallow-session"
        launcher.write_bytes(launcher.read_bytes() + b"# local edit\n")
        code, out, err = self.uninstall()
        self.assertEqual(code, 0, err)
        for path in (self.bin / self.daemon.name, launcher, self.share / ic.DESKTOP_NAME):
            self.assertTrue(path.is_file())
            self.assertIn("보존: " + str(path), out)
        self.assertEqual((self.share / ic.DESKTOP_NAME).read_bytes(), b"user desktop")
        self.assertTrue((self.bin / "marshmallow-msg").exists())  # not in 5-path list
        self.assertFalse((self.bin / self.comp.name).exists())
        self.assertFalse((self.share / ic.PORTALS_NAME).exists())
        self.assertFalse(self.manifest.exists())

    def test_missing_and_self_referential_build_artifacts_cannot_prove_ownership(self):
        self.legacy_install()
        artifact = self.build / "compositor/release" / self.comp.name
        artifact.unlink()
        os.link(self.bin / self.comp.name, artifact)
        (self.build / "daemon/release" / self.daemon.name).unlink()
        code, out, err = self.uninstall()
        self.assertEqual(code, 0, err)
        for binary in (self.comp, self.daemon):
            self.assertTrue((self.bin / binary.name).exists())
            self.assertIn("보존: " + str(self.bin / binary.name), out)
        self.assertFalse((self.bin / "marshmallow-msg").exists())
        self.assertFalse(self.manifest.exists())

    def test_direct_uninstall_with_explicit_binary_references(self):
        self.legacy_install()
        self.daemon.write_bytes(b"other build")
        code, out, err = self.uninstall("--compositor-bin", str(self.comp), "--daemon-bin", str(self.daemon))
        self.assertEqual(code, 0, err)
        self.assertFalse((self.bin / self.comp.name).exists())
        self.assertEqual((self.bin / self.daemon.name).read_bytes(), b"fake-daemon")
        self.assertIn("보존: " + str(self.bin / self.daemon.name), out)

    def test_unreadable_legacy_file_is_reported_and_preserved(self):
        self.legacy_install()
        real_open = os.open

        def open_file(name, flags, *args, **kwargs):
            if name == ic.DESKTOP_NAME:
                raise PermissionError("unreadable installed file")
            return real_open(name, flags, *args, **kwargs)

        with mock.patch.object(ic.os, "open", side_effect=open_file):
            code, out, err = self.uninstall()
        self.assertEqual(code, 0, err)
        self.assertIn("보존: " + str(self.share / ic.DESKTOP_NAME), out)
        self.assertTrue((self.share / ic.DESKTOP_NAME).is_file())
        self.assertFalse((self.bin / self.comp.name).exists())
        self.assertFalse(self.manifest.exists())

    def test_legacy_preflight_and_retry_after_partial_deletion(self):
        self.legacy_install()
        before = self.manifest.read_bytes()
        portal = self.share / ic.PORTALS_NAME
        portal.unlink()
        os.mkfifo(portal)
        self.assertEqual(self.uninstall()[0], 1)
        self.assertTrue((self.bin / self.comp.name).exists())
        self.assertEqual(self.manifest.read_bytes(), before)
        portal.unlink()
        unlink = os.unlink

        def fail_daemon(name, **kwargs):
            if name == self.daemon.name:
                raise PermissionError("injected")
            return unlink(name, **kwargs)

        with mock.patch.object(ic.os, "unlink", side_effect=fail_daemon):
            self.assertEqual(self.uninstall()[0], 1)
        self.assertFalse((self.bin / self.comp.name).exists())
        self.assertEqual(self.manifest.read_bytes(), before)
        (self.bin / self.daemon.name).write_bytes(b"local after failure")
        self.assertEqual(self.uninstall()[0], 0)
        self.assertEqual((self.bin / self.daemon.name).read_bytes(), b"local after failure")
        self.assertFalse((self.bin / "marshmallow-session").exists())
        self.assertFalse(self.manifest.exists())

    def test_released_launchers_remain_verifiable_after_template_update(self):
        relative = "companion-shell/standalone/"
        for revision in ("89803b18", "ab9d80fa"):
            with self.subTest(revision=revision):
                for name in ("install_compositor.py", "marshmallow-session.sh"):
                    result = subprocess.run(["git", "show", revision + ":" + relative + name],
                                            cwd=MODULE_PATH.parents[2], capture_output=True)
                    if result.returncode:
                        self.skipTest("historical installer fixtures unavailable in this checkout")
                    (self.repo / relative / name).write_bytes(result.stdout)
                process = subprocess.run(["python3", "-B", self.repo / relative / "install_compositor.py",
                                          "install", "--skip-build", "--prefix", self.prefix],
                                         capture_output=True, text=True)
                self.assertEqual(process.returncode, 0, process.stderr)
                paths = json.loads(self.manifest.read_bytes())["files"]
                self.assertEqual(len(paths), 5 if revision == "89803b18" else 6)
                (self.repo / relative / "marshmallow-session.sh").write_text("#!/bin/sh\n# new release\n")
                code, _, err = self.uninstall()
                self.assertEqual(code, 0, err)
                self.assertFalse(self.manifest.exists())
                self.assertEqual([p for p in paths if Path(p).exists()], [])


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
        self.assertFalse((share / "marshmallow-safe-mode.desktop").exists())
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
