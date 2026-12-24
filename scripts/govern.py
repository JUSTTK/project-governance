"""项目治理文档预览、维护与静态初筛。默认只读。"""
import argparse
import errno
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from collections.abc import Iterable
from pathlib import Path
from typing import Any

import architecture
import baseline
import gates
import history
from context_audit import BUDGET, audit_data, directory, inspect_links
from inventory import INFO, linked, paths, read, scan
from messages import text
from release import VERSION, doctor
from rules import inspect, report

Inventory = dict[str, Any]
Change = tuple[str, bytes | None, bytes]

ROOT = "AGENTS.md"
QA = "CONSTRAINTS.md"
ADAPTERS: dict[str, tuple[str, str | None] | None] = {
    "codex": None,
    "cursor": None,
    "opencode": None,
    "windsurf": None,
    "claude": ("CLAUDE.md", "@AGENTS.md"),
    "gemini": ("GEMINI.md", "@./AGENTS.md"),
    "copilot": (".github/copilot-instructions.md", None),
}
COPILOT_TEXT = {
    "zh": "先读取仓库根目录的 [AGENTS.md](../AGENTS.md)，并按目标路径检查目录级规范。",
    "en": "Read the repository root [AGENTS.md](../AGENTS.md) first, and check directory-level rules along the target path.",
}
MARK = "<!-- project-governance:"
END = MARK + "end -->"
BEGIN = re.compile(re.escape(MARK) + r"start sha256=([0-9a-f]{64}) -->")
LINK_FALLBACK_ERRNOS = {
    errno.EPERM,
    errno.EXDEV,
    errno.EACCES,
    getattr(errno, "ENOTSUP", -1),
    getattr(errno, "EOPNOTSUPP", -1),
}
STACK_POINTS = ("Vue", "React", "Go", "Java", "Kotlin", "Rust", "C", "C++", "Python")
DEFAULTS: dict[str, Any] = {
    "write": False, "check": False, "adopt": False, "only": "both", "lang": None, "targets": None,
    "candidate": None, "target": None, "json": False, "evidence": None, "base": None, "changed_only": False,
    "baseline": None, "new_only": False, "exceptions": None, "message_file": None, "scope": None,
    "budget": None, "strict": False,
}


def code(value: str) -> str:
    """文件名作为数据展示，阻止换行、标签或反引号改变 Markdown 结构。"""
    clean = re.sub(r"[\x00-\x1f`<>|\u2028\u2029]", "?", value)
    return "`" + clean + "`"


def listing(items: Iterable[str], limit: int = 8, lang: str = "zh", total: int | None = None) -> str:
    values = list(items)
    result = text(lang, "list.sep").join(map(code, values[:limit]))
    count = len(values) if total is None else total
    if count > limit:
        result += text(lang, "list.more", count=count, extra=count - limit)
    return result


def commands(mod: dict[str, Any]) -> list[str]:
    pm = mod["manager"]
    return [f"{pm} run {name}" if pm else name for name in mod["scripts"]]


def detect_lang(root: Path) -> str:
    """按根文档中汉字与拉丁字母的比例判断语言，零星中文名不会把英文仓库判为中文。"""
    saw_english = False
    for rel in (ROOT, QA, "README.md", "CONTRIBUTING.md"):
        if not (root / rel).is_file():
            continue
        try:
            sample = read(root / rel)[:4000]
        except (OSError, ValueError):
            continue
        cjk = len(re.findall(r"[\u4e00-\u9fff]", sample))
        latin = len(re.findall(r"[A-Za-z]", sample))
        if cjk >= 2 and cjk * 10 >= latin:
            return "zh"
        if latin >= 20:
            saw_english = True
    return "en" if saw_english else "zh"


def review_points(mod: dict[str, Any], lang: str = "zh") -> list[str]:
    """按已识别的模块列出待核实的具体问题；不把通用建议冒充现有契约。"""
    points = [text(lang, "point." + stack) for stack in mod["stacks"] if stack in STACK_POINTS]
    manifests = {path.name for path in map(Path, mod["evidence"])}
    checks = (
        ("go.mod", "go.mod" in manifests),
        ("Cargo.toml", "Cargo.toml" in manifests),
        ("pom.xml", "pom.xml" in manifests),
        ("gradle", bool(manifests & {"build.gradle", "build.gradle.kts"})),
        ("c-cxx", "C" in mod["stacks"] and "C++" in mod["stacks"]),
        ("Makefile", "Makefile" in manifests),
        ("CMakeLists.txt", "CMakeLists.txt" in manifests),
        ("python", "Python" in mod["stacks"]),
    )
    points.extend(text(lang, "point." + key) for key, matched in checks if matched)
    return points


def governance_summary(inv: Inventory, lang: str = "zh") -> str:
    gov = inv.get("governance") or {}
    items: list[str] = []
    for key in ("ownership", "hooks", "commit", "templates", "security"):
        items.extend(gov.get(key, []))
    return listing(items, 8, lang)


def module_summary(mod: dict[str, Any], lang: str) -> str:
    if mod["scripts"]:
        key = "render.commands" if mod["manager"] else "render.script_names"
        summary = text(lang, key, items=listing(commands(mod), 16, lang=lang))
    else:
        summary = text(lang, "render.no_commands")
    if mod.get("py_tools"):
        summary += text(lang, "render.py_tools", items=listing(mod["py_tools"], 8, lang=lang))
    if mod.get("presets"):
        summary += text(lang, "render.presets", items=listing(mod["presets"], 8, lang=lang))
    if mod["tests"]:
        return summary + text(lang, "render.tests", items=listing(mod["tests"], 1, lang, mod["test_count"]))
    return summary + text(lang, "render.no_tests")


def render(inv: Inventory, target: str, lang: str = "zh") -> str:
    """生成可重复推导的事实，项目特有的人工决策留在区块之外。"""
    agent = target == ROOT
    lines = [text(lang, "render.agent.title" if agent else "render.qa.title"), ""]
    gov_text = governance_summary(inv, lang)
    if agent:
        lines.append(text(lang, "render.agent.intro"))
        related = [p for p in ("ARCHITECTURE.md", "CONTRIBUTING.md", "SECURITY.md", QA) if p in inv["docs"]]
        if related:
            lines.append(text(lang, "render.related", items=listing(related, lang=lang)))
        if gov_text:
            lines.append(text(lang, "render.governance", items=gov_text))
        nested = [p for p in inv["docs"] if p.endswith("/AGENTS.md") or p.endswith("AGENTS.override.md")]
        if nested:
            lines.append(text(lang, "render.nested", items=listing(nested, lang=lang)))
    else:
        lines += [text(lang, "render.qa.intro"), text(lang, "render.qa.tests")]
        lines.append(text(lang, "render.ci", items=listing(inv["ci"], lang=lang) or text(lang, "render.ci.none")))
        if "ci_sha256" in inv:
            lines.append("  <!-- ci-sha256=" + inv["ci_sha256"] + " -->")
        configs = listing(inv["configs"], lang=lang) or text(lang, "render.configs.none")
        lines.append(text(lang, "render.configs", items=configs))
        if gov_text:
            lines.append(text(lang, "render.qa.governance", items=gov_text))
    lines.append("")
    for index, (key, mod) in enumerate(inv["modules"].items()):
        if agent and index >= 12:
            lines.append(text(lang, "render.truncated", total=len(inv["modules"])))
            break
        line = "- " + code(key) + " · " + " / ".join(mod["stacks"]) + " — "
        if agent:
            lines.append(line + listing(mod["evidence"] or mod["sources"].values(), lang=lang))
            continue
        lines.append(line + module_summary(mod, lang))
        if "scripts_sha256" in mod:
            lines.append("  <!-- scripts-sha256=" + mod["scripts_sha256"] + " -->")
        if "config_sha256" in mod:
            lines.append("  <!-- config-sha256=" + mod["config_sha256"] + " -->")
        if points := review_points(mod, lang):
            lines.append(text(lang, "render.verify", items=text(lang, "render.verify.sep").join(points)))
    if not inv["modules"]:
        lines.append(text(lang, "render.no_modules"))
    return "\n".join(lines).rstrip()


def block(body: str) -> str:
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"{MARK}start sha256={digest} -->\n{body}\n{END}"


def extract(text_body: str) -> re.Match[str] | None:
    """拒绝不完整、重复或被手工改动的受管区。"""
    if MARK not in text_body:
        return None
    line = r"(?:\r\n|\n)"
    match = re.search("^" + BEGIN.pattern + line + "(.*?)" + line + re.escape(END) + r"(?=\r?$)",
                      text_body, re.M | re.S)
    if (text_body.count(MARK) != 2 or not match
            or match[0].replace("\r\n", "\n") != block(match[2].replace("\r\n", "\n"))):
        raise ValueError(text("zh", "doc.integrity"))
    return match


def region_lang(region: re.Match[str]) -> str:
    return "en" if region[2].startswith(("## Project ", "## Quality ")) else "zh"


def safe(root: Path, rel: str | Path) -> Path:
    """仅允许固定目标，拒绝重定向到项目外的路径与大小写混写。"""
    root = Path(root).resolve(strict=True)
    path = root
    for part in Path(rel).parts:
        if path.is_dir() and any(p.name.casefold() == part.casefold() and p.name != part for p in path.iterdir()):
            raise ValueError(f"{rel} 存在文件名大小写冲突")
        path = path / part
        if os.path.lexists(path) and linked(path):
            raise ValueError(f"{rel} 包含链接或联接点")
    if not path.resolve().is_relative_to(root):
        raise ValueError("目标越过项目根目录")
    if path.exists() and (not path.is_file() or path.stat().st_size > 1000000 or path.stat().st_nlink > 1):
        raise ValueError(f"{rel} 不是可安全更新的普通文件")
    return path


def default_mode() -> int:
    """新文件沿用进程 umask，与普通创建文件的权限一致，而不是临时文件的 0600。"""
    mask = os.umask(0)
    os.umask(mask)
    return 0o666 & ~mask


def replace_file(root: Path, rel: str, before: bytes | None, after: bytes) -> None:
    """同目录原子替换，保存前再检查是否出现并发改动。"""
    path = safe(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(after)
    try:
        if before is None:
            tmp.chmod(default_mode())
            try:
                os.link(tmp, path)
            except OSError as exc:
                if exc.errno not in LINK_FALLBACK_ERRNOS:
                    raise
                safe(root, rel)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                fd = os.open(path, flags, 0o666)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(after)
        else:
            if safe(root, rel).read_bytes() != before:
                raise ValueError(f"{rel} 已变化，请重新预览")
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def adapter_targets(args: argparse.Namespace, root: Path, lang: str) -> dict[str, str | None]:
    if not read(safe(root, ROOT)).strip():
        raise ValueError("需要非空根 AGENTS.md")
    targets: dict[str, str | None] = {}
    for name in dict.fromkeys(args.targets.split(",")):
        if name not in ADAPTERS:
            raise ValueError("未知目标 " + name)
        adapter = ADAPTERS[name]
        if adapter:
            targets[adapter[0]] = COPILOT_TEXT[lang] if name == "copilot" else adapter[1]
        else:
            print(f"{name} 复用 AGENTS.md，请检查宿主发现范围")
    return targets


def planned_document(args: argparse.Namespace, rel: str, old: str, exists: bool, inv: Inventory,
                     lang: str) -> tuple[str, str] | None:
    """返回 (新正文, 预览)。None 表示保持原样。"""
    try:
        region = extract(old)
    except ValueError as err:
        raise ValueError(f"{rel} {err}") from err
    if not exists and args.mode == "update":
        print(rel, "不存在，更新时跳过")
        return None
    if exists and not region and not args.adopt:
        print(rel, "手写文档，保持原样。可人工补丁或明确用 --adopt 追加")
        return None
    doc_lang = region_lang(region) if region and args.lang in (None, "auto") else lang
    preview = block(render(inv, rel, doc_lang))
    newline = "\r\n" if "\r\n" in old else "\n"
    section = preview.replace("\n", newline)
    if region:
        return old[:region.start()] + section + old[region.end():], preview
    intro = old or text(doc_lang, "render.doc.agents" if rel == ROOT else "render.doc.constraints")
    return intro + newline * 2 + section + newline, preview


def plan(args: argparse.Namespace, root: Path, inv: Inventory, lang: str = "zh") -> list[Change]:
    if args.mode == "adapt":
        targets = adapter_targets(args, root, lang)
    else:
        docs = {"agents": (ROOT,), "constraints": (QA,), "both": (ROOT, QA)}
        targets = dict.fromkeys(docs[args.only])
        if QA in targets and args.mode == "generate" and QA not in inv["docs"]:
            inv["docs"].append(QA)
    changes: list[Change] = []
    for rel, adapter in targets.items():
        path = safe(root, rel)
        before = path.read_bytes() if path.exists() else None
        old = before.decode("utf-8-sig") if before else ""
        if "\x00" in old:
            raise ValueError(f"{rel} 不是 UTF-8 文本")
        if adapter:
            if before is not None:
                print(rel, "已有入口，保留并核对" if old.strip() != adapter else "一致")
                continue
            new, preview = adapter + "\n", adapter
        else:
            planned = planned_document(args, rel, old, before is not None, inv, lang)
            if planned is None:
                continue
            new, preview = planned
        after = (b"\xef\xbb\xbf" if before and before.startswith(b"\xef\xbb\xbf") else b"") + new.encode()
        if after == before:
            print(rel, "一致")
        else:
            changes.append((rel, before, after))
            print("\n", rel, " · 新增" if before is None else " · 更新受管区", "\n", preview, sep="")
    return changes


def audit_gates(data: dict[str, Any], lang: str) -> None:
    print(text(lang, "audit.gates"))
    enforcement = {True: "audit.gate.enforced", False: "audit.gate.not_enforced", None: "audit.gate.unknown_enforced"}
    for gate in data["gates"]:
        origin = text(lang, "audit.gate.external" if gate["external"] else "audit.gate.static")
        print("-", gate["id"], f"L{gate['level']}", origin, gate["result"] or text(lang, "audit.gate.unknown_result"),
              text(lang, enforcement[gate["enforced"]]), listing(gate["sources"], lang=lang))
        for note in gate.get("ci_review", []):
            print(text(lang, "audit.gate.review"), code(note["id"]), code(f"{note['source']}:{note['line']}"))


def audit_clues(data: dict[str, Any], lang: str) -> None:
    none = text(lang, "audit.none")
    print(text(lang, "audit.clues"))
    print(text(lang, "audit.ci", items=listing(data["ci"], lang=lang) or none))
    print(text(lang, "audit.configs", items=listing(data["configs"], lang=lang) or text(lang, "audit.configs.none")))
    print(text(lang, "audit.docs", items=listing(data["policy"]["documents"], lang=lang) or none))
    gov = data.get("governance") or {}
    parts = [f"{text(lang, 'audit.gov.' + key)}: {listing(gov[key], 4, lang)}"
             for key in ("ownership", "hooks", "commit", "templates", "security", "env_examples",
                         "agent_guardrails", "adrs") if gov.get(key)]
    joined = text(lang, "audit.governance.sep").join(parts) or text(lang, "audit.governance.none")
    print(text(lang, "audit.governance", items=joined))
    print(text(lang, "audit.native", items=listing(data["native_rules"], lang=lang) or none))
    chain = data["context"]
    print(text(lang, "audit.context", scope=code(chain["scope"])))
    print(text(lang, "audit.context.estimate", bytes=chain["bytes"], budget=chain["budget"]))
    for entry in chain["selected"]:
        suffix = text(lang, "audit.context.over") if entry["over_budget"] else ""
        print(text(lang, "audit.context.entry", path=code(entry["path"]), bytes=entry["bytes"], suffix=suffix))
    if chain["shadowed"]:
        print(text(lang, "audit.context.shadowed", items=listing(chain["shadowed"], lang=lang)))


def audit_modules(data: dict[str, Any], lang: str) -> None:
    for key, mod in data["modules"].items():
        print("\n##", code(key), " / ".join(mod["stacks"]))
        print(text(lang, "audit.module.evidence", items=listing(mod["evidence"] or mod["sources"].values(), lang=lang)))
        print(text(lang, "audit.module.tests", count=mod["test_count"], items=listing(mod["tests"], lang=lang)))
        scripts = listing(mod["commands"], 16, lang) or text(lang, "audit.module.commands.none")
        print(text(lang, "audit.module.commands", items=scripts))
        if mod.get("py_tools"):
            print(text(lang, "audit.module.py_tools", items=listing(mod["py_tools"], lang=lang)))
        if mod.get("presets"):
            print(text(lang, "audit.module.presets", items=listing(mod["presets"], lang=lang)))
        for point in mod["review_points"]:
            print(text(lang, "audit.module.point", point=point))


def audit_architecture(data: dict[str, Any], lang: str) -> None:
    arch = data.get("architecture")
    if not arch:
        return
    graph = arch.get("graph") or {}
    has_any = any(arch.get(k) for k in ("contracts", "migrations", "workspaces", "boundaries", "layer_clues")) or graph.get("nodes")
    if not has_any:
        return
    print(text(lang, "audit.arch"))
    for field, msg_key in (
        ("contracts", "audit.arch.contracts"),
        ("migrations", "audit.arch.migrations"),
        ("workspaces", "audit.arch.workspaces"),
        ("boundaries", "audit.arch.boundaries"),
        ("layer_clues", "audit.arch.layers"),
    ):
        if arch.get(field):
            print(text(lang, msg_key, items=listing(arch[field], 8, lang)))
    if graph.get("files_analyzed"):
        langs = " / ".join(graph.get("languages") or []) or "-"
        print(text(
            lang, "audit.arch.graph",
            langs=langs,
            files=graph["files_analyzed"],
            skipped=graph["files_skipped"],
            nodes=len(graph["nodes"]),
            edges=len(graph["edges"]),
            cycles=len(graph["cycles"]),
        ))
        if graph.get("roots"):
            print(text(lang, "audit.arch.roots", items=listing(graph["roots"], 8, lang)))
        if graph.get("leaves"):
            print(text(lang, "audit.arch.leaves", items=listing(graph["leaves"], 8, lang)))
        if graph.get("fan_in_top"):
            top = text(lang, "list.sep").join(f"{code(name)}({count})" for name, count in graph["fan_in_top"])
            print(text(lang, "audit.arch.fan_in", items=top))
        for cycle in graph.get("cycles", []):
            print(text(lang, "audit.arch.cycles", cycle=" → ".join(map(code, cycle))))


def audit(data: dict[str, Any], lang: str = "zh") -> None:
    print(text(lang, "audit.title"))
    print(text(lang, "audit.version", version=VERSION))
    audit_gates(data, lang)
    if "changes" in data:
        delta = data["changes"]
        print(text(lang, "audit.changes"))
        print(text(lang, "audit.changes.base", base=code(delta["base_commit"]), skipped=delta["skipped"]))
        for rel, status in delta["files"].items():
            print("-", status, code(rel))
    if "comparison" in data:
        print(text(lang, "audit.comparison", **data["comparison"]))
    if "unmatched_exceptions" in data:
        print(text(lang, "audit.unmatched_exceptions", count=data["unmatched_exceptions"]))
    audit_clues(data, lang)
    audit_architecture(data, lang)
    if data["imports"]:
        print(text(lang, "audit.imports"))
        for edge in data["imports"]:
            print("-", code(f"{edge['source']}:{edge['line']}"), "→", code(edge["target"]))
    audit_modules(data, lang)
    print(text(lang, "audit.issues"))
    for item in data["issues"]:
        loc = item["source"] + (f":{item['line']}" if item["line"] else "")
        state = text(lang, "audit.state." + item["state"]) if item.get("state") else ""
        print("-", text(lang, "audit.severity." + item["severity"]), state, code(item["id"]), code(loc),
              code(item["message"]))
        if "exception" in item:
            print(text(lang, "audit.exception", owner=code(item["exception"]["owner"]),
                       expires=item["exception"]["expires"]))
        if item.get("cycle"):
            print("  -", " → ".join(map(code, item["cycle"])))
    if not data["issues"]:
        print(text(lang, "audit.no_issues"))
    report(data["policy"], lang=lang)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version="project-governance " + VERSION)
    sub = parser.add_subparsers(dest="mode", required=True, metavar="mode")

    def command(name: str, summary: str) -> argparse.ArgumentParser:
        child = sub.add_parser(name, help=summary, description=summary, allow_abbrev=False)
        child.add_argument("root", type=Path, help="项目根目录")
        return child

    def check_only(child: argparse.ArgumentParser, summary: str = "存在差异或检查失败时返回非零") -> None:
        child.add_argument("--check", action="store_true", help=summary)

    def write_or_check(child: argparse.ArgumentParser) -> None:
        flags = child.add_mutually_exclusive_group()
        flags.add_argument("--write", action="store_true", help="应用与预览相同的文档计划")
        flags.add_argument("--check", action="store_true", help="存在待写差异时返回 1")

    def strict(child: argparse.ArgumentParser) -> None:
        child.add_argument("--strict", action="store_true", help="将待复核差异、过期规则和未匹配候选行也列为阻断")

    def as_json(child: argparse.ArgumentParser) -> None:
        child.add_argument("--json", action="store_true", help="输出 JSON")

    def lang(child: argparse.ArgumentParser, summary: str) -> None:
        child.add_argument("--lang", choices=["auto", "zh", "en"], help=summary)

    command("scan", "输出模块、命令、治理与安全资产 JSON")

    audit_cmd = command("audit", "静态审计规范、门禁与变更风险")
    check_only(audit_cmd)
    as_json(audit_cmd)
    strict(audit_cmd)
    lang(audit_cmd, "报告与问题文案语言，默认 zh，auto 随项目文档判断")
    audit_cmd.add_argument("--scope", help="估算 Codex 项目指令的相对工作目录，不缩小全仓检查范围")
    audit_cmd.add_argument("--budget", type=int, help="Codex 项目指令字节预算，默认 32768")
    audit_cmd.add_argument("--evidence", type=Path, help="补充外部执行与强制证据 JSON")
    audit_cmd.add_argument("--base", help="比较本地 Git 基准到工作区")
    audit_cmd.add_argument("--changed-only", action="store_true", help="聚焦改动模块，默认基准 HEAD，保留阻断项")
    audit_cmd.add_argument("--baseline", type=Path, help="对照上一次未过滤的审计 JSON")
    audit_cmd.add_argument("--new-only", action="store_true", help="对已记录的普通复核项放行，要求 --baseline --strict --check")
    audit_cmd.add_argument("--exceptions", type=Path, help="加载经审核的限期复核豁免 JSON")

    for name, summary in (("generate", "预览或生成 AGENTS.md 与 CONSTRAINTS.md"),
                          ("update", "刷新已有文档的自动维护区")):
        doc = command(name, summary)
        write_or_check(doc)
        strict(doc)
        lang(doc, "模板语言，默认随项目文档自动判断")
        doc.add_argument("--adopt", action="store_true", help="向未受管的现有文档末尾追加独立区块")
        doc.add_argument("--only", choices=["agents", "constraints", "both"], default="both")

    adapt = command("adapt", "为指定 Agent 复用或补齐入口文件")
    write_or_check(adapt)
    strict(adapt)
    lang(adapt, "入口模板语言，默认随项目文档自动判断")
    adapt.add_argument("--targets", required=True, help="逗号分隔，可选 " + ",".join(ADAPTERS))

    conflicts = command("conflicts", "只读比较已有规范或候选条款")
    check_only(conflicts, "存在规则阻断时返回 3")
    as_json(conflicts)
    strict(conflicts)
    lang(conflicts, "报告语言，默认 zh，auto 随项目文档判断")
    conflicts.add_argument("--candidate", type=Path, help="只读比较拟新增的 Markdown 片段")
    conflicts.add_argument("--target", help="候选拟加入的仓库相对规范路径，默认 AGENTS.md")

    doctor_cmd = command("doctor", "比较运行版本与指定安装目录的必需文件")
    check_only(doctor_cmd)
    as_json(doctor_cmd)

    commits = command("commits", "检查约定式提交标题")
    check_only(commits)
    as_json(commits)
    source = commits.add_mutually_exclusive_group(required=True)
    source.add_argument("--base", help="检查基准到 HEAD 的非合并提交")
    source.add_argument("--message-file", type=Path, help="单条提交消息文件，仅读取标题做检查")
    return parser


def run_audit(args: argparse.Namespace, root: Path, inv: Inventory, policy: dict[str, Any], blocked: bool,
              lang: str, docs: dict[str, str], files: set[str]) -> int:
    scope = directory(root, args.scope or ".")
    arch = architecture.analyze(root, inv, files=files)
    data = audit_data(root, inv, scope, args.budget or BUDGET, extract, render, review_points, commands,
                      policy=policy, docs=dict(docs), files=files, lang=lang, arch=arch)
    data.update(tool_version=VERSION, policy=policy)
    evidence = baseline.load_json(args.evidence) if args.evidence else None
    data["gates"] = gates.assess(root, inv, policy, evidence)
    for gate in data["gates"]:
        if gate["result"] == "failed":
            data["issues"].append(baseline.gate_failure(gate["id"], lang))
    if args.base is not None or args.changed_only:
        data["changes"] = history.changes(root, args.base if args.base is not None else "HEAD", data["issues"],
                                          files=files, lang=lang)
    prior = baseline.load_json(args.baseline) if args.baseline else None
    waivers = baseline.load_json(args.exceptions) if args.exceptions else None
    baseline.annotate(data, prior, waivers, lang=lang)
    for issue in data["issues"]:
        known = args.new_only and issue["state"] == "existing" and issue["id"] in baseline.WAIVABLE
        issue["blocking"] = issue["level"] == "error" or (args.strict and "exception" not in issue and not known)
    status = 3 if blocked else int(any(item["blocking"] for item in data["issues"]))
    data["check_exit_code"] = status
    if args.changed_only:
        baseline.filter_changed(data)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        audit(data, lang)
    return status if args.check else 0


def diagnostics(args: argparse.Namespace, root: Path) -> int:
    if args.mode == "doctor":
        data = doctor(root)
    else:
        data = history.commits(root, args.base, read(args.message_file) if args.message_file else None)
    data.update(schema_version=1, tool_version=VERSION)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("project-governance", VERSION)
        for key, value in data.items():
            print("-", key, value)
    return int(data["check_exit_code"]) if args.check else 0


def validate(args: argparse.Namespace, parser: argparse.ArgumentParser) -> None:
    """子命令已限定可用参数，这里只校验参数之间的依赖。"""
    if args.budget is not None and args.budget <= 0:
        parser.error("--budget 必须是正整数")
    if args.new_only and not (args.baseline and args.strict and args.check):
        parser.error("--new-only 需要 audit --baseline --strict --check")
    if args.strict and not (args.check or args.write):
        parser.error("--strict 需要 --check 或 --write")
    if args.target and not args.candidate:
        parser.error("--target 需要 --candidate")


def load_candidate(args: argparse.Namespace, root: Path, parser: argparse.ArgumentParser) -> tuple[str, str] | None:
    if not args.candidate:
        return None
    path = Path(args.target or ROOT)
    if path.anchor or ".." in path.parts or path.name not in INFO:
        parser.error("--target 必须是当前项目内的规范相对路径")
    safe(root, path)
    body = read(args.candidate)
    if not body.strip():
        parser.error("候选片段为空")
    return path.as_posix(), body


def resolve_lang(args: argparse.Namespace, root: Path) -> str:
    """生成类命令默认随项目文档判断；报告类命令默认中文以保持既有输出。"""
    if args.lang in ("zh", "en"):
        return str(args.lang)
    if args.lang is None and args.mode in ("audit", "conflicts"):
        return "zh"
    return detect_lang(root)


def adapter_cycles(root: Path, inv: Inventory, docs: dict[str, str], changes: list[Change]) -> bool:
    overlay = {name: new.decode("utf-8-sig") for name, _, new in changes}
    findings, _ = inspect_links(root, {**docs, **overlay})
    blocked = False
    for item in findings:
        if set(item.get("cycle", [])) & overlay.keys():
            print("入口会引入循环导入：", " → ".join(map(code, item["cycle"])))
            blocked = True
    return blocked


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    for key, value in DEFAULTS.items():
        if not hasattr(args, key):
            setattr(args, key, value)
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        parser.error("项目路径必须为目录")
    validate(args, parser)
    if args.mode in ("commits", "doctor"):
        return diagnostics(args, root)
    candidate = load_candidate(args, root, parser)
    notes: list[str] = []
    files = paths(root, notes)
    inv = scan(root, files=files, notes=notes)
    inv.update(tool_version=VERSION, schema_version=1)
    if args.mode == "scan":
        inv["architecture"] = architecture.analyze(root, inv, files=files)
        print(json.dumps(inv, indent=2, ensure_ascii=False))
        return 0
    lang = resolve_lang(args, root)
    changes: list[Change] = []
    if not args.json and inv["notes"] and args.mode != "audit":
        print("待确认", json.dumps(inv["notes"], ensure_ascii=False))
    if args.mode in ("generate", "update", "adapt"):
        changes = plan(args, root, inv, lang)
    docs = {rel: read(root / rel) for rel in inv["docs"] if (root / rel).exists()}
    result = inspect(root, inv, changes, candidate, docs=docs, lang=lang)
    result.update(tool_version=VERSION, schema_version=1)
    blocked = bool(result["counts"]["conflict"] or (args.strict and (
        result["counts"]["review"] or result["unmatched_candidate_lines"] or result.get("expired"))))
    if args.mode == "audit":
        return run_audit(args, root, inv, result, blocked, lang, docs, files)
    report(result, args.json, lang)
    if args.mode == "adapt" and changes and adapter_cycles(root, inv, docs, changes):
        blocked = True
    if blocked and (args.check or args.write):
        if not args.json:
            print("规范检查未通过，本次未写入任何文件。", file=sys.stderr)
        return 3
    if args.write:
        for rel, old, new in changes:
            replace_file(root, rel, old, new)
            print("已写入", rel)
    return int(bool(changes) and args.check)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as error:
        print("无法完成，请核对已输出的文件状态：", error, file=sys.stderr)
        sys.exit(2)
