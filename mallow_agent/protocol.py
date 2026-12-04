"""Bounded, strict JSON Lines reference transport for a trusted parent."""
import json
import re

from .core import Rejected, Runtime

VERSION = 1
MAX_FRAME = 65536
ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
TOKEN = re.compile(r"[A-Za-z0-9_-]{32}")
REQUIRED = {
    "hello": set(),
    "theme.snapshot": set(),
    "chat": {"prompt"},
    "approval.accept": {"proposalId", "revision"},
    "approval.reject": {"proposalId"},
    "theme.undo": {"revision"},
}
OPTIONAL = {"chat": {"provider"}}
COMMON = {"version", "id", "op"}


def pairs(items):
    value = {}
    for k, v in items:
        if k in value:
            raise ValueError("duplicate key")
        value[k] = v
    return value


def nonfinite(_):
    raise ValueError("nonfinite")


def failure(request_id, code):
    return {"version": VERSION, "id": request_id, "ok": False,
            "error": {"code": code}}


def handle(line, runtime):
    request_id = None
    try:
        req = json.loads(line.decode("utf-8"), object_pairs_hook=pairs,
                         parse_constant=nonfinite)
        if type(req) is not dict:
            raise Rejected("invalid-request")
        candidate = req.get("id")
        if type(candidate) is str and ID.fullmatch(candidate):
            request_id = candidate
        else:
            raise Rejected("invalid-id")
        if type(req.get("version")) is not int or req["version"] != VERSION:
            raise Rejected("unsupported-version")
        op = req.get("op")
        if type(op) is not str or op not in REQUIRED:
            raise Rejected("unknown-op")
        needed = COMMON | REQUIRED[op]
        if not needed <= set(req) or set(req) - needed - OPTIONAL.get(op, set()):
            raise Rejected("invalid-fields")
        if "proposalId" in req and (type(req["proposalId"]) is not str or
                                    not TOKEN.fullmatch(req["proposalId"])):
            raise Rejected("invalid-proposal-id")
        if op == "hello":
            result = runtime.hello()
        elif op == "theme.snapshot":
            result = runtime.snapshot()
        elif op == "chat":
            result = runtime.chat(req["prompt"], req.get("provider", "mock"))
        elif op == "approval.accept":
            result = runtime.accept(req["proposalId"], req["revision"])
        elif op == "approval.reject":
            result = runtime.reject(req["proposalId"])
        else:
            result = runtime.undo(req["revision"])
        return {"version": VERSION, "id": request_id, "ok": True, "result": result}
    except Rejected as exc:
        return failure(request_id, exc.code)
    except (ValueError, UnicodeError, RecursionError):
        return failure(request_id, "invalid-json")


def serve(source, sink, runtime=None):
    runtime = Runtime() if runtime is None else runtime
    while True:
        line = source.readline(MAX_FRAME + 1)
        if not line:
            return
        fatal = len(line) > MAX_FRAME or not line.endswith(b"\n")
        response = failure(None, "invalid-frame") if fatal else handle(line, runtime)
        data = (json.dumps(response, ensure_ascii=False, allow_nan=False,
                           separators=(",", ":")) + "\n").encode("utf-8")
        # With the bounded text and fixed schema, normal replies fit MAX_FRAME.
        # Fail closed if a future adapter breaks the bound.
        if len(data) > MAX_FRAME:
            data = (json.dumps(failure(response["id"], "response-too-large")) + "\n").encode("ascii")
            fatal = True
        sink.write(data)
        sink.flush()
        if fatal:
            return
