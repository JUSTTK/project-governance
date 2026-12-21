"""检查仓库内的规则入口与文档引用，不执行项目代码或加载用户配置。"""
from pathlib import Path, PurePosixPath
import re
from urllib.parse import unquote

from inventory import IGNORE, linked, read

BUDGET = 32 * 1024
ENTRY = {"CLAUDE.md", "GEMINI.md"}
LINK = re.compile(r"\]\(([^()\n]+?\.md)(?:#[^)]*)?\)", re.I)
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


def references(body):
    """仅处理独占一行的 @导入和普通 Markdown 链接。排除围栏、行内代码和注释。"""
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
            yield n, "link", unquote(match[1])


def resolve(root, source, value):
    """只在仓库内逐段检查。外部路径、链接、隐藏目录和依赖不跟读。"""
    if not value or value.startswith(("~", "/", "\\")) or ":" in value or "\x00" in value:
        return None
    parts = list(PurePosixPath(source).parent.parts)
    for part in PurePosixPath(value.replace("\\", "/")).parts:
        if part == "..":
            if not parts:
                return None
            parts.pop()
        else:
            if part.startswith(".") or part in IGNORE:
                return None
            parts.append(part)
    path = root
    for part in parts:
        path /= part
        if path.exists() and linked(path):
            return None
    return "/".join(parts)


def inspect_links(root, docs):
    """普通互链不是循环导入。仅从 Agent 导入入口向下追踪。"""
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
            if target not in docs and not (root / target).is_file():
                issues.append(finding("ref.missing", source, "本地 Markdown 目标不存在，修正相对路径或移除失效引用。", n, "error"))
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
                    docs[target] = read(root / target)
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


def audit_data(root, inv, scope, budget, extract, render, review_points, commands):
    docs = {rel: read(root / rel) for rel in inv["docs"]}
    issues = [finding("scan.note", ".", note) for note in inv["notes"]]
    chain = context(root, docs, scope, budget, issues)
    for rel, body in docs.items():
        if not body.strip():
            issues.append(finding("doc.empty", rel, "空文档，确认此入口是否仍需要。"))
        try:
            region = extract(body)
        except ValueError as exc:
            issues.append(finding("doc.integrity", rel, str(exc), level="error"))
            continue
        if region and rel in ("AGENTS.md", "CONSTRAINTS.md"):
            if region[2].replace("\r\n", "\n") != render(inv, rel):
                issues.append(finding("doc.drift", rel, "受管事实已变化，先运行 update 预览。", level="error"))
    links, imports = inspect_links(root, docs)
    issues.extend(links)
    modules = {}
    for key, mod in inv["modules"].items():
        modules[key] = dict(mod, commands=commands(mod), review_points=review_points(mod))
        if not mod["test_count"]:
            issues.append(finding("test.unknown", key, "未匹配常见测试路径，核实跨模块测试和测试发现配置。"))
    if not modules:
        issues.append(finding("module.unknown", ".", "没有识别到支持的模块，核实扫描范围。"))
    if not inv["ci"]:
        issues.append(finding("ci.unknown", ".", "未发现常见 CI 入口，核对外部流水线。"))
    return {"schema_version": 1, "static_only": True, "context": chain, "imports": imports,
            "native_rules": inv["native_rules"], "ci": inv["ci"], "configs": inv["configs"],
            "modules": modules, "issues": issues}
