#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
import motion_report as report


def sample():
    return {"format":"marshmallow-frame-callback-report","version":1,"source":"qt-frame-animation",
            "unit":"ms","targetHz":120,"intervals":[8,9,18,30,90,8,20,20],
            "context":{"channel":"dock","source":"drag","scenario":"exit","playbackRate":1,
                       "captureTargetHz":60,"quality":"economy","inputDevice":"touch",
                       "display":{"width":1280,"height":800,"dpr":1.25,"renderer":"opengl",
                                  "serial":"private"},"name":"private"},
            "statistics":{"p95":0}}


class MotionReport(unittest.TestCase):
    def test_recomputes_and_whitelists(self):
        result=report.one_report(sample())
        stats=result["statistics"]
        self.assertEqual(stats["bands"],[2,1,4,1])
        self.assertEqual(stats["overBudgetRatio"],.75)
        self.assertEqual(stats["longestLateRun"],4)
        self.assertEqual(stats["p95"],90)
        self.assertEqual(result["context"]["display"]["orientation"],"landscape")
        self.assertEqual(result["context"]["captureTargetHz"],60)
        self.assertNotIn("private",json.dumps(result))
        old=sample()
        old["context"]={}
        self.assertIsNone(report.one_report(old)["context"]["display"])

    def test_rejects_invalid_report(self):
        for key,value in [("version",2),("version",True),("targetHz",float("nan")),
                          ("intervals",[]),("intervals",[1]*241),("intervals",[True]),
                          ("intervals",[float("inf")]),("intervals",[0]),("intervals",[10001])]:
            with self.subTest(key=key,value=value):
                item=sample()
                item[key]=value
                with self.assertRaises(ValueError):
                    report.one_report(item)

    def test_local_comparison_and_size_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"private.json"
            path.write_text(json.dumps(sample()),encoding="utf-8")
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(report.main([str(path),str(path),"--json"]),0)
            result=json.loads(output.getvalue())
            self.assertEqual(len(result["reports"]),2)
            self.assertNotIn("private",output.getvalue())
            path.write_bytes(b" "*32769)
            with self.assertRaises(ValueError):
                report.read_report(path)


if __name__=="__main__":
    unittest.main()
