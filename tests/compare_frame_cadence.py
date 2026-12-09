#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Separate observed final callback gaps from other frame intervals without hiding either."""
import argparse
import json
import math
from pathlib import Path
import statistics


def distribution(values):
    values = sorted(values)
    result = {"samples": len(values)}
    for p in (50, 95, 99):
        if values:
            result[f"p{p}_ms"] = round(values[math.ceil(len(values)*p/100)-1], 4)
    return result


def summarize(report, threshold=30):
    if not math.isfinite(threshold) or threshold <= 0:
        raise ValueError("invalid long-gap threshold")
    trials = report.get("trials", [])
    if report.get("frame_samples_complete") is not True or not trials:
        raise ValueError("incomplete timing report")
    interior, terminal, all_intervals = [], [], []
    transitions = []
    for trial in trials:
        values = trial["intervals_ms"]
        if (not isinstance(values, list) or not values or trial["frame_swaps"] != len(values)+1
                or any(type(v) not in (int,float) or not math.isfinite(v) or v <= 0 for v in values)):
            raise ValueError("invalid frame interval/count")
        interior.extend(values[:-1])
        terminal.append(values[-1])
        all_intervals.extend(values)
        transitions.append({"selection": trial["selection"], "frame_swaps": trial["frame_swaps"],
                            "final_interval_ms": values[-1],
                            "interior_long_gaps": sum(v >= threshold for v in values[:-1])})
    return {"source_commit": report["source_commit"], "appearance": report["appearance"],
            "threshold_ms": threshold, "all": distribution(all_intervals),
            "nonfinal": distribution(interior), "final": distribution(terminal),
            "all_long_gaps": sum(v >= threshold for v in all_intervals),
            "nonfinal_long_gaps": sum(v >= threshold for v in interior),
            "final_long_gaps": sum(v >= threshold for v in terminal),
            "total_frame_swaps": sum(t["frame_swaps"] for t in transitions),
            "transitions": transitions}


def compare(before, after, threshold=30):
    for key in ("appearance","qt","platform","backend_requested"):
        if before[key] != after[key]:
            raise ValueError("incomparable " + key)
    a, b = summarize(before,threshold), summarize(after,threshold)
    if [t["selection"] for t in a["transitions"]] != [t["selection"] for t in b["transitions"]]:
        raise ValueError("different trial order")
    return {"baseline": a, "candidate": b, "interpretation":
            "Final means last observed inter-swap interval of a trial, not proof of idle time. "
            "All samples remain in all. Frame callback cadence is not GPU render time."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--threshold", type=float, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = compare(json.loads(args.baseline.read_text()), json.loads(args.candidate.read_text()), args.threshold)
    text = json.dumps(result,indent=2)+"\n"
    if args.output:
        args.output.write_text(text,encoding="utf-8")
    else:
        print(text,end="")


if __name__=="__main__":
    main()
