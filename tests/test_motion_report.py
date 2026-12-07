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

    def test_live_island_owner_counters_are_validated_and_private_fields_removed(self):
        raw = sample()
        raw["context"].update(channel="island", source="live", scenario="morph")
        raw["ownerGeometry"] = {"widthChanges": 0, "heightChanges": 0, "morphRuns": 2, "private": "secret"}
        result = report.one_report(raw)
        self.assertEqual(result["ownerGeometry"], {"widthChanges": 0, "heightChanges": 0, "morphRuns": 2})
        self.assertEqual(result["context"]["channel"], "island")
        self.assertNotIn("secret", json.dumps(result))
        for invalid in (True, -1, 100001, 0.5):
            raw["ownerGeometry"]["heightChanges"] = invalid
            with self.assertRaises(ValueError):
                report.one_report(raw)

    def test_geometry_gate_rejects_resize_empty_or_nonlive_evidence(self):
        raw = sample()
        raw["context"].update(channel="island", source="live", scenario="morph", captureTargetHz=120)
        raw["ownerGeometry"] = {"widthChanges": 0, "heightChanges": 0, "morphRuns": 2}
        self.assertTrue(report.island_geometry_pass(report.one_report(raw)))
        for key, value in (("widthChanges", 1), ("heightChanges", 1), ("morphRuns", 0)):
            changed = dict(raw, ownerGeometry=dict(raw["ownerGeometry"], **{key: value}))
            self.assertFalse(report.island_geometry_pass(report.one_report(changed)))
        self.assertFalse(report.island_geometry_pass(report.one_report(sample())))
        changed = dict(raw, context=dict(raw["context"], captureTargetHz=60))
        self.assertFalse(report.island_geometry_pass(report.one_report(changed)))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "island.json"
            for changed, code in ((raw, 0), (dict(raw, ownerGeometry=dict(raw["ownerGeometry"], heightChanges=2)), 1)):
                path.write_text(json.dumps(changed), encoding="utf-8")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(report.main([str(path), "--require-island-geometry", "--json"]), code)
                self.assertEqual(json.loads(output.getvalue())["islandGeometryPass"], code == 0)

    def test_finish_cache_gate_requires_visible_held_samples_and_sanitizes_counts(self):
        raw = sample()
        raw["context"].update(channel="island", source="live", scenario="morph", captureTargetHz=120)
        raw["ownerGeometry"] = {"widthChanges": 0, "heightChanges": 0, "morphRuns": 2}
        self.assertFalse(report.island_finish_cache_pass(report.one_report(raw)))
        raw["finishRaster"] = {"visibleSamples": 8, "heldSamples": 8, "comparedPairs": 6, "rasterChanges": 0,
                               "paintedDuringMorph": 2, "private": "secret"}
        result = report.one_report(raw)
        self.assertTrue(report.island_finish_cache_pass(result))
        self.assertNotIn("secret", json.dumps(result))
        self.assertEqual(result["finishRaster"]["paintedDuringMorph"], 2)
        for changed in (dict(visibleSamples=0, heldSamples=0, comparedPairs=0), dict(heldSamples=7),
                        dict(rasterChanges=1), dict(comparedPairs=0),
                        dict(visibleSamples=1, heldSamples=1, comparedPairs=0)):
            data = dict(raw, finishRaster=dict(raw["finishRaster"], **changed))
            self.assertFalse(report.island_finish_cache_pass(report.one_report(data)))
        for changed in (dict(visibleSamples=9), dict(heldSamples=9), dict(rasterChanges=8), dict(comparedPairs=8),
                        dict(paintedDuringMorph=True), dict(paintedDuringMorph=-1)):
            data = dict(raw, finishRaster=dict(raw["finishRaster"], **changed))
            with self.assertRaises(ValueError):
                report.one_report(data)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "finish.json"
            for data, code in ((raw, 0), (dict(raw, finishRaster=dict(raw["finishRaster"], rasterChanges=1)), 1)):
                path.write_text(json.dumps(data), encoding="utf-8")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(report.main([str(path), "--require-island-finish-cache", "--json"]), code)
                self.assertEqual(json.loads(output.getvalue())["islandFinishCachePass"], code == 0)

    def test_paired_comparison_equal_run_weight_and_strict_context(self):
        def raw(ms):
            item = sample()
            item["intervals"] = [ms] * 60
            item["context"]["captureTargetHz"] = 120
            return item
        values = [raw(ms) for ms in (10,8,20,10,8,12)]
        result = report.paired_comparison([report.one_report(v) for v in values])
        self.assertEqual(result["pairCount"],3)
        self.assertEqual(result["medianP95DeltaMs"],-2)
        self.assertEqual(result["medianP99DeltaMs"],-2)
        self.assertEqual(result["medianLateDeltaPercentagePoints"],-100)
        for key,value in (("quality","auto"),("inputDevice","mouse"),("captureTargetHz",60)):
            broken = values.copy()
            broken[1] = dict(values[1],context=dict(values[1]["context"], **{key:value}))
            with self.assertRaises(ValueError):
                report.paired_comparison([report.one_report(v) for v in broken])
        for intervals in ([8]*59,[8]*61):
            broken = values.copy()
            broken[1] = dict(values[1],intervals=intervals)
            with self.assertRaises(ValueError):
                report.paired_comparison([report.one_report(v) for v in broken])
        with self.assertRaises(ValueError):
            report.paired_comparison([report.one_report(v) for v in values[:4]])

    def test_paired_live_morph_requires_matching_valid_geometry(self):
        raw = sample()
        raw["intervals"] = [8]*60
        raw["context"].update(channel="island",source="live",scenario="morph",captureTargetHz=120)
        raw["ownerGeometry"] = {"widthChanges":0,"heightChanges":0,"morphRuns":3}
        valid = report.one_report(raw)
        self.assertEqual(report.paired_comparison([valid]*6)["medianP95DeltaMs"],0)
        for change in ({"morphRuns":4},{"widthChanges":1}):
            bad = report.one_report(dict(raw,ownerGeometry=dict(raw["ownerGeometry"],**change)))
            with self.assertRaises(ValueError):
                report.paired_comparison([valid,bad,valid,valid,valid,valid])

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
