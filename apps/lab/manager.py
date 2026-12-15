# SPDX-License-Identifier: MIT
"""App-lab operations; previews and saved profiles never launch an app."""
from contextlib import suppress
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import time

from . import catalog
from .file_io import read_regular
from .icon_renderer import IconError, load_icon, render_icon, validate_rendered_svg
from .storage import LabError, Store, atomic_write, checked_path, digest, json_bytes, private_dir, strict_json
from .theme_adapter import EntryError, _expand_exec, build_launch_plan, profile_support, recommend_engine, validate_profile

STYLES = (("badge", "원래 로고"), ("engraved", "단색 각인"), ("monogram", "이니셜"))
PROFILE_FIELDS = {"engine", "flavour", "appearance", "accent", "radius"}
# Well-known bus names have at least two non-empty, non-numeric-leading elements.
BUS_NAME = re.compile(r"[A-Za-z_-][A-Za-z0-9_-]*(?:[.][A-Za-z_-][A-Za-z0-9_-]*)+")
REQUEST_FIELDS = {
    "list": {"op"}, "overrides": {"op", "includeDesktopSources"}, "detail": {"op", "appId"},
    "preview-icons": {"op", "appId", "profile", "dark"},
    "apply-icon": {"op", "appId", "token"}, "reset-icon": {"op", "appId"},
    "save-profile": {"op", "appId", "profile", "dark"}, "reset-profile": {"op", "appId"},
    "launch": {"op", "appId", "profile", "dark"},
    "launch-desktop": {"op", "appId", "terminal", "execFingerprint", "dbus", "desktopFile"},
}
CUSTOM_UI = {"blender", "firefox", "chromium", "google-chrome", "code", "codium", "discord",
             "slack", "obsidian", "spotify", "org.gnome.nautilus", "org.gnome.calculator",
             "org.gnome.texteditor", "org.kde.discover", "systemsettings"}


def normalize_profile(value):
    if not isinstance(value, dict) or set(value) - PROFILE_FIELDS:
        raise LabError("invalid-profile", "앱 외형 설정의 항목을 확인해 주세요.")
    engine = value.get("engine", "qt")
    # 'original' uses the same appearance controls for icon generation, while
    # resetting the launch profile. The adapter only receives real engines.
    result = validate_profile({**value, "engine": "qt" if engine == "original" else engine})
    if engine == "original":
        result["engine"] = "original"
    return result


def resolved_dark(profile, dark):
    return profile["appearance"] == "dark" or profile["appearance"] == "follow" and dark


def palette_for(profile, dark):
    resolved = resolved_dark(profile, dark)
    path = catalog.ROOT / "source" / ("dark-palettes.json" if resolved else "palettes.json")
    source = json.loads(path.read_text(encoding="utf-8"))[profile["flavour"]]
    return {**source, "paper": source["view"], "card": source["card"], "tint": source["tint"],
            "berry": profile["accent"] or source["accent"], "ink": source["ink"],
            "secondary": source["muted"]}


class Manager:
    def __init__(self, environment=None, *, entries=None, icons=None, spawn=None):
        self.env = dict(os.environ if environment is None else environment)
        self.store = Store(self.env)
        self._entries = entries
        self._icons = icons
        self.spawn = spawn or subprocess.Popen

    @property
    def entries(self):
        if self._entries is None:
            self._entries = catalog.applications(self.env)
        return self._entries

    @property
    def icons(self):
        if self._icons is None:
            self._icons = catalog.original_icons(self.env)
        return self._icons

    def entry(self, app_id):
        if not isinstance(app_id, str) or not catalog.APP_ID.fullmatch(app_id):
            raise LabError("invalid-app", "앱을 목록에서 다시 선택해 주세요.")
        entry = self.entries.get(app_id)
        if not entry:
            raise LabError("missing-app", "앱이 제거되었거나 목록이 바뀌었습니다. 새로 고침해 주세요.")
        return entry

    def support(self, entry):
        identity = entry["id"].lower()
        short = identity.rsplit(".", 1)[-1]
        if identity in CUSTOM_UI or short in CUSTOM_UI:
            return ["original"], "original", "자체 화면 또는 다른 UI 도구를 사용하는 앱입니다. 아이콘을 꾸밀 수 있으며 내부 테마는 앱에서 설정해 주세요."
        engines, reasons = ["original"], []
        for engine in ("qt", "gtk3"):
            status = profile_support(entry, engine)
            if status["supported"]:
                engines.append(engine)
            elif status.get("reason"):
                reasons.append(status["reason"])
        recommended = recommend_engine(entry) or "original"
        if recommended not in engines:
            recommended = "original"
        if len(engines) == 1:
            reason = reasons[0] if reasons else "이 앱은 기본 실행만 지원합니다. 아이콘은 별도로 꾸밀 수 있습니다."
        elif recommended == "original":
            reason = "UI 도구를 자동 판별하지 못했습니다. Qt Widgets 또는 GTK 3 앱임을 확인한 뒤 엔진을 선택해 주세요. 자체 화면에는 적용되지 않을 수 있습니다."
        else:
            reason = "Qt Widgets·GTK 3의 표준 컨트롤을 실험적으로 꾸밉니다. 이미 실행 중인 앱과 자체 화면은 바뀌지 않을 수 있습니다."
        return engines, recommended, reason

    def public_app(self, entry, state):
        path = catalog.icon_file(entry, self.icons)
        engines, recommended, reason = self.support(entry)
        saved = state["profiles"].get(entry["id"])
        try:
            saved = normalize_profile(saved) if saved is not None else None
        except ValueError:
            saved = None
        # Without an original file the shell may still find a theme icon by
        # name, as the app library does. Paths are never handed to that lookup.
        name = entry.get("icon", "")
        icon_name = name if not path and name and "/" not in name and not name.startswith("file:") else ""
        return {"id": entry["id"], "name": entry["name"], "genericName": entry.get("genericName", ""),
                "icon": path.as_uri() if path else "", "iconName": icon_name,
                "iconOverride": self.store.icon_url(state["icons"].get(entry["id"])),
                "profile": saved, "allowedEngines": engines, "recommendedEngine": recommended, "reason": reason}

    def detail(self, entry, state=None, message=""):
        app = self.public_app(entry, state if state is not None else self.store.read())
        return {"ok": True, "app": app, "profile": app["profile"], "iconOverride": app["iconOverride"], "message": message}

    def dispatch(self, request):
        if not isinstance(request, dict) or not isinstance(request.get("op"), str) or request["op"] not in REQUEST_FIELDS:
            raise LabError("invalid-request", "지원하지 않는 실험실 작업입니다.")
        op = request["op"]
        if set(request) - REQUEST_FIELDS[op] or "dark" in request and type(request["dark"]) is not bool:
            raise LabError("invalid-request", "실험실 요청의 형식을 확인해 주세요.")
        if op == "overrides":
            include_sources = request.get("includeDesktopSources", False)
            if type(include_sources) is not bool:
                raise LabError("invalid-request", "실험실 요청의 형식을 확인해 주세요.")
            state = self.store.read()
            icons, profiles = {}, {}
            for app_id, record in state["icons"].items():
                url = self.store.icon_url(record)
                if catalog.APP_ID.fullmatch(app_id) and url:
                    icons[app_id] = url
            for app_id, profile in state["profiles"].items():
                try:
                    if catalog.APP_ID.fullmatch(app_id) and normalize_profile(profile)["engine"] != "original":
                        profiles[app_id] = app_id
                except ValueError:
                    pass
            result = {"ok": True, "icons": icons, "profiles": profiles}
            if include_sources:
                result["desktopSources"] = catalog.desktop_sources(self.env)
            return result
        if op == "list":
            state = self.store.read()
            apps = [self.public_app(entry, state) for entry in self.entries.values()]
            return {"ok": True, "apps": sorted(apps, key=lambda app: (app["name"].casefold(), app["id"]))}
        entry = self.entry(request.get("appId"))
        if op == "launch-desktop":
            return self.launch_desktop(entry, request)
        if op == "detail":
            return self.detail(entry)
        if op == "preview-icons":
            return self.preview_icons(entry, normalize_profile(request.get("profile", {})), request.get("dark", False))
        if op == "apply-icon":
            return self.apply_icon(entry, request.get("token"))
        if op in ("reset-icon", "reset-profile"):
            with self.store.locked():
                state = self.store.read()
                state["icons" if op == "reset-icon" else "profiles"].pop(entry["id"], None)
                self.store.write(state)
                if op == "reset-icon":
                    self.store.collect_icons(state)
            return self.detail(entry, state, "원래 아이콘으로 돌아갔습니다." if op == "reset-icon" else "기본 실행 설정으로 돌아갔습니다.")
        if op == "save-profile":
            profile = normalize_profile(request.get("profile", {}))
            if profile["engine"] not in self.support(entry)[0]:
                raise LabError("unsupported-profile", self.support(entry)[2])
            with self.store.locked():
                state = self.store.read()
                if profile["engine"] == "original":
                    state["profiles"].pop(entry["id"], None)
                else:
                    state["profiles"][entry["id"]] = profile
                self.store.write(state)
            return self.detail(entry, state, "설정을 저장했습니다. 다음에 마시멜로에서 앱을 열 때 사용합니다.")
        if op == "launch":
            saved = self.store.read()["profiles"].get(entry["id"])
            profile = normalize_profile(request.get("profile", saved or {"engine": "original"}))
            # Resolve fallible catalog/state reads before starting the process.
            # A response failure after spawning can otherwise invite a retry
            # even though the user's application has already been launched.
            result = self.detail(entry)
            self.launch(entry, profile, request.get("dark", False))
            result["message"] = "앱 실행을 요청했습니다. 이미 실행 중인 앱은 완전히 종료한 뒤 다시 열어 주세요."
            return result
        raise LabError("invalid-request", "지원하지 않는 실험실 작업입니다.")

    def preview_icons(self, entry, profile, dark):
        palette = palette_for(profile, dark)
        source, source_error = None, "이 앱의 원래 아이콘을 찾지 못했습니다. 이니셜을 사용할 수 있습니다."
        path = catalog.icon_file(entry, self.icons)
        if path:
            try:
                source = load_icon(path, allowed_roots=(path.parent,))
            except IconError as exc:
                source_error = "원래 아이콘을 안전하게 변환할 수 없습니다. 이니셜을 사용할 수 있습니다. (" + exc.code + ")"
        previews = []
        folder = private_dir(self.store.cache / "previews")
        for style, label in STYLES:
            if style != "monogram" and source is None:
                previews.append({"style": style, "label": label, "available": False, "reason": source_error})
                continue
            try:
                svg = render_icon(source, name=entry["name"], palette=palette, style=style, size=256,
                                  radius=min(24, profile["radius"]))
            except IconError as exc:
                previews.append({"style": style, "label": label, "available": False, "reason": str(exc)})
                continue
            token = digest(entry["id"].encode("utf-8") + b"\0" + style.encode("ascii") + b"\0" + svg)
            # Disposable previews are regenerated after interruption. Keep
            # atomic publication, but reserve fsync for applied icons/state.
            atomic_write(folder / (token + ".svg"), svg, durable=False)
            atomic_write(folder / (token + ".json"), json_bytes({"appId": entry["id"], "style": style, "sha256": digest(svg)}),
                         durable=False)
            previews.append({"style": style, "label": label, "available": True,
                             "url": (folder / (token + ".svg")).as_uri(), "token": token, "reason": ""})
        self.prune_previews(folder)
        return {**self.detail(entry), "previews": previews,
                "message": "로컬에서 아이콘을 만들었습니다. 마음에 드는 스타일을 선택해 적용해 주세요."}

    @staticmethod
    def prune_previews(folder):
        # Applied icons have independent durable copies. Keep recent previews
        # bounded without removing another window's freshly generated choice.
        try:
            manifests = sorted(folder.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
            for path in manifests[128:]:
                if re.fullmatch(r"[0-9a-f]{64}\.json", path.name):
                    path.with_suffix(".svg").unlink(missing_ok=True)
                    path.unlink(missing_ok=True)
        except OSError:
            pass

    @staticmethod
    def prune_themes(folder, current, keep=64, min_age=24 * 3600):
        # One theme folder per profile, palette and template combination: without
        # pruning the cache grows with every tweak. Keep the most recent ones and
        # anything used in the last day, which a running app may still read.
        try:
            folder = folder.resolve()
            used = next(parent for parent in current.parents if parent.parent == folder)
            os.utime(used)
            themes = [path for path in folder.iterdir()
                      if re.fullmatch(r"theme-[0-9a-f]{24}", path.name) and not path.is_symlink() and path.is_dir()]
            themes.sort(key=lambda path: path.stat().st_mtime, reverse=True)
            cutoff = time.time() - min_age
            for path in themes[keep:]:
                if path != used and path.stat().st_mtime < cutoff:
                    shutil.rmtree(path, ignore_errors=True)
        except (OSError, StopIteration):
            pass

    def apply_icon(self, entry, token):
        target = self.store.icon_path(token)
        folder = checked_path(self.store.cache / "previews")
        manifest, source = folder / (token + ".json"), folder / (token + ".svg")
        try:
            record = strict_json(read_regular(manifest, 4096).decode("utf-8"))
            svg = read_regular(source, 4 * 1024 * 1024)
            if not isinstance(record, dict) or record.get("appId") != entry["id"] or record.get("sha256") != digest(svg) \
                    or record.get("style") not in dict(STYLES) \
                    or token != digest(entry["id"].encode("utf-8") + b"\0" + record["style"].encode("ascii") + b"\0" + svg):
                raise ValueError()
            # A checksum proves consistency, not that cached bytes still obey
            # the renderer's static SVG contract. Revalidate before persisting.
            validate_rendered_svg(svg)
        except (OSError, UnicodeError, ValueError, TypeError, RecursionError) as exc:
            raise LabError("invalid-preview", "아이콘 미리보기가 만료되었거나 바뀌었습니다. 다시 만들어 주세요.") from exc
        with self.store.locked():
            state = self.store.read()
            atomic_write(target, svg)
            state["icons"][entry["id"]] = {"token": token, "sha256": digest(svg), "style": record["style"]}
            self.store.write(state)
            self.store.collect_icons(state)
        return self.detail(entry, state, "마시멜로 앱 서랍·독·창 목록에 아이콘을 적용했습니다.")

    def launch_desktop(self, entry, request):
        """Use the installed XDG entry, never an executable or arguments from QML."""
        raw = entry["rawExec"]
        terminal = entry.get("Terminal", "").lower() in ("true", "1")
        dbus = entry.get("DBusActivatable", "").lower() == "true"
        # A literal %%k is not a request for the desktop entry location.
        location = not terminal and not dbus and "%k" in raw.replace("%%", "")
        # Qt.md5 is only a stale-selection check, not a trust decision. The
        # catalog has already selected and validated the highest-priority ID.
        if (request.get("terminal") is not terminal or request.get("dbus", False) is not dbus
                or not (dbus or raw and (terminal or location or re.search(r"%[ic%]", raw)))
                or request.get("execFingerprint") != hashlib.md5(raw.encode(), usedforsecurity=False).hexdigest()):
            raise LabError("changed-app", "앱 실행 항목이 바뀌었습니다. 목록을 새로 고쳐 주세요.")
        if dbus:
            # gio launch reads a keyfile without a desktop filename. Activate
            # the installed basename directly, not a flattened XDG ID, a symlink
            # target, or a bus name supplied by the caller.
            source = entry["desktopSource"]
            if entry.get("desktopAmbiguous") or request.get("desktopFile") != source:
                raise LabError("changed-app", "앱 실행 항목이 바뀌었습니다. 목록을 새로 고쳐 주세요.")
            target = Path(source).name.removesuffix(".desktop")
            if len(target) > 255 or not BUS_NAME.fullmatch(target):
                raise LabError("changed-app", "앱의 D-Bus 실행 이름이 올바르지 않습니다. 설치 상태를 확인해 주세요.")
            tool = "gapplication"
        else:
            if "desktopFile" in request:
                raise LabError("invalid-request", "실험실 요청의 형식을 확인해 주세요.")
            if location:
                # gio launch parses a keyfile without its filename, so %k is
                # lost. Use the existing no-files adapter, with the selected
                # XDG source rather than the target of a possible symlink.
                source = entry.get("desktopSource", "")
                if entry.get("desktopAmbiguous") or not Path(source).is_absolute():
                    raise LabError("changed-app", "앱 실행 항목을 확인하지 못했습니다. 목록을 새로 고쳐 주세요.")
                cwd = entry.get("Path") or None
                if cwd and not Path(cwd).is_absolute():
                    raise LabError("unsupported-entry", "앱 실행 폴더의 전체 경로를 확인해 주세요.")
                try:
                    argv = _expand_exec({**entry, "desktopFile": source})
                except EntryError as exc:
                    raise LabError("unsupported-entry", str(exc)) from exc
                self._start_application(argv, self.env, cwd)
                return {"ok": True}
            target = entry["desktopFile"]
            tool = "gio"
        launcher = shutil.which(tool, path=self.env.get("PATH", os.defpath))
        if not launcher:
            message = ("이 앱을 열려면 D-Bus 실행 도구(gapplication)가 필요합니다." if dbus
                       else "이 앱을 열려면 기본 실행 도구(gio)가 필요합니다.")
            raise LabError("missing-launcher", message)
        try:
            child = self.spawn([launcher, "launch", target], env=self.env, stdin=subprocess.DEVNULL,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise LabError("launch-failed", "앱 실행 도구를 시작하지 못했습니다.") from exc
        # Wait only for the launcher, not the app. A lost acknowledgement
        # cannot safely trigger a second, direct launch.
        try:
            code = child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            if dbus:
                # Stop only our helper, not the application. The bus may already
                # have delivered Activate, so this is never a safe retry.
                with suppress(OSError):
                    child.kill()
                with suppress(OSError, subprocess.TimeoutExpired):
                    child.wait(timeout=1)
            return {"ok": False, "outcomeUnknown": True}
        except OSError:
            return {"ok": False, "outcomeUnknown": True}
        if code < 0:
            return {"ok": False, "outcomeUnknown": True}
        if code:
            if dbus:
                raise LabError("launch-failed", "D-Bus로 앱을 열지 못했습니다. 앱과 세션 서비스의 상태를 확인해 주세요.")
            message = ("터미널이나 앱을 열지 못했습니다. 터미널과 앱이 설치되어 있는지 확인해 주세요."
                       if terminal else "앱을 열지 못했습니다. 설치 상태와 실행 폴더를 확인해 주세요.")
            raise LabError("launch-failed", message)
        return {"ok": True}

    def launch(self, entry, profile, dark):
        if profile["engine"] == "original":
            gio = shutil.which("gio", path=self.env.get("PATH", os.defpath))
            if not gio:
                raise LabError("missing-launcher", "기본 실행 도구(gio)를 찾지 못했습니다. 앱 서랍에서 열어 주세요.")
            argv, environment, cwd = [gio, "launch", entry["desktopFile"]], self.env, None
        else:
            if profile["engine"] not in self.support(entry)[0]:
                raise LabError("unsupported-profile", self.support(entry)[2])
            themes = private_dir(self.store.cache / "themes")
            plan = build_launch_plan(entry, profile, themes,
                                     dark=resolved_dark(profile, dark), palette=palette_for(profile, dark), environment=self.env)
            argv, cwd = plan["argv"], plan.get("cwd") or None
            environment = {**self.env, **plan["env"]}
            self.prune_themes(themes, Path(plan["styleFile"]))
        self._start_application(argv, environment, cwd)

    def _start_application(self, argv, environment, cwd):
        # The app may outlive the helper. Spawn acceptance is not a window.
        try:
            self.spawn(argv, env=environment, cwd=cwd, stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as exc:
            raise LabError("launch-failed", "앱을 시작하지 못했습니다. 설치 상태와 실행 폴더를 확인해 주세요.") from exc
