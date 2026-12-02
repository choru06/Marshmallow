#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""One structured request and one JSON response; never shell-evaluates input."""
from pathlib import Path
import argparse
import json
import sys

# The installed bundle is receipt-verified. Runtime imports must not add .pyc
# files there and make an otherwise unchanged installation impossible to remove.
sys.dont_write_bytecode = True

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from apps.lab.manager import Manager
from apps.lab.storage import LabError, too_deep


def main(argv=None):
    parser = argparse.ArgumentParser(description="Marshmallow per-app appearance lab")
    parser.add_argument("--request", required=True)
    args = parser.parse_args(argv)
    try:
        if len(args.request.encode("utf-8")) > 65536:
            raise LabError("request-size", "실험실 요청이 너무 큽니다.")
        try:
            request = json.loads(args.request)
        except (ValueError, RecursionError) as exc:
            raise LabError("invalid-json", "실험실 요청의 JSON 형식을 확인해 주세요.") from exc
        if too_deep(request):
            raise LabError("invalid-json", "실험실 요청의 JSON 형식을 확인해 주세요.")
        result = Manager().dispatch(request)
    except ValueError as exc:
        result = {"ok": False, "code": getattr(exc, "code", "invalid-value"), "message": str(exc)}
    except (OSError, KeyError, TypeError):
        result = {"ok": False, "code": "operation-failed", "message": "실험실 작업을 마치지 못했습니다. 설치 상태와 저장 폴더를 확인해 주세요."}
    print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
