#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import contextlib
import importlib.util
import io
import json
import math
import tempfile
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


    def test_template_includes_the_dedicated_compositor(self):
        data = evaluation.template()
        self.assertEqual(data["schema"], 2)
        self.assertEqual(list(data["candidates"]), [*evaluation.LEGACY_CANDIDATES, "marshmallow"])
        result = evaluation.evaluate(data)
        self.assertEqual(result["schema"], 2)
        self.assertEqual(result["candidates"]["marshmallow"]["status"], "incomplete")

    def test_dedicated_compositor_is_ranked_and_cannot_be_left_out(self):
        data = evaluation.template()
        data["context"] = dict.fromkeys(evaluation.CONTEXT, "fixture")
        data["baseline"] = {"version": "fixture", "samples": samples()}
        for name in evaluation.CANDIDATES:
            item = data["candidates"][name]
            item["version"] = "fixture"
            item["samples"] = samples()
            item["gates"] = {gate: {"status": "pass", "evidence": "fixture"} for gate in evaluation.GATES}
            item["ratings"] = {key: {"score": 3, "evidence": "fixture"} for key in evaluation.WEIGHTS}
        data["candidates"]["marshmallow"]["ratings"]["touch"]["score"] = 5
        result = evaluation.evaluate(data)
        self.assertTrue(result["selectionReady"])
        self.assertEqual(result["eligibleRanking"][0], {"backend": "marshmallow", "score": 70.0})
        # A pending gate on the dedicated compositor blocks the selection
        # instead of silently dropping it.
        data["candidates"]["marshmallow"]["gates"]["ime_apps"]["status"] = "not-run"
        result = evaluation.evaluate(data)
        self.assertFalse(result["selectionReady"])
        self.assertEqual(result["candidates"]["marshmallow"]["pendingGates"], ["ime_apps"])
        del data["candidates"]["marshmallow"]
        with self.assertRaisesRegex(ValueError, "marshmallow"):
            evaluation.evaluate(data)

    def test_schema_one_evidence_keeps_the_five_transitional_candidates(self):
        legacy = evaluation.template()
        legacy["schema"] = 1
        del legacy["candidates"]["marshmallow"]
        result = evaluation.evaluate(legacy)
        self.assertEqual(result["schema"], 1)
        self.assertEqual(list(result["candidates"]), list(evaluation.LEGACY_CANDIDATES))
        legacy["candidates"]["marshmallow"] = evaluation.template()["candidates"]["marshmallow"]
        with self.assertRaises(ValueError):
            evaluation.evaluate(legacy)
        with self.assertRaises(ValueError):
            evaluation.evaluate({**evaluation.template(), "schema": 3})

    def test_schema_must_be_an_integer_not_a_boolean_or_float(self):
        for schema in (True, 1.0, "1"):
            with self.subTest(schema=schema), self.assertRaises(ValueError):
                evaluation.evaluate({**evaluation.template(), "schema": schema})

    def test_oversized_integer_metric_is_a_validation_error(self):
        row = {**samples()[0], "powerWatts": 10 ** 400}
        with self.assertRaisesRegex(ValueError, "invalid metric: powerWatts"):
            evaluation.measurement_summary([row])

    def test_even_median_remains_finite_without_changing_normal_medians(self):
        runs = [{**samples()[0], "id": str(i), "powerWatts": v}
                for i, v in enumerate((1e308, 1e308, 1.2e308, 1.2e308))]
        median = evaluation.measurement_summary(runs)["medians"]["powerWatts"]
        self.assertTrue(math.isfinite(median))
        self.assertEqual(median, 1.1e308)
        runs = [{**row, "powerWatts": i} for i, row in enumerate(samples())]
        runs.append({**runs[-1], "id": "run-4", "powerWatts": 3})
        self.assertEqual(evaluation.measurement_summary(runs)["medians"]["powerWatts"], 1.5)

    def test_cli_rejects_ambiguous_and_nonfinite_json(self):
        valid = json.dumps(evaluation.template())
        malformed = [
            valid.replace('"schema": 2', '"schema": 1, "schema": 2', 1),
            valid.replace('"machine": ""', '"machine": "one", "machine": "two"', 1),
            valid.replace('"machine": ""', r'"machine": "one", "\u006dachine": "two"', 1),
            *(valid[:-1] + ', "extra": ' + token + '}'
              for token in ("NaN", "Infinity", "-Infinity", "1e309")),
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            for payload in malformed:
                with self.subTest(payload=payload[:120]):
                    path.write_text(payload, encoding="utf-8")
                    out, err = io.StringIO(), io.StringIO()
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                        self.assertEqual(evaluation.main(["--evaluate", str(path)]), 1)
                    self.assertEqual(out.getvalue(), "")
                    self.assertIn("evidence error:", err.getvalue())
            path.write_text(valid, encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(evaluation.main(["--evaluate", str(path)]), 0)
            self.assertFalse(json.loads(out.getvalue())["selectionReady"])

if __name__ == "__main__":
    unittest.main()
