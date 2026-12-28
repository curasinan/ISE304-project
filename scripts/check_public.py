"""Ask a deployed TacticLens at its public address, as a stranger would, without a model call.

    python3 scripts/check_public.py https://tacticlens.example.org

``check_stack.py`` looks at the containers from the server itself. This looks from outside:
the certificate is valid, the web client and both services answer, the numbers of the services
stay inside, and plain http leads to https. It needs no account and nothing but Python. A new
server gets its certificate some seconds after its start, so the checks are tried for a minute.

Exit codes: 0 all checks passed, 1 a check failed, 2 the command cannot be run like this.
"""

import http.client
import json
import ssl
import sys
import time
import urllib.parse
from collections.abc import Callable, Sequence

Ask = Callable[[str, str, str], tuple[int, str]]
PATIENCE_SECONDS = 60
QUESTION = json.dumps({"team_id": "t-01", "match_id": "m-001", "question": "?"})


def asker(host: str) -> Ask:
    def ask(scheme: str, method: str, path: str) -> tuple[int, str]:
        """The status and the text of an answer, no redirect followed; status 0 without one."""
        if scheme == "https":
            connection: http.client.HTTPConnection = http.client.HTTPSConnection(
                host, timeout=20, context=ssl.create_default_context()
            )
        else:
            connection = http.client.HTTPConnection(host, timeout=20)
        body = QUESTION if method == "POST" else None
        try:
            headers = {"Content-Type": "application/json"}
            connection.request(method, path, body=body, headers=headers)
            answer = connection.getresponse()
            return answer.status, answer.read().decode("utf-8", "replace")
        except OSError as error:  # no connection, or a certificate that is not valid
            return 0, str(error)
        finally:
            connection.close()

    return ask


def _is_refusal(answer: tuple[int, str]) -> bool:
    """Whether it is a 401 in the format that the web client reads."""
    status, text = answer
    try:
        body = json.loads(text)
    except ValueError:
        return False
    return status == 401 and isinstance(body, dict) and {"code", "message"} <= body.keys()


def failures(ask: Ask) -> list[str]:
    """What is wrong, one line for each; empty when the system answers as it should."""
    status, text = ask("https", "GET", "/")
    checks = {
        "https:// shows the web client": status == 200 and '<div id="root">' in text,
        "the backend is reached and tells a stranger nothing": _is_refusal(
            ask("https", "GET", "/api/auth/me")
        ),
        "the assistant is reached and refuses a question without a token": _is_refusal(
            ask("https", "POST", "/assistant/ask")
        ),
        "the numbers of the services stay inside": all(
            status and "tacticlens_" not in text
            for status, text in (ask("https", "GET", path) for path in ("/metrics", "/api/metrics"))
        ),
        "http:// leads to https": ask("http", "GET", "/")[0] in {301, 308},
    }
    return [name for name, passed in checks.items() if not passed]


def main(argv: Sequence[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    address = urllib.parse.urlsplit(arguments[0]) if len(arguments) == 1 else None
    if (
        address is None
        or address.scheme != "https"
        or not address.netloc
        or address.path.strip("/")
    ):
        print("usage: check_public.py https://<host>", file=sys.stderr)
        return 2
    ask = asker(address.netloc)
    deadline = time.monotonic() + PATIENCE_SECONDS
    failed = failures(ask)
    while failed and time.monotonic() < deadline:
        time.sleep(5)
        failed = failures(ask)
    for name in failed:
        print(f"FAILED  {name}")
    if not failed:
        print(f"ok      {address.netloc} answers as it should")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
