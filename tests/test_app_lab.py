#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Exercise real catalog, icon state and launch plans in an isolated XDG tree."""
from pathlib import Path
from unittest.mock import patch
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.lab import catalog
from apps.lab.manager import Manager, normalize_profile
from apps.lab.storage import LabError, Store, atomic_write, json_bytes

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><circle cx="32" cy="32" r="24" fill="#b42b39"/></svg>'


class AppLabTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="marshmallow-app-lab-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.env = {"HOME": str(self.root), "XDG_DATA_HOME": str(self.root / "share"),
                    "XDG_DATA_DIRS": str(self.root / "system"), "XDG_CACHE_HOME": str(self.root / "cache"),
                    "PATH": str(self.root / "bin") + os.pathsep + os.defpath, "LANG": "ko_KR.UTF-8", "XDG_CURRENT_DESKTOP": "KDE"}
        (self.root / "bin").mkdir()
        self.executable = self.root / "bin" / "lab-fixture"
        self.executable.write_text("#!/bin/sh\nexit 0\n")
        self.executable.chmod(0o755)
        self.icon = self.root / "source.svg"
        self.icon.write_bytes(SVG)
        self.desktop = self.write_entry("paint", "Name=Paint\nName[ko]=드로잉 도구\nExec=lab-fixture %F\nIcon=" + str(self.icon))
        self.write_entry("other", "Name=Other\nExec=lab-fixture %U\nIcon=" + str(self.icon))
        self.launched = []
        self.manager = self.fresh()

    def write_entry(self, name, body, *, system=False):
        directory = self.root / ("system" if system else "share") / "applications"
        path = directory / (name + ".desktop")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Desktop Entry]\nType=Application\n" + body + "\n", encoding="utf-8")
        return path

    def fresh(self):
        return Manager(self.env, entries=catalog.applications(self.env), icons={},
                       spawn=lambda argv, **kwargs: self.launched.append((argv, kwargs)))

    def request(self, op, app="paint", **values):
        return self.manager.dispatch({"op": op, **({"appId": app} if app is not None else {}), **values})

    def preview(self):
        return self.request("preview-icons", profile={"engine": "qt", "flavour": "Mint", "accent": "#334455", "radius": 28})

    def test_catalog_priority_localization_visibility_and_tombstones(self):
        self.write_entry("hidden", "Name=Hidden\nExec=lab-fixture", system=True)
        self.write_entry("hidden", "Hidden=true")
        self.write_entry("foreign", "Name=Foreign\nExec=lab-fixture\nOnlyShowIn=GNOME;")
        self.write_entry("private", "Name=Private\nExec=lab-fixture\nNoDisplay=true")
        self.write_entry("missing", "Name=Missing\nExec=lab-fixture\nTryExec=never-installed-328ab")
        self.write_entry("tools/nested", "Name=Nested\nExec=lab-fixture")
        entries = catalog.applications(self.env)
        self.assertEqual(entries["paint"]["name"], "드로잉 도구")
        self.assertTrue({"paint", "other", "tools-nested"}.issubset(entries))
        self.assertFalse({"hidden", "foreign", "private", "missing"}.intersection(entries))
        self.assertEqual(entries["paint"]["rawExec"], "lab-fixture %F")

    def test_preview_is_local_side_effect_free_for_apps_and_durable_state(self):
        before = (self.icon.read_bytes(), self.desktop.read_bytes())
        result = self.preview()
        self.assertEqual([p["style"] for p in result["previews"]], ["badge", "engraved", "monogram"])
        self.assertTrue(all(p["available"] for p in result["previews"]))
        self.assertFalse(self.manager.store.path.exists())
        self.assertEqual(before, (self.icon.read_bytes(), self.desktop.read_bytes()))
        self.assertEqual(self.launched, [])

    def test_apply_survives_cache_removal_then_reset_preserves_original(self):
        preview = self.preview()["previews"][0]
        result = self.request("apply-icon", token=preview["token"])
        self.assertTrue(result["iconOverride"].startswith("file:///"))
        for path in (self.manager.store.cache / "previews").iterdir():
            path.unlink()
        overrides = self.fresh().dispatch({"op": "overrides"})
        self.assertEqual(overrides["icons"]["paint"], result["iconOverride"])
        self.request("reset-icon")
        self.assertEqual(self.request("overrides", None)["icons"], {})
        self.assertEqual(self.icon.read_bytes(), SVG)
        self.assertEqual(self.manager.store.path.stat().st_mode & 0o777, 0o600)

    def test_token_cannot_cross_apps_paths_or_modified_previews(self):
        token = self.preview()["previews"][0]["token"]
        for bad in ("../source", "file:///tmp/source.svg", "", None):
            with self.assertRaises(LabError):
                self.request("apply-icon", token=bad)
        with self.assertRaises(LabError):
            self.request("apply-icon", "other", token=token)
        path = self.manager.store.cache / "previews" / (token + ".svg")
        path.write_bytes(SVG)
        with self.assertRaises(LabError):
            self.request("apply-icon", token=token)
        self.assertFalse(self.manager.store.path.exists())

    def test_generated_icon_collection_preserves_other_apps_and_unknown_files(self):
        for flavour in ("Cream", "Mint", "Lavender"):
            token = self.request("preview-icons", profile={"flavour": flavour})["previews"][0]["token"]
            self.request("apply-icon", token=token)
        folder = self.manager.store.root / "icons"
        self.assertEqual(len(list(folder.glob("*.svg"))), 1)
        token = self.request("preview-icons", "other", profile={})["previews"][0]["token"]
        self.request("apply-icon", "other", token=token)
        (folder / "keep.svg").write_bytes(SVG)
        self.request("reset-icon")
        self.assertTrue((folder / (token + ".svg")).exists())
        self.assertEqual(len(list(folder.glob("*.svg"))), 2)
        self.assertEqual((folder / "keep.svg").read_bytes(), SVG)

    def test_owned_directory_symlink_cannot_redirect_reads_or_writes(self):
        unrelated = self.root / "unrelated"
        unrelated.mkdir()
        (self.root / "share" / "marshmallow").symlink_to(unrelated, target_is_directory=True)
        with self.assertRaises(LabError):
            self.request("save-profile", profile={"engine": "qt"})
        with self.assertRaises(LabError):
            self.request("overrides", None)
        self.assertEqual(list(unrelated.iterdir()), [])

    def test_explicit_xdg_anchor_can_itself_be_a_symlink(self):
        real = self.root / "real-data"
        real.mkdir()
        link = self.root / "linked-data"
        link.symlink_to(real, target_is_directory=True)
        manager = Manager({**self.env, "XDG_DATA_HOME": str(link)}, entries=self.manager.entries, icons={})
        manager.dispatch({"op": "save-profile", "appId": "paint", "profile": {"engine": "qt"}})
        self.assertTrue((real / "marshmallow/app-lab/state.json").exists())

    def test_unsafe_or_missing_source_offers_only_monogram(self):
        self.icon.write_text('<svg xmlns="http://www.w3.org/2000/svg"><script>bad()</script></svg>')
        values = self.preview()["previews"]
        self.assertEqual([p["available"] for p in values], [False, False, True])
        self.icon.unlink()
        self.assertEqual([p["available"] for p in self.preview()["previews"]], [False, False, True])

    def test_profile_save_never_launches_and_next_launch_uses_committed_settings(self):
        result = self.request("save-profile", profile={"engine": "qt", "flavour": "Cream", "appearance": "dark", "radius": 22})
        self.assertEqual(self.launched, [])
        self.assertEqual(result["profile"]["radius"], 22)
        self.assertFalse((self.manager.store.cache / "themes").exists())
        self.manager = self.fresh()
        self.request("launch", dark=False)
        argv, options = self.launched[0]
        self.assertEqual(argv[0], str(self.executable))
        self.assertEqual(argv[1], "-stylesheet")
        self.assertNotIn("%F", argv)
        self.assertEqual(options["env"], self.env)
        self.assertTrue(options["start_new_session"])
        style = Path(argv[2]).read_text()
        dark = json.loads((ROOT / "source/dark-palettes.json").read_text())["Cream"]
        self.assertIn(dark["window"].upper(), style)
        self.assertIn("22px", style)

    def test_gtk_environment_is_child_only_and_one_off_launch_does_not_save(self):
        self.request("launch", profile={"engine": "gtk3", "appearance": "light", "accent": "#ffffff"}, dark=True)
        argv, options = self.launched[0]
        self.assertEqual(argv, [str(self.executable)])
        self.assertTrue(options["env"]["GTK_THEME"].startswith("MarshmallowLab-"))
        self.assertFalse(options["env"]["GTK_THEME"].endswith(":dark"))
        self.assertNotIn("GTK_THEME", self.env)
        self.assertFalse(self.manager.store.path.exists())

    def test_reset_profiles_and_original_save_keep_other_apps(self):
        self.request("save-profile", profile={"engine": "qt"})
        self.request("save-profile", "other", profile={"engine": "gtk3"})
        self.request("save-profile", profile={"engine": "original"})
        self.assertEqual(self.request("overrides", None)["profiles"], {"other": "other"})
        self.request("reset-profile", "other")
        self.assertEqual(self.request("overrides", None)["profiles"], {})

    def test_atomic_save_failure_keeps_previous_profile(self):
        self.request("save-profile", profile={"engine": "qt", "radius": 12})
        before = self.manager.store.path.read_bytes()
        with patch("apps.lab.storage.os.replace", side_effect=OSError("read-only fixture")):
            with self.assertRaises(OSError):
                self.request("save-profile", profile={"engine": "qt", "radius": 28})
        self.assertEqual(self.manager.store.path.read_bytes(), before)
        self.assertEqual(list(self.manager.store.root.glob(".pending-*")), [])

    def test_two_manager_writes_merge_latest_state(self):
        second = self.fresh()
        self.request("save-profile", profile={"engine": "qt"})
        second.dispatch({"op": "save-profile", "appId": "other", "profile": {"engine": "gtk3"}})
        self.assertEqual(set(self.manager.store.read()["profiles"]), {"paint", "other"})

    def test_case_distinct_ids_remain_distinct_in_override_manifest(self):
        self.write_entry("Paint", "Name=Upper\nExec=lab-fixture --upper\nIcon=" + str(self.icon))
        self.manager = self.fresh()
        self.request("save-profile", "Paint", profile={"engine": "qt"})
        token = self.request("preview-icons", "Paint", profile={})["previews"][0]["token"]
        self.request("apply-icon", "Paint", token=token)
        values = self.request("overrides", None)
        self.assertEqual(values["profiles"], {"Paint": "Paint"})
        self.assertEqual(list(values["icons"]), ["Paint"])
        self.assertIsNone(self.request("detail", "paint")["profile"])

    def test_future_or_malformed_state_is_not_overwritten(self):
        for raw in (b'{"version":999,"icons":{},"profiles":{}}', b'{bad-json'):
            atomic_write(self.manager.store.path, raw)
            with self.assertRaises(LabError):
                self.request("save-profile", profile={"engine": "qt"})
            self.assertEqual(self.manager.store.path.read_bytes(), raw)

    def test_invalid_request_and_profile_values(self):
        for request in ({"op": "erase-all"}, {"op": "list", "command": "bad"},
                        {"op": "detail", "appId": "../paint"}, {"op": "launch", "appId": "paint", "dark": 1}):
            with self.assertRaises(ValueError):
                self.manager.dispatch(request)
        for profile in ({"engine": "qt", "command": "bad"}, {"radius": True}, {"accent": "red"}, {"radius": 29}):
            with self.assertRaises(ValueError):
                normalize_profile(profile)
        self.assertEqual(self.launched, [])

    def test_wrapped_or_dbus_apps_cannot_receive_profile(self):
        for body in ("Exec=sh -c bad", "Exec=lab-fixture\nDBusActivatable=true", "Exec=lab-fixture\nTerminal=true"):
            self.write_entry("blocked", "Name=Blocked\n" + body)
            manager = self.fresh()
            self.assertEqual(manager.dispatch({"op": "detail", "appId": "blocked"})["app"]["allowedEngines"], ["original"])
            with self.assertRaises(ValueError):
                manager.dispatch({"op": "save-profile", "appId": "blocked", "profile": {"engine": "qt"}})

    def test_cli_has_one_json_error_and_no_traceback(self):
        result = subprocess.run([sys.executable, "-B", str(ROOT / "apps/lab/cli.py"), "--request", "{"],
                                env=self.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertFalse(json.loads(result.stdout)["ok"])
        self.assertEqual(result.stderr, "")


if __name__ == "__main__":
    unittest.main()
