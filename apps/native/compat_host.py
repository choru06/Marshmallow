# SPDX-License-Identifier: MIT
"""Qt host for the independent compatibility app center."""
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import Property, QTimer, Signal, Slot
from PySide6.QtGui import QGuiApplication

from apps.compat.catalog import Catalog
from apps.compat.components import ComponentManager
from apps.compat.experience import History
from apps.compat.launch_profile import LaunchProfile, parse_profile_json
from apps.compat.core import CompatError, SCOPED_ENGINES, scoped_target
from apps.compat.scoped_inventory import discover_scopes, register_scoped
from apps.compat.setup import setup_report, prefix_commands, install_plan, runtime_version
from apps.compat.runtime_manager import build_install_plan, package_version
from apps.compat.prefixes import PrefixManager
from apps.compat.vm import VMRequest, make_vm_plan, vm_status, create_disk, copy_disk
from apps.compat.vm_profiles import VMProfiles
from apps.compat.vm_backup import backup_vm, restore_vm
from apps.compat.firmware import create_vars
from apps.compat.tpm import create_state
from .compat_vm import start_vm
import shlex
from .compat_center import add_app, engine_options, prepare_app, start_catalog_approved
from .compat_discovery import discover, register_discovered
from .compat_wine import discover_wine, register_wine
from .compat_launcher import catalog_launcher
from .host import AppHost
from .future_delivery import FutureDelivery


class CompatHost(AppHost):
    changed = Signal()

    def __init__(self, *args, compat_store=None, compat_app_id=None, **kwargs):
        super().__init__(*args, **kwargs)
        self._store = Catalog() if compat_store is None else compat_store
        self._initial_app = compat_app_id
        self._apps = []
        self._discovery = {}
        self._scoped_discovery = {}
        self._scoped_wanted = False
        self._waydroid_readiness = {}
        self._waydroid_wanted = False
        self._setup = {}
        self._app_diagnostic = {}
        self._audit = {}
        self._repair_id = ""
        self._repair_info = {}
        self._repair_plan = {}
        self._component_wanted = False
        self._vm_info = {}
        self._vm_profiles = {}
        self._vm_plan = None
        self._vm_wanted = False
        self._managed_vm = None
        self._vm_control = {}
        self._prefixes = {}
        self._invalid = 0
        self._status = ""
        self._plan = None
        self._plan_id = ""
        self._future = None
        self._action = ""
        self._closed = False
        self._process = None
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-compat")
        self._completion = FutureDelivery(self, self._finish)
        self._process_timer = QTimer(self)
        self._process_timer.setInterval(250)
        self._process_timer.timeout.connect(self._finish_process)

    @Property("QVariantList", notify=changed)
    def apps(self):
        return self._apps

    @Property("QVariantMap", notify=changed)
    def discovery(self):
        if self._discovery.get("source") != "wine":
            return self._discovery
        # Keep exact nanosecond/inode evidence in Python, not QML JS numbers.
        return dict(self._discovery, apps=[
            {key: row[key] for key in ("name", "engine", "target", "prefix")}
            for row in self._discovery["apps"]])

    @Property("QVariantMap", notify=changed)
    def waydroidReadiness(self):
        return self._waydroid_readiness

    @Slot(result=bool)
    def checkWaydroid(self):
        if self._closed or self.busy or self._plan is not None or self._vm_plan is not None:
            return False
        from apps.compat.package_readiness import readiness
        self._discovery = {}
        self._waydroid_readiness = {}
        return self._submit("waydroid-readiness", readiness, "waydroid", wanted="_waydroid_wanted")

    @Slot()
    def clearWaydroidReadiness(self):
        self._waydroid_wanted = False
        if self._waydroid_readiness:
            self._waydroid_readiness = {}
            self.changed.emit()

    @Slot(result=bool)
    def copyWaydroidSessionHint(self):
        if (self._closed or self.busy
                or self._waydroid_readiness.get("session_start_hint") != "waydroid session start"):
            return False
        QGuiApplication.clipboard().setText("waydroid session start")
        self._status = "세션 시작 후보 명령을 복사했습니다. 현재 환경을 확인한 후 일반 사용자 터미널에서 실행하세요."
        self.changed.emit()
        return True

    @Property("QVariantMap", notify=changed)
    def scopedDiscovery(self):
        # Registration evidence remains private to the Python host.
        return {key: value for key, value in self._scoped_discovery.items()
                if key not in ("tool_evidence", "environments", "apps")} | {
            key: [{k: v for k, v in row.items() if k != "evidence"}
                  for row in self._scoped_discovery.get(key, [])]
            for key in ("environments", "apps")}

    @Slot()
    def clearScopedDiscovery(self):
        self._scoped_wanted = False
        if self._scoped_discovery:
            self._scoped_discovery = {}
            self.changed.emit()

    @Slot(str, str, result=bool)
    def discoverScopes(self, engine, scope):
        if (self._closed or self.busy or self._plan is not None or self._vm_plan is not None
                or engine not in SCOPED_ENGINES):
            return False
        self._scoped_discovery = {}
        return self._submit("scoped-discover", discover_scopes, engine, scope or None, wanted="_scoped_wanted")

    def _register_scoped(self, snapshot, target):
        result = register_scoped(self._store, snapshot, target)
        return self._store.list(), result

    @Slot(str, result=bool)
    def registerScoped(self, target):
        if self._closed or self.busy or self._plan is not None or self._vm_plan is not None:
            return False
        data = self._scoped_discovery
        engine = data.get("engine")
        if engine not in SCOPED_ENGINES or data.get("status") not in ("snapshot", "partial"):
            return False
        try:
            scope, _ = scoped_target(engine, target)
        except CompatError:
            return False
        if scope != data.get("selected") or not any(row["name"] == scope for row in data["environments"]):
            return False
        if engine != "distrobox" and not any(row["target"] == target for row in data["apps"]):
            return False
        return self._submit("scoped-register", self._register_scoped, data, target)

    @Property("QVariantMap", notify=changed)
    def setupInfo(self):
        return self._setup

    @Property("QVariantMap", notify=changed)
    def vmInfo(self):
        return dict(self._vm_info, profiles=self._vm_profiles.get("profiles", []),
                    invalid_profiles=self._vm_profiles.get("invalid_count", 0),
                    plan=dict(self._vm_plan.public(), management="private-qmp") if self._vm_plan else {})

    @Property("QVariantMap", notify=changed)
    def vmControlInfo(self):
        return dict(self._vm_control, active=self._managed_vm is not None)

    @Slot(str, result=bool)
    def controlVM(self, action):
        if self._managed_vm is None or action not in ("status", "pause", "resume", "shutdown", "reset"):
            return False
        status = self._vm_control.get("status", "unknown")
        if (status == "unavailable" or (action in ("pause", "shutdown", "reset") and status != "running")
                or (action == "resume" and status != "paused")):
            return False
        return self._submit("vm-control", self._managed_vm.control, action)

    @Slot(result=bool)
    def diagnoseVM(self):
        def diagnose():
            return vm_status(), VMProfiles().list()
        return self._submit("vm-status", diagnose)

    @Slot(str, result=bool)
    def createVMTpm(self, path):
        return self._submit("vm-tpm", create_state, path)

    @Slot(str, str, result=bool)
    def createVMVars(self, template, destination):
        return self._submit("vm-vars", create_vars, template, destination)

    @Slot(str, str, str, int, int, str, bool, result=bool)
    @Slot(str, str, str, int, int, str, bool, str, str, str, result=bool)
    @Slot(str, str, str, int, int, str, bool, str, str, str, str, result=bool)
    def saveVMProfile(self, name, disk, iso, memory, cpus, accelerator, writable,
                      firmware="bios", code="", variables="", tpm=""):
        request = VMRequest(disk, iso, memory, cpus, accelerator, writable, firmware, code, variables, tpm)
        def save():
            store = VMProfiles()
            store.add(name, request)
            return store.list()
        return self._submit("vm-profile-save", save)

    @Slot(str, result=bool)
    def prepareSavedVM(self, profile_id):
        if (self._closed or self.busy or self.running or self._plan is not None
                or self._vm_plan is not None or not any(
                    row["id"] == profile_id for row in self._vm_profiles.get("profiles", []))):
            return False
        return self._submit("vm-plan", lambda: VMProfiles().plan(profile_id), wanted="_vm_wanted")

    @Slot(str, result=bool)
    def removeVMProfile(self, profile_id):
        if not any(row["id"] == profile_id for row in self._vm_profiles.get("profiles", [])):
            return False
        def remove():
            store = VMProfiles()
            store.remove(profile_id)
            return store.list()
        return self._submit("vm-profile-remove", remove)

    @Slot(str, int, result=bool)
    def createVMDisk(self, path, size):
        if self.running:
            return False
        return self._submit("vm-disk", create_disk, path, size)

    @Slot(str, str, bool, result=bool)
    def backupVMProfile(self, profile_id, destination, offline):
        if self.running or not offline or not any(
                row["id"] == profile_id for row in self._vm_profiles.get("profiles", [])):
            return False
        return self._submit("vm-backup", lambda: backup_vm(profile_id, destination, offline=True))

    @Slot(str, str, str, bool, result=bool)
    def restoreVMProfile(self, source, destination, name, offline):
        if self.running or not offline:
            return False
        def restore():
            store = VMProfiles()
            result = restore_vm(source, destination, name, offline=True, store=store)
            return result, store.list()
        return self._submit("vm-restore", restore)

    @Slot(str, str, bool, result=bool)
    def copyVMDisk(self, source, destination, offline):
        if self.running or not offline:
            return False
        return self._submit("vm-copy", copy_disk, source, destination)

    @Slot(str, str, int, int, str, bool, result=bool)
    @Slot(str, str, int, int, str, bool, str, str, str, result=bool)
    @Slot(str, str, int, int, str, bool, str, str, str, str, result=bool)
    def prepareVM(self, disk, iso, memory, cpus, accelerator, writable,
                  firmware="bios", code="", variables="", tpm=""):
        if self._closed or self.busy or self.running or self._plan is not None or self._vm_plan is not None:
            return False
        request = VMRequest(disk, iso, memory, cpus, accelerator, writable, firmware, code, variables, tpm)
        return self._submit("vm-plan", make_vm_plan, request, wanted="_vm_wanted")

    @Slot()
    def cancelVM(self):
        self._vm_wanted = False
        self._vm_plan = None
        self.changed.emit()

    @Slot(result=bool)
    def confirmVM(self):
        if self._closed or self.busy or self.running or self._vm_plan is None:
            return False
        plan, self._vm_plan = self._vm_plan, None
        self._vm_wanted = False
        try:
            self._process = start_vm(plan)
            self._managed_vm = self._process
            self._vm_control = {"status": "unknown"}
        except (OSError, ValueError, RuntimeError) as exc:
            self._status = str(exc) if isinstance(exc, CompatError) else "가상 머신 요청을 시작하지 못했습니다."
            self.changed.emit()
            return False
        self._status = "가상 머신 시작 요청을 전달했습니다. 게스트 부팅은 미검증입니다."
        self._process_timer.start()
        self.changed.emit()
        return True

    @Property("QVariantMap", notify=changed)
    def prefixInfo(self):
        return self._prefixes

    @Property("QVariantMap", notify=changed)
    def appDiagnostic(self):
        return self._app_diagnostic

    @Slot(str, result=bool)
    def diagnoseApp(self, app_id):
        if self._closed or self.busy or self._plan is not None or self._vm_plan is not None or not self._known(app_id):
            return False
        self._app_diagnostic = {}
        return self._submit("app-diagnostic", self._store.diagnose, app_id)

    def _diagnostic_selected(self, app_id):
        return (not self._closed and not self.busy and not self.running
                and self._app_diagnostic.get("id") == app_id and self._known(app_id))

    @Slot(str, str, "QVariantList", result=bool)
    def previewComponentPlan(self, app_id, backup, verbs):
        if not self._diagnostic_selected(app_id):
            return False
        info = self._app_diagnostic.get("components", {})
        if info.get("status") != "reviewable":
            return False
        if self._plan is not None or self._vm_plan is not None:
            return False
        self._component_wanted = False
        self._app_diagnostic = {key: value for key, value in self._app_diagnostic.items()
                                if key != "component_plan"}
        def prepare():
            fresh = self._store.diagnose(app_id).get("components", {})
            if fresh.get("status") != "reviewable" or fresh.get("prefix_path") != info.get("prefix_path"):
                raise CompatError("등록 환경이 변경되었습니다.")
            plan = ComponentManager().plan(fresh["prefix"], backup, verbs)
            if plan["prefix_path"] != fresh["prefix_path"]:
                raise CompatError("등록 환경이 변경되었습니다.")
            return {key: plan[key] for key in ("prefix", "backup", "verbs", "argv", "apply_command", "warning")}
        return self._submit("component-plan", prepare, wanted="_component_wanted")

    @Slot(str, str, "QVariantList", result=bool)
    def copyComponentApproval(self, app_id, backup, verbs):
        if not self._diagnostic_selected(app_id):
            return False
        plan = self._app_diagnostic.get("component_plan", {})
        if (not plan.get("apply_command") or plan["backup"] != backup
                or not isinstance(verbs, list) or any(not isinstance(v, str) for v in verbs)
                or sorted(set(verbs)) != sorted(plan["verbs"])):
            return False
        QGuiApplication.clipboard().setText(plan["apply_command"])
        self._status = "검토된 설치 명령을 복사했습니다. 모든 Wine 앱을 종료한 후 일반 사용자 터미널에서 실행하세요."
        self.changed.emit()
        return True

    @Slot()
    def clearComponentPlan(self):
        self._component_wanted = False
        if "component_plan" in self._app_diagnostic:
            self._app_diagnostic = {key: value for key, value in self._app_diagnostic.items()
                                    if key != "component_plan"}
            self.changed.emit()

    @Slot(str, str, str, result=bool)
    def rateAppRun(self, app_id, run_id, verdict):
        if not self._diagnostic_selected(app_id):
            return False
        if not any(row["id"] == run_id for row in self._app_diagnostic.get("experience", {}).get("runs", [])):
            return False
        def update():
            History(self._store).rate(app_id, run_id, verdict)
            return self._store.experience(app_id)
        return self._submit("experience-rate", update)

    @Slot(str, result=bool)
    def clearAppHistory(self, app_id):
        if not self._diagnostic_selected(app_id):
            return False
        def update():
            History(self._store).clear(app_id)
            return self._store.experience(app_id)
        return self._submit("experience-clear", update)

    @Slot(str, str, str, str, str, int, result=bool)
    def saveWineRecipe(self, app_id, revision, graphics, debug, hud, fps):
        if not self._diagnostic_selected(app_id):
            return False
        if self._app_diagnostic.get("wine_recipe", {}).get("revision") != revision:
            return False
        def update():
            result = self._store.configure(app_id, revision, {"graphics": graphics, "debug": debug,
                                                            "hud": hud, "dxvk_fps": fps})
            return result, self._store.experience(app_id)
        return self._submit("recipe-save", update)

    @Slot(result=bool)
    def diagnoseRuntimes(self):
        if self._closed or self.busy or self._plan is not None:
            return False
        self._setup = {}
        return self._submit("setup", setup_report)

    @Slot(str, result=bool)
    def copyInstallHint(self, engine):
        if self._closed or self.busy:
            return False
        row = next((item for item in self._setup.get("engines", []) if item["engine"] == engine), None)
        if row is None or not row["install_command"]:
            return False
        QGuiApplication.clipboard().setText(row["install_command"])
        self._status = "설치 후보 명령을 복사했습니다. 직접 검토 후 터미널에서 실행하세요."
        self.changed.emit()
        return True

    @Slot(str, result=bool)
    def queryRuntimeVersion(self, engine):
        row = next((item for item in self._setup.get("engines", []) if item["engine"] == engine), None)
        if not row or not row.get("version_supported") or row["status"] != "command-found":
            return False
        return self._submit("runtime-version", runtime_version, engine)

    @Slot(str, result=bool)
    def queryPackageVersion(self, engine):
        row = next((item for item in self._setup.get("engines", []) if item["engine"] == engine), None)
        if not row or not row.get("package"):
            return False
        return self._submit("package-version", package_version, self._setup, engine)

    @Slot("QVariantList", result=bool)
    def previewInstallPlan(self, engines):
        if self._closed or self.busy or not self._setup.get("engines"):
            return False
        try:
            plan = install_plan(engines, self._setup)
            reviewed = build_install_plan(self._setup, engines)
            # The tool fingerprints and digest are retained in Python. Expose
            # only displayable values to QML (no lossy JS nanosecond numbers).
            plan["reviewed"] = {key: reviewed[key] for key in
                                ("can_apply", "apply_command", "blocked", "skipped", "packages")}
            plan["reviewed"]["command"] = shlex.join(reviewed["argv"]) if reviewed["argv"] else ""
        except CompatError:
            return False
        self._setup = dict(self._setup, install_plan=plan)
        self._status = "설치 후보 계획을 확인하세요. 자동으로 설치하지 않습니다."
        self.changed.emit()
        return True

    @Slot()
    def clearInstallPlan(self):
        if "install_plan" in self._setup:
            self._setup = {key: value for key, value in self._setup.items() if key != "install_plan"}
            self.changed.emit()

    @Slot(result=bool)
    def copyBatchInstallHint(self):
        if self._closed or self.busy:
            return False
        plan = self._setup.get("install_plan", {})
        if not plan.get("command"):
            return False
        QGuiApplication.clipboard().setText(plan["command"])
        self._status = "묶음 설치 후보 명령을 복사했습니다. 직접 검토 후 터미널에서 실행하세요."
        self.changed.emit()
        return True

    @Slot(result=bool)
    def copyReviewedInstall(self):
        if self._closed or self.busy:
            return False
        reviewed = self._setup.get("install_plan", {}).get("reviewed", {})
        if not reviewed.get("can_apply") or not reviewed.get("apply_command"):
            return False
        QGuiApplication.clipboard().setText(reviewed["apply_command"])
        self._status = "승인용 명령을 복사했습니다. 신뢰하는 체크아웃 또는 설치 번들의 대화형 터미널에서 검토 후 실행하세요."
        self.changed.emit()
        return True

    @Slot(result=bool)
    def refreshPrefixes(self):
        return self._submit("prefixes", lambda: PrefixManager().list())

    @Slot(str, result=bool)
    def createPrefix(self, name):
        def create():
            manager = PrefixManager()
            result = manager.create(name)
            return manager.list(), result
        return self._submit("prefix-create", create)

    @Slot(str, result=bool)
    def copyPrefixPath(self, name):
        if not any(row["name"] == name for row in self._prefixes.get("prefixes", [])):
            return False
        return self._submit("prefix-path", lambda: PrefixManager().detail(name))

    @Slot(str, str, result=bool)
    def copyPrefixHint(self, name, action):
        if self._closed or self.busy or action not in ("plan", "initialize"):
            return False
        if not any(row["name"] == name and row["state"] == "empty"
                   for row in self._prefixes.get("prefixes", [])):
            return False
        try:
            command = shlex.join(prefix_commands(name)[action])
        except CompatError:
            return False
        QGuiApplication.clipboard().setText(command)
        self._status = "초기화 명령을 복사했습니다. 리포지토리 또는 설치 번들에서 직접 검토하세요."
        self.changed.emit()
        return True

    @Property("QVariantList", constant=True)
    def engines(self):
        return engine_options()

    @Property(int, notify=changed)
    def invalidCount(self):
        return self._invalid

    @Property(str, notify=changed)
    def status(self):
        return self._status

    @Property(bool, notify=changed)
    def busy(self):
        return self._future is not None

    @Property(bool, notify=changed)
    def running(self):
        return self._process is not None

    @Property("QVariantMap", notify=changed)
    def plan(self):
        return self._plan.public() if self._plan is not None else {}

    def _known(self, app_id):
        return any(row["id"] == app_id for row in self._apps)

    def _submit(self, action, func, *args, plan_id=None, wanted=None):
        if self._closed or self.busy or self._plan is not None or self._vm_plan is not None:
            return False
        try:
            future = self._pool.submit(func, *args)
        except (RuntimeError, OSError):
            # submit can enqueue before starting its first worker. A rejected
            # registration, disk creation or repair must never run on retry.
            self._pool.shutdown(wait=False, cancel_futures=True)
            self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="mallow-compat")
            if wanted is not None:
                setattr(self, wanted, False)
            self._status = "작업을 시작하지 못했습니다. 다시 시도하세요."
            self.changed.emit()
            return False
        self._status = ""
        self._action = action
        self._future = future
        if plan_id is not None:
            self._plan_id = plan_id
        if wanted is not None:
            setattr(self, wanted, True)
        # Register delivery and the plan identity before any synchronous
        # observer can close the center or process a completed future.
        self._completion.watch(future)
        self.changed.emit()
        return True

    @Property("QVariantMap", notify=changed)
    def auditInfo(self):
        return self._audit

    @Property("QVariantMap", notify=changed)
    def repairInfo(self):
        return self._repair_info

    @Property("QVariantMap", notify=changed)
    def repairPlan(self):
        return self._repair_plan

    @Slot(result=bool)
    def auditRegistrations(self):
        if self._closed or self.busy or self._plan is not None or self._vm_plan is not None:
            return False
        self._audit = {}
        return self._submit("catalog-audit", self._store.audit)

    @Slot(str, result=bool)
    def openRepair(self, app_id):
        if (self._closed or self.busy or self.running or self._plan is not None
                or self._vm_plan is not None or not self._known(app_id)):
            return False
        self._repair_id = app_id
        self._repair_info = {}
        self._repair_plan = {}
        return self._submit("repair-info", self._store.repair_info, app_id)

    @Slot(str, str, str, str, str, result=bool)
    @Slot(str, str, str, str, str, str, result=bool)
    def previewRepair(self, app_id, engine, target, prefix, sysroot, profile_json=None):
        if (self._closed or self.busy or self.running or self._repair_id != app_id
                or self._repair_info.get("id") != app_id or not self._known(app_id)):
            return False
        self._repair_plan = {}
        def review():
            return self._store.preview_repair(app_id, engine, target, prefix or None, sysroot=sysroot or None,
                                              profile=parse_profile_json(profile_json))
        return self._submit("repair-plan", review)

    @Slot()
    def discardRepairPlan(self):
        if not self.busy and self._repair_plan:
            self._repair_plan = {}
            self.changed.emit()

    @Slot(str, result=bool)
    def applyRepair(self, app_id):
        if (self._closed or self.busy or self.running or self._plan is not None
                or self._vm_plan is not None or self._repair_id != app_id or not self._known(app_id)
                or self._repair_plan.get("id") != app_id or not self._repair_plan.get("changed")):
            return False
        review, self._repair_plan = self._repair_plan, {}
        self._repair_info = {}
        def save():
            new = review["proposed"]
            result = self._store.apply_repair(app_id, new["engine"], new["target"], new["prefix"],
                                              sysroot=new["sysroot"], digest=review["digest"],
                                              profile=new.get("profile") or LaunchProfile().public())
            try:
                listing = self._store.list()
            except (OSError, ValueError, RuntimeError):
                listing = None
            return result, listing
        return self._submit("repair-apply", save)

    @Slot()
    def cancelRepair(self):
        self._repair_id = ""
        self._repair_info = {}
        self._repair_plan = {}
        self.changed.emit()

    @Slot(result=bool)
    def refresh(self):
        return self._submit("refresh", self._store.list)

    @Slot(str, result=bool)
    def discoverApps(self, source):
        if source not in ("flatpak", "android") or self.busy or self._plan is not None:
            return False
        self._discovery = {}
        self._waydroid_readiness = {}
        return self._submit("discover", discover, source)

    @Slot(str, result=bool)
    def discoverWine(self, prefix):
        if self.busy or self._plan is not None:
            return False
        self._discovery = {}
        self._waydroid_readiness = {}
        return self._submit("discover", discover_wine, prefix)

    @Slot(str, str, result=bool)
    def manageAppLauncher(self, app_id, action):
        if action not in ("register", "remove", "status") or not self._known(app_id):
            return False
        return self._submit("launcher", catalog_launcher, self._store, app_id, action)

    def _register_wine(self, row):
        result = register_wine(self._store, row)
        return self._store.list(), result

    def _register_discovered(self, source, engine, target):
        result = register_discovered(self._store, source, engine, target)
        return self._store.list(), result

    @Slot(str, str, result=bool)
    def registerDiscovered(self, engine, target):
        row = next((r for r in self._discovery.get("apps", [])
                    if r["engine"] == engine and r["target"] == target), None)
        if row is None:
            return False
        if self._discovery["source"] == "wine":
            return self._submit("discovered", self._register_wine, row)
        return self._submit("discovered", self._register_discovered,
                            self._discovery["source"], engine, target)

    def _register(self, name, engine, target, prefix, sysroot="", profile_json=None):
        add_app(self._store, name, engine, target, prefix, sysroot, parse_profile_json(profile_json))
        return self._store.list()

    @Slot(str, str, str, str, result=bool)
    @Slot(str, str, str, str, str, result=bool)
    @Slot(str, str, str, str, str, str, result=bool)
    def registerApp(self, name, engine, target, prefix, sysroot="", profile_json=None):
        return self._submit("register", self._register, name, engine, target, prefix, sysroot, profile_json)

    def _unregister(self, app_id):
        self._store.remove(app_id)
        return self._store.list()

    @Slot(str, result=bool)
    def unregisterApp(self, app_id):
        if not self._known(app_id):
            return False
        return self._submit("remove", self._unregister, app_id)

    @Slot(str, result=bool)
    def prepareLaunch(self, app_id):
        if self.running or not self._known(app_id):
            return False
        return self._submit("plan", prepare_app, self._store, app_id, plan_id=app_id)

    def _finish(self):
        if self._future is None or not self._future.done():
            return
        future, self._future = self._future, None
        if self._closed:
            return
        try:
            result = future.result()
        except (OSError, ValueError, RuntimeError) as exc:
            self._status = str(exc) if isinstance(exc, CompatError) else "앱 정보를 다시 확인해 주세요."
            self._plan_id = ""
            if self._action in ("scoped-discover", "scoped-register"):
                self._scoped_discovery = {}
                self._scoped_wanted = False
            if self._action in ("repair-info", "repair-plan", "repair-apply"):
                self._repair_plan = {}
                if self._action == "repair-apply":
                    self._audit = {}
                    self._app_diagnostic = {}
            if self._action == "recipe-save":
                # CAS failure must not silently overwrite a newer edit.
                self._app_diagnostic = {key: value for key, value in self._app_diagnostic.items()
                                        if key != "wine_recipe"}
                self._status = "Wine 설정을 저장하지 못했습니다. 진단을 닫고 다시 조회해 주세요."
            if self._action == "vm-control" and self._managed_vm is not None:
                self._vm_control = {"status": "unavailable"}
        else:
            if self._action == "vm-control":
                if self._managed_vm is not None:
                    self._vm_control = result
                    self._status = ("게스트 상태가 바뀌어 제어 명령을 보내지 않았습니다. 다시 확인해 주세요."
                                    if result.get("action_applied") is False else
                                    "QMP 요청 응답을 확인했습니다. 게스트 OS 준비 또는 정상 종료 완료를 보장하지 않습니다.")
            elif self._action == "plan":
                self._plan = result
                self._status = "실행 계획을 확인해 주세요."
            elif self._action == "vm-status":
                self._vm_info, self._vm_profiles = result
                self._status = "QEMU 명령, KVM API 및 저장한 가상 머신을 확인했습니다."
            elif self._action in ("vm-profile-save", "vm-profile-remove"):
                self._vm_profiles = result
                self._status = ("가상 머신 설정을 저장했습니다." if self._action == "vm-profile-save"
                                else "설정 등록만 해제했습니다. 가상 디스크 및 ISO는 보존됩니다.")
            elif self._action == "vm-tpm":
                self._status = "VM 전용 TPM 상태 폴더를 생성했습니다: " + result["path"]
            elif self._action == "vm-vars":
                self._status = "VM 전용 NVRAM을 생성했습니다: " + result["path"]
            elif self._action == "vm-disk":
                self._status = "새 디스크를 생성했습니다: " + result["path"]
            elif self._action == "vm-copy":
                self._status = "새 디스크 복제본을 생성했습니다 (NVRAM/TPM 제외): " + result["path"]
            elif self._action == "vm-backup":
                self._status = "종료된 VM 구성을 백업했습니다: " + result["path"]
            elif self._action == "vm-restore":
                restored, self._vm_profiles = result
                self._status = "복구된 VM을 새로 등록했습니다 (자동 실행하지 않음): " + restored["path"]
            elif self._action == "vm-plan":
                if self._vm_wanted:
                    self._vm_plan = result
                    self._status = "가상 머신 실행 계획을 확인해 주세요."
            elif self._action == "catalog-audit":
                self._audit = result
                self._status = "등록 파일과 환경의 식별 정보를 점검했습니다. 런타임 및 호환성은 미검증입니다."
            elif self._action == "repair-info":
                if self._repair_id == result["id"]:
                    self._repair_info = result
                    self._status = "현재 등록 정보를 확인했습니다. 변경할 경로 또는 엔진을 선택하세요."
            elif self._action == "repair-plan":
                if self._repair_id == result["id"]:
                    self._repair_plan = result
                    self._status = "변경 전후 실행 경로를 검토하세요." if result["changed"] else "등록 변경 사항이 없습니다."
            elif self._action == "repair-apply":
                saved, listing = result
                self._audit = {}
                self._app_diagnostic = {}
                self._repair_info = {}
                self._repair_id = ""
                self._status = "등록 정보를 갱신했습니다. 앱 ID와 실행 이력은 유지됩니다. 프로그램은 실행하지 않았습니다."
                if listing is not None:
                    self._apps = listing["apps"]
                    self._invalid = listing["invalid_count"]
                else:
                    self._status += " 앱 목록 새로고침에 실패했습니다. 직접 새로고침해 주세요."
            elif self._action == "app-diagnostic":
                self._app_diagnostic = result
                self._status = "앱의 준비 조건을 진단했습니다. 실제 실행 여부는 미검증입니다."
            elif self._action == "component-plan":
                if self._component_wanted:
                    self._app_diagnostic = dict(self._app_diagnostic, component_plan=result)
                    self._status = "구성요소 설치 계획을 확인하세요. 백업 또는 설치는 시작하지 않았습니다."
                self._component_wanted = False
            elif self._action in ("experience-rate", "experience-clear"):
                self._app_diagnostic = dict(self._app_diagnostic, experience=result)
                self._status = ("사용자 평가를 저장했습니다." if self._action == "experience-rate"
                                else "이 앱의 로컬 실행 이력을 지웠습니다.")
            elif self._action == "recipe-save":
                recipe, experience = result
                self._app_diagnostic = dict(self._app_diagnostic, wine_recipe=recipe, experience=experience)
                self._status = "Wine 실행 설정을 저장했습니다. 앱을 실행하거나 DLL을 설치하지 않았습니다."
            elif self._action == "setup":
                self._setup = result
                self._status = "런타임 명령 존재 여부를 확인했습니다."
            elif self._action == "runtime-version":
                versions = dict(self._setup.get("versions", {}))
                versions[result["engine"]] = result
                self._setup = dict(self._setup, versions=versions)
                self._status = "엔진 버전 조회를 마쳤습니다. 앱 준비 상태는 미검증입니다."
            elif self._action == "package-version":
                versions = dict(self._setup.get("package_versions", {}))
                versions[result["engine"]] = result
                self._setup = dict(self._setup, package_versions=versions)
                self._status = "배포판 패키지 정보를 조회했습니다. 실제 실행 파일의 버전과는 다를 수 있습니다."
            elif self._action == "prefixes":
                self._prefixes = result
                self._status = "Wine 관리 환경 구조를 조회했습니다."
            elif self._action == "prefix-path":
                QGuiApplication.clipboard().setText(result["path"])
                self._status = "Wine 환경 절대 경로를 복사했습니다."
            elif self._action == "prefix-create":
                self._prefixes, created = result
                self._status = "빈 Wine 관리 환경을 만들었습니다: " + created["path"]
            elif self._action == "launcher":
                self._status = {"registered": "메뉴 런처가 등록되었습니다.",
                                "absent": "메뉴 런처가 없습니다.",
                                "conflict": "사용자 수정 또는 다른 런처와 충돌합니다. 변경하지 않았습니다."}[result]
            elif self._action == "waydroid-readiness":
                if self._waydroid_wanted:
                    self._waydroid_readiness = result
                    self._status = "Waydroid 상태를 조회했습니다. 세션 시작이나 설치는 요청하지 않았습니다."
                self._waydroid_wanted = False
            elif self._action == "scoped-discover":
                if self._scoped_wanted:
                    self._scoped_discovery = result
                    self._status = "환경 목록을 조회했습니다. 실제 앱 실행 가능 여부는 미검증입니다."
                self._scoped_wanted = False
            elif self._action == "discover":
                self._discovery = result
                self._status = "설치 앱 조회를 마쳤습니다. 실제 실행 가능 여부는 확인하지 않았습니다."
            else:
                existing = False
                if self._action in ("discovered", "scoped-register"):
                    result, registration = result
                    existing = registration.get("existing", False)
                self._audit = {}
                self._apps = result["apps"]
                self._invalid = result["invalid_count"]
                self._status = {"refresh": "", "register": "앱 등록을 완료했습니다.",
                                "discovered": "이미 등록된 앱입니다." if existing else "탐색한 앱을 등록했습니다.",
                                "scoped-register": "이미 등록된 앱입니다." if existing else "환경 실행 대상을 등록했습니다. 실제 실행은 별도 승인합니다.",
                                "remove": "등록만 해제했습니다. 원본 앱과 데이터는 유지됩니다."}[self._action]
        self.changed.emit()
        if self._action == "refresh" and self._initial_app is not None:
            app_id, self._initial_app = self._initial_app, None
            if not self.prepareLaunch(app_id):
                self._status = "런처의 등록된 앱을 찾을 수 없습니다."
                self.changed.emit()

    @Slot()
    def discardPlan(self):
        if self.busy:
            return
        self._plan = None
        self._plan_id = ""
        self.changed.emit()

    @Slot(result=bool)
    def confirmLaunch(self):
        if self._closed or self.busy or self.running or self._plan is None:
            return False
        plan, app_id = self._plan, self._plan_id
        self._plan, self._plan_id = None, ""
        try:
            self._process = start_catalog_approved(app_id, plan)
        except (OSError, ValueError, RuntimeError) as exc:
            self._status = str(exc) if isinstance(exc, CompatError) else "실행 요청을 시작하지 못했습니다."
            self.changed.emit()
            return False
        self._status = "실행 요청을 전달했습니다. 실제 앱 준비 상태는 확인하지 않았습니다."
        self._process_timer.start()
        self.changed.emit()
        return True

    def _finish_process(self):
        if self._process is None:
            self._process_timer.stop()
            return
        code = self._process.poll()
        if code is None:
            return
        self._process = None
        self._managed_vm = None
        self._vm_control = {}
        self._process_timer.stop()
        self._status = ("실행 호출이 종료되었습니다. 앱 정상 동작을 보장하지 않습니다." if code == 0
                        else f"실행 호출이 실패하거나 종료되었습니다 (코드 {code}).")
        self.changed.emit()

    @Slot()
    def closeCenter(self):
        if self._closed:
            return
        self._closed = True
        self._scoped_wanted = False
        self._scoped_discovery = {}
        self._waydroid_wanted = False
        self._waydroid_readiness = {}
        self._completion.close()
        self._process_timer.stop()
        self._plan = None
        self._plan_id = ""
        self._vm_plan = None
        self._vm_wanted = False
        self._repair_id = ""
        self._repair_info = {}
        self._repair_plan = {}
        if self._managed_vm is not None:
            self._managed_vm.detach()
            self._managed_vm = None
        if self._process is not None:
            self._process.poll()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def wait_for_scan(self):
        self.closeCenter()
        self._pool.shutdown(wait=True)
