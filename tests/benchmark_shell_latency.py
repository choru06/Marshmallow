#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Compare the same shell readiness contract in isolated, alternating launches."""
import argparse
import json
import math
from pathlib import Path
import subprocess
import sys

from shell_smoke import COMMON_PAGES, summarize_samples

HARNESS = Path(__file__).with_name("shell_smoke.py").resolve()
METADATA = ("schemaVersion", "backend", "compositor", "outputSize", "pollIntervalMs",
            "repeats", "readinessEndpoint", "sessionMode", "commonRoutes")


def valid_ms(value):
    return type(value) in (int, float) and math.isfinite(value) and value > 0


def aggregate(reports, runs):
    if len(reports) != runs or not reports:
        raise ValueError("missing launch samples")
    metadata = {key: reports[0].get(key) for key in METADATA}
    if (any(value is None for value in metadata.values())
            or metadata["readinessEndpoint"] != "pageState"
            or metadata["commonRoutes"] is not True
            or type(metadata["repeats"]) is not int or not 2 <= metadata["repeats"] <= 100):
        raise ValueError("invalid comparison metadata")
    raw = {"startupIpc": []}
    for call, page in COMMON_PAGES:
        raw["first." + page] = []
        raw["repeat." + page] = []
    for report in reports:
        if (report.get("complete") is not True or report.get("skipped") is not False
                or report.get("failures") != [] or any(report.get(k) != v for k, v in metadata.items())):
            raise ValueError("incomplete or incompatible launch")
        raw["startupIpc"].append(report.get("startupIpcMs"))
        for call, page in COMMON_PAGES:
            raw["first." + page].append(report.get("firstPageMs", {}).get(call))
            series = report.get("repeatPageMs", {}).get(page, {})
            samples = series.get("samples")
            if (series.get("complete") is not True or series.get("expected") != metadata["repeats"]
                    or not isinstance(samples, list) or len(samples) != metadata["repeats"]):
                raise ValueError("incomplete repeat series: " + page)
            raw["repeat." + page].extend(samples)
    if any(not valid_ms(v) for samples in raw.values() for v in samples):
        raise ValueError("nonpositive or invalid timing")
    return metadata, {key: summarize_samples(values, len(values)) for key, values in raw.items()}


def compare(baseline, candidate, runs):
    left, before = aggregate(baseline, runs)
    right, after = aggregate(candidate, runs)
    if left != right:
        raise ValueError("measurement settings differ")
    metrics = {}
    for key, old in before.items():
        new = after[key]
        metrics[key] = {"baseline": old, "candidate": new,
                        "p50Speedup": round(old["p50"] / new["p50"], 3),
                        "p95Speedup": round(old["p95"] / new["p95"], 3)}
    return {"metadata": left, "metrics": metrics}


def assess_target(metrics, target):
    """Require every measured readiness endpoint at both percentiles.

    Use raw times rather than rounded display ratios. This is not a claim
    about unmeasured boot, GPU presentation or native application startup.
    """
    if not valid_ms(target) or target < 1:
        raise ValueError("target speedup must be finite and at least 1")
    expected = {"startupIpc"}
    for _, page in COMMON_PAGES:
        expected.update(("first." + page, "repeat." + page))
    if set(metrics) != expected:
        raise ValueError("missing or unexpected comparison metrics")
    checks = []
    for key, metric in metrics.items():
        for percentile in ("p50", "p95"):
            old, new = metric["baseline"][percentile], metric["candidate"][percentile]
            if not valid_ms(old) or not valid_ms(new):
                raise ValueError("invalid target timing")
            ratio = old / new
            checks.append({"metric": key, "percentile": percentile,
                           "speedup": ratio, "met": ratio >= target})
    failed = [check for check in checks if not check["met"]]
    return {"targetSpeedup": target, "met": not failed, "checks": checks,
            "failed": failed, "worst": min(checks, key=lambda check: check["speedup"])}


def revision(root):
    if not (root / "companion-shell/shell.qml").is_file():
        raise ValueError("missing shell in " + str(root))
    sha = subprocess.check_output(["git", "-C", str(root), "rev-parse", "HEAD"], text=True).strip()
    if subprocess.check_output(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               text=True).strip():
        raise ValueError("tracked checkout changes: " + str(root))
    return sha


def launch(root, repeats, poll):
    result = subprocess.run([sys.executable, "-B", str(HARNESS), "--require-runtime",
                             "--latency-report", "--latency-common", "--shell-root", str(root),
                             "--latency-repeats", str(repeats), "--latency-poll-ms", str(poll)],
                            text=True, capture_output=True, timeout=900)
    lines = [line[11:] for line in result.stdout.splitlines() if line.startswith("MM-LATENCY ")]
    if len(lines) != 1:
        raise ValueError("missing or duplicate latency report: " + (result.stdout + result.stderr)[-2000:])
    report = json.loads(lines[0])
    if result.returncode:
        report["complete"] = False
        report["failures"] = list(report.get("failures", [])) + ["exit " + str(result.returncode)]
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--poll-ms", type=int, default=20)
    parser.add_argument("--target-speedup", type=float,
                        help="require this speedup at every measured endpoint's p50 and p95")
    args = parser.parse_args(argv)
    if not 2 <= args.runs <= 20 or not 2 <= args.repeats <= 100 or not 10 <= args.poll_ms <= 1000:
        parser.error("runs 2–20, repeats 2–100, poll-ms 10–1000")
    if args.target_speedup is not None and (not valid_ms(args.target_speedup) or args.target_speedup < 1):
        parser.error("target speedup must be finite and at least 1")
    roots = {"baseline": args.baseline.resolve(), "candidate": args.candidate.resolve()}
    reports = {"baseline": [], "candidate": []}
    result = {"complete": False, "runs": args.runs, "revisions": {}, "reports": reports}
    try:
        result["revisions"] = {key: revision(root) for key, root in roots.items()}
        if len(set(result["revisions"].values())) != 2:
            raise ValueError("select different revisions")
        for i in range(args.runs):
            order = ("baseline", "candidate") if i % 2 == 0 else ("candidate", "baseline")
            for key in order:
                print(f"launch {i + 1}/{args.runs}: {key}", file=sys.stderr, flush=True)
                report = launch(roots[key], args.repeats, args.poll_ms)
                reports[key].append(report)
                if report.get("complete") is not True:
                    raise ValueError("incomplete launch: " + key)
        # Verify no tracked revision changed during the comparison.
        if any(revision(root) != result["revisions"][key] for key, root in roots.items()):
            raise ValueError("checkout changed during measurement")
        result.update(compare(reports["baseline"], reports["candidate"], args.runs))
        if args.target_speedup is not None:
            result["goal"] = assess_target(result["metrics"], args.target_speedup)
        result["complete"] = True
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    print("MM-COMPARISON " + json.dumps(result, separators=(",", ":"), allow_nan=False))
    if not result["complete"]:
        return 1
    return 2 if args.target_speedup is not None and not result["goal"]["met"] else 0


if __name__ == "__main__":
    sys.exit(main())
