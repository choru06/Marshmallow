#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Resolve actual temporary app icons, including XDG and desktop-file variants."""
import importlib.util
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

    def test_bad_desktop_file_does_not_discard_other_apps(self):
        good = self.image(self.home / "good.svg")
        bad = self.desktop("bad.desktop", "")
        bad.write_bytes(b"[Desktop Entry]\nIcon=\xff\n")
        self.desktop("nested/good.desktop", f"[Desktop Entry]\nIcon={good}\n")
        self.assertEqual(icons.original_icons(), {str(good): good.as_uri()})


    def test_desktop_icon_fast_path_matches_original_parser(self):
        import random
        import re

        def reference(content):
            escapes = {"s": " ", "n": "\n", "t": "\t", "r": "\r", "\\": "\\"}
            main = False
            for raw_line in content.splitlines():
                line = raw_line.strip()
                if line.startswith("["):
                    main = line == "[Desktop Entry]"
                    continue
                if not main or line.startswith("#"):
                    continue
                key, separator, value = line.partition("=")
                if separator and re.fullmatch(r"Icon(?:\[[^\]]+\])?", key.strip()):
                    yield re.sub(r"\\([sntr\\])", lambda match: escapes[match[1]], value.strip())

        rng = random.Random(92)
        keys = ['Icon', 'Icon[ko]', 'Icon[]', 'Icon[ ]', 'Icon[[]',
                'Icon[ko]]', 'Icon [ko]', 'Iconx', 'Icon\t', 'icon',
                'Name', 'Icon[ko_KR.UTF-8]', 'Icon[é]', 'Icon[=]']
        values = ['/tmp/한글.svg', r'/tmp/a\sb.svg', r'file:///tmp/a\\b.png',
                  r'a\q\n\r\t', '', '  named.svg  ', 'a=b']
        lines = ['[Desktop Entry]']
        for i in range(20000):
            lines.append(rng.choice(['', ' ', '\t', '\u3000']) + rng.choice(keys)
                         + rng.choice(['=', ' = ', '\t=', '']) + rng.choice(values))
            if i % 137 == 0:
                lines.extend(['[Desktop Action Other]', 'Icon=ignore', '[Desktop Entry]'])
        for start in range(0, len(lines), 200):
            content = '[Desktop Entry]\n' + '\n'.join(lines[start:start+200])
            path = self.desktop("generated.desktop", content)
            self.assertEqual(list(icons.desktop_icon_names(path)), list(reference(content)))

    def test_icon_basename_fast_path_matches_pathlib(self):
        import random
        rng = random.Random(25)
        names = ['.svg', '..svg', '...svg', '....PNG', '.hidden.svg',
                 'a.SvGz', 'a.', 'a..png', '한글.svg', 'a\\b.svg', 'a\n.svg']
        names += [''.join(rng.choices('.abc한글 ', k=rng.randrange(1, 25)))
                  + rng.choice(['.svg', '.SVGZ', '.txt', '.png', '.XPM', ''])
                  for _ in range(10000)]
        for name in names:
            path = Path(name)
            rank = icons.ICON_FORMAT_ORDER.get(path.suffix.lower())
            expected = None if rank is None else (rank, path.stem)
            self.assertEqual(icons.icon_name(name), expected, repr(name))

    def test_dotfile_and_case_sensitive_stems_remain_distinct(self):
        folder = self.user / "icons/hicolor/scalable/apps"
        hidden = self.image(folder / ".hidden.SVG")
        double_dot = self.image(folder / "..svg")
        upper = self.image(folder / "Editor.svg")
        lower = self.image(folder / "editor.png")
        self.image(folder / ".svg")
        self.assertEqual(icons.original_icons(), {
            ".hidden": hidden.as_uri(), ".": double_dot.as_uri(),
            "Editor": upper.as_uri(), "editor": lower.as_uri()})


if __name__ == "__main__":
    unittest.main()
