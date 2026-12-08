"""Host-only native-intent preview, aligned with #15's trust boundary.

No provider, network, IPC listener, filesystem or clipboard access. A trusted
host owns this object; the model only sees the allowlisted tool description.
"""
from collections import OrderedDict
from copy import deepcopy
import math
import secrets
import time
import unicodedata

from .core import calculate, MAX_INPUT


class Rejected(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


HISTORY_LIMIT = 20
# Keep the existing model-input allowlist separate from local calculator history.
# Only successfully evaluated, normalized user input reaches the history.
VISIBLE_CHARS = frozenset("0123456789.eE+-*/()% ×÷−")
HISTORY_CHARS = VISIBLE_CHARS | frozenset(",")


def _lease_clock():
    # CLOCK_BOOTTIME includes suspend but ignores wall-clock adjustments.
    # Without a trustworthy clock, expire access rather than extending it.
    try:
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    except (AttributeError, OSError):
        return float("inf")


class CalculatorSession:
    """One selected calculator instance. UI and native intent share one state."""
    def __init__(self, clock=None):
        self._clock = _lease_clock if clock is None else clock
        self._session = None
        self._expires = 0
        self._revision = 0
        self._expression = ""
        self._answer = ""
        self._error = ""
        self._composing = False
        self._proposal = None
        self._history = OrderedDict()
        # Local calculation history is separate from the redacted AI revision log.
        self._calculations = []
        self._next_calculation_id = 1

    @property
    def revision(self):
        return self._revision

    def state(self):
        # This is a local UI property, NOT a model-facing observation.
        return {"expression": self._expression, "answer": self._answer, "error": self._error}

    def calculation_history(self):
        """Local UI only; never part of the model-facing observation."""
        # Records contain only immutable integer IDs and strings. Copy every
        # dictionary to isolate callers without recursively visiting scalars.
        return [entry.copy() for entry in self._calculations]

    def _record_calculation(self):
        if not self._answer or self._error:
            return
        # The calculator accepts NFKC compatibility forms and ASCII whitespace.
        # Store the equivalent visible form so reuse cannot reinsert e.g.
        # full-width digits or tabs that the intent allowlist would reject.
        expression = " ".join(unicodedata.normalize("NFKC", self._expression).split())
        if (not 1 <= len(expression) <= MAX_INPUT or not set(expression) <= HISTORY_CHARS
                or not set(self._answer) <= VISIBLE_CHARS):
            return
        for index, entry in enumerate(self._calculations):
            if (entry["expression"], entry["answer"]) == (expression, self._answer):
                self._calculations.insert(0, self._calculations.pop(index))
                return
        self._calculations.insert(0, {"id": self._next_calculation_id,
                                      "expression": expression, "answer": self._answer})
        self._next_calculation_id += 1
        del self._calculations[HISTORY_LIMIT:]

    def clear_calculation_history(self):
        self._calculations.clear()

    def reuse_calculation(self, entry_id, use_answer):
        if self._composing:
            raise Rejected("user-editing")
        if type(entry_id) is not int or type(use_answer) is not bool:
            raise Rejected("invalid-value")
        entry = next((row for row in self._calculations if row["id"] == entry_id), None)
        if entry is None:
            raise Rejected("history-unavailable")
        # Reuse is a human edit even if the same expression was already shown.
        self._expression = entry["answer" if use_answer else "expression"]
        self._answer, self._error = "", ""
        self._changed()

    def _remember(self):
        if self._session is not None:
            self._history[self._revision] = self._nodes()
            while len(self._history) > 16:
                self._history.popitem(last=False)

    def _changed(self):
        self._revision += 1
        self._proposal = None
        self._remember()

    def edit(self, expression):
        if type(expression) is not str or len(expression) > MAX_INPUT:
            raise Rejected("invalid-expression")
        if expression != self._expression:
            self._expression, self._answer, self._error = expression, "", ""
            self._changed()

    def set_composing(self, composing):
        if type(composing) is not bool:
            raise Rejected("invalid-value")
        if composing != self._composing:
            self._composing = composing
            self._changed()

    def evaluate(self):
        result = calculate(self._expression)
        self._answer, self._error = result["text"], result["error"]
        if result["ok"]:
            self._record_calculation()
        self._changed()
        return deepcopy(result)

    def open(self):
        # Only a trusted UI/host may open this short-lived, non-persistent lease.
        self.close()
        now = self._clock()
        if not math.isfinite(now):
            raise Rejected("session-closed")
        self._session = secrets.token_urlsafe(18)
        self._expires = now + 300
        self._remember()
        return self.hello()

    def close(self):
        self._session = None
        self._expires = 0
        self._proposal = None
        self._history.clear()

    @property
    def active(self):
        if self._session is not None and self._clock() >= self._expires:
            self.close()
        return self._session is not None

    def _check(self, session, revision=None):
        if not self.active:
            raise Rejected("session-closed")
        if type(session) is not str or session != self._session:
            raise Rejected("wrong-session")
        if revision is not None and (type(revision) is not int or revision != self._revision):
            raise Rejected("stale-revision")

    def hello(self):
        if not self.active:
            raise Rejected("session-closed")
        return {
            "version": 1, "mode": "native-app-preview", "scope": "calculator",
            "sessionId": self._session,
            "capabilities": {"nativeIntentPreview": True, "semanticObserve": True,
                             "semanticAct": False, "delta": True, "screenCapture": False,
                             "coordinateInput": False, "externalIO": False},
            "tools": [{
                "name": "calculator.preview",
                "description": "Prepare a calculation in the selected calculator. User approval is required to change its display.",
                "parameters": {"type": "object", "properties": {"expression": {"type": "string", "minLength": 1, "maxLength": MAX_INPUT}},
                               "required": ["expression"], "additionalProperties": False},
            }],
        }

    def _nodes(self):
        # No expression, answer, error message, clipboard, selection or private text
        # in observations. Node IDs are opaque and scoped to a single lease.
        return {
            self._session + ":expression": {"id": self._session + ":expression", "role": "textbox",
                                           "name": "계산할 식", "enabled": True, "actions": [], "valueRedacted": True},
            self._session + ":result": {"id": self._session + ":result", "role": "text",
                                       "name": "계산 결과", "enabled": True, "actions": [], "valueRedacted": True},
        }

    def observe(self, session, since=None):
        self._check(session)
        if since is not None and (type(since) is not int or not 0 <= since <= self._revision):
            raise Rejected("invalid-revision")
        nodes = self._nodes()
        previous = self._history.get(since)
        return {"scope": "calculator", "sessionId": self._session, "revision": self._revision,
                "kind": "full" if previous is None else "delta",
                "baseRevision": None if previous is None else since,
                "nodes": list(nodes.values()) if previous is None else [
                    node for key, node in nodes.items() if previous.get(key) != node],
                "removed": [] if previous is None else [key for key in previous if key not in nodes]}

    def prepare(self, session, revision, name, arguments):
        self._check(session)
        if type(revision) is not int or revision != self._revision:
            raise Rejected("stale-revision")
        if self._composing:
            raise Rejected("user-editing")
        if name != "calculator.preview" or type(name) is not str:
            raise Rejected("unknown-tool")
        if type(arguments) is not dict or set(arguments) != {"expression"}:
            raise Rejected("invalid-fields")
        expression = arguments["expression"]
        if type(expression) is not str or not 1 <= len(expression) <= MAX_INPUT:
            raise Rejected("invalid-expression")
        # Prevent invisible/control/bidi characters in the approval preview.
        # Restrict the model-facing input to the visible calculator grammar.
        if any(char not in VISIBLE_CHARS for char in expression):
            raise Rejected("invalid-expression")
        result = calculate(expression)
        if not result["ok"]:
            raise Rejected("invalid-calculation")
        if self.pending() is not None:
            raise Rejected("approval-pending")
        # Recheck after calculation and pending-state validation: either can
        # cross the lease boundary, including while the machine is suspended.
        now = self._clock()
        if self._session is None or now >= self._expires:
            self.close()
            raise Rejected("session-closed")
        self._proposal = {"id": secrets.token_urlsafe(24), "baseRevision": self._revision,
                          "expression": expression, "answer": result["text"],
                          "expires": min(self._expires, now + 120)}
        # Model sees only status; the approval ID is for the trusted UI.
        return {"status": "approval-required", "baseRevision": self._revision}

    def pending(self):
        if not self.active or self._proposal is None:
            return None
        now = self._clock()
        if now >= self._expires:
            self.close()
            return None
        if now >= self._proposal["expires"]:
            self._proposal = None
            return None
        return {key: value for key, value in self._proposal.items() if key != "expires"}

    def accept(self, proposal_id, revision):
        if self._composing:
            raise Rejected("user-editing")
        proposal = self.pending()
        if proposal is None or type(proposal_id) is not str or proposal_id != proposal["id"]:
            raise Rejected("proposal-unavailable")
        if type(revision) is not int or revision != self._revision or revision != proposal["baseRevision"]:
            raise Rejected("stale-revision")
        # Consume before mutation. Never use model-supplied replacement text.
        self._proposal = None
        self._expression, self._answer, self._error = proposal["expression"], proposal["answer"], ""
        self._record_calculation()
        self._changed()
        return {"status": "completed", "revision": self._revision}

    def reject(self, proposal_id):
        proposal = self.pending()
        if proposal is None or type(proposal_id) is not str or proposal_id != proposal["id"]:
            raise Rejected("proposal-unavailable")
        self._proposal = None
        return {"status": "rejected"}
