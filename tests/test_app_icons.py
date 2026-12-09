#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resolve actual temporary app icons, including XDG and desktop-file variants."""
import importlib.util
import json
import subprocess
import sys
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("app_originals", ROOT / "companion-shell/app-icons/originals.py")
icons = importlib.util.module_from_spec(spec)
spec.loader.exec_module(icons)
SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"/>'


class OriginalIconTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name)
        self.user = self.home / "user-share"
        self.system = self.home / "system-share"
        for target, value in [("data_dirs", lambda: [self.user, self.system])]:
            patcher = patch.object(icons, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        home = patch.object(Path, "home", return_value=self.home)
        home.start()
        self.addCleanup(home.stop)

    def image(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SVG, encoding="utf-8")
        return path

    def desktop(self, name, content):
        path = self.user / "applications" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def index(self, root, text):
        path = root / "icons/hicolor/index.theme"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_bridge_reply_is_opt_in_and_matches_raw_catalogue(self):
        env = {**os.environ, "HOME": str(self.home), "XDG_DATA_HOME": str(self.user),
               "XDG_DATA_DIRS": str(self.system)}
        script = ROOT / "companion-shell/app-icons/originals.py"
        self.image(self.user / "icons/hicolor/scalable/apps/fixture.svg")
        def run(*args):
            return json.loads(subprocess.check_output([sys.executable, "-B", str(script), *args],
                                                      env=env, text=True, timeout=10))
        raw = run()
        self.assertIn("fixture", raw)
        self.assertEqual(run("--bridge-reply"), {"ok": True, "value": raw})

    def pack_index(self, root, name, inherits="", hidden=False):
        path = root / "icons" / name / "index.theme"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("[Icon Theme]\nName=" + name + "\nDirectories=app/64,other\n"
                        "Inherits=" + inherits + "\nHidden=" + str(hidden) + "\n"
                        "[app/64]\nSize=64\nType=Fixed\nContext=Applications\n"
                        "[other]\nSize=64\nType=Fixed\nContext=Actions\n", encoding="utf-8")

    def test_installed_pack_inheritance_priority_and_cycles(self):
        self.pack_index(self.system, "Dessert", "Parent,hicolor")
        self.pack_index(self.system, "Parent", "Dessert", hidden=True)
        first = self.image(self.user / "icons/Dessert/app/64/editor.svg")
        self.image(self.system / "icons/Dessert/app/64/editor.svg")
        inherited = self.image(self.system / "icons/Parent/app/64/terminal.svg")
        self.image(self.system / "icons/Parent/app/64/editor.svg")
        self.image(self.system / "icons/Dessert/other/not-an-app.svg")
        self.image(self.system / "icons/hicolor/scalable/apps/base.svg")
        self.assertEqual(icons.installed_packs(), ["Dessert"])
        self.assertEqual(icons.named_pack("Dessert"), {"editor": first.as_uri(), "terminal": inherited.as_uri()})
        self.assertEqual(icons.original_icons()["base"], (self.system / "icons/hicolor/scalable/apps/base.svg").as_uri())

    def test_pack_rejects_paths_and_unavailable_names(self):
        for name in ("../escape", "/tmp/escape", "file:///tmp/escape", "", ".", "hicolor", "x"*81, None):
            self.assertIsNone(icons.named_pack(name))
        self.assertIsNone(icons.named_pack("NotInstalled"))
        self.pack_index(self.system, "Child", "../../escape,Missing")
        self.assertEqual(icons.named_pack("Child"), {})

    def test_pack_cli_preserves_raw_bridge_and_identifies_selected_theme(self):
        self.pack_index(self.user, "Dessert")
        image = self.image(self.user / "icons/Dessert/app/64/editor.svg")
        env = {**os.environ, "HOME":str(self.home), "XDG_DATA_HOME":str(self.user), "XDG_DATA_DIRS":str(self.system)}
        script = ROOT / "companion-shell/app-icons/originals.py"
        def run(*args):
            return json.loads(subprocess.check_output([sys.executable,"-B",str(script),*args],env=env,text=True,timeout=10))
        self.assertIn("Dessert", run("--bridge-catalogue")["themes"])
        self.assertEqual(run("--bridge-pack","Dessert"), {"ok":True,"theme":"Dessert","value":{"editor":image.as_uri()}})
        self.assertEqual(run("--bridge-pack","../escape"), {"ok":False,"theme":"../escape","error":"unavailable"})

    def test_escaped_space_backslash_and_korean_path(self):
        image = self.image(self.home / "한글 name\\logo.svg")
        escaped = str(self.home) + r"/한글\sname\\logo.svg"
        self.desktop("escaped.desktop", "[Desktop Entry]\nType=Application\nIcon=" + escaped + "\n")
        self.assertEqual(icons.original_icons()[str(image)], image.as_uri())

    def test_escaped_control_characters_in_local_filename(self):
        image = self.image(self.home / "tab\tline\nreturn\r.svg")
        self.desktop("control.desktop", "[Desktop Entry]\nIcon=" + str(self.home)
                     + r"/tab\tline\nreturn\r.svg" + "\n")
        self.assertEqual(icons.original_icons()[str(image)], image.as_uri())


    def test_absolute_scan_matches_full_parser_across_line_boundaries(self):
        for sep in ("\n", "\r", "\r\n", "\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(separator=repr(sep)):
                path = self.desktop("absolute.desktop", sep.join((
                    "[Desktop Entry]", "Name=Example", "Exec=/usr/bin/example",
                    "Icon=theme", "Icon[ko] = /한글\\sicon.svg",
                    "\u00a0Icon\t=\tfile:///tmp/image.svg",
                    "Icon[" + "a" * 300 + "]=/tmp/long.svg",
                    "Icon=\\s/not-absolute", "[Desktop Action New]",
                    "Icon=/tmp/not-main.svg", "[Desktop Entry]", "Icon=/tmp/last.svg",
                )))
                full = list(icons.desktop_icon_names(path))
                self.assertEqual(list(icons.desktop_icon_names(path, absolute_only=True)),
                                 [name for name in full if name.startswith(("/", "file:///"))])
                self.assertEqual(list(icons.desktop_icon_names(path, absolute_only=True)),
                                 ["/한글 icon.svg", "file:///tmp/image.svg", "/tmp/long.svg", "/tmp/last.svg"])

    def test_theme_only_metadata_skips_parser_but_full_mode_keeps_names(self):
        path = self.desktop("theme.desktop", "[Desktop Entry]\nExec=/usr/bin/example\nIcon=theme\n")
        self.assertEqual(list(icons.desktop_icon_names(path)), ["theme"])
        with patch.object(icons.re, "fullmatch", side_effect=AssertionError("unneeded metadata parse")):
            self.assertEqual(list(icons.desktop_icon_names(path, absolute_only=True)), [])

    def test_all_localized_icons_are_cached_but_actions_are_not(self):
        default = self.image(self.home / "default.svg")
        korean = self.image(self.home / "한국어.svg")
        action = self.image(self.home / "action.svg")
        self.desktop("localized.desktop", f"[Desktop Entry]\nIcon={default}\nIcon[ko_KR]={korean}\n"
                     f"[Desktop Action New]\nIcon={action}\n")
        result = icons.original_icons()
        self.assertEqual(result[str(default)], default.as_uri())
        self.assertEqual(result[str(korean)], korean.as_uri())
        self.assertNotIn(str(action), result)

    def test_percent_encoded_local_uri_is_preserved(self):
        image = self.image(self.home / "name with space.svg")
        self.desktop("uri.desktop", f"[Desktop Entry]\nIcon={image.as_uri()}\n")
        self.assertEqual(icons.original_icons()[image.as_uri()], image.as_uri())

    def test_declared_directory_names_and_scaled_assets(self):
        self.index(self.system, """[Icon Theme]
Directories=brand/vectors,brand/large,brand/small
ScaledDirectories=brand/hidpi
[brand/vectors]
Size=64
Type=Scalable
Context=Applications
[brand/large]
Size=128
Type=Fixed
Context=Applications
[brand/small]
Size=16
Context=Applications
[brand/hidpi]
Size=32
Scale=2
Context=Applications
""")
        theme = self.system / "icons/hicolor"
        vector = self.image(theme / "brand/vectors/vector.svg")
        hidpi = self.image(theme / "brand/hidpi/raster.svg")
        self.image(theme / "brand/large/raster.svg")
        self.image(theme / "brand/small/raster.svg")
        result = icons.original_icons()
        self.assertEqual(result["vector"], vector.as_uri())
        self.assertEqual(result["raster"], hidpi.as_uri())

    def test_system_index_applies_to_user_override_directory(self):
        self.index(self.system, "[Icon Theme]\nDirectories=brand/apps\n[brand/apps]\nSize=64\nContext=Applications\n")
        user_icon = self.image(self.user / "icons/hicolor/brand/apps/editor.svg")
        self.image(self.system / "icons/hicolor/brand/apps/editor.svg")
        self.assertEqual(icons.original_icons()["editor"], user_icon.as_uri())

    def test_first_index_governs_all_roots(self):
        self.index(self.user, "[Icon Theme]\nDirectories=preferred/apps\n[preferred/apps]\nSize=64\n")
        self.index(self.system, "[Icon Theme]\nDirectories=other/apps\n[other/apps]\nSize=64\n")
        expected = self.image(self.system / "icons/hicolor/preferred/apps/editor.svg")
        ignored = self.image(self.system / "icons/hicolor/other/apps/unlisted.svg")
        result = icons.original_icons()
        self.assertEqual(result["editor"], expected.as_uri())
        self.assertNotIn(ignored.stem, result)

    def test_invalid_and_outside_directories_are_ignored(self):
        outside = self.image(self.home / "outside/foreign.svg")
        self.index(self.system, f"""[Icon Theme]
Directories=../escape,{outside.parent},negative,actions,valid/apps
[../escape]
Size=64
[{outside.parent}]
Size=64
[negative]
Size=32
Scale=-2
[actions]
Size=64
Context=Actions
[valid/apps]
Size=64
Context=Applications
""")
        theme = self.system / "icons/hicolor"
        self.image(theme.parent / "escape/escape.svg")
        self.image(theme / "negative/negative.svg")
        self.image(theme / "actions/action.svg")
        expected = self.image(theme / "valid/apps/editor.svg")
        self.assertEqual(icons.original_icons(), {"editor": expected.as_uri()})

    def test_partial_hicolor_without_index_keeps_conventional_layout(self):
        small = self.image(self.user / "icons/hicolor/16x16/apps/editor.svg")
        expected = self.image(self.user / "icons/hicolor/32x32@2/apps/editor.svg")
        self.assertNotEqual(small.as_uri(), expected.as_uri())
        self.assertEqual(icons.original_icons()["editor"], expected.as_uri())

    def test_corrupt_index_falls_back_to_conventional_layout(self):
        self.index(self.user, "not an ini file")
        expected = self.image(self.user / "icons/hicolor/scalable/apps/editor.svg")
        self.assertEqual(icons.original_icons()["editor"], expected.as_uri())

    def test_fifo_index_falls_back_without_waiting_for_writer(self):
        theme = self.user / "icons/hicolor"
        theme.mkdir(parents=True)
        os.mkfifo(theme / "index.theme")
        expected = self.image(theme / "scalable/apps/editor.svg")
        self.assertEqual(icons.original_icons()["editor"], expected.as_uri())

    def test_oversized_index_falls_back_to_next_valid_root(self):
        self.index(self.user, "#" * (icons.ICON_INDEX_LIMIT + 1))
        self.index(self.system, "[Icon Theme]\nDirectories=brand/apps\n[brand/apps]\nSize=64\n")
        expected = self.image(self.user / "icons/hicolor/brand/apps/editor.svg")
        self.assertEqual(icons.original_icons()["editor"], expected.as_uri())

    def test_fifo_desktop_file_does_not_block_other_entries(self):
        path = self.desktop("blocked.desktop", "")
        path.unlink()
        os.mkfifo(path)
        good = self.image(self.home / "good.svg")
        self.desktop("good.desktop", f"[Desktop Entry]\nIcon={good}\n")
        self.assertEqual(icons.original_icons()[str(good)], good.as_uri())

    def test_invalid_zero_size_conventional_directory_is_ignored(self):
        theme = self.user / "icons/hicolor"
        self.image(theme / "0x0/apps/invalid.svg")
        expected = self.image(theme / "32x32@2/apps/editor.svg")
        self.assertEqual(icons.original_icons(), {"editor": expected.as_uri()})

    def test_unreadable_icon_does_not_discard_its_neighbors(self):
        folder = self.user / "icons/hicolor/scalable/apps"
        broken = self.image(folder / "broken.svg")
        good = self.image(folder / "good.svg")
        is_file = icons.is_icon_file

        def readable(entry):
            if Path(entry.path) == broken:
                raise PermissionError("unreadable icon")
            return is_file(entry)

        with patch.object(icons, "is_icon_file", readable):
            self.assertEqual(icons.original_icons(), {"good": good.as_uri()})

    def test_lower_priority_copies_skip_file_checks_after_valid_winner(self):
        theme = self.user / "icons/hicolor"
        winner = self.image(theme / "scalable/apps/editor.svg")
        duplicate = self.image(theme / "64x64/apps/editor.png")
        self.image(self.system / "icons/hicolor/scalable/apps/editor.svg")
        self.desktop("one.desktop", f"[Desktop Entry]\nIcon={winner}\n")
        self.desktop("two.desktop", f"[Desktop Entry]\nIcon={winner}\n")
        checked = []
        direct = []
        original = Path.is_file
        original_entry = icons.is_icon_file

        def tracked(path):
            direct.append(path)
            return original(path)

        def tracked_entry(entry):
            checked.append(Path(entry.path))
            return original_entry(entry)

        with patch.object(Path, "is_file", tracked), patch.object(icons, "is_icon_file", tracked_entry):
            result = icons.original_icons()
        self.assertEqual(result["editor"], winner.as_uri())
        self.assertEqual(result[str(winner)], winner.as_uri())
        self.assertEqual(checked, [winner], "one directory-entry lookup")
        self.assertEqual(direct, [winner], "one separate direct path lookup")
        self.assertNotIn(duplicate, checked)
        self.assertNotIn(self.system / "icons/hicolor/scalable/apps/editor.svg", checked)

    def test_invalid_preferred_copy_still_uses_valid_fallback(self):
        theme = self.user / "icons/hicolor"
        invalid = theme / "scalable/apps/editor.svg"
        invalid.parent.mkdir(parents=True)
        invalid.symlink_to(self.home / "missing.svg")
        fallback = self.image(theme / "64x64/apps/editor.png")
        self.assertEqual(icons.original_icons()["editor"], fallback.as_uri())

    def test_index_does_not_recheck_lower_priority_icons(self):
        winner = self.image(self.user / "icons/hicolor/scalable/apps/editor.svg")
        alternate = self.image(self.user / "icons/hicolor/scalable/apps/editor.png")
        smaller = self.image(self.user / "icons/hicolor/32x32/apps/editor.png")
        system = self.image(self.system / "icons/hicolor/scalable/apps/editor.svg")
        pixmap = self.image(self.system / "pixmaps/editor.xpm")
        other = self.image(self.system / "pixmaps/other.png")
        checked = []
        is_file = icons.is_icon_file

        def record(entry):
            checked.append(Path(entry.path))
            return is_file(entry)

        with patch.object(icons, "is_icon_file", record), patch.object(
                Path, "is_file", side_effect=AssertionError("unexpected explicit path stat")):
            result = icons.original_icons()
        self.assertEqual(result, {"editor": winner.as_uri(), "other": other.as_uri()})
        self.assertEqual(checked, [winner, other])
        for path in (alternate, smaller, system, pixmap):
            self.assertNotIn(path, checked)

    def test_invalid_high_priority_candidate_does_not_hide_valid_fallback(self):
        folder = self.user / "icons/hicolor/scalable/apps"
        folder.mkdir(parents=True)
        (folder / "editor.svg").symlink_to(folder / "missing.svg")
        (folder / "viewer.svg").mkdir()
        editor = self.image(folder / "editor.png")
        viewer = self.image(self.system / "pixmaps/viewer.png")
        linked = folder / "linked.svg"
        linked.symlink_to(editor)
        self.assertEqual(icons.original_icons(), {
            "editor": editor.as_uri(), "viewer": viewer.as_uri(), "linked": linked.as_uri()})

    def test_missing_theme_declaration_is_not_read_twice(self):
        winner = self.image(self.user / "icons/hicolor/scalable/apps/editor.svg")
        self.index(self.system, "corrupt theme")
        with patch.object(icons, "declared_dirs", wraps=icons.declared_dirs) as read:
            self.assertEqual(icons.original_icons(), {"editor": winner.as_uri()})
            self.assertEqual([call.args[0] for call in read.call_args_list],
                             [self.home / ".icons/hicolor", self.user / "icons/hicolor",
                              self.system / "icons/hicolor"])
        # The cache lasts only for this scan; a new index is observed next time.
        self.index(self.system, "[Icon Theme]\nDirectories=brand/apps\n[brand/apps]\nSize=64\n")
        replacement = self.image(self.system / "icons/hicolor/brand/apps/editor.svg")
        self.assertEqual(icons.original_icons(), {"editor": replacement.as_uri()})

    def test_scandir_preserves_file_type_format_and_symlink_fallback(self):
        folder = self.user / "icons/hicolor/scalable/apps"
        preferred = self.image(folder / "editor.SVG")
        self.image(folder / "editor.png")
        self.image(folder / "unrelated.txt")
        os.mkfifo(folder / "fifo.svg")
        fifo_fallback = self.image(folder / "fifo.png")
        (folder / "broken.svg").symlink_to(folder / "missing")
        broken_fallback = self.image(folder / "broken.png")
        linked = folder / "linked.svg"
        linked.symlink_to(preferred)
        self.assertEqual(icons.original_icons(), {
            "editor": preferred.as_uri(), "fifo": fifo_fallback.as_uri(),
            "broken": broken_fallback.as_uri(), "linked": linked.as_uri()})
        preferred.unlink()
        self.assertEqual(icons.original_icons()["editor"], (folder / "editor.png").as_uri())
        self.assertNotIn("linked", icons.original_icons())

    def test_candidate_names_keep_path_suffix_semantics(self):
        folder = self.home / "candidate-names"
        names = (".svg", "..svg", "...svg", ".hidden.svg", "한글.아이콘.SVG",
                 "a..png", "a.png.", "logo.svgz", "test", "name with space.xpm",
                 "mixed.PNG", "mixed.SVG")
        for name in names:
            self.image(folder / name)
        expected = {}
        for name in sorted(names, key=lambda n: (icons.ICON_FORMAT_ORDER.get(Path(n).suffix.lower(), 99), n)):
            path = folder / name
            if path.suffix.lower() in icons.ICON_FORMAT_ORDER:
                expected.setdefault(path.stem, path.as_uri())
        result = {}
        icons.collect(folder, result)
        self.assertEqual(list(result.items()), list(expected.items()))

    def test_candidate_scan_avoids_path_objects_for_rejected_names(self):
        folder = self.home / "candidate-scan"
        winner = self.image(folder / "new.svg")
        for i in range(100):
            self.image(folder / f"old{i}.png")
            self.image(folder / f"ignored{i}.txt")
        result = {f"old{i}": "existing" for i in range(100)}
        with patch.object(icons, "Path", wraps=Path) as construct:
            icons.collect(folder, result)
        construct.assert_not_called()
        self.assertEqual(result["new"], winner.as_uri())
        self.assertEqual(len(result), 101)

    def test_candidate_scan_preserves_priorities_and_invalid_fallback(self):
        folder = self.home / "candidate-fallback"
        folder.mkdir()
        (folder / "broken.svg").symlink_to(folder / "missing")
        broken = self.image(folder / "broken.png")
        os.mkfifo(folder / "fifo.svg")
        fifo = self.image(folder / "fifo.png")
        winner = self.image(folder / "winner.SVG")
        self.image(folder / "winner.svg")
        self.image(folder / "winner.png")
        result = {}
        icons.collect(folder, result)
        self.assertEqual(result, {"broken": broken.as_uri(), "fifo": fifo.as_uri(),
                                  "winner": winner.as_uri()})

    def test_bad_desktop_file_does_not_discard_other_apps(self):
        good = self.image(self.home / "good.svg")
        bad = self.desktop("bad.desktop", "")
        bad.write_bytes(b"[Desktop Entry]\nIcon=\xff\n")
        self.desktop("nested/good.desktop", f"[Desktop Entry]\nIcon={good}\n")
        self.assertEqual(icons.original_icons(), {str(good): good.as_uri()})


if __name__ == "__main__":
    unittest.main()
