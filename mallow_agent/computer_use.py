"""CU0: isolated in-memory semantic desktop fixture, never controls a real session.

An independent host-only stdio protocol. Model adapters cannot reach this
module via Runtime.chat; it advertises no real screen/input/network capability.
"""
import json
import secrets
import sys
from collections import OrderedDict

from .core import Rejected
from .protocol import ID, MAX_FRAME, VERSION, failure, nonfinite, pairs

HISTORY = 16
COMMON = {"version", "id", "op"}
REQUIRED = {
    "hello": set(),
    "observe": set(),
    "act": {"sessionId", "revision", "nodeId", "action"},
    "close": {"sessionId"},
}
OPTIONAL = {"observe": {"sinceRevision"}, "act": {"value"}}


class FixtureDesktop:
    """One synthetic workspace, session-scoped nodes and bounded observations."""

    def __init__(self):
        self._session = secrets.token_urlsafe(18)
        self._revision = 0
        self._closed = False
        self._controls = False
        self._dnd = False
        self._brightness = 60
        self._minutes = 25
        self._timer_running = False
        self._history = OrderedDict()
        self._remember()

    def hello(self):
        return {
            "mode": "semantic-fixture",
            "scope": "synthetic-workspace",
            "sessionId": self._session,
            "capabilities": {"semanticObserve": True, "semanticAct": True,
                             "delta": True, "realDesktop": False, "screenCapture": False,
                             "coordinateInput": False, "externalIO": False},
            "actions": {
                "invoke": {"value": "forbidden"},
                "toggle": {"value": "forbidden"},
                "setValue": {"value": "integer", "bounds": "node.range"},
            },
        }

    def _node(self, key, role, name, action, *, enabled=True, **fields):
        return {"id": self._session + ":" + key, "role": role, "name": name,
                "enabled": enabled, "actions": [action] if enabled else [], **fields}

    def _nodes(self):
        nodes = [self._node("controls", "button", "제어 센터",
                            "invoke", expanded=self._controls)]
        if self._controls:
            nodes += [
                self._node("dnd", "checkbox", "방해 금지", "toggle", checked=self._dnd),
                self._node("brightness", "slider", "밝기", "setValue",
                           value=self._brightness, range={"min": 0, "max": 100, "step": 1}),
                self._node("minutes", "spinbutton", "타이머 분", "setValue",
                           enabled=not self._timer_running, value=self._minutes,
                           range={"min": 1, "max": 180, "step": 1}),
                self._node("start", "button", "타이머 시작", "invoke",
                           enabled=not self._timer_running),
                self._node("cancel", "button", "타이머 취소", "invoke",
                           enabled=self._timer_running),
            ]
        return {node["id"]: node for node in nodes}

    def _remember(self):
        self._history[self._revision] = self._nodes()
        while len(self._history) > HISTORY:
            self._history.popitem(last=False)

    def _open(self):
        if self._closed:
            raise Rejected("session-closed")

    def _check_session(self, session):
        self._open()
        if type(session) is not str or session != self._session:
            raise Rejected("wrong-session")

    def observe(self, since=None):
        self._open()
        if since is not None and (type(since) is not int or since < 0 or since > self._revision):
            raise Rejected("invalid-revision")
        current = self._nodes()
        old = self._history.get(since)
        if old is None:
            kind, nodes, removed = "full", list(current.values()), []
            base = None
        else:
            kind = "delta"
            nodes = [node for key, node in current.items() if old.get(key) != node]
            removed = [key for key in old if key not in current]
            base = since
        return {"scope": "synthetic-workspace", "sessionId": self._session,
                "revision": self._revision, "kind": kind, "baseRevision": base,
                "nodes": nodes, "removed": removed}

    def act(self, session, revision, node_id, action, *, has_value=False, value=None):
        self._check_session(session)
        if type(revision) is not int or revision != self._revision:
            raise Rejected("stale-revision")
        if type(node_id) is not str or len(node_id) > 128:
            raise Rejected("invalid-node")
        node = self._nodes().get(node_id)
        if node is None:
            raise Rejected("node-unavailable")
        if not node["enabled"]:
            raise Rejected("node-disabled")
        if type(action) is not str or action not in node["actions"]:
            raise Rejected("action-denied")
        if action == "setValue":
            bounds = node["range"]
            if (not has_value or type(value) is not int
                    or not bounds["min"] <= value <= bounds["max"]):
                raise Rejected("invalid-value")
        elif has_value:
            raise Rejected("unexpected-value")
        # No arbitrary dispatch. The identifier is from the current synthetic
        # tree, and action/arguments were checked against its capabilities.
        key = node_id.split(":", 1)[1]
        if key == "controls":
            self._controls = not self._controls
        elif key == "dnd":
            self._dnd = not self._dnd
        elif key == "brightness":
            self._brightness = value
        elif key == "minutes":
            self._minutes = value
        elif key == "start":
            self._timer_running = True
        elif key == "cancel":
            self._timer_running = False
        else:
            raise Rejected("action-denied")
        # Every successful action consumes its observation, including no-op
        # setValue. Replayed actions at the old revision cannot toggle twice.
        self._revision += 1
        self._remember()
        return {"status": "completed", "observation": self.observe(revision)}

    def close(self, session):
        self._check_session(session)
        self._closed = True
        self._history.clear()
        return {"closed": True}


def handle(line, desktop):
    request_id = None
    try:
        req = json.loads(line.decode("utf-8"), object_pairs_hook=pairs,
                         parse_constant=nonfinite)
        if type(req) is not dict:
            raise Rejected("invalid-request")
        candidate = req.get("id")
        if type(candidate) is not str or not ID.fullmatch(candidate):
            raise Rejected("invalid-id")
        request_id = candidate
        if type(req.get("version")) is not int or req["version"] != VERSION:
            raise Rejected("unsupported-version")
        op = req.get("op")
        if type(op) is not str or op not in REQUIRED:
            raise Rejected("unknown-op")
        needed = COMMON | REQUIRED[op]
        if not needed <= set(req) or set(req) - needed - OPTIONAL.get(op, set()):
            raise Rejected("invalid-fields")
        if op == "hello":
            result = desktop.hello()
        elif op == "observe":
            if "sinceRevision" in req and type(req["sinceRevision"]) is not int:
                raise Rejected("invalid-revision")
            result = desktop.observe(req.get("sinceRevision"))
        elif op == "act":
            result = desktop.act(req["sessionId"], req["revision"], req["nodeId"],
                                 req["action"], has_value="value" in req, value=req.get("value"))
        else:
            result = desktop.close(req["sessionId"])
        return {"version": VERSION, "id": request_id, "ok": True, "result": result}
    except Rejected as exc:
        return failure(request_id, exc.code)
    except (ValueError, UnicodeError, RecursionError):
        return failure(request_id, "invalid-json")


def serve(source, sink):
    desktop = FixtureDesktop()
    while True:
        line = source.readline(MAX_FRAME + 1)
        if not line:
            return
        fatal = len(line) > MAX_FRAME or not line.endswith(b"\n")
        response = failure(None, "invalid-frame") if fatal else handle(line, desktop)
        data = (json.dumps(response, ensure_ascii=False, allow_nan=False,
                           separators=(",", ":")) + "\n").encode("utf-8")
        if len(data) > MAX_FRAME:
            data = (json.dumps(failure(response["id"], "response-too-large")) + "\n").encode("ascii")
            fatal = True
        sink.write(data)
        sink.flush()
        if fatal:
            return


if __name__ == "__main__":
    serve(sys.stdin.buffer, sys.stdout.buffer)
