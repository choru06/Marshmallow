#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import math
import os
from pathlib import Path
import struct
import sys
import unittest
from unittest.mock import Mock, patch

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

    def test_earcon_waveforms_and_output_contract(self):
        waves = []
        for kind in speaker.PHRASES:
            data = speaker.earcon(kind)
            frames = list(struct.iter_unpack("=hh", data))
            self.assertLess(len(frames), speaker.RATE * 0.6)
            self.assertEqual(frames[0], (0, 0))
            self.assertLessEqual(abs(frames[-1][0]), 2)
            self.assertTrue(all(left == right for left, right in frames))
            peak = max(abs(left) for left, _ in frames)
            self.assertGreater(peak, 100)
            self.assertLessEqual(peak, 3000)
            waves.append(bytes(data))
            argv = speaker.earcon_command("42", kind)
            self.assertEqual(argv[:3], ["pw-play", "--target", "42"])
            props = json.loads(argv[argv.index("--properties")+1])
            self.assertEqual(props["media.role"], "Notification")
            for key in ("node.dont-fallback", "node.dont-reconnect", "node.dont-move"):
                self.assertIs(props[key], True)
        self.assertEqual(len(set(waves)), 3)
        for serial, kind in [("0", "timer"), ("42", "unknown")]:
            with self.assertRaises(ValueError):
                speaker.earcon_command(serial, kind)
        with self.assertRaises(ValueError):
            speaker.earcon("unknown")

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

    def test_timeout_and_cancel_do_not_wait_indefinitely_for_child(self):
        for cancel in (False, True):
            with self.subTest(cancel=cancel):
                child = Mock()
                child.poll.return_value = None

                def wait(timeout=None):
                    self.assertIsNotNone(timeout, "child reap must be bounded")
                    self.assertLessEqual(timeout, 0.2)
                    raise speaker.subprocess.TimeoutExpired("pw-play", timeout)

                child.wait.side_effect = wait
                clock = [0.0, 0.0, 0.0 if cancel else 2.0]
                with patch.object(speaker.subprocess, "Popen", return_value=child), \
                     patch.object(os, "pidfd_open", side_effect=OSError("unsupported"), create=True), \
                     patch.object(speaker, "audio_clock", side_effect=clock), \
                     patch.object(speaker.select, "select", side_effect=[([], [], []), ([0], [], [])]):
                    self.assertFalse(speaker.play(["pw-play"], b"pcm", 0, timeout=1))
                child.kill.assert_called_once_with()
                child.wait.assert_called_once()

    def test_exit_observed_after_deadline_is_not_success(self):
        child = Mock()
        child.poll.return_value = 0
        with patch.object(speaker.subprocess, "Popen", return_value=child), \
             patch.object(os, "pidfd_open", side_effect=OSError("unsupported"), create=True), \
             patch.object(speaker, "audio_clock", side_effect=[0.0, 0.0, 0.0, 2.0]), \
             patch.object(speaker.select, "select", return_value=([], [], [])):
            self.assertFalse(speaker.play(["pw-play"], b"pcm", 0, timeout=1))
        child.kill.assert_not_called()

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd unavailable")
    def test_pidfd_wait_does_not_poll_control_every_50ms(self):
        # Use a real child and kernel pidfd. Do not depend on scheduler timing.
        try:
            fd = os.pidfd_open(os.getpid())
        except OSError as error:
            self.skipTest(str(error))
        else:
            os.close(fd)
        with patch.object(speaker.select, "select", wraps=speaker.select.select) as wait, \
             patch.object(os, "pidfd_open", wraps=os.pidfd_open) as opened:
            self.assertTrue(self.run_child("import time; time.sleep(0.22)"))
        self.assertEqual(wait.call_count, 1)  # Only the pre-launch cancel check.
        opened.assert_called_once()

    def test_pidfd_unavailable_keeps_bounded_polling(self):
        with patch.object(os, "pidfd_open", side_effect=OSError("unsupported"), create=True) as opened, \
             patch.object(speaker.select, "select", wraps=speaker.select.select) as wait:
            self.assertTrue(self.run_child("import time; time.sleep(0.12)"))
        opened.assert_called_once()
        self.assertGreater(wait.call_count, 1)
        self.assertTrue(all(0 <= call.args[3] <= .05 for call in wait.call_args_list))

    @unittest.skipUnless(hasattr(os, "pidfd_open"), "pidfd unavailable")
    def test_pidfd_and_cancellation_ready_together_cancel_and_close_fd(self):
        control_r, control_w = os.pipe()
        ready_r, ready_w = os.pipe()
        child = Mock(pid=123)
        child.poll.return_value = 0

        def open_ready(pid):
            self.assertEqual(pid, child.pid)
            os.write(control_w, b"STOP")
            os.write(ready_w, b"exit")
            return ready_r

        try:
            with patch.object(speaker.subprocess, "Popen", return_value=child), \
                 patch.object(os, "pidfd_open", side_effect=open_ready):
                self.assertFalse(speaker.play(["pw-play"], b"pcm", control_r))
            with self.assertRaises(OSError):
                os.fstat(ready_r)
            child.kill.assert_not_called()
        finally:
            for fd in (control_r, control_w, ready_r, ready_w):
                try:
                    os.close(fd)
                except OSError:
                    pass

    def test_real_child_reads_finite_pcm_and_success_requires_exit_zero(self):
        self.assertTrue(self.run_child("import sys; data=sys.stdin.buffer.read(); sys.exit(0 if len(data)==115200 else 1)"))
        self.assertFalse(self.run_child("raise SystemExit(1)"))
        self.assertFalse(self.run_child("raise SystemExit(0)",cancel=True))
        self.assertFalse(self.run_child("import time; time.sleep(5)",timeout=0.2))



class WaveWorkTests(unittest.TestCase):
    def test_tone_matches_reference_without_envelope_min_per_frame(self):
        for mode in speaker.MODES:
            expected = bytearray(speaker.FRAMES * 4)
            for i in range(speaker.FRAMES):
                envelope = min(1.0, i / speaker.FADE, (speaker.FRAMES - 1 - i) / speaker.FADE)
                sample = round(speaker.AMPLITUDE * envelope * math.sin(2 * math.pi * 440 * i / speaker.RATE))
                struct.pack_into('=hh', expected, i * 4,
                                 0 if mode == 'right' else sample,
                                 0 if mode == 'left' else sample)
            with patch.object(speaker, 'min', wraps=min, create=True) as minimum:
                self.assertEqual(speaker.tone(mode), expected)
            self.assertEqual(minimum.call_count, 0)

    def test_earcon_matches_reference_with_fewer_sine_calls(self):
        for kind, phrase in speaker.PHRASES.items():
            frames = math.ceil(max(start + length for start, _, length in phrase) * speaker.RATE)
            expected = bytearray(frames * 4)
            active = 0
            for frame in range(frames):
                value = 0.0
                for start, frequency, length in phrase:
                    age = frame / speaker.RATE - start
                    if not 0 <= age < length:
                        continue
                    active += 1
                    a = min(1.0, age / 0.025, (length - age) / 0.055)
                    envelope = math.sin(a * math.pi / 2) ** 2 * math.exp(-3.5 * age)
                    angle = 2 * math.pi * frequency * age
                    value += envelope * (0.88 * math.sin(angle) + 0.12 * math.sin(2 * angle))
                sample = round(1500 * value)
                struct.pack_into('=hh', expected, frame * 4, sample, sample)
            with patch.object(speaker.math, 'sin', wraps=math.sin) as sine:
                self.assertEqual(speaker.earcon(kind), expected)
            self.assertLess(sine.call_count, 3 * active)



if __name__ == "__main__":
    unittest.main()
