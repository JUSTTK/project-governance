"""检查仓库内的规则入口、上下文健康度、原生规则头与文档引用，不执行项目代码或加载用户配置。"""
import re
from pathlib import Path, PurePosixPath
from urllib.parse import unquote

from inventory import IGNORE, linked, read, scan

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


def finding(kind, source, message, line=0, level="review"):
    return {"id": kind, "level": level, "source": source, "line": line, "message": message}


def directory(root, raw):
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


def context(root, docs, scope, budget, issues):
    selected, shadowed = [], []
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
                              f"目录链合计 {total} 字节，超过估算预算 {budget}。拆出细则并核实宿主配置。"))
    if not selected:
        issues.append(finding("context.missing", str(scope), "没有匹配项目指令，核对其他文件名或宿主入口。"))
    return {"scope": str(scope), "selected": selected, "shadowed": shadowed,
            "bytes": total, "budget": budget, "project_only": True}


def inspect_doc_health(docs, issues):
    """检查根指令长度膨胀与多宿主独立维护导致的漂移风险。"""
    has_root_agents = bool(docs.get("AGENTS.md", "").strip())
    for rel, body in sorted(docs.items()):
        if rel not in ROOT_ENTRIES:
            continue
        nonempty = sum(1 for line in body.splitlines() if line.strip())
        if nonempty > LINE_LIMIT:
            issues.append(finding(
                "context.bloat",
                rel,
                f"根指令含 {nonempty} 行非空内容，超过建议上限 {LINE_LIMIT} 行，易引发注意力稀释；建议保留核心索引并将细则拆至按需文档。",
            ))
        if has_root_agents and rel in {"CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"}:
            if nonempty >= MULTI_ENTRY_LINES and "agents.md" not in body.lower():
                issues.append(finding(
                    "context.multi_entry",
                    rel,
                    "多宿主入口维护较长独立正文且未引用 AGENTS.md，易产生规则漂移；建议复用根 AGENTS.md 并仅补宿主差异。",
                ))


def parse_frontmatter(body):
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
    keys = {}
    current = None
    for raw in lines[1:end]:
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not raw.startswith((" ", "\t")):
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*)\s*:(.*)$", raw)
            if m:
                current = m[1]
                keys[current] = bool(m[2].strip())
            else:
                current = None
        elif current and stripped.startswith("-"):
            keys[current] = True
    return keys


def inspect_native_frontmatter(root, native_paths, issues):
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
            issues.append(finding("native.unreadable", rel, "宿主规则文件无法安全读取，请核对编码和大小。"))
            continue
        fm = parse_frontmatter(body)
        if is_cursor:
            if not isinstance(fm, dict) or not (set(fm) & {"description", "globs", "alwaysApply"}):
                issues.append(finding(
                    "native.frontmatter",
                    rel,
                    "Cursor .mdc 规则缺少有效的 frontmatter（description/globs/alwaysApply），可能无法按预期生效。",
                ))
        elif is_copilot:
            if not isinstance(fm, dict) or not fm.get("applyTo"):
                issues.append(finding(
                    "native.frontmatter",
                    rel,
                    "Copilot 局部指令缺少 frontmatter 中的 applyTo 字段，可能不会按路径匹配生效。",
                ))
        elif is_claude_rule:
            if fm is False or (isinstance(fm, dict) and "paths" in fm and not fm["paths"]):
                issues.append(finding(
                    "native.frontmatter",
                    rel,
                    "Claude 路径规则的 frontmatter 未闭合或 paths 字段为空，请核对语法。",
                ))


def references(body):
    """仅处理独占一行的 @导入和普通 Markdown 链接。排除围栏、行内代码、图片和注释。"""
    fence = None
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


def resolve(root, source, value):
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


def inspect_links(root, docs):
    """普通互链不是循环导入。仅从 Agent 导入入口向下追踪，同时验活本地相对路径链接。"""
    issues, imports, visited = [], [], set()
    extra = 0
    active = []
    limit = 200

    def visit(source, follow=True):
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
                issues.append(finding("ref.unverified", source, "未跟读外部路径、链接或排除目录，请人工核实。", n))
                continue
            target_path = root / target
            is_md = target.lower().endswith(".md")
            exists = (target in docs or target_path.is_file()) if (kind == "import" or is_md) else target_path.exists()
            if not exists:
                msg = "本地 Markdown 目标不存在，修正相对路径或移除失效引用。" if (kind == "import" or is_md) else "本地引用路径不存在，修正相对路径或移除失效链接。"
                issues.append(finding("ref.missing", source, msg, n, "error"))
                continue
            if kind != "import":
                continue
            imports.append({"source": source, "line": n, "target": target})
            if target in active:
                cycle = active[active.index(target):] + [target]
                item = finding("ref.cycle", source, "循环导入，请保留单向引用。", n, "error")
                issues.append(dict(item, cycle=cycle))
                continue
            if len(active) >= 16 or (target not in docs and extra >= limit):
                issues.append(finding("ref.limit", source, "达到导入追踪上限，需单独核对。", n))
                continue
            if target not in docs:
                extra += 1
                try:
                    docs[target] = read(target_path)
                except (OSError, ValueError):
                    issues.append(finding("ref.unreadable", source, "导入目标无法安全读取，核对大小和编码。", n))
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


def audit_data(root, inv, scope, budget, extract, render, review_points, commands, policy=None):
    docs = {rel: read(root / rel) for rel in inv["docs"]}
    issues = [finding("scan.note", ".", note) for note in inv["notes"]]
    chain = context(root, docs, scope, budget, issues)
    inspect_doc_health(docs, issues)
    inspect_native_frontmatter(root, inv["native_rules"], issues)
    inventories = {".": inv}
    for rel, body in docs.items():
        if not body.strip():
            issues.append(finding("doc.empty", rel, "空文档，确认此入口是否仍需要。"))
        try:
            region = extract(body)
        except ValueError as exc:
            issues.append(finding("doc.integrity", rel, str(exc), level="error"))
            continue
        target = PurePosixPath(rel)
        if region and target.name in ("AGENTS.md", "CONSTRAINTS.md"):
            # generate 子目录时以该目录为扫描根，重新推导时保持相同语义。
            base = str(target.parent)
            if base not in inventories:
                inventories[base] = scan(root / base)
            block_lang = "en" if region[2].startswith(("## Project ", "## Quality ")) else "zh"
            if region[2].replace("\r\n", "\n") != render(inventories[base], target.name, block_lang):
                issues.append(finding("doc.drift", rel, "受管事实已变化，请以文档所在目录为根预览 update。", level="error"))
    links, imports = inspect_links(root, docs)
    issues.extend(links)
    for guardrail in inv.get("governance", {}).get("agent_guardrails", []):
        issues.append(finding(
            "guardrail.review",
            guardrail,
            "检测到项目级 Agent 护栏或 MCP 配置文件，请人工核对 hooks、权限边界与外部工具风险。",
        ))
    if policy:
        for item in policy.get("expired", []):
            owner = f" ({item['owner']})" if item.get("owner") else ""
            issues.append(finding(
                "policy.expired",
                item["source"],
                f"规则 {item['key']}={item['value']} 已于 {item['expires']} 过期{owner}，请复核是否延期或移除。",
                item["line"],
            ))
    modules = {}
    for key, mod in inv["modules"].items():
        modules[key] = dict(mod, commands=commands(mod), review_points=review_points(mod))
        if not mod["test_count"]:
            issues.append(finding("test.unknown", key, "未匹配常见测试路径，核实跨模块测试和测试发现配置。"))
    if not modules:
        issues.append(finding("module.unknown", ".", "没有识别到支持的模块，核实扫描范围。"))
    if not inv["ci"]:
        issues.append(finding("ci.unknown", ".", "未发现常见 CI 入口，核对外部流水线。"))
    result = {
        "schema_version": 1,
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
    if "ci_sha256" in inv:
        result["ci_sha256"] = inv["ci_sha256"]
    return result
