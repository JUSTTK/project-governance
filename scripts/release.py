"""离线核对当前 Skill 与指定安装目录，不导入待检查副本。"""
import hashlib
import re
from pathlib import Path
from typing import Any

from inventory import linked, read

VERSION = "1.0.0"
HERE = Path(__file__).resolve().parents[1]
FILES = ["SKILL.md", "agents/openai.yaml",
         *(f"scripts/{name}.py" for name in ("govern", "context_audit", "inventory", "rules", "baseline",
                                             "gates", "history", "messages", "release")),
         *(f"references/{name}.md" for name in ("adapters", "audit", "conflicts", "practices", "stacks", "workflow",
                                               "architecture", "testing", "reliability", "change-management",
                                               "quality-gates", "cli")),
         "references/usage.html", "references/audit.schema.json"]


def contents(root: Path, rel: str) -> str | None:
    path = root
    try:
        for part in Path(rel).parts:
            path /= part
            if linked(path):
                return None
        return read(path).replace("\r\n", "\n")
    except (OSError, ValueError):
        return None


def inventory(root: Path) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for name in FILES:
        body = contents(root, name)
        if body and body.strip():
            hashes[name] = hashlib.sha256(body.encode()).hexdigest()
    return hashes


def doctor(root: Path) -> dict[str, Any]:
    active = inventory(HERE)
    target = active if root == HERE else inventory(root)
    missing = sorted(set(FILES) - target.keys())
    different = sorted(name for name in target if active.get(name) != target[name])
    version = re.search(r'^VERSION = "(\d+\.\d+\.\d+)"$', contents(root, "scripts/release.py") or "", re.M)
    return {"same_location": root == HERE, "target_version": version[1] if version else None,
            "missing": missing, "different": different, "running_missing": sorted(set(FILES) - active.keys()),
            "check_exit_code": int(bool(missing or different or len(active) != len(FILES)))}
