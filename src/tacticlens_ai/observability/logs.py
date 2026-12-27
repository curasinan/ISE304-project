"""One JSON object for each log line, with the fields that the code attached to it.

``config/logging.json`` uses it; the container starts uvicorn with that file. Without it,
for example on a developer's computer, Python's usual text format applies.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

# What every record has; anything else was attached with ``extra=``.
_STANDARD = frozenset(vars(logging.makeLogRecord({}))) | {"message", "asctime", "color_message"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        line: dict[str, Any] = {
            "time": datetime.fromtimestamp(record.created, UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for name, value in vars(record).items():
            # LiteLLM marks records of other libraries with a field of its own.
            if name not in _STANDARD and not name.startswith("litellm_"):
                line[name] = value
        if record.exc_info:
            line["exception"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False, default=str)
