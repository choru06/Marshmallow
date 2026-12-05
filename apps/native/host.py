"""Qt reference host. Shared by the launcher and integration tests."""
from pathlib import Path
import json
import math
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine, QJSEngine
from .core import ROOT, theme_snapshot
from .intents import CalculatorSession, Rejected


class AppHost(QObject):
    themeChanged = Signal()

    def __init__(self, flavour="Strawberry", dark=False, radius=None, reduced_motion=False,
                 font_family="Sans Serif", motion_settings=None):
        super().__init__()
        self._font_family = font_family
        self._motion_settings = dict(motion_settings or {})
        # Execute only the shipped resolver, never code from a settings file.
        self._motion_engine = QJSEngine(self)
        self._motion_resolver = None
        try:
            source = (ROOT / "companion-shell" / "motion.js").read_text(encoding="utf-8")
            source = source.removeprefix(".pragma library")
            evaluated = self._motion_engine.evaluate(source, "motion.js")
            if not evaluated.isError():
                candidate = self._motion_engine.globalObject().property("resolve")
                if candidate.isCallable():
                    self._motion_resolver = candidate
        except OSError:
            pass
        self._theme = self._snapshot(flavour, dark, radius, reduced_motion)

    def _snapshot(self, flavour, dark, radius, reduced_motion):
        theme = theme_snapshot(flavour, dark, radius, reduced_motion)
        # A missing/incompatible shared resolver fails to still motion.
        theme.update(motionSpatial=False, motionAvailable=False, pressedScale=1.0,
                     pressDepth=0.0, pressMs=0, releaseMs=0,
                     pressCurve=[0.2, 0, 0.4, 1, 1, 1],
                     releaseCurve=[1/3, 1, 2/3, 1, 1, 1])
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
        except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
            pass
        return theme

    @Property("QVariantMap", notify=themeChanged)
    def theme(self):
        return dict(self._theme, fontFamily=self._font_family)

    @Slot(str, bool, int, bool, result=bool)
    def selectTheme(self, flavour, dark, radius, reduced_motion):
        try:
            new = self._snapshot(flavour, dark, radius, reduced_motion)
        except (ValueError, KeyError, OSError):
            return False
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
            self._calculator.open()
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



def make_host(app_name, *args, ai_demo=False, notes_path=None, **kwargs):
    if app_name == "calculator":
        return CalculatorHost(*args, ai_demo=ai_demo, **kwargs)
    if app_name == "notes":
        from .notes_host import NotesHost
        return NotesHost(*args, notes_path=notes_path, **kwargs)
    if app_name == "gallery":
        return AppHost(*args, **kwargs)
    raise ValueError("Unknown application")


def create_engine(app_name, host):
    """No global context property or shell dependency. Load after attaching diagnostics."""
    directory = Path(__file__).resolve().parent / "qml"
    filename = {"calculator": "Calculator.qml", "gallery": "Gallery.qml", "notes": "Notes.qml"}[app_name]
    engine = QQmlApplicationEngine()
    engine.addImportPath(str(directory))
    engine.setInitialProperties({"host": host})
    return engine, QUrl.fromLocalFile(str(directory / filename))
