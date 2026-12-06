#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import unittest

spec = importlib.util.spec_from_file_location("speaker_test", Path(__file__).resolve().parents[1] / "companion-shell/speaker_test.py")
speaker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(speaker)


class SpeakerTest(unittest.TestCase):
    def test_tone_channel_isolation_fades_and_amplitude(self):
        for mode in speaker.MODES:
            frames = list(struct.iter_unpack("=hh", speaker.tone(mode)))
            self.assertEqual(len(frames), 28800)
            self.assertEqual(frames[0], (0, 0))
            self.assertEqual(frames[-1], (0, 0))
            for i, channel in enumerate(zip(*frames)):
                peak = max(map(abs, channel))
                if (mode, i) in (("left", 1), ("right", 0)):
                    self.assertEqual(peak, 0)
                else:
                    self.assertGreater(peak, 3000)
                    self.assertLessEqual(peak, 3276)
        with self.assertRaises(ValueError):
            speaker.tone("all")

    def test_target_and_mix_policy(self):
        for mode in speaker.MODES:
            cmd = speaker.command("18446744073709551615", mode)
            self.assertEqual(cmd[cmd.index("--target")+1], "18446744073709551615")
            self.assertEqual(cmd[cmd.index("--channel-map")+1], "FL,FR")
            self.assertEqual(cmd[-1], "-")
            self.assertNotIn("--raw", cmd)
            props = json.loads(cmd[cmd.index("--properties")+1])
            for key in ("node.dont-fallback", "node.dont-reconnect", "node.dont-move"):
                self.assertIs(props[key], True)
            self.assertEqual(props.get("channelmix.disable", False), mode != "both")
        for serial in ("", "0", "01", "auto", "18446744073709551616", "--target", None):
            with self.assertRaises(ValueError):
                speaker.command(serial, "left")

    def run_child(self, code, *, timeout=2, cancel=False):
        r,w = os.pipe()
        try:
            if cancel:
                os.write(w,b"STOP")
            return speaker.play([sys.executable,"-S","-c",code],speaker.tone("left"),r,timeout=timeout)
        finally:
            os.close(r)
            os.close(w)

    def test_real_child_reads_finite_pcm_and_success_requires_exit_zero(self):
        self.assertTrue(self.run_child("import sys; data=sys.stdin.buffer.read(); sys.exit(0 if len(data)==115200 else 1)"))
        self.assertFalse(self.run_child("raise SystemExit(1)"))
        self.assertFalse(self.run_child("raise SystemExit(0)",cancel=True))
        self.assertFalse(self.run_child("import time; time.sleep(5)",timeout=0.2))


if __name__ == "__main__":
    unittest.main()
