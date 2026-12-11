#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Generate and summarize manually collected, comparable compositor evidence.

This never benchmarks hardware or infers a score from missing data.
"""
import argparse
import json
import math
from pathlib import Path
import statistics
import sys

# Schema 1 evidence predates the dedicated compositor and keeps its five
# transitional candidates. Schema 2 adds marshmallow-compositor as "marshmallow".
LEGACY_CANDIDATES = ("kwin", "wayfire", "hyprland", "niri", "labwc")
CANDIDATES = LEGACY_CANDIDATES + ("marshmallow",)
SCHEMA = 2
GATES = ("touch_gestures", "rotation_scaling_hotplug", "ime_apps",
         "lock_resume_portal", "window_layout_focus", "notifications_capture_accessibility")
WEIGHTS = {"touch": 25, "compatibility": 25, "responsiveness": 20,
           "resources": 15, "maintenance": 10, "visual_effects": 5}
METRICS = ("idleCpuPercent", "pssKiB", "frameP95Ms", "frameP99Ms",
           "switchP95Ms", "powerWatts")
CONTEXT = ("machine", "kernel", "gpuDriver", "display", "workload", "shellRevision")


def candidates_for(schema):
    return LEGACY_CANDIDATES if schema == 1 else CANDIDATES


def template():
    return {"schema": SCHEMA, "context": dict.fromkeys(CONTEXT, ""),
            "baseline": {"version": "", "samples": []},
            "candidates": {
                name: {"version": "", "gates": {gate: {"status": "not-run", "evidence": ""} for gate in GATES},
                       "ratings": {key: {"score": None, "evidence": ""} for key in WEIGHTS},
                       "samples": []}
                for name in CANDIDATES}}


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def metric(value):
    if type(value) not in (int, float) or value < 0:
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def finite_median(values):
    # Keep the standard median (and integer precision for odd sample counts).
    # For two very large finite nonnegative values their sum may overflow.
    result = statistics.median(values)
    if math.isfinite(result):
        return result
    ordered = sorted(values)
    middle = len(ordered) // 2
    low, high = ordered[middle - 1], ordered[middle]
    return low + (high - low) / 2


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate evidence key: " + key)
        result[key] = value
    return result


def reject_constant(value):
    raise ValueError("nonfinite JSON number: " + value)


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("nonfinite JSON number")
    return number


def load_evidence(text):
    return json.loads(text, object_pairs_hook=unique_object,
                      parse_constant=reject_constant, parse_float=finite_float)


def measurement_summary(samples):
    if not isinstance(samples, list):
        raise ValueError("samples must be an array")
    seen = set()
    for sample in samples:
        if not isinstance(sample, dict) or not nonempty(sample.get("id")) or sample["id"] in seen:
            raise ValueError("each sample requires a unique nonempty id")
        seen.add(sample["id"])
        for key in METRICS:
            value = sample.get(key)
            if value is not None and not metric(value):
                raise ValueError("invalid metric: " + key)
        if (sample.get("frameP95Ms") is not None and sample.get("frameP99Ms") is not None
                and sample["frameP99Ms"] < sample["frameP95Ms"]):
            raise ValueError("frame p99 cannot be below p95")
    counts = {key: sum(sample.get(key) is not None for sample in samples) for key in METRICS}
    medians = {key: finite_median([sample[key] for sample in samples if sample.get(key) is not None])
               if counts[key] >= 3 else None for key in METRICS}
    return {"sampleCount": len(samples), "counts": counts, "medians": medians,
            "complete": len(samples) >= 3 and all(count >= 3 for count in counts.values())}


def evaluate(data):
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data["schema"] not in (1, SCHEMA):
        raise ValueError("unsupported evidence schema")
    schema = data["schema"]
    names = candidates_for(schema)
    context = data.get("context")
    if not isinstance(context, dict):
        raise ValueError("missing comparison context")
    context_ready = all(nonempty(context.get(key)) for key in CONTEXT)
    baseline = data.get("baseline")
    if not isinstance(baseline, dict):
        raise ValueError("missing Plasma baseline")
    baseline_result = measurement_summary(baseline.get("samples"))
    baseline_ready = nonempty(baseline.get("version")) and baseline_result["complete"]
    candidates = data.get("candidates")
    if not isinstance(candidates, dict) or set(candidates) != set(names):
        raise ValueError("schema " + str(schema) + " evidence must include exactly these candidates: "
                         + ", ".join(names))
    results = {}
    for name in names:
        item = candidates[name]
        if not isinstance(item, dict):
            raise ValueError("invalid candidate: " + name)
        gates, ratings = item.get("gates"), item.get("ratings")
        if not isinstance(gates, dict) or set(gates) != set(GATES):
            raise ValueError("invalid gates: " + name)
        if not isinstance(ratings, dict) or set(ratings) != set(WEIGHTS):
            raise ValueError("invalid ratings: " + name)
        failed, pending = [], []
        for key in GATES:
            gate = gates[key]
            if not isinstance(gate, dict) or gate.get("status") not in ("pass", "fail", "not-run"):
                raise ValueError("invalid gate status: " + name + "/" + key)
            status = gate["status"]
            if status == "not-run" or not nonempty(gate.get("evidence")):
                pending.append(key)
            elif status == "fail":
                failed.append(key)
        values = {}
        for key, weight in WEIGHTS.items():
            rating = ratings[key]
            if not isinstance(rating, dict):
                raise ValueError("invalid rating: " + key)
            score = rating.get("score")
            if score is not None and (type(score) is not int or not 0 <= score <= 5):
                raise ValueError("rating must be integer 0..5 or null: " + key)
            if score is not None and nonempty(rating.get("evidence")):
                values[key] = score * weight / 5
        summary = measurement_summary(item.get("samples"))
        complete = (context_ready and baseline_ready and nonempty(item.get("version"))
                    and not pending and not failed and summary["complete"] and len(values) == len(WEIGHTS))
        excluded = bool(failed) and nonempty(item.get("version")) and context_ready
        results[name] = {"status": "eligible" if complete else "failed-gate" if excluded else "incomplete",
                         "failedGates": failed, "pendingGates": pending,
                         "measurement": summary, "weightedScore": round(sum(values.values()), 2) if complete else None}
    ranked = sorted(({"backend": name, "score": row["weightedScore"]} for name, row in results.items()
                     if row["status"] == "eligible"), key=lambda row: (-row["score"], row["backend"]))
    # A missing candidate can never be silently eliminated. A documented hard
    # gate failure can eliminate it without forcing an unsafe benchmark.
    selection_ready = context_ready and baseline_ready and bool(ranked) and all(
        row["status"] in ("eligible", "failed-gate") for row in results.values())
    return {"schema": schema, "contextReady": context_ready, "baselineReady": baseline_ready,
            "baseline": baseline_result, "candidates": results, "eligibleRanking": ranked,
            "selectionReady": selection_ready, "note": "Ranking is evidence-based input to a manual decision, not an automatic selection."}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--template", action="store_true")
    group.add_argument("--evaluate", type=Path)
    args = parser.parse_args(argv)
    try:
        value = template() if args.template else evaluate(load_evidence(args.evaluate.read_text(encoding="utf-8")))
        encoded = json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)
    except (OSError, ValueError, OverflowError, RecursionError) as error:
        print("evidence error: " + str(error), file=sys.stderr)
        return 1
    print(encoded)
    return 0


if __name__ == "__main__":
    sys.exit(main())
