"""Shared diagnostic constructor. Callers supply normalized metadata only."""
from typing import Any


def finding(kind: str, source: str, message: str, line: int = 0, level: str = "review",
            *, key: str = "") -> dict[str, Any]:
    item: dict[str, Any] = {"id": kind, "level": level, "source": source, "line": line, "message": message}
    if key:
        item["_key"] = key
    return item
