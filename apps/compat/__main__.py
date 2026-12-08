# SPDX-License-Identifier: MIT
"""Unified Mallow Compat CLI; optional modules load only when requested."""
import argparse
from importlib import import_module
import json
import sys

from .core import CompatError, RUNTIMES, SCOPED_ENGINES, execute, make_plan, probe, routes
from .recipes import DEBUG, GRAPHICS, HUD


# Keep the CLI's existing importable bindings while loading each owning module
# only when a command (or an explicit importer) needs one.
_LAZY_IMPORTS = {
    name: module
    for module, names in {
        ".resources": ("assess_budget", "read_host_memory"),
        ".inspect": ("inspect_file",),
        ".catalog": ("Catalog", "ENGINES"),
        ".launch_profile": ("parse_profile_json", "profiled_plan"),
        ".experience": ("History", "VERDICTS", "recorded_execute"),
        ".inventory": ("android_inventory", "flatpak_inventory", "waydroid_status"),
        ".prefixes": ("PrefixManager",),
        ".setup": ("setup_report", "install_plan", "runtime_version", "target_setup"),
        ".runtime_manager": ("build_install_plan", "apply_install", "package_version"),
        ".vm": ("VMRequest", "create_disk", "copy_disk", "make_vm_plan", "execute_vm", "vm_status"),
        ".vm_profiles": ("VMProfiles",),
        ".firmware": ("create_vars",),
        ".tpm": ("create_state",),
        ".vm_backup": ("backup_vm", "restore_vm", "read_backup"),
    }.items()
    for name in names
}


def __getattr__(name):
    module = _LAZY_IMPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    return getattr(import_module(module, __package__), name)


class _LazyChoices:
    def __init__(self, load):
        self.load = load

    def __iter__(self):
        return iter(self.load())


# Fixed module map, not a user-supplied import path. Keeping imports lazy
# avoids loading optional diagnostics/backup modules for ordinary launches.
FEATURES = {
    "graphics": "inspect and compare graphics DLLs; preview only",
    "components": "reviewed Winetricks components with offline backup",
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
    cli = sys.modules[__name__]
    parser = argparse.ArgumentParser(description="Mallow Compat — optional app runtime adapters")
    sub = parser.add_subparsers(dest="action", required=True)
    for name, help_text in FEATURES.items():
        sub.add_parser(name, help=help_text, add_help=False)
    sub.add_parser("doctor", help="read-only executable discovery")
    setup = sub.add_parser("setup", help="runtime preparation, explicit version query and installation preview")
    setup_options = setup.add_mutually_exclusive_group()
    setup_options.add_argument("--version", dest="runtime_version", choices=RUNTIMES)
    setup_options.add_argument("--install-plan", nargs="+", choices=RUNTIMES)
    setup_options.add_argument("--target", help="read-only preparation for a selected file")
    runtime = sub.add_parser("runtime", help="reviewed package transactions and guest loader diagnostics")
    runtime_sub = runtime.add_subparsers(dest="runtime_action", required=True)
    runtime_sub.add_parser("plan", help="preview and digest a batch install").add_argument(
        "engines", nargs="+", choices=RUNTIMES)
    runtime_sub.add_parser("package-version", help="query installed package metadata").add_argument(
        "engine", choices=RUNTIMES)
    readiness_check = runtime_sub.add_parser("readiness", help="explicit read-only Android/APK/Flatpak preparation")
    # Add choices after registration so argparse resolves them only when
    # validating the selected subcommand or formatting its help.
    readiness_check.add_argument("engine").choices = _LazyChoices(
        lambda: import_module(".package_readiness", __package__).ENGINES)
    readiness_check.add_argument("target", nargs="?")
    libraries = runtime_sub.add_parser("check-libraries", help="bounded read-only ELF dependency candidates")
    libraries.add_argument("target")
    libraries.add_argument("--sysroot", help="existing guest root; no host fallback")
    libraries.add_argument("--directory", action="append", default=[], help="additional absolute directory (guest-relative if sysroot is set)")
    sysroot_check = runtime_sub.add_parser("check-sysroot", help="read-only guest ELF loader preflight")
    sysroot_check.add_argument("target")
    sysroot_check.add_argument("sysroot")
    apply = runtime_sub.add_parser("apply", help="apply a matching plan in an interactive user terminal")
    apply.add_argument("engines", nargs="+", choices=RUNTIMES)
    apply.add_argument("--digest", required=True)
    vm = sub.add_parser("vm", help="explicit local x86-64 PC system emulation")
    vm_sub = vm.add_subparsers(dest="vm_action", required=True)
    vm_sub.add_parser("status")
    disk = vm_sub.add_parser("create-disk", help="create a new RAW/QCOW2 file, never overwrite")
    disk.add_argument("path")
    disk.add_argument("--size-gib", type=int, required=True)
    backup = vm_sub.add_parser("copy-disk", help="copy an offline disk to a new file (disk only)")
    backup.add_argument("source")
    backup.add_argument("destination")
    backup.add_argument("--offline", action="store_true", required=True,
                        help="confirm all guests using the source disk are stopped")
    nvram = vm_sub.add_parser("create-vars", help="copy a trusted OVMF VARS template without overwrite")
    nvram.add_argument("template")
    nvram.add_argument("destination")
    tpm = vm_sub.add_parser("create-tpm", help="create a new private software TPM state directory")
    tpm.add_argument("path")
    full = vm_sub.add_parser("backup", help="copy stopped saved VM to a new directory")
    full.add_argument("profile_id")
    full.add_argument("destination")
    full.add_argument("--offline", action="store_true", required=True)
    restore = vm_sub.add_parser("restore", help="restore backup to new directory and profile")
    restore.add_argument("source")
    restore.add_argument("destination")
    restore.add_argument("name")
    restore.add_argument("--offline", action="store_true", required=True)
    examine = vm_sub.add_parser("inspect-backup", help="read backup layout (not a full integrity check)")
    examine.add_argument("source")
    vm_sub.add_parser("list", help="list saved VM profiles")
    for action in ("plan-saved", "run-saved", "remove"):
        vm_sub.add_parser(action).add_argument("profile_id")
    for action in ("plan", "run", "save"):
        guest = vm_sub.add_parser(action)
        if action == "save":
            guest.add_argument("name")
        guest.add_argument("--disk", default="")
        guest.add_argument("--iso", default="")
        guest.add_argument("--memory-mib", type=int, default=2048)
        guest.add_argument("--vcpus", type=int, default=2)
        guest.add_argument("--accelerator", choices=("tcg", "kvm"), required=True)
        guest.add_argument("--write-disk", action="store_true", help="explicitly allow guest writes to RAW/QCOW2 disk")
        guest.add_argument("--firmware", choices=("bios", "uefi"), default="bios")
        guest.add_argument("--firmware-code", default="")
        guest.add_argument("--firmware-vars", default="")
        guest.add_argument("--tpm-state", default="", help="explicit private TPM 2.0 state folder (UEFI only)")
    budget = sub.add_parser("budget", help="one-shot host memory advisory, no limits applied")
    budget.add_argument("--peak-mib", type=int, help="measured or explicitly estimated incremental peak")
    budget.add_argument("--reserve-mib", type=int, help="user-selected memory headroom")
    inventory = sub.add_parser("inventory", help="one-shot installed-app or runtime status query")
    inventory.add_argument("engine", choices=["flatpak", "waydroid", "android-apps"] + sorted(SCOPED_ENGINES))
    inventory.add_argument("--environment", help="explicit Bottles or Distrobox environment")
    inspect = sub.add_parser("inspect", help="read-only local file format and architecture hints")
    inspect.add_argument("target")
    sub.add_parser("routes", help="read-only file routing candidates and engine presence").add_argument("target")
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
    catalog_sub.add_parser("audit", help="read-only registration identity audit")
    catalog_sub.add_parser("repair-info", help="read registration even when the target changed").add_argument("app_id")
    for action in ("repair-plan", "repair-apply"):
        repair = catalog_sub.add_parser(action, help="review or explicitly update a registration")
        repair.add_argument("app_id")
        repair.add_argument("engine").choices = _LazyChoices(lambda: sorted(cli.ENGINES))
        repair.add_argument("target")
        repair.add_argument("--prefix")
        repair.add_argument("--sysroot")
        repair.add_argument("--profile-json", help="explicit args/cwd/venv JSON; omit to preserve")
        if action == "repair-apply":
            repair.add_argument("--digest", required=True)
    catalog_sub.add_parser("diagnose", help="read-only registered app preparation and dependencies").add_argument("app_id")
    catalog_sub.add_parser("history", help="read private local invocation observations").add_argument("app_id")
    rating = catalog_sub.add_parser("rate", help="explicitly rate a recorded invocation")
    rating.add_argument("app_id")
    rating.add_argument("run_id")
    rating.add_argument("verdict").choices = _LazyChoices(lambda: cli.VERDICTS)
    catalog_sub.add_parser("clear-history", help="delete this registered app's local history").add_argument("app_id")
    add = catalog_sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("engine", choices=["auto", *RUNTIMES])
    add.add_argument("target")
    add.add_argument("--prefix")
    add.add_argument("--sysroot", help="existing QEMU guest interpreter prefix")
    add.add_argument("--profile-json", help="explicit args/cwd/venv JSON")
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
        cmd.add_argument("--sysroot", help="existing QEMU guest interpreter prefix")
        cmd.add_argument("--profile-json", help="explicit args/cwd/venv JSON")
    args = parser.parse_args(argv)
    if args.action in FEATURES:
        parser.error("optional command must be the first argument")
    try:
        if args.action == "doctor":
            print(json.dumps(probe(), ensure_ascii=False, indent=2))
            return 0
        if args.action == "setup":
            if args.runtime_version:
                result = cli.runtime_version(args.runtime_version)
            elif args.install_plan:
                result = cli.install_plan(args.install_plan)
            elif args.target is not None:
                result = cli.target_setup(args.target)
            else:
                result = cli.setup_report()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "runtime":
            if args.runtime_action == "apply":
                code = cli.apply_install(args.engines, args.digest)
                return code if code >= 0 else 128 - code
            if args.runtime_action == "readiness":
                from .package_readiness import readiness
                result = readiness(args.engine, args.target)
            elif args.runtime_action == "check-libraries":
                from .elf_libraries import library_report
                result = library_report(args.target, sysroot=args.sysroot, directories=args.directory)
            elif args.runtime_action == "check-sysroot":
                from .elf_launch import sysroot_report
                result = sysroot_report(args.target, args.sysroot)
            else:
                report = cli.setup_report()
                result = (cli.build_install_plan(report, args.engines) if args.runtime_action == "plan"
                          else cli.package_version(report, args.engine))
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "vm":
            if args.vm_action == "status":
                result = cli.vm_status()
            elif args.vm_action == "create-disk":
                result = cli.create_disk(args.path, args.size_gib)
            elif args.vm_action == "copy-disk":
                result = cli.copy_disk(args.source, args.destination)
            elif args.vm_action == "create-vars":
                result = cli.create_vars(args.template, args.destination)
            elif args.vm_action == "create-tpm":
                result = cli.create_state(args.path)
            elif args.vm_action == "backup":
                result = cli.backup_vm(args.profile_id, args.destination, offline=args.offline)
            elif args.vm_action == "restore":
                result = cli.restore_vm(args.source, args.destination, args.name, offline=args.offline)
            elif args.vm_action == "inspect-backup":
                from dataclasses import asdict
                result = {"request": asdict(cli.read_backup(args.source)), "verification": "layout-only"}
            elif args.vm_action == "list":
                result = cli.VMProfiles().list()
            elif args.vm_action == "remove":
                result = cli.VMProfiles().remove(args.profile_id)
            else:
                if args.vm_action in ("plan-saved", "run-saved"):
                    plan = cli.VMProfiles().plan(args.profile_id)
                else:
                    request = cli.VMRequest(args.disk, args.iso, args.memory_mib,
                                            args.vcpus, args.accelerator, args.write_disk,
                                            args.firmware, args.firmware_code, args.firmware_vars, args.tpm_state)
                    if args.vm_action == "save":
                        print(json.dumps(cli.VMProfiles().add(args.name, request), ensure_ascii=False, indent=2))
                        return 0
                    plan = cli.make_vm_plan(request)
                if args.vm_action in ("run", "run-saved"):
                    code = cli.execute_vm(plan)
                    return code if code >= 0 else 128 - code
                result = plan.public()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "budget":
            print(json.dumps(cli.assess_budget(cli.read_host_memory(), args.peak_mib, args.reserve_mib),
                             ensure_ascii=False, indent=2))
            return 0
        if args.action == "inventory":
            if args.engine in SCOPED_ENGINES:
                from .scoped_inventory import discover_scopes
                result = discover_scopes(args.engine, args.environment)
            else:
                if args.environment is not None:
                    raise CompatError("환경 이름은 Bottles 또는 Distrobox에만 지정할 수 있습니다.")
                readers = {
                    "flatpak": cli.flatpak_inventory,
                    "waydroid": cli.waydroid_status,
                    "android-apps": cli.android_inventory,
                }
                result = readers[args.engine]()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.action == "routes":
            print(json.dumps(routes(args.target), ensure_ascii=False, indent=2))
            return 0
        if args.action == "inspect":
            print(json.dumps(cli.inspect_file(args.target), ensure_ascii=False, indent=2))
            return 0
        if args.action == "prefix":
            manager = cli.PrefixManager()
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
            store = cli.Catalog()
            action = args.catalog_action
            if action == "list":
                result = store.list()
            elif action == "audit":
                result = store.audit()
            elif action == "repair-info":
                result = store.repair_info(args.app_id)
            elif action in ("repair-plan", "repair-apply"):
                repair = store.preview_repair if action == "repair-plan" else store.apply_repair
                options = {"sysroot": args.sysroot}
                if args.profile_json is not None:
                    options["profile"] = cli.parse_profile_json(args.profile_json)
                if action == "repair-apply":
                    options["digest"] = args.digest
                result = repair(args.app_id, args.engine, args.target, args.prefix, **options)
            elif action == "add":
                options = {"sysroot": args.sysroot} if args.sysroot is not None else {}
                if args.profile_json is not None:
                    options["profile"] = cli.parse_profile_json(args.profile_json)
                result = store.add(args.name, args.engine, args.target, args.prefix, **options)
            elif action == "remove":
                result = store.remove(args.app_id)
            elif action == "diagnose":
                result = store.diagnose(args.app_id)
            elif action == "history":
                result = cli.History(store).view(args.app_id)
            elif action == "rate":
                result = cli.History(store).rate(args.app_id, args.run_id, args.verdict)
            elif action == "clear-history":
                result = cli.History(store).clear(args.app_id)
            elif action == "recipe":
                result = store.recipe(args.app_id)
            elif action == "configure":
                result = store.configure(args.app_id, args.revision, {
                    "graphics": args.graphics, "debug": args.debug,
                    "hud": args.hud, "dxvk_fps": args.dxvk_fps})
            else:
                plan = store.plan(args.app_id)
                if action == "run":
                    returncode = cli.recorded_execute(store, args.app_id, plan, execute)
                    return returncode if returncode >= 0 else 128 - returncode
                result = plan.public()
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.profile_json is None:
            options = {"sysroot": args.sysroot} if args.sysroot is not None else {}
            plan = make_plan(args.engine, args.target, args.prefix, **options)
        else:
            plan = cli.profiled_plan(make_plan, args.engine, args.target, args.prefix,
                                     sysroot=args.sysroot, profile=cli.parse_profile_json(args.profile_json))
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
