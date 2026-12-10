"""Qt reference host. Shared by the launcher and integration tests."""
from pathlib import Path
import json
import math
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QTimer, QFileSystemWatcher, Qt, QCoreApplication, QEvent, QThread
from PySide6.QtGui import QGuiApplication, QFontDatabase
from PySide6.QtQml import QQmlApplicationEngine, QJSEngine
from .core import (ROOT, theme_snapshot, shell_preferences, shell_settings_path, contrast,
                   shader_pack_ready, on_battery, material_opacity, effective_graphics_quality, accessible_palette, normalize_surface_optics, normalize_surface_radii)
from .intents import CalculatorSession, Rejected
from .theme_reload import snapshot_key, effective_preferences, initial_snapshot
from .shared_js import module_source


class AppHost(QObject):
    themeChanged = Signal()

    def __init__(self, flavour="Strawberry", dark=False, radius=None, reduced_motion=False,
                 font_family=None, motion_settings=None, appearance_settings=None, *, prime_shell_snapshot=False):
        super().__init__()
        self._font_family = font_family
        self._font_cache = {}
        self._motion_settings = dict(motion_settings or {})
        self._appearance_settings = dict(appearance_settings or {})
        self._shell_overrides = None
        self._last_shell_key = None
        self._shader_ready = shader_pack_ready()
        # Execute only the shipped resolver, never code from a settings file.
        self._motion_engine = QJSEngine(self)
        self._motion_resolver = None
        try:
            evaluated = self._motion_engine.evaluate(
                module_source(ROOT / "companion-shell", "motion.js"), "motion.js")
            if not evaluated.isError():
                candidate = evaluated.property("resolve")
                if candidate.isCallable():
                    self._motion_resolver = candidate
        except (OSError, ValueError):
            pass
        self._palette_engine = QJSEngine(self)
        self._palette_resolver = None
        try:
            catalog = self._palette_engine.evaluate(
                module_source(ROOT / "companion-shell", "ThemeCatalog.js"), "ThemeCatalog.js")
            if not catalog.isError() and catalog.property("resolvePalette").isCallable():
                factory = self._palette_engine.evaluate("""(function(Catalog) {
                    return function(base, options, dark) {
                        const palette = Catalog.resolvePalette(base, options, dark);
                        const panel = Catalog.effectiveMaterial(options, "panel");
                        const control = Catalog.effectiveMaterial(options, "control");
                        const card = Catalog.effectiveMaterial(options, "widget");
                        const mode = Catalog.paletteMode(options);
                        return {window: mode === "custom" || panel !== "milk" || options.highContrast
                                ? Catalog.surfaceTone(palette, panel) : base.wallpaper,
                            view: palette.paper, card: card === "milk" ? palette.card : Catalog.surfaceTone(palette, card),
                            controlSurface: control === "milk" ? palette.card : Catalog.surfaceTone(palette, control),
                            tint: palette.tint, accent: palette.berry, ink: palette.ink, muted: palette.secondary,
                            pressed: palette.pressed, pressedStrong: palette.pressedStrong,
                            panelMaterial: panel, cardMaterial: card, controlMaterial: control};
                    };
                })""")
                if factory.isCallable():
                    resolver = factory.call([catalog])
                    if resolver.isCallable():
                        self._palette_resolver = resolver
        except (OSError, ValueError):
            pass
        if prime_shell_snapshot:
            prefs = effective_preferences(flavour, dark, radius, reduced_motion,
                                          self._motion_settings, self._appearance_settings)
            battery = on_battery() if self._appearance_settings.get("graphicsOnBattery") is True else False
            self._theme, self._last_shell_key = initial_snapshot(
                prefs, battery, lambda: QGuiApplication.font().family(), ROOT / "source",
                lambda: self._snapshot(flavour, dark, radius, reduced_motion, battery=battery))
        else:
            self._theme = self._snapshot(flavour, dark, radius, reduced_motion)

    @staticmethod
    def _js_json(engine, value):
        return engine.evaluate("JSON.parse(" + json.dumps(json.dumps(value, allow_nan=False)) + ")")

    def _apply_palette(self, theme):
        options = self._appearance_settings
        theme.update(controlSurface=theme["card"], panelMaterial="milk", cardMaterial="milk",
                     controlMaterial="milk", highContrast=False, reduceTransparency=True,
                     pressed=theme["tint"], pressedStrong=theme["accent"],
                     onPressed=theme["ink"], onPressedStrong=theme["onAccent"])
        scale = options.get("textScale", 1)
        if type(scale) in (float, int) and -1e6 <= scale <= 1e6:
            for role in ("body", "section", "caption"):
                theme[role] = round(theme[role] * min(1.3, max(0.9, scale)))
        minimum = 7 if options.get("highContrast") is True else 4.5
        # Apply the accessibility contract even if the optional shared JS
        # resolver is unavailable or returns an invalid custom palette.
        palette = dict(theme)
        palette_source = "fallback" if options else "native"
        if self._palette_resolver is not None and options:
            try:
                base = dict(wallpaper=theme["window"], paper=theme["view"], card=theme["card"],
                            tint=theme["tint"], berry=theme["accent"], ink=theme["ink"], secondary=theme["muted"])
                value = self._palette_resolver.call([self._js_json(self._palette_engine, base),
                    self._js_json(self._palette_engine, options), self._palette_engine.evaluate("true" if theme["dark"] else "false")])
                if value.isError():
                    raise ValueError("shared palette evaluation failed")
                palette.update(value.toVariant())
                palette = accessible_palette(palette, theme["dark"], minimum)
                palette_source = "shared"
            except (TypeError, ValueError, KeyError, OverflowError):
                palette = accessible_palette(theme, theme["dark"], minimum)
        else:
            palette = accessible_palette(theme, theme["dark"], minimum)
        theme.update(palette, highContrast=minimum == 7, paletteSource=palette_source)

    def _font_for_choice(self, choice):
        system = QGuiApplication.font().family()
        if choice == "system":
            return system
        if choice == "rounded" and self._font_family:
            return self._font_family
        if choice not in self._font_cache:
            paths = ("rounded/NanumSquareRoundR.ttf", "rounded/NanumSquareRoundB.ttf") if choice == "rounded" else ("SUIT-Variable.ttf",)
            family = ""
            valid = True
            for name in paths:
                font_id = QFontDatabase.addApplicationFont(str(ROOT / "typography" / name))
                families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
                if not families:
                    valid = False
                elif not family:
                    family = families[0]
            self._font_cache[choice] = family if valid else ""
        return self._font_cache[choice] or (self._font_for_choice("suit") if choice == "rounded" else system)

    def _apply_material_policy(self, theme, battery=None):
        options = self._appearance_settings
        quality = options.get("graphicsQuality", "balanced")
        if quality not in ("simple", "balanced", "detail"):
            quality = "balanced"
        accessibility = theme["highContrast"] or options.get("reduceTransparency") is True
        simplify = options.get("graphicsOnBattery") is True
        if battery is None:
            battery = on_battery() if simplify else False
        effective = effective_graphics_quality(quality, simplify, battery)
        theme.update(berry=theme["accent"], graphicsQuality=quality, effectiveGraphicsQuality=effective,
                     reduceTransparency=options.get("reduceTransparency") is True,
                     materialEffectsAllowed=not accessibility and effective != "simple",
                     gpuMaterialAllowed=not accessibility and effective != "simple" and self._shader_ready,
                     decoration=options.get("decoration", "none"), effectLayers=options.get("effectLayers", []))
        for key, default in (("glossStrength", 60), ("textureStrength", 45),
                             ("decorationStrength", 40), ("effectStrength", 55)):
            value = options.get(key, default)
            theme[key] = max(0, min(100, value)) if type(value) in (int, float) and -1e6 <= value <= 1e6 else default
        theme["surfaceOptics"] = normalize_surface_optics(options.get("surfaceOptics"))
        theme["surfaceRadii"] = normalize_surface_radii(options.get("surfaceRadii"))
        # Divide the total compositing allowance between the cached finish,
        # glass optics and local blur. Text-bearing surfaces use the worst
        # case of any light/dark overlay, not the nominal fill alone.
        for surface, key in (("window", "panelFxOpacity"), ("card", "cardFxOpacity"),
                             ("controlSurface", "controlFxOpacity")):
            theme[key] = material_opacity(theme[surface], (theme["ink"], theme["muted"]))

    def follow_shell(self, path=None, overrides=None):
        """Observe atomic writes without modifying the shell's settings."""
        if self._shell_overrides is not None:
            raise RuntimeError("Already following shell preferences")
        self._shell_path = Path(path) if path is not None else shell_settings_path()
        self._shell_overrides = dict(overrides or {})
        self._shell_watch = QFileSystemWatcher(self)
        self._shell_watch.fileChanged.connect(self._schedule_shell_reload)
        self._shell_watch.directoryChanged.connect(self._schedule_shell_reload)
        self._shell_debounce = QTimer(self)
        self._shell_debounce.setSingleShot(True)
        self._shell_debounce.setInterval(160)
        self._shell_debounce.timeout.connect(self.reload_shell)
        self._shell_clock = QTimer(self)
        self._shell_clock.setInterval(60_000)
        self._shell_clock.timeout.connect(self.reload_shell)
        self._shell_clock.start()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._schedule_shell_reload)
        self.reload_shell()

    def _schedule_shell_reload(self, *_):
        self._shell_debounce.start()

    @Slot()
    def reload_shell(self):
        if self._shell_overrides is None:
            return
        for path in (self._shell_path.parent, self._shell_path):
            name = str(path)
            if path.exists() and name not in self._shell_watch.files() + self._shell_watch.directories():
                self._shell_watch.addPath(name)
        prefs = shell_preferences(self._shell_path, strict=True,
            system_dark=QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark)
        if prefs is None:
            return  # Keep last good snapshot on missing, partial or newer schema.
        prefs.update(self._shell_overrides)
        appearance = prefs.get("appearance_settings", {})
        battery = on_battery() if appearance.get("graphicsOnBattery") is True else False
        key = snapshot_key(effective_preferences(**prefs), battery, QGuiApplication.font().family(), ROOT / "source")
        if key is not None and key == self._last_shell_key:
            return  # Memo/tasks/other private writes need no palette or motion resolution.
        old_motion, old_appearance = self._motion_settings, self._appearance_settings
        self._motion_settings = dict(prefs.get("motion_settings", {}))
        self._appearance_settings = dict(prefs.get("appearance_settings", {}))
        try:
            new = self._snapshot(prefs.get("flavour", "Strawberry"), prefs.get("dark", False),
                                 prefs.get("radius"), prefs.get("reduced_motion", False), battery=battery)
        except (ValueError, KeyError, OSError):
            self._motion_settings, self._appearance_settings = old_motion, old_appearance
            return
        self._last_shell_key = key
        if new != self._theme:
            self._theme = new
            self.themeChanged.emit()

    def _snapshot(self, flavour, dark, radius, reduced_motion, *, battery=None):
        theme = theme_snapshot(flavour, dark, radius, reduced_motion)
        font_choice = self._appearance_settings.get("fontChoice", "rounded")
        if font_choice not in ("rounded", "suit", "system"):
            font_choice = "rounded"
        theme.update(fontChoice=font_choice, fontFamily=self._font_for_choice(font_choice),
                     pressResponse=self._appearance_settings.get("pressResponse", "classic"))
        self._apply_palette(theme)
        self._apply_material_policy(theme, battery)
        # A missing/incompatible shared resolver fails to still motion.
        theme.update(motionSpatial=False, motionAvailable=False, pressedScale=1.0,
                     pressDepth=0.0, pressMs=0, releaseMs=0,
                     pressCurve=[0.2, 0, 0.4, 1, 1, 1],
                     releaseCurve=[1/3, 1, 2/3, 1, 1, 1],
                     pageMotionSettings={"animationsEnabled": False},
                     pageSpatial=False, pageFade=False, pageEnterMs=0, pageFadeMs=0,
                     pageEntryScale=1, pageX=0, pageY=0, pageEntryOpacity=1,
                     pageScaleCurve=[1/3, 1, 2/3, 1, 1, 1], pageXCurve=[1/3, 1, 2/3, 1, 1, 1],
                     pageYCurve=[1/3, 1, 2/3, 1, 1, 1], pageFadeCurve=[1/3, 1, 2/3, 1, 1, 1])
        if self._motion_resolver is None:
            return theme
        settings = dict(self._motion_settings, reducedMotion=reduced_motion)
        try:
            # JSON.parse receives a quoted string literal, never user code.
            payload = json.dumps(settings, allow_nan=False)
            argument = self._motion_engine.evaluate("JSON.parse(" + json.dumps(payload) + ")")
            channel = self._motion_engine.evaluate('"controls"')
            value = self._motion_resolver.call([argument, channel])
            if value.isError():
                return theme
            resolved = value.toVariant()
            spatial = bool(resolved["spatial"])
            def duration(role, cap):
                return min(cap, max(0, math.floor(resolved["durations"][role] / resolved["speed"] + 0.5))) if spatial else 0
            theme.update(motionAvailable=True, motionSpatial=spatial,
                         pressedScale=resolved["pressedScale"], pressDepth=resolved["pressDepth"],
                         pressMs=duration("press", 500), releaseMs=duration("release", 1600),
                         pressCurve=resolved["curves"]["press"]["points"],
                         releaseCurve=resolved["curves"]["release"]["points"])
            page = self._motion_resolver.call([argument, self._motion_engine.evaluate('"sheet"')])
            if not page.isError():
                page = page.toVariant()
                def page_time(role, cap):
                    return min(cap, max(0, math.floor(page["durations"][role] / page["speed"] + 0.5)))
                tracks = page.get("transitionTracks") or {}
                enter = page["curves"]["enter"]["points"]
                theme.update(pageMotionSettings=settings, pageSpatial=page["spatial"], pageFade=page["fade"],
                             pageEnterMs=page_time("enter", 1600) if page["spatial"] else 0,
                             pageFadeMs=page_time("fade", 120 if page["reduced"] else 400) if page["fade"] else 0,
                             pageEntryScale=page["entryScale"], pageX=page["entryX"], pageY=page["entryY"],
                             pageEntryOpacity=page["entryOpacity"], pageScaleCurve=tracks.get("scale") or enter,
                             pageXCurve=tracks.get("x") or enter, pageYCurve=tracks.get("y") or enter,
                             pageFadeCurve=tracks.get("opacity") or page["curves"]["fade"]["points"])
        except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
            pass
        return theme

    @Property("QVariantMap", notify=themeChanged)
    def theme(self):
        return dict(self._theme)

    @Slot(str, bool, int, bool, result=bool)
    def selectTheme(self, flavour, dark, radius, reduced_motion):
        try:
            new = self._snapshot(flavour, dark, radius, reduced_motion)
        except (ValueError, KeyError, OSError):
            return False
        self._last_shell_key = None  # Any local selection retires the initial/reload key.
        if self._shell_overrides is not None:
            for key, snapshot_key, value in (("flavour", "flavour", flavour), ("dark", "dark", dark),
                    ("radius", "radius", radius), ("reduced_motion", "reducedMotion", reduced_motion)):
                if self._theme[snapshot_key] != value:
                    self._shell_overrides[key] = value
        if new != self._theme:
            self._theme = new
            self.themeChanged.emit()
        return True

    @Slot(str, result=bool)
    def copyText(self, text):
        if not text or len(text) > 256:
            return False
        QGuiApplication.clipboard().setText(text)
        return True


class CalculatorHost(AppHost):
    calculatorChanged = Signal()
    assistantChanged = Signal()
    calculationHistoryChanged = Signal()

    def __init__(self, *args, ai_demo=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._calculator = CalculatorSession()
        self._notebook_evaluator = None
        self._ai_demo = ai_demo
        self._lease_timer = QTimer(self)
        self._lease_timer.setInterval(500)
        self._lease_timer.timeout.connect(self._check_lease)

    @Property("QVariantMap", notify=calculatorChanged)
    def calculator(self):
        return self._calculator.state()

    @Property("QVariantList", notify=calculationHistoryChanged)
    def calculationHistory(self):
        return self._calculator.calculation_history()

    @Slot()
    def clearCalculationHistory(self):
        self._calculator.clear_calculation_history()
        self.calculationHistoryChanged.emit()

    @Slot(int, bool, result=bool)
    def reuseCalculation(self, entry_id, use_answer):
        try:
            self._calculator.reuse_calculation(entry_id, use_answer)
        except Rejected:
            return False
        self.calculatorChanged.emit()
        self.assistantChanged.emit()
        return True

    @Property("QVariantMap", notify=assistantChanged)
    def assistant(self):
        return {"active": self._calculator.active, "pending": self._calculator.pending() or {},
                "demo": self._ai_demo}

    def _check_lease(self):
        # Only poll during explicit opt-in. Expiry also happens synchronously
        # at every broker entry, so a suspended event loop cannot extend access.
        if not self._calculator.active:
            self._lease_timer.stop()
        self.assistantChanged.emit()

    @Slot(str, result="QVariantMap")
    def evaluateNotebook(self, source):
        if self._notebook_evaluator is None:
            from .calculation_notebook import NotebookEvaluator
            self._notebook_evaluator = NotebookEvaluator()
        return self._notebook_evaluator.evaluate(source)

    @Slot(QUrl, result="QVariantMap")
    def loadNotebook(self, url):
        from .calculation_notebook import validate_notebook_source, MAX_SOURCE
        from .notes_files import read_regular_file
        from .notes_store import NotesError
        if not url.isLocalFile():
            return {"ok": False, "error": "로컬 노트 파일을 선택하세요."}
        path = Path(url.toLocalFile())
        try:
            if path.suffix.lower() != ".txt":
                raise ValueError("text-only")
            data = read_regular_file(path, MAX_SOURCE * 4 + 3, "notebook-invalid", "notebook-limit")
            source = validate_notebook_source(data.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n"))
        except (OSError, ValueError, NotesError):
            return {"ok": False, "error": "UTF-8 텍스트 노트를 읽을 수 없습니다. 파일 형식과 크기를 확인하세요."}
        return {"ok": True, "source": source}

    @Slot(QUrl, str, bool, result="QVariantMap")
    def saveNotebook(self, url, source, report):
        from .calculation_notebook import validate_notebook_source, notebook_report
        from .notes_files import publish_new_file
        from .notes_store import NotesError
        if not url.isLocalFile():
            return {"ok": False, "error": "로컬 저장 위치를 선택하세요."}
        path = Path(url.toLocalFile())
        try:
            if path.suffix.lower() != ".txt":
                raise ValueError("text-only")
            text = notebook_report(source) if report else validate_notebook_source(source)
            with publish_new_file(path) as target:
                target.write(text.encode("utf-8"))
        except FileExistsError:
            return {"ok": False, "error": "같은 이름이 있습니다. 기존 파일은 변경하지 않았습니다."}
        except NotesError as error:
            if error.code == "export-sync-failed":
                return {"ok": False, "error": "파일을 생성했지만 저장 완료를 확인하지 못했습니다. 저장 위치를 확인하세요."}
            return {"ok": False, "error": "계산 노트를 저장하지 못했습니다."}
        except (OSError, ValueError):
            return {"ok": False, "error": "텍스트 형식, 입력 한도와 저장 위치를 확인하세요."}
        return {"ok": True}

    @Slot(str, result=bool)
    def copyNotebookReport(self, source):
        from .calculation_notebook import notebook_report
        try:
            text = notebook_report(source)
        except ValueError:
            return False
        QGuiApplication.clipboard().setText(text)
        return True

    @Slot(str)
    def editCalculator(self, expression):
        before = self._calculator.revision
        try:
            self._calculator.edit(expression)
        except Rejected:
            return
        if self._calculator.revision != before:
            self.calculatorChanged.emit()
            self.assistantChanged.emit()

    @Slot(bool)
    def setCalculatorComposing(self, composing):
        self._calculator.set_composing(composing)
        self.assistantChanged.emit()

    @Slot()
    def evaluateCalculator(self):
        result = self._calculator.evaluate()
        self.calculatorChanged.emit()
        if result["ok"]:
            self.calculationHistoryChanged.emit()
        self.assistantChanged.emit()

    @Slot()
    def enableAssistant(self):
        # QML trusted user gesture only; not an exported model tool.
        if not self._calculator.active:
            try:
                self._calculator.open()
            except Rejected:
                self._lease_timer.stop()
                self.assistantChanged.emit()
                return
            self._lease_timer.start()
            self.assistantChanged.emit()

    @Slot()
    def disableAssistant(self):
        self._calculator.close()
        self._lease_timer.stop()
        self.assistantChanged.emit()

    # These Python-only methods are a future #15 trusted broker adapter seam,
    # not QML slots, an MCP server, or an endpoint exposed to a provider.
    def intent_hello(self):
        return self._calculator.hello()

    def intent_observe(self, session, since=None):
        return self._calculator.observe(session, since)

    def intent_prepare(self, session, revision, name, arguments):
        result = self._calculator.prepare(session, revision, name, arguments)
        self.assistantChanged.emit()
        return result

    @Slot()
    def demoProposal(self):
        if not self._ai_demo or not self._calculator.active:
            return
        try:
            info = self.intent_hello()
            self.intent_prepare(info["sessionId"], self._calculator.revision,
                                "calculator.preview", {"expression": "(128 + 64) × 1.5"})
        except Rejected:
            pass

    @Slot(str, int)
    def acceptAssistant(self, proposal_id, revision):
        try:
            self._calculator.accept(proposal_id, revision)
        except Rejected:
            self.assistantChanged.emit()
            return
        self.calculatorChanged.emit()
        self.calculationHistoryChanged.emit()
        self.assistantChanged.emit()

    @Slot(str)
    def rejectAssistant(self, proposal_id):
        try:
            self._calculator.reject(proposal_id)
        except Rejected:
            pass
        self.assistantChanged.emit()



def make_host(app_name, *args, ai_demo=False, notes_path=None, process_reader=None, files_home=None, favorites_path=None, compat_store=None, compat_app_id=None, calendar_path=None, tasks_path=None,
              music_path=None, reader_path=None, reader_fetcher=None, board_path=None, fonts_path=None, **kwargs):
    if app_name == "calculator":
        return CalculatorHost(*args, ai_demo=ai_demo, **kwargs)
    if app_name == "notes":
        from .notes_host import NotesHost
        return NotesHost(*args, notes_path=notes_path, **kwargs)
    if app_name == "processes":
        from .process_host import ProcessHost
        return ProcessHost(*args, process_reader=process_reader, **kwargs)
    if app_name == "files":
        from .files_host import FilesHost
        return FilesHost(*args, files_home=files_home, favorites_path=favorites_path, **kwargs)
    if app_name == "clipboard":
        from .clipboard_host import ClipboardHost
        return ClipboardHost(*args, **kwargs)
    if app_name == "compat":
        from .compat_host import CompatHost
        return CompatHost(*args, compat_store=compat_store, compat_app_id=compat_app_id, **kwargs)
    if app_name == "calendar":
        from .calendar_host import CalendarHost
        return CalendarHost(*args, calendar_path=calendar_path, **kwargs)
    if app_name == "tasks":
        from .tasks_host import TasksHost
        return TasksHost(*args, tasks_path=tasks_path, **kwargs)
    if app_name == "video":
        from .video_host import VideoHost
        return VideoHost(*args, **kwargs)
    if app_name == "music":
        from .music_host import MusicHost
        return MusicHost(*args, music_path=music_path, **kwargs)
    if app_name == "reader":
        from .reader_host import ReaderHost
        return ReaderHost(*args, reader_path=reader_path, reader_fetcher=reader_fetcher, **kwargs)
    if app_name == "archive":
        from .archive_host import ArchiveHost
        return ArchiveHost(*args, **kwargs)
    if app_name == "reference":
        from .board_host import BoardHost
        return BoardHost(*args, board_path=board_path, **kwargs)
    if app_name == "disk":
        from .disk_host import DiskHost
        return DiskHost(*args, **kwargs)
    if app_name == "photos":
        from .photos_host import PhotosHost
        return PhotosHost(*args, **kwargs)
    if app_name == "pdf":
        from .pdf_host import PdfHost
        return PdfHost(*args, **kwargs)
    if app_name == "fonts":
        from .fonts_host import FontsHost
        return FontsHost(*args, fonts_path=fonts_path, **kwargs)
    if app_name == "gallery":
        return AppHost(*args, **kwargs)
    raise ValueError("Unknown application")


def create_engine(app_name, host):
    """No global context property or shell dependency. Load after attaching diagnostics."""
    directory = Path(__file__).resolve().parent / "qml"
    from .app_catalog import CATALOG

    filename = CATALOG[app_name].qml
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(directory))
    if app_name in ("photos", "pdf"):
        engine.addImageProvider(app_name, host.images)
    engine.setInitialProperties({"host": host})
    return engine, QUrl.fromLocalFile(str(directory / filename))


def dispose_native_host(host, engine=None):
    """Join workers, then destroy Qt objects on their owning thread.

    Explicit deferred deletion prevents Python cyclic GC on a worker from
    destroying a retired host's timers, watchers or JS engines.
    """
    if QThread.currentThread() != host.thread():
        raise RuntimeError("native host teardown must run on its owning thread")
    if hasattr(host, "wait_for_monitor"):
        host.wait_for_monitor()
    if hasattr(host, "wait_for_scan"):
        host.wait_for_scan()
    if hasattr(host, "close_clipboard"):
        host.close_clipboard()
    if hasattr(host, "close_archive"):
        host.close_archive()
    if hasattr(host, "close_store"):
        host.close_store()
    if hasattr(host, "close_music"):
        host.close_music()
    if hasattr(host, "close_reader"):
        host.close_reader()
    if hasattr(host, "close_board"):
        host.close_board()
    if hasattr(host, "close_disk"):
        host.close_disk()
    if hasattr(host, "wait_for_photos"):
        host.wait_for_photos()
    if hasattr(host, "wait_for_pdf"):
        host.wait_for_pdf()
    # QML still references the host until the engine has been destroyed.
    for obj in (engine, host):
        if obj is not None:
            obj.deleteLater()
            QCoreApplication.sendPostedEvents(obj, QEvent.Type.DeferredDelete.value)
