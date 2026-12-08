# SPDX-License-Identifier: MIT
"""Unified Mallow Compat CLI; optional modules load only when requested."""
import argparse
from importlib import import_module
import json
import sys

from .core import CompatError, RUNTIMES, execute, make_plan, probe
from .recipes import DEBUG, GRAPHICS, HUD


# Fixed module map, not a user-supplied import path. Keeping imports lazy
# avoids loading optional diagnostics/backup modules for ordinary launches.
FEATURES = {
    "graphics": "inspect and compare graphics DLLs; preview only",
    "backup": "explicit offline backup and new-prefix restore",
    "pressure": "one-shot visible cgroup/PSI diagnostics",
    "energy": "explicit whole-device battery energy measurement",
    "measurement": "explicit process-set PSS/CPU observation",
    "scopes": "opt-in systemd user scope launch and accounting",
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] in FEATURES:
        # The delegated module owns its full parser, validation and exit
        # status. No shell, fallback, or reinterpretation of arguments.
        return import_module("." + argv[0], __package__).main(argv[1:])
    parser = argparse.ArgumentParser(description="Mallow Compat — optional app runtime adapters")
    sub = parser.add_subparsers(dest="action", required=True)
    for name, help_text in FEATURES.items():
        sub.add_parser(name, help=help_text, add_help=False)
    sub.add_parser("doctor", help="read-only executable discovery")
    budget = sub.add_parser("budget", help="one-shot host memory advisory, no limits applied")
    budget.add_argument("--peak-mib", type=int, help="measured or explicitly estimated incremental peak")
    budget.add_argument("--reserve-mib", type=int, help="user-selected memory headroom")
    inventory = sub.add_parser("inventory", help="one-shot installed-app or runtime status query")
    inventory.add_argument("engine", choices=["flatpak", "waydroid", "android-apps"])
    inspect = sub.add_parser("inspect", help="read-only local file format and architecture hints")
    inspect.add_argument("target")
    prefix = sub.add_parser("prefix", help="manage explicit private Wine environments")
    prefix_sub = prefix.add_subparsers(dest="prefix_action", required=True)
    prefix_sub.add_parser("list")
    for action in ("create", "detail", "plan-init", "init", "engine", "version"):
        prefix_sub.add_parser(action).add_argument("name")
    bind = prefix_sub.add_parser("bind", help="bind an installed Wine bundle to an empty managed prefix")
    bind.add_argument("name")
    bind.add_argument("bin_dir")
    wait = prefix_sub.add_parser("wait", help="bounded wait for selected wineserver; never stop it")
    wait.add_argument("name")
    wait.add_argument("--seconds", type=int, default=4)
    catalog = sub.add_parser("catalog", help="explicit local app registrations")
    catalog_sub = catalog.add_subparsers(dest="catalog_action", required=True)
    catalog_sub.add_parser("list")
    add = catalog_sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("engine", choices=["auto", *RUNTIMES])
    add.add_argument("target")
    add.add_argument("--prefix")
    catalog_sub.add_parser("recipe", help="show saved Wine recipe and revision").add_argument("app_id")
    configure = catalog_sub.add_parser("configure", help="replace a Wine recipe explicitly")
    configure.add_argument("app_id")
    configure.add_argument("--revision", required=True)
    configure.add_argument("--graphics", choices=GRAPHICS, default="default")
    configure.add_argument("--debug", choices=DEBUG, default="default")
    configure.add_argument("--hud", choices=HUD, default="default")
    configure.add_argument("--dxvk-fps", type=int, default=0)
    for action in ("plan", "run", "remove"):
        catalog_sub.add_parser(action).add_argument("app_id")
    for action in ("plan", "run"):
        cmd = sub.add_parser(action, help="preview" if action == "plan" else "explicitly invoke")
        cmd.add_argument("engine", choices=["auto", *RUNTIMES])
        cmd.add_argument("target")
        cmd.add_argument("--prefix", help="existing user-owned Wine prefix")
    args = parser.parse_args(argv)
    if args.action in FEATURES:
        parser.error("optional command must be the first argument")
    try:
        if args.action == "doctor":
            print(json.dumps(probe(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "budget":
            from .resources import assess_budget, read_host_memory

            print(json.dumps(assess_budget(read_host_memory(), args.peak_mib, args.reserve_mib),
                             ensure_ascii=False, indent=2))
            return 0
        if args.action == "inventory":
            from .inventory import android_inventory, flatpak_inventory, waydroid_status

            readers = {"flatpak": flatpak_inventory, "waydroid": waydroid_status, "android-apps": android_inventory}
            result = readers[args.engine]()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "inspect":
            from .inspect import inspect_file

            print(json.dumps(inspect_file(args.target), ensure_ascii=False, indent=2))
            return 0
        if args.action == "prefix":
            from .prefixes import PrefixManager

            manager = PrefixManager()
            action = args.prefix_action
            if action == "list":
                result = manager.list()
            elif action == "create":
                result = manager.create(args.name)
            elif action == "detail":
                result = manager.detail(args.name)
            elif action == "plan-init":
                result = manager.plan_init(args.name).public()
            elif action == "wait":
                result = manager.wait(args.name, args.seconds)
            elif action == "bind":
                result = manager.bind(args.name, args.bin_dir)
            elif action == "engine":
                result = manager.engine(args.name)
            elif action == "version":
                result = manager.version(args.name)
            else:
                result = manager.initialize(args.name)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            code = result.get("returncode", 0)
            return code if code >= 0 else 128 - code
        if args.action == "catalog":
            from .catalog import Catalog

            store = Catalog()
            action = args.catalog_action
            if action == "list":
                result = store.list()
            elif action == "add":
                result = store.add(args.name, args.engine, args.target, args.prefix)
            elif action == "remove":
                result = store.remove(args.app_id)
            elif action == "recipe":
                result = store.recipe(args.app_id)
            elif action == "configure":
                result = store.configure(args.app_id, args.revision, {
                    "graphics": args.graphics, "debug": args.debug,
                    "hud": args.hud, "dxvk_fps": args.dxvk_fps})
            else:
                plan = store.plan(args.app_id)
                if action == "run":
                    returncode = execute(plan)
                    return returncode if returncode >= 0 else 128 - returncode
                result = plan.public()
            print(json.dumps(result, ensure_ascii=False, indent=2))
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
