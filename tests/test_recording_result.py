# SPDX-License-Identifier: MIT
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'companion-shell'))
import recording_result as result

NAME = 'marshmallow-20261207-123456-' + 'a' * 32 + '.webm'
NATIVE = 'marshmallow-native-1760000000-123456789-12-0.webm'
MAGIC = b'\x1a\x45\xdf\xa3'


class RecordingResultTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name) / 'Recordings'
        self.folder.mkdir()
        self.target = self.folder / NAME
        self.target.write_bytes(MAGIC + b'test')
        self.target.chmod(0o600)
        patcher = patch.object(result, 'allowed_folders', return_value={self.folder})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_inspect_reports_size_even_without_probe(self):
        with patch.object(result.shutil, 'which', return_value=None):
            value = result.inspect(str(self.target))
        self.assertEqual(value, {'path': str(self.target), 'bytes': 8, 'duration': None})

    def test_real_webm_duration(self):
        if not shutil.which('ffmpeg') or not shutil.which('ffprobe'):
            self.skipTest('optional FFmpeg tools unavailable')
        subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=blue:s=64x64:r=15',
                        '-t', '1', '-c:v', 'libvpx', '-an', '-y', str(self.target)], check=True)
        value = result.inspect(str(self.target))
        self.assertEqual(value['bytes'], self.target.stat().st_size)
        self.assertAlmostEqual(value['duration'], 1.0, places=1)

    def test_invalid_paths_and_files_fail_closed(self):
        native = self.folder / NATIVE
        native.write_bytes(MAGIC + b'test')
        native.chmod(0o600)
        with patch.object(result.shutil, 'which', return_value=None):
            self.assertEqual(result.inspect(str(native))['bytes'], 8)
        outside = self.folder.parent / NAME
        outside.write_bytes(MAGIC + b'test')
        outside.chmod(0o600)
        with self.assertRaises(ValueError):
            result.inspect(str(outside))
        self.target.unlink()
        self.target.symlink_to(native)
        with self.assertRaises(OSError):
            result.inspect(str(self.target))
        self.target.unlink()
        os.mkfifo(self.target, 0o600)
        with self.assertRaises(ValueError):
            result.inspect(str(self.target))
        self.target.unlink()
        self.target.write_bytes(b'wrong')
        self.target.chmod(0o600)
        with self.assertRaises(ValueError):
            result.inspect(str(self.target))

    def test_replaced_file_and_failed_probe(self):
        def replace(_fd):
            self.target.unlink()
            self.target.write_bytes(MAGIC + b'new')
            self.target.chmod(0o600)
            return 1.0
        with patch.object(result, 'duration', side_effect=replace), self.assertRaises(ValueError):
            result.inspect(str(self.target))
        with patch.object(result.shutil, 'which', return_value='ffprobe'), \
                patch.object(result.subprocess, 'run', side_effect=subprocess.TimeoutExpired('ffprobe', 3)):
            self.assertIsNone(result.inspect(str(self.target))['duration'])

    def test_playback_request_validates_and_never_uses_shell(self):
        with patch.object(result.shutil, 'which', return_value='/usr/bin/xdg-open'), \
                patch.object(result.subprocess, 'Popen') as launch:
            launch.return_value.wait.side_effect = subprocess.TimeoutExpired('xdg-open', 0.3)
            self.assertEqual(result.play(str(self.target)), {'path': str(self.target), 'requested': True})
            self.assertEqual(launch.call_args.args[0], ['/usr/bin/xdg-open', str(self.target)])
            self.assertTrue(launch.call_args.kwargs['start_new_session'])
            self.target.unlink()
            with self.assertRaises(OSError):
                result.play(str(self.target))
            self.assertEqual(launch.call_count, 1)


if __name__ == '__main__':
    unittest.main()
