# SPDX-License-Identifier: MIT
"""GUI-facing catalog observations and one-use explicit launch approvals."""
from dataclasses import asdict, dataclass
import hashlib
import json
import secrets
import time
import unicodedata

from .catalog import Catalog
from .core import CompatError, execute, probe
from .prefixes import PrefixManager
from .recipes import WineRecipe

APPROVAL_SECONDS = 60


def approval_clock():
    # A user cannot renew an approval during suspend. Use the same elapsed
    # boot clock in the GUI and detached child, not wall time or MONOTONIC.
    return time.clock_gettime(time.CLOCK_BOOTTIME)


def plan_digest(plan):
    """Cross-process plan equality, not authentication."""
    raw = json.dumps(asdict(plan), ensure_ascii=True, sort_keys=True,
                     separators=(",", ":")).encode("ascii")
    return hashlib.sha256(raw).hexdigest()


@dataclass(frozen=True)
class LaunchRequest:
    argv: tuple
    deadline: float


def display_name(value):
    # Catalog accepts arbitrary Unicode names. Don't render bidi/control
    # characters as invisible changes in the approval label.
    return "".join(c if not unicodedata.category(c).startswith("C") else
                   "\\u%04x" % ord(c) for c in value)


@dataclass(frozen=True)
class Approval:
    token: str
    app_id: str
    name: str
    plan: object
    deadline: float

    def public(self):
        # Plain JSON shows exact argv/env rather than a shell string; escape
        # all non-ASCII in the plan so invisible chars cannot change display.
        return {"token": self.token, "name": display_name(self.name), "engine": self.plan.engine,
                "plan": json.dumps(self.plan.public(), ensure_ascii=True, indent=2),
                "app_id": self.app_id}


@dataclass(frozen=True)
class PrefixApproval:
    token: str
    name: str
    kind: str
    plan: object
    deadline: float

    def public(self):
        if self.kind == "bind":
            path, _, folder, entries = self.plan
            data = {"operation": "bind-engine", "prefix": path, "bin_dir": folder,
                    "entrypoints": [p for p, directory, _ in entries if not directory],
                    "verification": "entrypoint-identities-only"}
        else:
            data = self.plan.public()
        return {"token": self.token, "name": display_name(self.name), "kind": self.kind,
                "plan": json.dumps(data, ensure_ascii=True, indent=2)}


class ManagerModel:
    def __init__(self, catalog=None, prefixes=None, *, discover=probe,
                 executor=execute, clock=approval_clock):
        self.catalog = Catalog() if catalog is None else catalog
        self.prefixes = PrefixManager() if prefixes is None else prefixes
        self.discover = discover
        self.executor = executor
        self.clock = clock
        self._pending = None

    def snapshot(self):
        # All operations here are read-only. Never query running engines,
        # launch a process, create a catalog/prefix, or install a package.
        apps = self.catalog.list()
        prefixes = self.prefixes.list()
        found = self.discover()
        rows = [{**row, "display_name": display_name(row["name"])} for row in apps["apps"]]
        engines = [{"name": name, **info, "implemented": True}
                   for name, info in found["engines"].items()]
        engines.extend({"name": name, **info, "implemented": False}
                       for name, info in found["future"].items())
        return {"apps": rows, "prefixes": prefixes["prefixes"], "engines": engines,
                "invalid_apps": apps["invalid_count"], "invalid_prefixes": prefixes["invalid_count"]}

    def prepare(self, app_id, expected_name, expected_engine):
        # This method returns a candidate, not an active approval. Only the
        # UI thread installs it after the async request is still current.
        matches = [row for row in self.catalog.list()["apps"] if row["id"] == app_id]
        if (len(matches) != 1 or matches[0]["name"] != expected_name
                or matches[0]["engine"] != expected_engine):
            raise CompatError("앱 등록 목록이 변경되었습니다. 새로고침해 주세요.")
        plan = self.catalog.plan(app_id)
        after = [row for row in self.catalog.list()["apps"] if row["id"] == app_id]
        if after != matches:
            raise CompatError("앱 등록 목록이 변경되었습니다. 새로고침해 주세요.")
        if plan.operation != "launch" or plan.engine != expected_engine:
            raise CompatError("등록 앱의 실행 계획이 변경되었습니다.")
        return Approval(secrets.token_hex(16), app_id, expected_name, plan,
                        self.clock() + APPROVAL_SECONDS)

    def install(self, approval):
        self._pending = approval if self.clock() < approval.deadline else None

    def cancel(self):
        self._pending = None

    def consume(self, token):
        pending, self._pending = self._pending, None
        if pending is None or token != pending.token or self.clock() >= pending.deadline:
            raise CompatError("실행 승인이 만료되었거나 변경되었습니다. 다시 확인해 주세요.")
        return pending

    def _revalidate(self, approval):
        # Compare the complete original Plan, including catalog/target/prefix
        # identities and engine binding. Core revalidates immediately before
        # invoking. Never silently rebuild and execute a changed plan.
        if not isinstance(approval, Approval) or self.clock() >= approval.deadline:
            raise CompatError("실행 승인이 만료되었습니다.")
        current = self.catalog.plan(approval.app_id)
        if current != approval.plan:
            raise CompatError("실행 계획이 바뀌었습니다. 다시 미리보기해 주세요.")
        if self.clock() >= approval.deadline:
            raise CompatError("실행 승인이 만료되었습니다.")
        return current

    def run(self, approval):
        # Retain the original direct invocation contract for Python callers.
        return self.executor(self._revalidate(approval))

    def detached_request(self, approval):
        current = self._revalidate(approval)
        Catalog.filename(approval.app_id)
        argv = ("-B", "-m", "apps.compat.gui_launch", approval.app_id,
                plan_digest(current), format(approval.deadline, ".9f"))
        return LaunchRequest(argv, approval.deadline)

    def prepare_prefix(self, name, kind, bin_dir=""):
        if kind == "bind":
            plan = self.prefixes.plan_bind(name, bin_dir)
        elif kind == "init":
            plan = self.prefixes.plan_init(name)
        else:
            raise CompatError("지원하지 않는 Wine 환경 작업입니다.")
        return PrefixApproval(secrets.token_hex(16), name, kind, plan,
                              self.clock() + APPROVAL_SECONDS)

    def run_prefix(self, approval):
        if not isinstance(approval, PrefixApproval) or self.clock() >= approval.deadline:
            raise CompatError("Wine 환경 작업 승인이 만료되었거나 변경되었습니다.")
        # The backend compares the exact snapshot again INSIDE the exclusive
        # prefix lock. No replay of a changed environment or engine.
        if approval.kind == "bind":
            return self.prefixes.bind(approval.name, approval.plan[2], expected_plan=approval.plan)
        if approval.kind == "init":
            return self.prefixes.initialize(approval.name, expected_plan=approval.plan)
        raise CompatError("지원하지 않는 Wine 환경 작업입니다.")

    def load_recipe(self, app_id, expected_name):
        Catalog.filename(app_id)
        def matching():
            return [row for row in self.catalog.list()["apps"] if row["id"] == app_id]
        before = matching()
        if (len(before) != 1 or before[0]["engine"] != "wine"
                or before[0]["name"] != expected_name):
            raise CompatError("Wine 앱 목록이 변경되었습니다. 새로고침해 주세요.")
        result = self.catalog.recipe(app_id)
        if matching() != before or result["id"] != app_id:
            raise CompatError("Wine 앱 목록이 변경되었습니다. 새로고침해 주세요.")
        return {"id": app_id, "name": display_name(expected_name),
                "revision": result["revision"],
                "recipe": WineRecipe.parse(result["recipe"]).public()}

    def save_recipe(self, app_id, revision, graphics, debug, hud, fps):
        recipe = WineRecipe.parse({"graphics": graphics, "debug": debug,
                                   "hud": hud, "dxvk_fps": fps}).public()
        # Catalog owns compare-and-swap, locking and atomic publication.
        # Do not rebuild a revision after a conflict or execute the app.
        return self.catalog.configure(app_id, revision, recipe)

    def create_prefix(self, name):
        return self.prefixes.create(name)

    def register(self, name, engine, target, prefix):
        # Explicit GUI registration is not an invocation. Catalog enforces
        # supported formats, identity, permissions and no installer records.
        return self.catalog.add(name, engine, target, prefix or None)
