#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare local studio callback reports; no network, system probing or writes."""
import argparse
import json
import math
import os
import statistics
from pathlib import Path

MAX_BYTES = 32768
MAX_REPORTS = 64


def number(value, low, high):
    return type(value) in (int, float) and low <= value <= high


def stats(samples, hz):
    budget = 1000 / hz
    ordered = sorted(samples)
    def percentile(p):
        return ordered[max(0, math.ceil(len(ordered)*p)-1)]
    bands = [0, 0, 0, 0]
    streak = longest = 0
    for ms in samples:
        band = 0 if ms <= budget + .5 else 1 if ms <= 2*budget + .5 else 2 if ms <= 4*budget + .5 else 3
        bands[band] += 1
        streak = streak + 1 if band else 0
        longest = max(longest, streak)
    return {"count": len(samples), "p50": percentile(.5), "p95": percentile(.95),
            "p99": percentile(.99), "max": ordered[-1], "mean": sum(samples)/len(samples),
            "overBudget": len(samples)-bands[0], "overBudgetRatio": (len(samples)-bands[0])/len(samples),
            "longestLateRun": longest, "bands": bands, "budget": budget}


def one_report(raw):
    if not isinstance(raw, dict) or raw.get("format") != "marshmallow-frame-callback-report" \
            or type(raw.get("version")) is not int or raw["version"] != 1 \
            or raw.get("source") != "qt-frame-animation" or raw.get("unit") != "ms":
        raise ValueError("unsupported report format")
    hz = raw.get("targetHz")
    samples = raw.get("intervals")
    if not number(hz, 30, 360) or not isinstance(samples, list) or not 1 <= len(samples) <= 240 \
            or not all(number(v, 0, 10000) and v > 0 for v in samples):
        raise ValueError("invalid sample count, interval or target Hz")
    c = raw.get("context", {})
    if not isinstance(c, dict):
        raise ValueError("invalid context")
    def choice(key, allowed, fallback):
        value = c.get(key)
        return value if isinstance(value, str) and value in allowed else fallback
    context = {"channel": choice("channel", ("dock","sheet","launcher","notifications","island"),"unknown"),
               "source": choice("source", ("drag","curve","recorded","live"),"unknown"),
               "scenario": choice("scenario", ("settle","exit","morph"),"unknown"),
               "quality": choice("quality", ("auto","economy"),"unknown"),
               "graphicsQuality": choice("graphicsQuality", ("simple","balanced","precise"),"unknown"),
               "inputDevice": choice("inputDevice", ("mouse","touch","touchpad"),"unknown"),
               "playbackRate": c.get("playbackRate") if number(c.get("playbackRate"),.1,2) else None,
               "captureTargetHz": c.get("captureTargetHz") if number(c.get("captureTargetHz"),30,360) else None}
    display = c.get("display")
    if isinstance(display, dict) and type(display.get("width")) is int and 1 <= display["width"] <= 16384 \
            and type(display.get("height")) is int and 1 <= display["height"] <= 16384 \
            and number(display.get("dpr"),.5,8):
        w,h=display["width"],display["height"]
        context["display"]={"width":w,"height":h,"dpr":display["dpr"],
                            "orientation":"portrait" if h>w else "landscape" if h<w else "square",
                            "renderer":display.get("renderer") if display.get("renderer") in
                            ("software","opengl","vulkan","metal","d3d11","d3d12") else "unknown"}
    else:
        context["display"]=None
    # Recompute from intervals, never trust claimed statistics or echo extra fields.
    result = {"targetHz":hz,"context":context,"statistics":stats(samples,hz)}
    if context["channel"] == "island" and context["source"] == "live":
        owner = raw.get("ownerGeometry")
        keys = ("widthChanges", "heightChanges", "morphRuns")
        if not isinstance(owner, dict) or not all(type(owner.get(k)) is int and 0 <= owner[k] <= 100000 for k in keys):
            raise ValueError("invalid live island owner geometry counters")
        result["ownerGeometry"] = {k: owner[k] for k in keys}
        # Optional since older live reports have no finish-cache evidence.
        if "finishRaster" in raw:
            finish = raw["finishRaster"]
            keys = ("visibleSamples", "heldSamples", "comparedPairs", "rasterChanges", "paintedDuringMorph")
            if not isinstance(finish, dict) or not all(type(finish.get(k)) is int and 0 <= finish[k] <= 100000 for k in keys):
                raise ValueError("invalid live island finish counters")
            if not (finish["rasterChanges"] <= finish["comparedPairs"] <= max(0, finish["heldSamples"] - 1)
                    and finish["heldSamples"] <= finish["visibleSamples"] <= len(samples)):
                raise ValueError("inconsistent live island finish counters")
            result["finishRaster"] = {k: finish[k] for k in keys}
    return result


def island_geometry_pass(result):
    """Only a measured live morph with unchanged Qt owner size qualifies."""
    context = result["context"]
    owner = result.get("ownerGeometry")
    return (context["channel"] == "island" and context["source"] == "live"
            and context["scenario"] == "morph" and context["display"] is not None
            and context["captureTargetHz"] == result["targetHz"]
            and result["statistics"]["count"] > 0 and isinstance(owner, dict)
            and owner["morphRuns"] > 0 and owner["widthChanges"] == 0 and owner["heightChanges"] == 0)


def island_finish_cache_pass(result):
    """Require actual visible cached-finish samples, not an untextured surface."""
    finish = result.get("finishRaster")
    return (island_geometry_pass(result) and isinstance(finish, dict)
            and finish["visibleSamples"] >= 2
            and finish["heldSamples"] == finish["visibleSamples"]
            and finish["comparedPairs"] >= 1 and finish["rasterChanges"] == 0)


def paired_comparison(results):
    """Alternating baseline/candidate reports. Equal weighting per run."""
    if len(results) < 6 or len(results) % 2:
        raise ValueError("need at least three baseline/candidate pairs")
    first = results[0]
    context = first["context"]
    display = context["display"]
    if (display is None or display["renderer"] == "unknown"
            or any(context[k] == "unknown" for k in ("channel", "source", "scenario"))
            or (context["source"] == "live" and context["graphicsQuality"] == "unknown")
            or (context["source"] != "live" and context["quality"] == "unknown")
            or context["playbackRate"] is None
            or (context["source"] == "drag" and context["inputDevice"] == "unknown")
            or context["captureTargetHz"] != first["targetHz"]):
        raise ValueError("missing comparison context")
    pairs = []
    for before, after in zip(results[::2], results[1::2]):
        for result in (before, after):
            if (result["context"] != context or result["targetHz"] != first["targetHz"]
                    or result["statistics"]["count"] < 60):
                raise ValueError("incompatible context or fewer than 60 samples")
            if context["channel"] == "island" and context["source"] == "live":
                if not island_geometry_pass(result):
                    raise ValueError("invalid live island geometry")
        if before["statistics"]["count"] != after["statistics"]["count"]:
            raise ValueError("unequal callback sample counts in pair")
        if before.get("ownerGeometry", {}).get("morphRuns") != after.get("ownerGeometry", {}).get("morphRuns"):
            raise ValueError("unequal morph counts in pair")
        old, new = before["statistics"], after["statistics"]
        pairs.append({"baseline": {k: old[k] for k in ("count","p50","p95","p99","overBudgetRatio")},
                      "candidate": {k: new[k] for k in ("count","p50","p95","p99","overBudgetRatio")},
                      "p95DeltaMs": new["p95"] - old["p95"],
                      "p99DeltaMs": new["p99"] - old["p99"],
                      "lateDeltaPercentagePoints": 100 * (new["overBudgetRatio"] - old["overBudgetRatio"])})
    return {"pairs": pairs, "pairCount": len(pairs),
            "medianP95DeltaMs": statistics.median(p["p95DeltaMs"] for p in pairs),
            "medianP99DeltaMs": statistics.median(p["p99DeltaMs"] for p in pairs),
            "medianLateDeltaPercentagePoints": statistics.median(p["lateDeltaPercentagePoints"] for p in pairs),
            "scope": "qt-callback-intervals-only"}


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def read_report(filename, seen_files=None):
    with Path(filename).open("rb") as file:
        if seen_files is not None:
            # Compare the opened file, not its path: aliases are not new runs.
            stat = os.fstat(file.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if identity in seen_files:
                raise ValueError("repeated comparison file")
            seen_files.add(identity)
        data=file.read(MAX_BYTES+1)
    if len(data)>MAX_BYTES:
        raise ValueError("report exceeds size limit")
    return one_report(json.loads(data, object_pairs_hook=unique_object))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reports",nargs="+",help="locally saved studio JSON reports (max 64)")
    parser.add_argument("--json",action="store_true",help="emit sanitized comparison JSON")
    parser.add_argument("--require-island-geometry",action="store_true",
                        help="fail unless every report is a live morph with unchanged Qt owner dimensions")
    parser.add_argument("--require-island-finish-cache",action="store_true",
                        help="require live geometry and visible, unchanged held finish raster samples")
    parser.add_argument("--paired",action="store_true",
                        help="strict comparison: baseline candidate repeated at least three times")
    args=parser.parse_args(argv)
    if len(args.reports)>MAX_REPORTS:
        parser.error("too many reports")
    results=[]
    seen_files = set() if args.paired else None
    for i,filename in enumerate(args.reports,1):
        try:
            results.append(read_report(filename, seen_files))
        except (ValueError,OSError,RecursionError) as exc:
            parser.error(f"report {i}: invalid or unreadable")  # No private paths or contents.
    gate = all(island_geometry_pass(result) for result in results) if args.require_island_geometry else None
    finish_gate = all(island_finish_cache_pass(result) for result in results) if args.require_island_finish_cache else None
    try:
        paired = paired_comparison(results) if args.paired else None
    except ValueError as exc:
        parser.error(str(exc))
    if args.json:
        output = {"format":"marshmallow-callback-comparison","reports":results}
        if paired is not None:
            output["pairedComparison"] = paired
        if gate is not None:
            output["islandGeometryPass"] = gate
        if finish_gate is not None:
            output["islandFinishCachePass"] = finish_gate
        print(json.dumps(output,indent=2,allow_nan=False))
    else:
        print("Qt callback intervals only — not GPU present, dropped frames or input latency.")
        print(" #  Hz  n   p50    p95    p99   late%   run   display / renderer / source / quality")
        for i,result in enumerate(results,1):
            s,c=result["statistics"],result["context"]
            display=c["display"]
            label=(f'{display["width"]}x{display["height"]} @{display["dpr"]} {display["renderer"]}'
                   if display else "display unknown")
            print(f'{i:2} {result["targetHz"]:3g} {s["count"]:3} {s["p50"]:6.2f} {s["p95"]:6.2f} '
                  f'{s["p99"]:6.2f} {100*s["overBudgetRatio"]:6.1f} {s["longestLateRun"]:5}  '
                  f'{label} / {c["channel"]}:{c["source"]} / {c["quality"]}')
        if paired is not None:
            print(f'Paired runs: {paired["pairCount"]}; median candidate - baseline p95 '
                  f'{paired["medianP95DeltaMs"]:+.2f} ms; p99 {paired["medianP99DeltaMs"]:+.2f} ms; '
                  f'late {paired["medianLateDeltaPercentagePoints"]:+.2f} percentage points')
        if gate is not None:
            print("Qt island owner geometry: " + ("PASS" if gate else "FAIL"))
        if finish_gate is not None:
            print("Qt island finish cache: " + ("PASS" if finish_gate else "FAIL"))
    return 1 if gate is False or finish_gate is False else 0


if __name__=="__main__":
    raise SystemExit(main())
