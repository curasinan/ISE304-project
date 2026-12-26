"""What promptfoo calls: its provider and its two checks (``promptfooconfig.*.yaml``).

promptfoo runs this file in Python processes of its own, so it needs nothing but the
standard library. The provider hands the ID of the question to the process that holds the
assistant (``host.py``) and returns what it says. The question itself is never taken from
promptfoo's prompt, which may have gone through its template engine.
"""

import json
import os
import socket
from functools import cache
from pathlib import Path
from typing import Any

from evaluation.checks import Case, grade

# Set by run_eval.py for the time of a run.
SOCKET = "TACTICLENS_EVAL_SOCKET"
CASES = "TACTICLENS_EVAL_CASES"


def call_api(prompt: str, options: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    request = json.dumps({"id": context["vars"]["id"]}).encode("utf-8") + b"\n"
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.connect(os.environ[SOCKET])
        connection.sendall(request)
        with connection.makefile("rb") as answer:
            line = answer.readline()
    if not line:
        return {"error": "the evaluation has ended"}
    reply: dict[str, Any] = json.loads(line)
    if "output" in reply:
        reply["cost"] = reply["output"]["cost_micro_usd"] / 1_000_000
    return reply


def grounded(output: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return _check("grounded", output, context)


def correct(output: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    return _check("correct", output, context)


def _check(name: str, output: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    case = Case(**_cases(os.environ[CASES])[context["vars"]["id"]])
    result = grade(case, output)[name]
    return {"pass": result.passed, "score": float(result.passed), "reason": result.reason}


@cache
def _cases(path: str) -> dict[str, dict[str, Any]]:
    return {case["id"]: case for case in json.loads(Path(path).read_text("utf-8"))}
