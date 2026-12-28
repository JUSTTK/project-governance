"""仅显式请求时读取本地 Git 对象。不检出代码，也不运行目标仓库的过滤器。"""
import ast
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tokenize
from collections import Counter
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from findings import finding
from inventory import AGENT_GUARDRAIL_PATHS, IGNORE, MAX_BYTES, is_ci_file, is_test_file, linked, paths
from messages import text

SUBJECT = re.compile(r"(?P<type>[a-zA-Z][\w-]*)(?:\([^\r\n()]+\))?(?P<breaking>!)?: \S.*")
SKIP = re.compile(
    r"@\s*(?:unittest\.)?skip(?:If|Unless)?\b|(?:self\.skipTest|pytest\.skip)\s*\(|pytest\.mark\.skip(?:if)?\b|"
    r"@Disabled\b|@Ignore\b|(?:it|describe|test)\.skip\b|t\.Skip(?:f|Now)?\("
)
ASSERT = re.compile(r"\b(?:assert\w*|expect|require)\b")
BYPASS = re.compile(
    r"\|\|\s*(?:true\b|exit\s+0\b|:)|--passWithNoTests\b|"
    r"continue-on-error:\s*true\b|allow_failure:\s*true\b|continueOnError:\s*true\b"
)
SUPPRESS = re.compile(r"#\s*(?:noqa|type:\s*ignore)|@ts-(?:ignore|nocheck)|//\s*nolint|eslint-disable")
SOURCE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rs", ".java", ".kt",
          ".c", ".cpp", ".cc", ".cxx", ".vue"}
DEP_MANIFEST_NAMES = {"package.json", "pyproject.toml", "go.mod", "Cargo.toml", "pom.xml",
                      "build.gradle", "build.gradle.kts", "libs.versions.toml"}
REQ_TXT = re.compile(r"^requirements(?:[._-][\w.-]+)?\.txt$", re.I)
GRADLE_DEP = re.compile(
    r"^\s*(?:implementation|api|compileOnly|runtimeOnly|testImplementation|testRuntimeOnly|"
    r"kapt|ksp|classpath)\s*[\(\s]",
)
POM_DEP = re.compile(r"<dependency\b[^>]*>(.*?)</dependency>", re.S)


def _git_error(exc: OSError | subprocess.SubprocessError) -> str:
    """将常见 Git 故障归类为受控提示，绝不回显原始 stderr 或仓库路径。"""
    if isinstance(exc, subprocess.TimeoutExpired):
        return "读取本地 Git 对象超时，请核对仓库规模与磁盘状态"
    if isinstance(exc, subprocess.CalledProcessError):
        raw = (exc.stderr or b"").decode("utf-8", "ignore").lower()
        if "dubious ownership" in raw or "safe.directory" in raw:
            return ("Git 因目录所有权不一致拒绝访问（已隔离全局配置，safe.directory 不生效）；"
                    "容器或跨用户场景请确认目录属主一致后再运行")
        if "not a git repository" in raw:
            return "目标路径不是有效的 Git 仓库"
        if any(token in raw for token in ("unknown revision", "not a valid object name",
                                          "ambiguous argument", "needed a single revision")):
            return "无法解析指定的 Git 基准引用，请核对分支、标签或提交在本地是否存在（浅克隆需先补齐历史）"
    return "无法读取本地 Git 对象，请核对仓库、基准引用及历史完整性"


def git(root: Path, *args: str, stdin_bytes: bytes | None = None) -> bytes:
    # 只查本机对象，不调用 diff、checkout、项目过滤器、fsmonitor 或网络。
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    binary = shutil.which("git.exe" if os.name == "nt" else "git")
    if not binary or Path(binary).resolve().is_relative_to(root):
        raise ValueError("需要仓库外的 Git 可执行文件")
    command = [binary, "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(root), *args]
    try:
        if stdin_bytes is None:
            return subprocess.run(command, check=True, env=env, capture_output=True,
                                  stdin=subprocess.DEVNULL, timeout=30).stdout
        return subprocess.run(command, check=True, env=env, capture_output=True,
                              input=stdin_bytes, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(_git_error(exc)) from None


def read_blobs(root: Path, oids: list[str]) -> dict[str, bytes]:
    """用单次 git cat-file --batch 批量读取多个历史对象，减少逐文件子进程开销。"""
    unique = list(dict.fromkeys(oid for oid in oids if oid))
    if not unique:
        return {}
    raw = git(root, "cat-file", "--batch", stdin_bytes=("\n".join(unique) + "\n").encode("ascii"))
    blobs: dict[str, bytes] = {}
    pos, total = 0, len(raw)
    while pos < total:
        nl = raw.find(b"\n", pos)
        if nl == -1:
            break
        header = raw[pos:nl].decode("ascii", "replace").split()
        pos = nl + 1
        if len(header) == 3 and header[1] == "blob":
            size = int(header[2])
            blobs[header[0]] = raw[pos:pos + size]
            pos += size + 1
        elif len(header) >= 2 and header[1] == "missing":
            continue
        elif len(header) == 3 and header[2].isdigit():
            pos += int(header[2]) + 1
        else:
            break
    return blobs


def revision(root: Path, ref: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./~^-]{0,254}", ref) or ".." in ref:
        raise ValueError("--base 仅支持本地分支、标签、提交或祖先引用")
    if git(root, "rev-parse", "--show-prefix").strip() or not (root / ".git").exists():
        raise ValueError("Git 比较需指定仓库根目录")
    oid = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
        raise ValueError("无法确认基准提交")
    return oid.decode("ascii")


def commits(root: Path, base: str | None = None, message: str | None = None,
            types: str | None = None) -> dict[str, Any]:
    allowed = None if types is None else {part.strip() for part in types.split(",")}
    if allowed and not all(re.fullmatch(r"[a-zA-Z][\w-]*", name) for name in allowed):
        raise ValueError("--types 需要逗号分隔的有效提交类型")
    if message is not None:
        messages = [message]
    else:
        assert base is not None
        start = revision(root, base)
        # %s 会将首段多行合成一行，无法与提交前的首行检查保持一致。
        raw = git(root, "log", "--no-merges", "--no-notes", "--no-show-signature", "-z", "--format=%B", start + "..HEAD")
        messages = [s.decode("utf-8", "replace") for s in raw.split(b"\0")[:-1]]
    subjects = [s.partition("\n")[0].removesuffix("\r") for s in messages]
    invalid, breaking = [], []
    for i, subject in enumerate(subjects, 1):
        match = SUBJECT.fullmatch(subject)
        if not match or (allowed and match["type"] not in allowed):
            invalid.append(i)
        elif match["breaking"]:
            breaking.append(i)
    return {"checked": len(subjects), "invalid_positions": invalid, "breaking_positions": breaking,
            "check_exit_code": int(bool(invalid or not subjects))}


def monitored(path: str) -> bool:
    parts = PurePosixPath(path).parts
    if not parts or parts[-1].lower() == ".mcp.json" or path in AGENT_GUARDRAIL_PATHS:
        return False
    return not any(p in IGNORE or p.lower().startswith((".env", "cmake-build-")) for p in parts) and (
        parts[:2] != (".github", "skills") and parts[:2] != (".husky", "_")
    )


def tree(root: Path, oid: str) -> dict[str, tuple[str, int]]:
    before: dict[str, tuple[str, int]] = {}
    for record in git(root, "ls-tree", "-rlz", oid).split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, blob, size = meta.split()
        rel = path.decode("utf-8")
        if mode.startswith(b"100") and kind == b"blob" and monitored(rel):
            before[rel] = (blob.decode("ascii"), int(size))
    return before


def dependencies(raw: str) -> set[tuple[str, str, str]] | None:
    try:
        body = json.loads(raw or "{}")
        return {(group, name, str(version)) for group in ("dependencies", "devDependencies", "peerDependencies",
                                                         "optionalDependencies")
                for name, version in body.get(group, {}).items()}
    except (ValueError, AttributeError, RecursionError):
        return None


def _is_dep_manifest(name: str) -> bool:
    return name in DEP_MANIFEST_NAMES or bool(REQ_TXT.fullmatch(name))


def _toml_statements(body: str) -> Iterator[tuple[str, list[str]]]:
    """跨 Python 版本按逻辑行提取字符串。仅在引号外识别数组边界和注释。"""
    parts: list[str] = []
    values: list[str] = []
    depth = 0
    quote = ""
    start = 0
    for raw in body.splitlines():
        pos = 0
        while pos < len(raw):
            char = raw[pos]
            if quote:
                if quote[0] == '"' and char == "\\":
                    pos += 2
                elif raw.startswith(quote, pos):
                    values.append(raw[start:pos])
                    pos += len(quote)
                    quote = ""
                else:
                    pos += 1
            elif char == "#":
                break
            elif char in "\"'":
                quote = char * 3 if raw.startswith(char * 3, pos) else char
                pos += len(quote)
                start = pos
            else:
                if char == "[":
                    depth += 1
                elif char == "]":
                    depth -= 1
                if depth < 0:
                    raise ValueError("TOML 数组未配对")
                pos += 1
        if line := raw[:pos].strip():
            parts.append(line)
        if quote:
            if len(quote) == 1:
                raise ValueError("TOML 字符串未闭合")
            values.append(raw[start:])
            start = 0
        elif parts and not depth:
            yield " ".join(parts), values
            parts, values = [], []
    if quote or depth:
        raise ValueError("TOML 内容不完整")


def _toml_dep_entries(body: str, sections: set[str]) -> set[str] | None:
    entries: set[str] = set()
    tables = sections - {"project"}
    active = ""
    try:
        for line, values in _toml_statements(body):
            if line.startswith("["):
                active = line.strip("[] ").lower()
            elif active == "project" and "project" in sections:
                if line.partition("=")[0].strip(" \"'").lower() == "dependencies":
                    entries.update(f"project:{v}" for v in values)
            elif any(active == s or active.startswith(s + ".") for s in tables):
                entries.add(f"{active}:{line}")
    except ValueError:
        return None
    return entries


def _manifest_deps(name: str, body: str) -> set[str] | None:
    if name == "package.json":
        parsed = dependencies(body)
        return None if parsed is None else {f"{g}:{n}:{v}" for g, n, v in parsed}
    if REQ_TXT.fullmatch(name):
        return {line.split("#", 1)[0].strip() for line in body.splitlines()
                if line.split("#", 1)[0].strip() and not line.strip().startswith(("-r", "--requirement"))}
    if name == "pyproject.toml":
        return _toml_dep_entries(body, {"project", "project.optional-dependencies", "dependency-groups",
                                        "tool.poetry.dependencies", "tool.poetry.group"})
    if name == "go.mod":
        entries: set[str] = set()
        in_block = False
        for raw in body.splitlines():
            line = raw.split("//", 1)[0].strip()
            if not line:
                continue
            if re.match(r"^(?:require|replace)\s*\(", line):
                in_block = True
                continue
            if in_block:
                if line.startswith(")"):
                    in_block = False
                else:
                    entries.add(line)
            elif line.startswith(("require ", "replace ")):
                entries.add(line.split(None, 1)[1].strip())
        return entries
    if name == "Cargo.toml":
        return _toml_dep_entries(body, {"dependencies", "dev-dependencies", "build-dependencies",
                                        "workspace.dependencies"})
    if name == "pom.xml":
        return {" ".join(block.split()) for block in POM_DEP.findall(body)}
    if name in {"build.gradle", "build.gradle.kts"}:
        return {line.strip() for line in body.splitlines() if GRADLE_DEP.match(line)}
    if name == "libs.versions.toml":
        return _toml_dep_entries(body, {"versions", "libraries", "plugins"})
    return set()


def increased(regex: re.Pattern[str], old: str, new: str) -> bool:
    def selected(body: str) -> Counter[str]:
        return Counter(line.strip() for line in body.splitlines() if regex.search(line))
    return bool(selected(new) - selected(old))


def python_code(body: str) -> str:
    """去掉样例字符串和文档字符串，保留真正的检查豁免注释。"""
    try:
        tokens = tokenize.generate_tokens(io.StringIO(body).readline)
        return tokenize.untokenize(t._replace(string="''") if t.type == tokenize.STRING else t for t in tokens)
    except (tokenize.TokenError, SyntaxError, ValueError):
        return body


def review_change(rel: str, old: str, new: str, lang: str = "zh") -> Iterator[dict[str, Any]]:
    """局部启发式仅产生复核项，不把静态文本变化定性为缺陷。"""
    path = PurePosixPath(rel)
    if path.suffix.lower() == ".py":
        old, new = python_code(old), python_code(new)
    if is_test_file(rel) and path.suffix.lower() in SOURCE:
        # 字符串已由 tokenize 替换。检查跳过和断言时排除注释，豁免检查仍需原注释。
        previous, current = old, new
        if path.suffix.lower() == ".py":
            previous, current = (re.sub(r"#[^\r\n]*", "", s) for s in (old, new))
        if increased(SKIP, previous, current):
            yield finding("change.skip", rel, text(lang, "change.skip"))
        if old and (not new or len(ASSERT.findall(previous)) > len(ASSERT.findall(current))):
            yield finding("change.assertions", rel, text(lang, "change.assertions"))
    if path.suffix.lower() in SOURCE and increased(SUPPRESS, old, new):
        yield finding("change.suppression", rel, text(lang, "change.suppression"))
    if _is_dep_manifest(path.name):
        a, b = _manifest_deps(path.name, old), _manifest_deps(path.name, new)
        if a is None or b is None or b - a:
            yield finding("change.dependencies", rel, text(lang, "change.dependencies"))
    if is_ci_file(rel) or path.name == "package.json":
        if not new.strip() or increased(BYPASS, old, new):
            yield finding("change.gate", rel, text(lang, "change.gate"))


def same_blob(content: bytes, oid: str) -> bool:
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    digest.update(b"blob %d\0" % len(content))
    digest.update(content)
    return digest.hexdigest() == oid


def _needs_text_review(rel: str) -> bool:
    path = PurePosixPath(rel)
    return (is_test_file(rel) or path.suffix.lower() in SOURCE
            or is_ci_file(rel) or _is_dep_manifest(path.name))


def _assertions(node: ast.AST) -> int:
    return sum(isinstance(n, ast.Assert) or
               (isinstance(n, ast.Name) and bool(ASSERT.fullmatch(n.id))) or
               (isinstance(n, ast.Attribute) and bool(ASSERT.fullmatch(n.attr))) for n in ast.walk(node))


def _python_tests(body: str) -> tuple[dict[tuple[str, str], tuple[bytes, int]], int]:
    """保留用例的 AST 摘要、断言数以及用例外的断言总数，不留存或执行源码。"""
    tree = ast.parse(body)
    tests: dict[tuple[str, str], tuple[bytes, int]] = {}
    outside = _assertions(tree)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and not node.name.startswith("Test") and not any(
            (isinstance(base, ast.Name) and base.id.endswith("TestCase")) or
            (isinstance(base, ast.Attribute) and base.attr.endswith("TestCase")) for base in node.bases
        ):
            continue
        group = node.name if isinstance(node, ast.ClassDef) else ""
        for fn in node.body if isinstance(node, ast.ClassDef) else [node]:
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith("test"):
                key = (group, fn.name)
                if key in tests:
                    raise ValueError("同一作用域存在重名用例")
                count = _assertions(fn)
                tests[key] = hashlib.sha256(ast.dump(fn).encode()).digest(), count
                outside -= count
    return tests, outside


def _test_moves(old: str, new: str) -> tuple[Counter[bytes], Counter[bytes]]:
    """只认跨文件完整迁移。保留的测试或辅助代码削弱时继续复核原文件。"""
    try:
        before, old_other = _python_tests(old)
        after, new_other = _python_tests(new)
    except (SyntaxError, ValueError, RecursionError, OverflowError):
        return Counter(), Counter()
    added = Counter(after[k][0] for k in after.keys() - before.keys())
    if old_other > new_other or any(before[k][1] > after[k][1] for k in before.keys() & after.keys()):
        return Counter(), added
    return Counter(before[k][0] for k in before.keys() - after.keys()), added


def changes(
    root: Path,
    ref: str,
    issues: list[dict[str, Any]],
    files: set[str] | None = None,
    lang: str = "zh",
) -> dict[str, Any]:
    oid = revision(root, ref)
    if any(record.startswith(b"S ") for record in git(root, "ls-files", "-t", "-z", "--cached").split(b"\0")):
        raise ValueError("增量比较需要完整检出，请核对 sparse-checkout 或 skip-worktree")
    before = tree(root, oid)
    tracked = {p.decode("utf-8") for p in git(root, "ls-files", "-z", "--cached", "--others",
                                              "--exclude-standard").split(b"\0") if p}
    scanned = paths(root, []) if files is None else files
    after = {rel for rel in scanned & tracked if monitored(rel)}
    changed: dict[str, str] = {}
    pending_review: list[tuple[str, str, bytes]] = []
    skipped = 0
    budget = 256 * 1024 * 1024
    for rel in sorted(set(before) | after):
        blob, size = before.get(rel, ("", 0))
        path = root / rel
        if rel in after:
            if linked(path) or not path.is_file():
                skipped += 1
                continue
            current_size = path.stat().st_size
            if current_size > budget:
                skipped += 1
                changed[rel] = "added" if not blob else "unverified"
                continue
            with path.open("rb") as stream:
                current = stream.read(min(budget, 8 * MAX_BYTES) + 1)
            if len(current) > 8 * MAX_BYTES or len(current) != current_size:
                skipped += 1
                changed[rel] = "added" if not blob else "unverified"
                continue
            budget -= len(current)
            if blob and (same_blob(current, blob) or same_blob(current.replace(b"\r\n", b"\n"), blob)):
                continue
        else:
            current = b""
        changed[rel] = "added" if not blob else "deleted" if rel not in after else "modified"
        if not _needs_text_review(rel):
            continue
        if size > MAX_BYTES or len(current) > MAX_BYTES or size > budget:
            skipped += 1
            continue
        budget -= size
        pending_review.append((rel, blob, current))

    blobs = read_blobs(root, [blob for _, blob, _ in pending_review if blob])
    reviews: list[dict[str, Any]] = []
    removed: dict[str, Counter[bytes]] = {}
    additions: Counter[bytes] = Counter()
    for rel, blob, current in pending_review:
        original = blobs.get(blob, b"") if blob else b""
        if (blob and blob not in blobs) or b"\0" in original or b"\0" in current:
            skipped += 1
            continue
        old, new = original.decode("utf-8-sig", "replace"), current.decode("utf-8-sig", "replace")
        reviews.extend(review_change(rel, old, new, lang=lang))
        if rel.lower().endswith(".py") and is_test_file(rel):
            lost, gained = _test_moves(old, new)
            additions.update(gained)
            if lost:
                removed[rel] = lost
    # 同一副本不能抵消多处删除，源和目标的排序不影响结论。
    needed: Counter[bytes] = Counter()
    for lost in removed.values():
        needed.update(lost)
    unmatched = needed - additions
    for item in reviews:
        candidate = removed.get(item["source"])
        if item["id"] == "change.assertions" and candidate and not candidate.keys() & unmatched.keys():
            continue
        issues.append(item)
    if skipped:
        issues.append(finding("change.incomplete", ".", text(lang, "change.incomplete", skipped=skipped)))
    return {"base_commit": oid, "files": changed, "skipped": skipped}
