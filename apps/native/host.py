"""Qt reference host. Shared by the launcher and integration tests."""
from pathlib import Path
from PySide6.QtCore import QObject, Property, Signal, Slot, QUrl, QTimer
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from .core import theme_snapshot
from .intents import CalculatorSession, Rejected


class AppHost(QObject):
    themeChanged = Signal()

    def __init__(self, flavour="Strawberry", dark=False, radius=None, reduced_motion=False,
                 font_family="Sans Serif"):
        super().__init__()
        self._theme = theme_snapshot(flavour, dark, radius, reduced_motion)
        self._font_family = font_family

    @Property("QVariantMap", notify=themeChanged)
    def theme(self):
        return dict(self._theme, fontFamily=self._font_family)

    @Slot(str, bool, int, bool, result=bool)
    def selectTheme(self, flavour, dark, radius, reduced_motion):
        try:
            new = theme_snapshot(flavour, dark, radius, reduced_motion)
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
        self._calculator.evaluate()
        self.calculatorChanged.emit()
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
