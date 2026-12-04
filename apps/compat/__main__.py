# SPDX-License-Identifier: MIT
"""Usage: python3 -m apps.compat {doctor,budget,plan,run}."""
import argparse
import json
import sys

from .core import CompatError, RUNTIMES, execute, make_plan, probe
from .resources import assess_budget, read_host_memory


def main(argv=None):
    parser = argparse.ArgumentParser(description="Mallow Compat — optional app runtime adapters")
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("doctor", help="read-only executable discovery")
    budget = sub.add_parser("budget", help="one-shot host memory advisory, no limits applied")
    budget.add_argument("--peak-mib", type=int, help="measured or explicitly estimated incremental peak")
    budget.add_argument("--reserve-mib", type=int, help="user-selected memory headroom")
    for action in ("plan", "run"):
        cmd = sub.add_parser(action, help="preview" if action == "plan" else "explicitly invoke")
        cmd.add_argument("engine", choices=["auto", *RUNTIMES])
        cmd.add_argument("target")
        cmd.add_argument("--prefix", help="existing user-owned Wine prefix")
    args = parser.parse_args(argv)
    try:
        if args.action == "doctor":
            print(json.dumps(probe(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "budget":
            print(json.dumps(assess_budget(read_host_memory(), args.peak_mib, args.reserve_mib),
                             ensure_ascii=False, indent=2))
            return 0
        plan = make_plan(args.engine, args.target, args.prefix)
        if args.action == "plan":
            print(json.dumps(plan.public(), ensure_ascii=False, indent=2))
            return 0
        returncode = execute(plan)
        return returncode if returncode >= 0 else 128 - returncode
    except CompatError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
