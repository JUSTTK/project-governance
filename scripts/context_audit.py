"""检查仓库内的规则入口、上下文健康度、原生规则头与文档引用，不执行项目代码或加载用户配置。"""
import hashlib
import re
from collections.abc import Callable, Iterator
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote

from findings import finding
from inventory import IGNORE, linked, read, scan
from messages import text
from yaml_text import uncomment

BUDGET = 32 * 1024
LINE_LIMIT = 250
MULTI_ENTRY_LINES = 20
ENTRY = {"CLAUDE.md", "GEMINI.md"}
ROOT_ENTRIES = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"}
SAFE_ROOT_DOTFILES = {
    ".editorconfig", ".gitattributes", ".pre-commit-config.yaml", ".pre-commit-config.yml",
    ".gitleaks.toml", ".lefthook.yml", ".env.example", ".env.sample", ".env.template", ".env.schema",
}
LINK = re.compile(r"(!?)\[[^\]\n]*\]\(([^()\n]+?)\)")
IMPORT = re.compile(r"^@((?:\\ |[^\s])+?\.md)$", re.I)


def directory(root: Path, raw: str) -> PurePosixPath:
    """作用域只能是项目内实际存在的目录，不能借助链接跳转。"""
    where = Path(raw)
    if where.anchor or ".." in where.parts:
        raise ValueError("--scope 需要仓库内相对目录")
    path = root
    for part in where.parts:
        path /= part
        if not path.is_dir() or linked(path):
            raise ValueError("--scope 不存在或经过链接")
    return PurePosixPath(where.as_posix())


def context(root: Path, docs: dict[str, str], scope: PurePosixPath, budget: int,
            issues: list[dict[str, Any]], lang: str = "zh") -> dict[str, Any]:
    selected: list[dict[str, Any]] = []
    shadowed: list[str] = []
    total = 0
    for base in (*reversed(scope.parents), scope):
        names = [str(base / name) for name in ("AGENTS.override.md", "AGENTS.md")]
        active = [n for n in names if n in docs and docs[n].strip()]
        if not active:
            continue
        rel = active[0]
        size = (root / rel).stat().st_size
        selected.append({"path": rel, "bytes": size, "over_budget": total + size > budget})
        total += size
        if len(active) > 1:
            shadowed.append(active[1])
    first = next((item for item in selected if item["over_budget"]), None)
    if first:
        issues.append(finding("context.budget", first["path"],
                              text(lang, "context.budget", total=total, budget=budget)))
    if not selected:
        issues.append(finding("context.missing", str(scope), text(lang, "context.missing")))
    return {"scope": str(scope), "selected": selected, "shadowed": shadowed,
            "bytes": total, "budget": budget, "project_only": True}


def inspect_doc_health(docs: dict[str, str], issues: list[dict[str, Any]], lang: str = "zh") -> None:
    """检查根指令长度膨胀与多宿主独立维护导致的漂移风险。"""
    has_root_agents = bool(docs.get("AGENTS.md", "").strip())
    for rel, body in sorted(docs.items()):
        if rel not in ROOT_ENTRIES:
            continue
        nonempty = sum(1 for line in body.splitlines() if line.strip())
        if nonempty > LINE_LIMIT:
            issues.append(finding("context.bloat", rel,
                                  text(lang, "context.bloat", lines=nonempty, limit=LINE_LIMIT)))
        if has_root_agents and rel in {"CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"}:
            if nonempty >= MULTI_ENTRY_LINES and "agents.md" not in body.lower():
                issues.append(finding("context.multi_entry", rel, text(lang, "context.multi_entry")))


def _metadata_value(raw: str, key: str) -> bool:
    # Only the small scalar/list subset used by host metadata is recognized.
    value = uncomment(raw)
    if key == "alwaysApply":
        return value.lower() in {"true", "false"}
    if value.startswith("[") and value.endswith("]"):
        # A flat list only. Nested collections cannot be path patterns.
        parts = value[1:-1].split(",")
        return key in {"paths", "globs"} and any(
            _metadata_value(item, "pattern") for item in parts if not item.lstrip().startswith("[")
        )
    if not value or value.lower() in {"null", "~", "{}", "true", "false", "|", ">"}:
        return False
    if value[0] in "\"'":
        return len(value) > 1 and value[0] == value[-1] and bool(value[1:-1].strip())
    return not value.startswith(("[", "{"))


def parse_frontmatter(body: str) -> dict[str, bool] | bool | None:
    """仅提取 YAML frontmatter 的顶层键及是否非空，不输出原文。"""
    lines = body.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    end = None
    for idx in range(1, min(len(lines), 120)):
        if lines[idx].strip() == "---":
            end = idx
            break
    if end is None:
        return False
    keys: dict[str, bool] = {}
    current: str | None = None
    for raw in lines[1:end]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw.startswith((" ", "\t")):
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:(.*)$", raw)
            if m:
                current = m[1]
                keys[current] = _metadata_value(m[2], current)
            else:
                current = None
        elif current in ("paths", "globs") and stripped.startswith("-"):
            keys[current] |= _metadata_value(stripped[1:], current)
    return keys


def inspect_native_frontmatter(root: Path, native_paths: list[str], issues: list[dict[str, Any]],
                               lang: str = "zh") -> None:
    """校验宿主路径规则的 frontmatter 元数据完整性，避免规则静默失效。"""
    for rel in native_paths:
        is_cursor = rel.startswith(".cursor/rules/") and rel.endswith(".mdc")
        is_copilot = rel.startswith(".github/instructions/") and rel.endswith(".instructions.md")
        is_claude_rule = rel.startswith(".claude/rules/") and rel.endswith(".md")
        if not (is_cursor or is_copilot or is_claude_rule):
            continue
        try:
            body = read(root / rel)
        except (OSError, ValueError):
            issues.append(finding("native.unreadable", rel, text(lang, "native.unreadable")))
            continue
        fm = parse_frontmatter(body)
        if is_cursor:
            if not isinstance(fm, dict) or not any(fm.get(k) for k in ("description", "globs", "alwaysApply")):
                issues.append(finding("native.frontmatter", rel, text(lang, "native.frontmatter.cursor")))
        elif is_copilot:
            if not isinstance(fm, dict) or not fm.get("applyTo"):
                issues.append(finding("native.frontmatter", rel, text(lang, "native.frontmatter.copilot")))
        elif is_claude_rule:
            if fm is False or (isinstance(fm, dict) and "paths" in fm and not fm["paths"]):
                issues.append(finding("native.frontmatter", rel, text(lang, "native.frontmatter.claude")))


def references(body: str) -> Iterator[tuple[int, str, str]]:
    """仅处理独占一行的 @导入和普通 Markdown 链接。排除围栏、行内代码、图片和注释。"""
    fence: str | None = None
    comment = False
    for n, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", line):
                fence = None
            continue
        if comment:
            comment = "-->" not in line
            continue
        if line.startswith("<!--"):
            comment = "-->" not in line
            continue
        if mark := re.match(r"^(`{3,}|~{3,})", line):
            fence = mark[1]
            continue
        if raw.startswith(("    ", "\t")) or line.startswith(">"):
            continue
        line = re.sub(r"`+[^`]*`+", "", line)
        if m := IMPORT.fullmatch(line):
            yield n, "import", m[1].replace("\\ ", " ")
        for match in LINK.finditer(line):
            if match[1] == "!":
                continue
            target = re.split(r'\s+(?=["\'])', match[2].strip(), maxsplit=1)[0]
            target = target.split("#", 1)[0].split("?", 1)[0].strip()
            if not target:
                continue
            yield n, "link", unquote(target)


def resolve(root: Path, source: str, value: str) -> str | None:
    """只在仓库内逐段检查。外部路径、链接、敏感隐藏目录和依赖不跟读。"""
    if not value or value.startswith(("~", "/", "\\")) or ":" in value or "\x00" in value:
        return None
    parts = list(PurePosixPath(source).parent.parts)
    for part in PurePosixPath(value.replace("\\", "/")).parts:
        if part == ".":
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
            continue
        if part in IGNORE:
            return None
        if part.startswith("."):
            is_github_dir = not parts and part == ".github"
            is_safe_dotfile = not parts and part.lower() in SAFE_ROOT_DOTFILES
            if not (is_github_dir or is_safe_dotfile):
                return None
        if parts == [".github"] and part == "skills":
            return None
        parts.append(part)
    if not parts:
        return None
    path = root
    for part in parts:
        path /= part
        if path.exists() and linked(path):
            return None
    return "/".join(parts)


def inspect_links(root: Path, docs: dict[str, str], lang: str = "zh") -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """普通互链不是循环导入。仅从 Agent 导入入口向下追踪，同时验活本地相对路径链接。"""
    issues: list[dict[str, Any]] = []
    imports: list[dict[str, Any]] = []
    visited: set[str] = set()
    extra = 0
    active: list[str] = []
    limit = 200

    def visit(source: str, follow: bool = True) -> None:
        nonlocal extra
        if source in visited:
            return
        visited.add(source)
        active.append(source)
        for n, kind, value in references(docs[source]):
            if kind == "import" and not follow:
                continue
            if kind == "link" and re.match(r"^[a-z][a-z0-9+.-]*:|^//", value, re.I):
                continue
            target = resolve(root, source, value)
            if not target:
                ref_hash = hashlib.sha256(f"{kind}:{value}".encode()).hexdigest()
                issues.append(finding("ref.unverified", source, text(lang, "ref.unverified"), n, key=ref_hash))
                continue
            target_path = root / target
            is_md = target.lower().endswith(".md")
            exists = (target in docs or target_path.is_file()) if (kind == "import" or is_md) else target_path.exists()
            if not exists:
                msg_key = "ref.missing.md" if (kind == "import" or is_md) else "ref.missing.path"
                issues.append(finding("ref.missing", source, text(lang, msg_key), n, "error", key=f"{kind}:{target}"))
                continue
            if kind != "import":
                continue
            imports.append({"source": source, "line": n, "target": target})
            if target in active:
                cycle = active[active.index(target):] + [target]
                item = finding("ref.cycle", source, text(lang, "ref.cycle"), n, "error", key="->".join(cycle))
                issues.append(dict(item, cycle=cycle))
                continue
            if len(active) >= 16 or (target not in docs and extra >= limit):
                issues.append(finding("ref.limit", source, text(lang, "ref.limit"), n, key=f"{kind}:{target}"))
                continue
            if target not in docs:
                extra += 1
                try:
                    docs[target] = read(target_path)
                except (OSError, ValueError):
                    issues.append(finding("ref.unreadable", source, text(lang, "ref.unreadable"), n, key=f"{kind}:{target}"))
                    continue
            visit(target)
        active.pop()

    original = sorted(docs)
    for source in original:
        if PurePosixPath(source).name in ENTRY:
            visit(source)
    for source in original:
        visit(source, False)
    return issues, imports


def _sub_files(files: set[str], base: str) -> set[str]:
    prefix = base + "/"
    return {
        rel[len(prefix):] for rel in files
        if rel.startswith(prefix)
        and not rel[len(prefix):].startswith((".github/skills/", ".husky/_/"))
    }


def audit_data(
    root: Path,
    inv: dict[str, Any],
    scope: PurePosixPath,
    budget: int,
    extract: Callable[[str], re.Match[str] | None],
    render: Callable[[dict[str, Any], str, str], str],
    review_points: Callable[[dict[str, Any], str], list[str]],
    commands: Callable[[dict[str, Any]], list[str]],
    policy: dict[str, Any] | None = None,
    docs: dict[str, str] | None = None,
    files: set[str] | None = None,
    lang: str = "zh",
    arch: dict[str, Any] | None = None,
) -> dict[str, Any]:
    docs = {rel: read(root / rel) for rel in inv["docs"]} if docs is None else dict(docs)
    issues = [finding("scan.note", ".", note, key=note) for note in inv["notes"]]
    chain = context(root, docs, scope, budget, issues, lang)
    inspect_doc_health(docs, issues, lang)
    inspect_native_frontmatter(root, inv["native_rules"], issues, lang)
    inventories: dict[str, dict[str, Any]] = {".": inv}
    for rel, body in docs.items():
        if not body.strip():
            issues.append(finding("doc.empty", rel, text(lang, "doc.empty")))
        try:
            region = extract(body)
        except ValueError:
            issues.append(finding("doc.integrity", rel, text(lang, "doc.integrity"), level="error"))
            continue
        target = PurePosixPath(rel)
        if region and target.name in ("AGENTS.md", "CONSTRAINTS.md"):
            # generate 子目录时以该目录为扫描根，复用已扫描文件集避免重复遍历。
            base = str(target.parent)
            if base not in inventories:
                sub = _sub_files(files, base) if files is not None else None
                inventories[base] = scan(root / base, files=sub, notes=[])
            block_lang = "en" if region[2].startswith(("## Project ", "## Quality ")) else "zh"
            if region[2].replace("\r\n", "\n") != render(inventories[base], target.name, block_lang):
                issues.append(finding("doc.drift", rel, text(lang, "doc.drift"), level="error"))
    links, imports = inspect_links(root, docs, lang)
    issues.extend(links)
    for guardrail in inv.get("governance", {}).get("agent_guardrails", []):
        issues.append(finding("guardrail.review", guardrail, text(lang, "guardrail.review")))
    if policy:
        for item in policy.get("expired", []):
            owner = f" ({item['owner']})" if item.get("owner") else ""
            issues.append(finding(
                "policy.expired",
                item["source"],
                text(lang, "policy.expired", key=item["key"], value=item["value"],
                     expires=item["expires"], owner=owner),
                item["line"],
                key=f"{item['key']}={item['value']}@{item['expires']}",
            ))
    modules: dict[str, dict[str, Any]] = {}
    for key, mod in inv["modules"].items():
        modules[key] = dict(mod, commands=commands(mod), review_points=review_points(mod, lang))
        if not mod["test_count"]:
            issues.append(finding("test.unknown", key, text(lang, "test.unknown")))
    if not modules:
        issues.append(finding("module.unknown", ".", text(lang, "module.unknown")))
    if not inv["ci"]:
        issues.append(finding("ci.unknown", ".", text(lang, "ci.unknown")))
    if arch:
        graph = arch["graph"]
        if graph.get("incomplete"):
            issues.append(finding("arch.incomplete", ".", text(lang, "arch.incomplete")))
        for group in graph.pop("cycle_groups", []):
            item = finding("arch.cycle", group["source"], text(lang, "arch.cycle"))
            issues.append(dict(item, cycle=group["cycle"], view=group["view"], _edges=group["edges"]))
    result: dict[str, Any] = {
        "schema_version": 2,
        "static_only": True,
        "context": chain,
        "imports": imports,
        "native_rules": inv["native_rules"],
        "ci": inv["ci"],
        "configs": inv["configs"],
        "governance": inv.get("governance", {}),
        "modules": modules,
        "issues": issues,
    }
    if arch is not None:
        result["architecture"] = arch
    if "ci_sha256" in inv:
        result["ci_sha256"] = inv["ci_sha256"]
    return result
