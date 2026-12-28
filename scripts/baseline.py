"""审计差异及显式、逐条、有期限的复核豁免。硬错误和规范冲突始终保留。"""
import hashlib
import json
import re
from datetime import date
from pathlib import Path, PurePosixPath
from typing import Any, TypedDict

from findings import finding
from inventory import MAX_BYTES, read
from messages import text
from rules import OWNER_RE

SCHEMA_VERSION = 2
INCOMPLETE = {"arch.incomplete", "scan.note", "ref.limit", "change.incomplete"}
WAIVABLE = {"context.bloat", "context.multi_entry", "guardrail.review", "test.unknown", "ci.unknown",
            "context.budget", "native.frontmatter", "ref.unverified", "arch.cycle"}


def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def load_json(path: Path) -> dict[str, Any]:
    try:
        result = json.loads(read(path), object_pairs_hook=unique_object)
        if isinstance(result, dict):
            return result
    except (OSError, ValueError, RecursionError):
        pass
    raise ValueError("无法读取审计输入，请提供格式正确、键唯一的小型 UTF-8 JSON 对象")


def validate_fingerprint(value: Any) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("缺少有效的问题指纹")
    return value


class Contract(TypedDict):
    scope: str
    budget: int
    policy_version: int
    fingerprint_version: int
    analysis_complete: bool


def contract(data: dict[str, Any]) -> Contract:
    context = data["context"]
    return {"scope": context["scope"], "budget": context["budget"], "policy_version": 1,
            "fingerprint_version": 2, "analysis_complete": not any(i["id"] in INCOMPLETE for i in data["issues"])}


def compact(report: dict[str, Any]) -> str:
    """Serialize just the compatibility metadata and issue identities, never the original evidence."""
    if report.get("filtered") or not report["baseline_contract"]["analysis_complete"]:
        raise ValueError("无法从未完整检查的报告生成基线")
    issues = [{k: item[k] for k in ("id", "fingerprint", "edge_fingerprints") if k in item}
              for item in report["issues"]]
    payload = {"kind": "project-governance.baseline", "schema_version": SCHEMA_VERSION,
               "tool_version": report["tool_version"], "baseline_contract": report["baseline_contract"],
               "issues": issues}
    body = json.dumps(payload, ensure_ascii=True, separators=(",", ":"))
    if len(body) + 2 > MAX_BYTES:
        raise ValueError("精简基线超过输入上限，请按模块重新审计")
    return body


def previous(data: dict[str, Any], expected: Contract) -> set[str]:
    if (type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION
            or not isinstance(data.get("issues"), list) or data.get("filtered")):
        raise ValueError("--baseline 需要未过滤的 v2 审计报告；旧版报告请先在当前版本重新生成")
    if any(not isinstance(item, dict) or not isinstance(item.get("id"), str) for item in data["issues"]):
        raise ValueError("基线问题格式错误")
    context = data.get("context")
    compact_input = data.get("kind") == "project-governance.baseline"
    if not compact_input and (not isinstance(context, dict) or context.get("scope") != expected["scope"]
                              or context.get("budget") != expected["budget"]):
        raise ValueError("基线范围或预算不匹配，请按相同参数生成基线")
    metadata = data.get("baseline_contract")
    if any(item["id"] in INCOMPLETE for item in data["issues"]):
        raise ValueError("基线扫描未完成，请核查遗漏后重新生成")
    if compact_input or metadata is not None:
        required = dict(expected, analysis_complete=True)
        if (not isinstance(metadata, dict) or any(type(metadata.get(k)) is not type(v) or metadata[k] != v
                                                  for k, v in required.items())):
            raise ValueError("基线不完整或审计参数、策略、指纹版本不匹配")
    elif (any(item["id"] == "arch.cycle" for item in data["issues"])
          or (isinstance(data.get("architecture"), dict) and isinstance(data["architecture"].get("graph"), dict)
              and data["architecture"]["graph"].get("files_skipped"))):
        raise ValueError("旧基线未完整检查或未记录循环边，请重新生成")
    return {validate_fingerprint(item.get("fingerprint")) for item in data["issues"]}


def exceptions(data: dict[str, Any], today: date) -> dict[str, tuple[bool, dict[str, Any]]]:
    if (type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION
            or not isinstance(data.get("exceptions"), list)):
        raise ValueError("--exceptions 需要 v2 例外清单")
    parsed: dict[str, tuple[bool, dict[str, Any]]] = {}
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


def fingerprint(issue: dict[str, Any]) -> str:
    """只基于稳定标识与语义键生成指纹，不受行号偏移或文案/语言调整影响。"""
    values = [issue["id"], issue["source"], issue["level"], issue.get("_key", "")]
    return hashlib.sha256(json.dumps(values, ensure_ascii=True).encode()).hexdigest()


def gate_failure(gate_id: str, lang: str = "zh") -> dict[str, Any]:
    return finding("gate.failed", ".", text(lang, "gate.failed", gate=gate_id), level="error", key=gate_id)


def annotate(
    report: dict[str, Any],
    baseline: dict[str, Any] | None = None,
    waivers: dict[str, Any] | None = None,
    today: date | None = None,
    lang: str = "zh",
) -> None:
    metadata = contract(report)
    report["baseline_contract"] = metadata
    known = previous(baseline, metadata) if baseline is not None else set()
    known_edges: set[str] = set()
    if baseline is not None:
        for issue in baseline["issues"]:
            if issue.get("id") == "arch.cycle":
                edges = issue.get("edge_fingerprints")
                if not isinstance(edges, list) or not edges:
                    raise ValueError("基线未记录循环边，请重新生成")
                known_edges.update(validate_fingerprint(edge) for edge in edges)
    approved = exceptions(waivers, today or date.today()) if waivers is not None else {}
    issues: list[dict[str, Any]] = report["issues"]
    for expired, entry in approved.values():
        if expired:
            issues.append(finding(
                "exception.expired",
                ".",
                text(lang, "exception.expired", fingerprint=entry["fingerprint"][:12]),
                key=entry["fingerprint"],
            ))
    existing: set[str] = set()
    current: set[str] = set()
    for item in issues:
        if item["id"] == "arch.cycle":
            # Compare all cyclic edges. Removing edges can split an SCC without introducing a dependency.
            dependencies = item.pop("_edges")
            item["_cycle_nodes"] = {node for pair in dependencies for node in pair}
            edge_ids = [hashlib.sha256(json.dumps([item["view"], a, b]).encode()).hexdigest()
                        for a, b in dependencies]
            item["edge_fingerprints"] = sorted(edge_ids)
            item["_key"] = hashlib.sha256("".join(sorted(edge_ids)).encode()).hexdigest()
            if baseline is not None:
                added = [pair for pair, eid in zip(dependencies, edge_ids, strict=True) if eid not in known_edges]
                item["new_edge_count"] = len(added)
                item["new_edges"] = added[:20]
        key = item["fingerprint"] = fingerprint(item)
        item.pop("_key", None)
        current.add(key)
        item["severity"] = ("error" if item["level"] == "error" else
                            "warning" if item["id"].startswith(("change.", "policy.", "exception.")) else "review")
        if baseline is not None:
            unchanged = not item["new_edge_count"] if item["id"] == "arch.cycle" else key in known
            if unchanged:
                existing.add(key)
            item["state"] = "existing" if unchanged else "new"
        if key in approved:
            expired, entry = approved[key]
            if item["level"] != "review" or item["id"] not in WAIVABLE:
                raise ValueError("此类问题不能豁免")
            if not expired:
                item["exception"] = {"owner": entry["owner"], "expires": entry["expires"]}
                item["severity"] = "info"
    if baseline is not None:
        report["comparison"] = {"new": len(current - existing), "existing": len(existing),
                                "absent": len(known - current)}
    if waivers is not None:
        report["unmatched_exceptions"] = len(approved.keys() - current)


def _touches_changed(issue: dict[str, Any], paths: set[str], visible: set[str]) -> bool:
    if issue["blocking"] or issue["source"] in visible:
        return True
    for node in issue.get("_cycle_nodes", issue.get("cycle", ())):
        if node in visible or any(p == node or p.startswith((node + "/", node + ".")) for p in paths):
            return True
    return False


def filter_changed(report: dict[str, Any]) -> None:
    """仅过滤展示。保留全局发现、冲突、硬错误、涉及改动路径的环路及所有阻断项。"""
    paths = set(report["changes"]["files"])
    affected: set[str] = set()
    for rel in paths:
        for ancestor in PurePosixPath(rel).parents:
            if str(ancestor) in report["modules"]:
                affected.add(str(ancestor))
                break
    report["filtered"] = True
    report["modules"] = {k: v for k, v in report["modules"].items() if k in affected}
    visible = paths | affected | {"."}
    report["issues"] = [i for i in report["issues"] if _touches_changed(i, paths, visible)]
