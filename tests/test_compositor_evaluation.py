#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("evaluation", ROOT / "source/evaluate_compositors.py")
evaluation = importlib.util.module_from_spec(spec)
spec.loader.exec_module(evaluation)


def samples():
    return [{"id": "run-" + str(i), "idleCpuPercent": i, "pssKiB": 1000,
             "frameP95Ms": 10, "frameP99Ms": 15, "switchP95Ms": 50, "powerWatts": 3}
            for i in range(1, 4)]


class EvaluationTests(unittest.TestCase):
    def test_empty_template_never_ranks_candidates(self):
        value = evaluation.evaluate(evaluation.template())
        self.assertFalse(value["selectionReady"])
        self.assertEqual(value["eligibleRanking"], [])
        self.assertTrue(all(row["weightedScore"] is None for row in value["candidates"].values()))

    def test_only_evidenced_gates_and_repeated_metrics_allow_score(self):
        data = evaluation.template()
        data["context"] = dict.fromkeys(evaluation.CONTEXT, "fixture")
        data["baseline"] = {"version": "fixture", "samples": samples()}
        kwin = data["candidates"]["kwin"]
        kwin["version"] = "fixture"
        kwin["samples"] = samples()
        kwin["gates"] = {gate: {"status": "pass", "evidence": "fixture"} for gate in evaluation.GATES}
        kwin["ratings"] = {key: {"score": 4, "evidence": "fixture"} for key in evaluation.WEIGHTS}
        result = evaluation.evaluate(data)
        self.assertEqual(result["eligibleRanking"], [{"backend":"kwin","score":80.0}])
        self.assertFalse(result["selectionReady"])
        self.assertEqual(result["candidates"]["kwin"]["measurement"]["medians"]["idleCpuPercent"], 2)
        for name in evaluation.CANDIDATES[1:]:
            data["candidates"][name]["version"] = "fixture"
            data["candidates"][name]["gates"]["lock_resume_portal"] = {"status":"fail","evidence":"fixture"}
        self.assertTrue(evaluation.evaluate(data)["selectionReady"])
        kwin["samples"][0]["powerWatts"] = None
        self.assertFalse(evaluation.evaluate(data)["selectionReady"])
        kwin["samples"][0]["powerWatts"] = 3
        kwin["gates"]["touch_gestures"]["evidence"] = ""
        self.assertIsNone(evaluation.evaluate(data)["candidates"]["kwin"]["weightedScore"])

    def test_reject_duplicate_runs_invalid_metrics_and_scores(self):
        data = evaluation.template()
        data["baseline"]["samples"] = [samples()[0], samples()[0]]
        with self.assertRaises(ValueError):
            evaluation.evaluate(data)
        for value in (-1, float("nan"), True, "10"):
            row = samples()[0]
            row["powerWatts"] = value
            with self.assertRaises(ValueError):
                evaluation.measurement_summary([row])
        data = evaluation.template()
        data["candidates"]["kwin"]["ratings"]["touch"]["score"] = 6
        with self.assertRaises(ValueError):
            evaluation.evaluate(data)


if __name__ == "__main__":
    unittest.main()
