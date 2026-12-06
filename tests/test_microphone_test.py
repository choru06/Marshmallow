#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import unittest

spec = importlib.util.spec_from_file_location("microphone_test", Path(__file__).resolve().parents[1] / "companion-shell/microphone_test.py")
meter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(meter)


class MicrophoneTest(unittest.TestCase):
    def test_exact_target_no_fallback_or_file(self):
        args = meter.command("18446744073709551615")
        self.assertEqual(args[args.index("--target")+1], "18446744073709551615")
        self.assertEqual(args[-1], "-")
        self.assertNotIn("--raw", args)
        self.assertEqual(args[args.index("--format")+1], "s16")
        self.assertEqual(args[args.index("--channels")+1], "1")
        self.assertEqual(args[args.index("--rate")+1], "16000")
        props = json.loads(args[args.index("--properties")+1])
        for key in ("node.dont-fallback", "node.dont-reconnect", "node.dont-move"):
            self.assertIs(props[key], True)
        for value in ("", "0", "auto", "01", "18446744073709551616", "--target", None):
            with self.assertRaises(ValueError):
                meter.command(value)

    def test_peak_is_pcm_not_gain_and_handles_negative_full_scale(self):
        for values, expected in [([0,0],0),([8192,-1],25),([-32768,32767],100),([16384,0],50)]:
            self.assertEqual(meter.peak_percent(struct.pack("="+"h"*len(values),*values)),expected)
        for block in (b"",b"x"):
            with self.assertRaises(ValueError):
                meter.peak_percent(block)

    def run_measure(self, code, *, duration=0.3, close=False, stop_after_sample=False):
        r,w = os.pipe()
        events=[]
        try:
            if close:
                os.close(w)
                w=None
            def emit(event):
                events.append(event)
                if stop_after_sample:
                    os.write(w,b"STOP")
            reason=meter.measure([sys.executable,"-S","-c",code],r,emit,duration=duration)
            return reason,events
        finally:
            os.close(r)
            if w is not None:
                os.close(w)

    def test_real_pipe_reads_fragmented_pcm_and_stops_on_command(self):
        code="import os,struct,time; b=struct.pack('=h',16384)*1600; os.write(1,b[:5]); os.write(1,b[5:]); time.sleep(5)"
        reason,events=self.run_measure(code,stop_after_sample=True,duration=2)
        self.assertEqual(reason,"stopped")
        self.assertEqual(events,[{"event":"level","peak":50}])

    def test_timeout_eof_and_no_samples_are_distinct(self):
        reason,events=self.run_measure("import time; time.sleep(5)")
        self.assertEqual((reason,events),("no-samples",[]))
        reason,events=self.run_measure("pass",duration=2)
        self.assertEqual((reason,events),("disconnected",[]))
        reason,events=self.run_measure("raise SystemExit(99)",close=True)
        self.assertEqual((reason,events),("stopped",[]))
        reason,events=self.run_measure("import os,time; os.write(1,b'\\0'*3200); time.sleep(5)",duration=2)
        self.assertEqual((reason,events),("finished",[{"event":"level","peak":0}]))

    def test_fast_provider_cannot_exceed_sample_budget(self):
        code="import os,time; b=bytes(3200); [os.write(1,b) for _ in range(150)]; time.sleep(5)"
        reason,events=self.run_measure(code,duration=3)
        self.assertEqual(reason,"finished")
        self.assertEqual(len(events),100)
        self.assertTrue(all(event == {"event":"level","peak":0} for event in events))


if __name__ == "__main__":
    unittest.main()
