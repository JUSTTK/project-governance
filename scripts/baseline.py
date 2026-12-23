"""审计差异及显式、逐条、有期限的复核豁免。硬错误和规范冲突始终保留。"""
import hashlib
import json
import re
from datetime import date
from pathlib import PurePosixPath

from context_audit import finding
from inventory import read
from rules import OWNER_RE

WAIVABLE = {"context.bloat", "context.multi_entry", "guardrail.review", "test.unknown", "ci.unknown",
            "context.budget", "native.frontmatter", "ref.unverified"}


def unique_object(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def load_json(path):
    try:
        result = json.loads(read(path), object_pairs_hook=unique_object)
        if isinstance(result, dict):
            return result
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError("无法读取审计输入，请提供格式正确、键唯一的小型 UTF-8 JSON 对象")


def validate_fingerprint(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("缺少有效的问题指纹")
    return value


def previous(data):
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1 or not isinstance(data.get("issues"), list) or data.get("filtered"):
        raise ValueError("--baseline 需要未过滤的 v1 审计报告")
    if any(not isinstance(item, dict) for item in data["issues"]):
        raise ValueError("基线问题格式错误")
    return {validate_fingerprint(item.get("fingerprint")) for item in data["issues"]}


def exceptions(data, today):
    if type(data.get("schema_version")) is not int or data["schema_version"] != 1 or not isinstance(data.get("exceptions"), list):
        raise ValueError("--exceptions 需要 v1 例外清单")
    parsed = {}
    for item in data["exceptions"]:
        if not isinstance(item, dict) or set(item) != {"fingerprint", "owner", "expires", "reason"}:
            raise ValueError("每条例外需且仅需 fingerprint、owner、expires 和 reason")
        key = validate_fingerprint(item["fingerprint"])
        if key in parsed or not isinstance(item["owner"], str) or not OWNER_RE.fullmatch(item["owner"]):
            raise ValueError("例外重复或负责人格式错误")
        if not isinstance(item["reason"], str) or not item["reason"].strip():
            raise ValueError("例外缺少理由")
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["expires"]):
                raise ValueError
            parsed[key] = (date.fromisoformat(item["expires"]) < today, item)
        except (TypeError, ValueError):
            raise ValueError("例外需提供合法的到期日 YYYY-MM-DD") from None
    return parsed


def fingerprint(issue):
    values = [issue[k] for k in ("id", "source", "line", "level", "message")]
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def annotate(report, baseline=None, waivers=None, today=None):
    known = previous(baseline) if baseline is not None else set()
    approved = exceptions(waivers, today or date.today()) if waivers is not None else {}
    issues = report["issues"]
    for expired, entry in approved.values():
        if expired:
            issues.append(finding("exception.expired", ".", f"例外 {entry['fingerprint'][:12]} 已到期，请复核。"))
    current = set()
    for item in issues:
        key = item["fingerprint"] = fingerprint(item)
        current.add(key)
        item["severity"] = ("error" if item["level"] == "error" else
                            "warning" if item["id"].startswith(("change.", "policy.", "exception.")) else "review")
        if baseline is not None:
            item["state"] = "existing" if key in known else "new"
        if key in approved:
            expired, entry = approved[key]
            if item["level"] != "review" or item["id"] not in WAIVABLE:
                raise ValueError("此类问题不能豁免")
            if not expired:
                item["exception"] = {"owner": entry["owner"], "expires": entry["expires"]}
                item["severity"] = "info"
    if baseline is not None:
        report["comparison"] = {"new": len(current - known), "existing": len(current & known),
                                "absent": len(known - current)}
    if waivers is not None:
        report["unmatched_exceptions"] = len(approved.keys() - current)


def filter_changed(report):
    """仅过滤展示。保留全局发现、冲突、硬错误和所有会阻断检查的问题。"""
    paths = set(report["changes"]["files"])
    affected = set()
    for rel in paths:
        for ancestor in PurePosixPath(rel).parents:
            if str(ancestor) in report["modules"]:
                affected.add(str(ancestor))
                break
    report["filtered"] = True
    report["modules"] = {k: v for k, v in report["modules"].items() if k in affected}
    visible = paths | affected | {"."}
    report["issues"] = [i for i in report["issues"] if i["blocking"] or i["source"] in visible]
