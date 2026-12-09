#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Screenshot helper contracts; no real screen or personal files are accessed."""
import base64
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("capture", ROOT / "companion-shell/capture.py")
capture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jWZkAAAAASUVORK5CYII=")


class CaptureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="mm-capture-")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "한글 사진" / "Screenshots"
        self.patch(capture, "screenshot_folder", return_value=self.folder)
        self.patch(capture.shutil, "which", side_effect=lambda name: "/usr/bin/" + name)
        self.patch(capture, "CANCEL_REQUESTED", False)
        self.commands = []
        self.process = Mock(pid=4321)
        self.process.wait.return_value = 0
        self.process.poll.return_value = 0

    def patch(self, target, name, *args, **kwargs):
        patcher = patch.object(target, name, *args, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def fake_capture(self, command, **kwargs):
        self.commands.append((command, kwargs))
        Path(command[-1]).write_bytes(PNG)
        return self.process

    def install_process(self, effect=None):
        return self.patch(capture.subprocess, "Popen", side_effect=effect or self.fake_capture)

    def test_modes_pointer_and_private_unique_results(self):
        self.install_process()
        files = []
        for mode, flag in capture.MODES.items():
            value = capture.capture(mode, "true")
            command, options = self.commands[-1]
            self.assertIn(flag, command)
            self.assertIn("--pointer", command)
            self.assertIn("--new-instance", command)
            self.assertTrue(options["start_new_session"])
            self.assertEqual(value["url"], Path(value["path"]).as_uri())
            self.assertEqual(Path(value["path"]).stat().st_mode & 0o777, 0o600)
            files.append(value["file"])
        self.assertEqual(len(set(files)), 4)

    def test_current_monitor_uses_spectacle_current_flag(self):
        self.install_process()
        capture.capture("current", "false")
        self.assertIn("--current", self.commands[0][0])

    def test_standalone_full_and_current_use_grim(self):
        self.install_process()
        capture.capture("full", "true", standalone=True)
        self.assertEqual(self.commands[0][0][:-1], ["/usr/bin/grim", "-c"])
        capture.capture("current", "false", standalone=True, output_name="DP-1")
        self.assertEqual(self.commands[1][0][:-1], ["/usr/bin/grim", "-o", "DP-1"])

    def test_standalone_region_uses_validated_slurp_geometry(self):
        selector = Mock(pid=4322, returncode=0)
        selector.communicate.return_value = (b"-20,10 400x300\n", None)
        selector.poll.return_value = 0
        def spawn(command, **options):
            if command == ["/usr/bin/slurp"]:
                return selector
            return self.fake_capture(command, **options)
        self.install_process(spawn)
        capture.capture("region", "false", standalone=True)
        self.assertEqual(self.commands[0][0][:-1], ["/usr/bin/grim", "-g", "-20,10 400x300"])
        selector.communicate.return_value = (b"invalid; command", None)
        with self.assertRaises(capture.CaptureError):
            capture.capture("region", "false", standalone=True)
        self.assertEqual(len(self.commands), 1)

    def test_standalone_unsupported_modes_never_spawn(self):
        process = self.install_process()
        for mode, name in (("window", ""), ("current", ""), ("current", "DP-1\nDP-2")):
            with self.assertRaises(capture.CaptureError):
                capture.capture(mode, "false", standalone=True, output_name=name)
        process.assert_not_called()

    def test_pointer_off_is_absent_from_arguments(self):
        self.install_process()
        capture.capture("full", "false")
        self.assertNotIn("--pointer", self.commands[0][0])

    def test_invalid_options_have_no_side_effects(self):
        process = self.install_process()
        for args in (("full;shutdown", "false"), ("full", "yes"), ("region", "1"), ("", "false")):
            with self.subTest(args=args), self.assertRaises(capture.CaptureError):
                capture.capture(*args)
        process.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_unknown_cli_arguments_do_not_capture(self):
        process = self.install_process()
        for args in ([], ["capture"], ["capture", "full", "false", "extra"], ["delete", "/tmp/file"]):
            with self.assertRaises(capture.CaptureError):
                capture.main(args)
        process.assert_not_called()

    def test_unavailable_tool_does_not_create_folder(self):
        capture.shutil.which.side_effect = lambda _: None
        with self.assertRaisesRegex(capture.CaptureError, "Spectacle"):
            capture.capture("full", "false")
        self.assertFalse(self.folder.exists())

    def test_existing_result_is_preserved_after_failed_capture(self):
        self.folder.mkdir(parents=True)
        old = self.folder / "keep.png"
        old.write_bytes(PNG)
        self.install_process()
        self.process.wait.return_value = 1
        with self.assertRaises(capture.CaptureError):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), [old])
        self.assertEqual(old.read_bytes(), PNG)

    def test_region_escape_cleans_empty_reservation(self):
        self.install_process(lambda command, **kwargs: self.process)
        with self.assertRaises(capture.CaptureCancelled):
            capture.capture("region", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_empty_fullscreen_is_a_failure(self):
        self.install_process(lambda command, **kwargs: self.process)
        with self.assertRaises(capture.CaptureError):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_corrupt_image_is_not_a_success(self):
        def corrupt(command, **kwargs):
            Path(command[-1]).write_bytes(b"not an image" * 8)
            return self.process
        self.install_process(corrupt)
        with self.assertRaises(capture.CaptureError):
            capture.capture("window", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_replaced_symlink_is_removed_without_changing_destination(self):
        outside = Path(self.temp.name) / "keep.txt"
        outside.write_text("unchanged")
        def replace(command, **kwargs):
            target = Path(command[-1])
            target.unlink()
            target.symlink_to(outside)
            return self.process
        self.install_process(replace)
        with self.assertRaises(OSError):
            capture.capture("full", "false")
        self.assertEqual(outside.read_text(), "unchanged")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_timeout_stops_only_own_process_group_and_cleans_file(self):
        self.install_process(lambda command, **kwargs: self.process)
        self.process.wait.side_effect = [subprocess.TimeoutExpired("spectacle", 0.2), 0]
        self.process.poll.return_value = None
        self.patch(capture.time, "monotonic", side_effect=[0, 0, 121])
        kill = self.patch(capture.os, "killpg")
        with self.assertRaisesRegex(capture.CaptureError, "2분"):
            capture.capture("region", "false")
        kill.assert_called_once_with(4321, signal.SIGTERM)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_cancel_before_launch_allocates_nothing(self):
        capture.CANCEL_REQUESTED = True
        process = self.install_process()
        with self.assertRaises(capture.CaptureCancelled):
            capture.capture("full", "false")
        process.assert_not_called()
        self.assertFalse(self.folder.exists())

    def test_cancel_during_final_wait_discards_completed_capture(self):
        self.install_process()

        def finish(timeout):
            capture.cancel_signal(signal.SIGTERM, None)
            return 0

        self.process.wait.side_effect = finish
        with self.assertRaises(capture.CaptureCancelled):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_cancel_during_image_validation_discards_capture(self):
        self.install_process()
        validate = capture.validate_image

        def finish(fd):
            result = validate(fd)
            capture.cancel_signal(signal.SIGTERM, None)
            return result

        self.patch(capture, "validate_image", side_effect=finish)
        with self.assertRaises(capture.CaptureCancelled):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_replacement_after_validation_does_not_chmod_unrelated_inode(self):
        self.install_process()
        outside = Path(self.temp.name) / "other.png"
        outside.write_bytes(PNG)
        outside.chmod(0o644)
        validate = capture.validate_image

        def replace_after_validation(fd):
            result = validate(fd)
            target = Path(self.commands[-1][0][-1])
            target.unlink()
            target.hardlink_to(outside)
            return result

        self.patch(capture, "validate_image", side_effect=replace_after_validation)
        with self.assertRaises(capture.CaptureError):
            capture.capture("full", "false")
        self.assertEqual(outside.stat().st_mode & 0o777, 0o644)
        self.assertEqual(outside.read_bytes(), PNG)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_external_writer_never_exposes_partial_public_png(self):
        def writing(command, **options):
            target = Path(command[-1])
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o700)
            self.assertEqual(list(self.folder.glob("marshmallow-*.png")), [])
            target.write_bytes(PNG[:12])
            self.assertEqual(list(self.folder.glob("marshmallow-*.png")), [])
            target.write_bytes(PNG)
            return self.process
        self.install_process(writing)
        result = capture.capture("full", "false")
        self.assertEqual(Path(result["path"]).read_bytes(), PNG)
        self.assertEqual(list(self.folder.iterdir()), [Path(result["path"])])

    def test_existing_public_name_never_overwritten_or_removed(self):
        self.install_process()
        real_link = os.link
        occupied = []
        def collide(source, name, **options):
            target = self.folder / name
            target.write_bytes(b"existing")
            occupied.append(target)
            return real_link(source, name, **options)
        self.patch(capture.os, "link", side_effect=collide)
        with self.assertRaises(FileExistsError):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), occupied)
        self.assertEqual(occupied[0].read_bytes(), b"existing")

    def test_destination_replacement_leaves_foreign_path_untouched(self):
        self.install_process()
        validate = capture.validate_image
        moved = self.folder.with_name("Moved")
        replacement = []
        def swap(fd):
            info = validate(fd)
            old_target = Path(self.commands[-1][0][-1])
            self.folder.rename(moved)
            self.folder.mkdir()
            old_target.parent.mkdir()
            old_target.write_bytes(b"foreign")
            replacement.append(old_target)
            return info
        self.patch(capture, "validate_image", side_effect=swap)
        with self.assertRaises(capture.CaptureError):
            capture.capture("full", "false")
        self.assertEqual(replacement[0].read_bytes(), b"foreign")
        self.assertEqual(list(moved.iterdir()), [])

    def test_same_inode_change_before_chmod_is_rejected(self):
        self.install_process()
        validate = capture.validate_image
        def changed(fd):
            info = validate(fd)
            target = Path(self.commands[-1][0][-1])
            target.write_bytes(PNG + b"modified")
            return info
        self.patch(capture, "validate_image", side_effect=changed)
        with self.assertRaises(capture.CaptureError):
            capture.capture("full", "false")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_region_cancellation_after_selector_never_launches_capture(self):
        process = self.install_process()
        def select(_):
            capture.CANCEL_REQUESTED = True
            return "0,0 10x10"
        self.patch(capture, "select_region", side_effect=select)
        with self.assertRaises(capture.CaptureCancelled):
            capture.capture("region", "false", standalone=True)
        process.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])

    def make_result(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        target = self.folder / "marshmallow-20261202-123456-Ab_123.png"
        target.write_bytes(PNG)
        return target

    def test_open_result_uses_validated_uri_and_preserves_spaces(self):
        target = self.make_result()
        spawn = self.patch(capture, "spawn_opener", return_value=4321)
        self.patch(capture.os, "waitpid", return_value=(4321, 0))
        for kind, expected in (("file", target), ("folder", target.parent)):
            capture.open_result(kind, target.name)
            self.assertEqual(spawn.call_args.args[0], ["/usr/bin/xdg-open", expected.as_uri()])

    def test_open_rejects_paths_missing_files_and_symlinks(self):
        target = self.make_result()
        spawn = self.patch(capture, "spawn_opener")
        for name in ("../" + target.name, str(target), "other.png", "marshmallow-20261202-123456-missing.png"):
            with self.assertRaises(capture.CaptureError):
                capture.open_result("file", name)
        target.unlink()
        target.symlink_to(Path(self.temp.name) / "outside.png")
        with self.assertRaises(capture.CaptureError):
            capture.open_result("file", target.name)
        spawn.assert_not_called()

    def test_open_path_refuses_same_basename_in_changed_folder(self):
        target = self.make_result()
        spawn = self.patch(capture, "spawn_opener", return_value=4321)
        self.patch(capture.os, "waitpid", return_value=(4321, 0))
        for kind, expected in (("file", target), ("folder", target.parent)):
            capture.main(["open-path", kind, str(target)])
            self.assertEqual(spawn.call_args.args[0], ["/usr/bin/xdg-open", expected.as_uri()])
        spawn.reset_mock()
        for kind in ("file", "folder"):
            for wrong in (str(target.parent.parent / target.name), target.name, str(target.parent / "other.png")):
                with self.subTest(kind=kind, wrong=wrong), self.assertRaises(capture.CaptureError):
                    capture.main(["open-path", kind, wrong])
        spawn.assert_not_called()

    def test_mark_preview_and_opaque_redaction_preserve_original(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261206-123456-source.png"
        Image.new("RGBA", (17, 11), (7, 19, 231, 73)).save(target)
        original = target.read_bytes()
        p = capture.main(["edit-copy", str(target), "mark-preview"])
        self.assertEqual((p["width"], p["height"]), (17, 11))
        import io
        with Image.open(io.BytesIO(base64.b64decode(p["png"]))) as preview:
            self.assertEqual(preview.size, (17, 11))
        result = capture.main(["edit-copy", str(target), "redact", "2,3,9,8", p["token"]])
        with Image.open(result["path"]) as image:
            for y in range(11):
                for x in range(17):
                    self.assertEqual(image.getpixel((x, y)), (0, 0, 0, 255)
                                     if 2 <= x < 9 and 3 <= y < 8 else (7, 19, 231, 73))
        self.assertEqual(target.read_bytes(), original)
        self.assertEqual(Path(result["path"]).stat().st_mode & 0o777, 0o600)

    def test_mark_outline_leaves_interior_and_exterior_pixels(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261206-123456-source.png"
        Image.new("RGBA", (17, 11), (7, 19, 231, 73)).save(target)
        p = capture.edit_copy(str(target), "mark-preview")
        result = capture.edit_copy(str(target), "outline", "1,1,16,10", p["token"])
        with Image.open(result["path"]) as image:
            self.assertEqual(image.getpixel((1, 1)), (255, 213, 0, 255))
            self.assertEqual(image.getpixel((8, 5)), (7, 19, 231, 73))
            self.assertEqual(image.getpixel((0, 0)), (7, 19, 231, 73))

    def test_mark_invalid_rectangle_and_stale_preview_never_save(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261206-123456-source.png"
        Image.new("RGBA", (17, 11), "blue").save(target)
        p = capture.edit_copy(str(target), "mark-preview")
        for rect in ("0,0,0,1", "1,1,18,4", "-1,0,2,3", "0,0,2,12", "00,0,1,1", "0,0,1,1;", "0,0,1"):
            with self.assertRaises(capture.CaptureError):
                capture.edit_copy(str(target), "redact", rect, p["token"])
        with self.assertRaises(capture.CaptureError):
            capture.edit_copy(str(target), "redact", "0,0,1,1", "0" * 64)
        Image.new("RGBA", (17, 11), "red").save(target)
        with self.assertRaises(capture.CaptureError):
            capture.edit_copy(str(target), "redact", "0,0,1,1", p["token"])
        self.assertEqual(list(self.folder.iterdir()), [target])

    def test_mark_preview_bounded_and_full_edge_redaction(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261206-123456-source.png"
        Image.new("RGB", (800, 400), "red").save(target)
        p = capture.edit_copy(str(target), "mark-preview")
        import io
        with Image.open(io.BytesIO(base64.b64decode(p["png"]))) as preview:
            self.assertEqual(preview.size, (320, 160))
        result = capture.edit_copy(str(target), "redact", "0,0,800,400", p["token"])
        with Image.open(result["path"]) as image:
            self.assertEqual(image.getextrema(), ((0, 0), (0, 0), (0, 0), (255, 255)))

    def test_edit_copy_rotation_and_square_preserve_original(self):
        try:
            from PIL import Image, PngImagePlugin
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261202-123456-source.png"
        source = Image.new("RGBA", (5, 3), "blue")
        source.putpixel((0, 0), (255, 0, 0, 255))
        source.putpixel((1, 0), (0, 255, 0, 255))
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("Comment", "private")
        source.save(target, pnginfo=metadata)
        original = target.read_bytes()
        for kind, size, pixel, expected in (
                ("rotate-left", (3, 5), (0, 4), (255, 0, 0, 255)),
                ("rotate-right", (3, 5), (2, 0), (255, 0, 0, 255)),
                ("crop-square", (3, 3), (0, 0), (0, 255, 0, 255))):
            value = capture.edit_copy(str(target), kind)
            result = Path(value["path"])
            self.assertNotEqual(result, target)
            self.assertEqual(result.parent, self.folder)
            self.assertEqual(result.stat().st_mode & 0o777, 0o600)
            self.assertEqual(value["url"], result.as_uri())
            with Image.open(result) as edited:
                self.assertEqual(edited.size, size)
                self.assertEqual(edited.getpixel(pixel), expected)
                self.assertNotIn("Comment", edited.info)
            self.assertEqual(target.read_bytes(), original)
        self.assertEqual(len(list(self.folder.iterdir())), 4)

    def test_preview_and_edit_strip_metadata_without_changing_transparency(self):
        import io
        try:
            from PIL import Image, PngImagePlugin
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261206-123456-source.png"
        for mode in ("P", "RGB", "RGBA"):
            with self.subTest(mode=mode):
                source = Image.new(mode, (5, 3))
                options = {}
                if mode == "P":
                    source.putpalette([255, 0, 0, 0, 255, 0] + [0] * 762)
                    source.putpixel((0, 0), 1)
                    options["transparency"] = 0
                elif mode == "RGB":
                    source.putpixel((0, 0), (255, 0, 0))
                    options["transparency"] = (0, 0, 0)
                else:
                    source.putpixel((0, 0), (255, 0, 0, 73))
                metadata = PngImagePlugin.PngInfo()
                metadata.add_text("Comment", "private")
                exif = Image.Exif()
                exif[0x010e] = "private description"
                source.save(target, pnginfo=metadata, icc_profile=b"private profile",
                            exif=exif, dpi=(96, 96), **options)
                original = target.read_bytes()
                with Image.open(target) as image:
                    expected = image.convert("RGBA")
                preview = capture.edit_copy(str(target), "mark-preview")
                result = capture.edit_copy(str(target), "rotate-right")
                for output, pixels in (
                        (io.BytesIO(base64.b64decode(preview["png"])), expected),
                        (result["path"], expected.transpose(Image.Transpose.ROTATE_270))):
                    with Image.open(output) as image:
                        self.assertEqual(image.mode, "RGBA")
                        self.assertEqual(image.size, pixels.size)
                        self.assertEqual(image.tobytes(), pixels.tobytes())
                        for key in ("Comment", "icc_profile", "exif", "dpi", "transparency"):
                            self.assertNotIn(key, image.info)
                self.assertEqual(target.read_bytes(), original)

    def test_edit_copy_rejects_invalid_and_oversize_sources(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261202-123456-source.png"
        Image.new("RGB", (2, 2)).save(target)
        link = self.folder / "marshmallow-20261202-123456-link.png"
        link.symlink_to(target)
        outside = self.folder.parent / target.name
        outside.write_bytes(target.read_bytes())
        for path, kind in ((target, "unknown"), (link, "rotate-left"), (outside, "rotate-left")):
            with self.assertRaises(capture.CaptureError):
                capture.edit_copy(str(path), kind)
        with patch.object(capture, "EDIT_MAX_PIXELS", 3):
            with self.assertRaises(capture.CaptureError):
                capture.edit_copy(str(target), "rotate-left")
        target.write_bytes(b"not a PNG")
        with self.assertRaises(capture.CaptureError):
            capture.edit_copy(str(target), "rotate-left")
        self.assertEqual(set(self.folder.iterdir()), {target, link})

    def test_edit_copy_collision_and_failed_encoding_never_overwrite(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261202-123456-source.png"
        Image.new("RGB", (2, 3)).save(target)
        original = target.read_bytes()
        with patch.object(capture.os, "link", side_effect=FileExistsError):
            with self.assertRaises(OSError):
                capture.edit_copy(str(target), "rotate-right")
        with patch.object(Image.Image, "save", side_effect=OSError("disk full")):
            with self.assertRaises(capture.CaptureError):
                capture.edit_copy(str(target), "crop-square")
        self.assertEqual(list(self.folder.iterdir()), [target])
        self.assertEqual(target.read_bytes(), original)

    def test_edit_copy_rejects_source_replacement_and_cancellation(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        self.folder.mkdir(parents=True)
        target = self.folder / "marshmallow-20261202-123456-source.png"
        Image.new("RGB", (3, 5)).save(target)
        with patch.object(capture, "CANCEL_REQUESTED", True):
            with self.assertRaises(capture.CaptureCancelled):
                capture.edit_copy(str(target), "rotate-left")
        original_save = Image.Image.save
        replacement = self.folder.parent / "replacement.png"
        Image.new("RGB", (1, 2), "red").save(replacement)
        def replace_source(image, *args, **kwargs):
            original_save(image, *args, **kwargs)
            replacement.replace(target)
        with patch.object(Image.Image, "save", replace_source):
            with self.assertRaises(capture.CaptureError):
                capture.edit_copy(str(target), "rotate-left")
        self.assertEqual(list(self.folder.iterdir()), [target])

    def test_copy_image_sends_only_validated_png_bytes_to_wl_copy(self):
        target = self.make_result()

        def read_clipboard(argv, *, stdin, **kwargs):
            self.assertEqual(argv, ["/usr/bin/wl-copy", "--type", "image/png"])
            self.assertEqual(os.read(stdin, len(PNG) + 1), PNG)
            self.assertTrue(kwargs["check"])

        run = self.patch(capture.subprocess, "run", side_effect=read_clipboard)
        self.assertIsNone(capture.main(["copy-image", str(target)]))
        run.assert_called_once()

    def test_copy_image_rejects_traversal_links_and_non_png_files(self):
        target = self.make_result()
        outside = self.folder.parent / target.name
        outside.write_bytes(PNG)
        symlink = self.folder / "marshmallow-20261202-123456-symlink.png"
        symlink.symlink_to(outside)
        hardlink = self.folder / "marshmallow-20261202-123456-hardlink.png"
        hardlink.hardlink_to(outside)
        fifo = self.folder / "marshmallow-20261202-123456-fifo.png"
        os.mkfifo(fifo)
        target.write_bytes(b"not a PNG" * 8)
        run = self.patch(capture.subprocess, "run")
        for path in (target, outside, symlink, hardlink, fifo, target.name,
                     self.folder / ".." / "Screenshots" / target.name):
            with self.subTest(path=path), self.assertRaises(capture.CaptureError):
                capture.copy_image(str(path))
        run.assert_not_called()

    def test_copy_image_reports_missing_clipboard_tool_and_failed_handoff(self):
        target = self.make_result()
        which = self.patch(capture.shutil, "which", return_value=None)
        with self.assertRaises(capture.CaptureError) as caught:
            capture.copy_image(str(target))
        self.assertEqual(caught.exception.code, "copy-unavailable")
        which.return_value = "/usr/bin/wl-copy"
        self.patch(capture.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "wl-copy"))
        with self.assertRaises(capture.CaptureError) as caught:
            capture.copy_image(str(target))
        self.assertEqual(caught.exception.code, "copy-failed")

    def test_open_command_failure_is_reported(self):
        target = self.make_result()
        self.patch(capture, "spawn_opener", return_value=4321)
        self.patch(capture.os, "waitpid", return_value=(4321, 4 << 8))
        with self.assertRaisesRegex(capture.CaptureError, "열지 못했습니다"):
            capture.open_result("folder", target.name)

    def test_opener_spawn_failure_is_reported(self):
        target = self.make_result()
        self.patch(capture, "spawn_opener", side_effect=OSError("cannot launch"))
        with self.assertRaisesRegex(capture.CaptureError, "열지 못했습니다"):
            capture.open_result("file", target.name)

    def test_long_running_opener_is_detached_and_never_killed_on_handoff(self):
        target = self.make_result()
        marker = Path(self.temp.name) / "opener.json"
        executable = Path(self.temp.name) / "xdg-open"
        executable.write_text("#!/usr/bin/python3\nimport json,os,time\nfrom pathlib import Path\n"
                              "Path(" + repr(str(marker)) + ").write_text(json.dumps({"
                              "'pid':os.getpid(),'sid':os.getsid(0),"
                              "'streams':[os.readlink('/proc/self/fd/'+str(fd)) for fd in (0,1,2)]}))\n"
                              "print('viewer output is not helper JSON',flush=True)\ntime.sleep(30)\n")
        executable.chmod(0o700)
        capture.shutil.which.side_effect = lambda _name: str(executable)
        spawn = capture.spawn_opener
        children = []

        def remember_child(*args, **kwargs):
            pid = spawn(*args, **kwargs)
            children.append(pid)
            return pid

        self.patch(capture, "spawn_opener", side_effect=remember_child)
        try:
            started = time.monotonic()
            self.assertIsNone(capture.open_result("file", target.name))
            self.assertLess(time.monotonic() - started, 2, "handoff must not wait for the viewer to exit")
            expires = time.monotonic() + 2
            while not marker.exists() and time.monotonic() < expires:
                time.sleep(0.02)
            self.assertTrue(marker.exists(), "test opener did not start")
            data = json.loads(marker.read_text())
            self.assertEqual(data["sid"], data["pid"])
            self.assertNotEqual(data["sid"], os.getsid(0))
            self.assertEqual(data["streams"], [os.devnull] * 3)
            os.kill(data["pid"], 0)  # Still alive after open_result has returned.
            self.assertEqual(target.read_bytes(), PNG)
        finally:
            # Only the disposable viewer from this test is terminated here.
            for pid in children:
                try:
                    os.kill(pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                os.waitpid(pid, 0)

    def test_real_opener_immediate_failure_is_reported(self):
        target = self.make_result()
        executable = Path(self.temp.name) / "xdg-open"
        executable.write_text("#!/usr/bin/python3\nraise SystemExit(4)\n")
        executable.chmod(0o700)
        capture.shutil.which.side_effect = lambda _name: str(executable)
        with self.assertRaisesRegex(capture.CaptureError, "열지 못했습니다"):
            capture.open_result("file", target.name)

    def test_folder_still_opens_after_the_image_is_removed(self):
        target = self.make_result()
        target.unlink()
        spawn = self.patch(capture, "spawn_opener", return_value=4321)
        self.patch(capture.os, "waitpid", return_value=(4321, 0))
        capture.open_result("folder", target.name)
        self.assertEqual(spawn.call_args.args[0], ["/usr/bin/xdg-open", target.parent.as_uri()])
        with self.assertRaises(capture.CaptureError):
            capture.open_result("file", target.name)


class CaptureRgbaReuseTests(unittest.TestCase):
    def test_rgba_edits_do_not_convert_and_preserve_pixels(self):
        try:
            from PIL import Image, ImageDraw, PngImagePlugin
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            target = folder / "marshmallow-20261208-123456-source.png"
            source = Image.new("RGBA", (17, 11), (7, 19, 231, 73))
            source.putpixel((0, 0), (255, 0, 0, 127))
            metadata = PngImagePlugin.PngInfo()
            metadata.add_text("Comment", "private")
            source.save(target, pnginfo=metadata, icc_profile=b"private profile", dpi=(96, 96))
            original = target.read_bytes()
            redacted = source.copy()
            redacted.paste((0, 0, 0, 255), (2, 3, 9, 8))
            outlined = source.copy()
            ImageDraw.Draw(outlined).rectangle((2, 3, 8, 7), outline=(255, 213, 0, 255), width=1)
            expected = {"rotate-left": source.transpose(Image.Transpose.ROTATE_90),
                        "rotate-right": source.transpose(Image.Transpose.ROTATE_270),
                        "crop-square": source.crop((3, 0, 14, 11)),
                        "redact": redacted, "outline": outlined}
            conversions = []
            convert = Image.Image.convert

            def record(image, *args, **kwargs):
                if image.mode == "RGBA":
                    conversions.append(image.size)
                return convert(image, *args, **kwargs)

            with patch.object(capture, "screenshot_folder", return_value=folder), \
                    patch.object(Image.Image, "convert", record):
                preview = capture.edit_copy(str(target), "mark-preview")
                with Image.open(io.BytesIO(base64.b64decode(preview["png"]))) as image:
                    self.assertEqual(image.tobytes(), source.tobytes())
                    self.assertFalse(image.info)
                for kind, pixels in expected.items():
                    args = ("2,3,9,8", preview["token"]) if kind in ("redact", "outline") else ()
                    result = capture.edit_copy(str(target), kind, *args)
                    with Image.open(result["path"]) as image:
                        self.assertEqual(image.mode, "RGBA")
                        self.assertEqual(image.size, pixels.size)
                        self.assertEqual(image.tobytes(), pixels.tobytes())
                        self.assertFalse(image.info)
                    self.assertEqual(Path(result["path"]).stat().st_mode & 0o777, 0o600)
                    self.assertEqual(target.read_bytes(), original)
            self.assertEqual(conversions, [])

    def test_lazily_loaded_png_metadata_is_removed(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow is not installed")
        import struct
        import zlib
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            target = folder / "marshmallow-20261208-123456-source.png"
            Image.new("RGBA", (2, 3), (12, 34, 56, 78)).save(target)
            # PNG permits text chunks after IDAT. Opening does not load them.
            data = b"tEXtComment\0private after IDAT"
            raw = target.read_bytes()
            target.write_bytes(raw[:-12] + struct.pack(">I", len(data) - 4) + data
                               + struct.pack(">I", zlib.crc32(data)) + raw[-12:])
            with Image.open(target) as image:
                self.assertNotIn("Comment", image.info)
                image.load()
                self.assertEqual(image.info["Comment"], "private after IDAT")
            with patch.object(capture, "screenshot_folder", return_value=folder):
                preview = capture.edit_copy(str(target), "mark-preview")
                result = capture.edit_copy(str(target), "redact", "0,0,1,1", preview["token"])
            for output in (io.BytesIO(base64.b64decode(preview["png"])), result["path"]):
                with Image.open(output) as image:
                    image.load()
                    self.assertFalse(image.info)
                    self.assertEqual(image.getpixel((1, 2)), (12, 34, 56, 78))


class ProcessCancellationTest(unittest.TestCase):
    def test_sigterm_reaps_spectacle_and_removes_reservation(self):
        """Run real helper + disposable child, then deliver a real SIGTERM."""
        with tempfile.TemporaryDirectory(prefix="mm-capture-process-") as temp:
            root = Path(temp)
            binary = root / "bin"
            binary.mkdir()
            pictures = root / "한글 사진"
            pictures.mkdir()
            marker = root / "child.pid"
            xdg = binary / "xdg-user-dir"
            xdg.write_text("#!/usr/bin/python3\nprint(" + repr(str(pictures)) + ")\n")
            fake = binary / "spectacle"
            fake.write_text("#!/usr/bin/python3\nimport os,time\nfrom pathlib import Path\nPath(" + repr(str(marker))
                            + ").write_text(str(os.getpid()))\ntime.sleep(30)\n")
            xdg.chmod(0o700)
            fake.chmod(0o700)
            env = dict(os.environ, PATH=str(binary) + os.pathsep + os.environ.get("PATH", ""))
            process = subprocess.Popen([sys.executable, str(ROOT / "companion-shell/capture.py"), "capture", "region", "false"],
                                       env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            try:
                expires = time.monotonic() + 5
                while not marker.exists() and time.monotonic() < expires:
                    time.sleep(0.02)
                self.assertTrue(marker.exists(), "fake Spectacle did not start")
                process.send_signal(signal.SIGTERM)
                stdout, stderr = process.communicate(timeout=5)
                self.assertEqual(stderr, "")
                self.assertEqual(process.returncode, 0)
                self.assertTrue(json.loads(stdout)["cancelled"])
                self.assertEqual(list((pictures / "Screenshots").iterdir()), [])
                with self.assertRaises(ProcessLookupError):
                    os.kill(int(marker.read_text()), 0)
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)


class ScreenshotFolderTests(unittest.TestCase):
    def folder(self, reply, home):
        from unittest import mock
        result = subprocess.CompletedProcess([], 0, stdout=reply + "\n")
        with mock.patch.dict(os.environ, {"HOME": str(home)}), \
                mock.patch.object(capture.shutil, "which", return_value="/usr/bin/xdg-user-dir"), \
                mock.patch.object(capture.subprocess, "run", return_value=result):
            return capture.screenshot_folder()

    def test_missing_pictures_entry_falls_back_to_the_pictures_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp).resolve()
            # xdg-user-dir prints $HOME when user-dirs.dirs has no PICTURES entry.
            self.assertEqual(self.folder(str(home), home), home / "Pictures/Screenshots")
            self.assertEqual(self.folder(str(home) + "/", home), home / "Pictures/Screenshots")
            self.assertEqual(self.folder("relative", home), home / "Pictures/Screenshots")
            self.assertEqual(self.folder(str(home / "사진"), home), home / "사진/Screenshots")


class ScreenWiringTests(unittest.TestCase):
    """The per-output hide handler is production QML; keep its guards in place.

    tests/qml/tst_capture_outputs.qml exercises the shared state with two outputs.
    """

    def setUp(self):
        self.source = (ROOT / "companion-shell/ScreenShell.qml").read_text(encoding="utf-8")

    def test_hide_request_respects_this_outputs_busy_operation(self):
        start = self.source.index("function onHideRequested()")
        handler = self.source[start:self.source.index("function onCompleted(", start)]
        guard = handler.index("if (scene.sheetOperationBusy) return;")
        self.assertLess(guard, handler.index('scene.page = ""'))
        self.assertIn("readonly property bool sheetOperationBusy: notificationBusy || "
                      "(!!content.item && content.item.operationBusy === true)", self.source)

    def test_every_output_reports_busy_and_queued_actions_to_the_shared_capture(self):
        surface = self.source[self.source.index("CaptureSurface {"):]
        surface = surface[:surface.index("\n    }\n")]
        self.assertIn("operationBusy: scene.sheetOperationBusy", surface)
        self.assertIn("actionBusy: action.running || scene.actionQueue.length > 0", surface)
        self.assertNotIn("capturePending", self.source)
        self.assertNotIn("captureDelay", self.source)

    def test_saved_capture_notice_offers_to_open_the_file_on_every_output(self):
        start = self.source.index("function onCompleted(")
        handler = self.source[start:self.source.index("function onOpeningChanged(", start)]
        # The success notice carries a one-tap action that opens the saved file.
        self.assertIn("result.ok === true && tool.lastCapture", handler)
        self.assertIn('label: "열기"', handler)
        self.assertIn("const savedPath = result.value.path;", handler)
        self.assertIn('tool.openCapture("file", savedPath)', handler)
        # Each output's island gets the action and reports a tap back.
        island = self.source[self.source.index("        Island {\n            id: island"):]
        island = island[:island.index("\n        }\n")]
        self.assertIn("noticeAction: scene.islandNoticeAction ? scene.islandNoticeAction.label", island)
        self.assertIn("onNoticeActionTriggered: scene.runNoticeAction()", island)
        # Opening from one output withdraws the offer on the others; a failure is shown.
        opening = self.source[self.source.index("function onOpeningChanged()"):]
        opening = opening[:opening.index("\n        }\n")]
        self.assertIn('scene.islandNoticeAction.kind === "capture"', opening)
        self.assertIn("scene.showNotice(tool.errorMessage)", opening)


if __name__ == "__main__":
    unittest.main()
