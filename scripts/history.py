"""仅显式请求时读取本地 Git 对象。不检出代码，也不运行目标仓库的过滤器。"""
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import tokenize
from collections import Counter
from pathlib import Path, PurePosixPath

from context_audit import finding
from inventory import AGENT_GUARDRAIL_PATHS, IGNORE, MAX_BYTES, TEST, linked, paths

SUBJECT = re.compile(r"[a-zA-Z][\w-]*(?:\([^\r\n()]+\))?!?: \S.*")
SKIP = re.compile(r"@(?:unittest\.)?skip\b|@Disabled\b|@Ignore\b|(?:it|describe|test)\.skip\b|pytest\.mark\.skip|t\.Skip\(")
ASSERT = re.compile(r"\b(?:assert\w*|expect|require)\b")
BYPASS = re.compile(r"\|\|\s*(?:true\b|exit\s+0\b|:)|--passWithNoTests\b|continue-on-error:\s*true\b|allow_failure:\s*true\b")
SUPPRESS = re.compile(r"#\s*(?:noqa|type:\s*ignore)|@ts-(?:ignore|nocheck)|//\s*nolint|eslint-disable")
SOURCE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rs", ".java", ".kt",
          ".c", ".cpp", ".cc", ".cxx", ".vue"}


def git(root, *args):
    # 只查本机对象，不调用 diff、checkout、项目过滤器、fsmonitor 或网络。
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    binary = shutil.which("git.exe" if os.name == "nt" else "git")
    if not binary or Path(binary).resolve().is_relative_to(root):
        raise ValueError("需要仓库外的 Git 可执行文件")
    command = [binary, "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(root), *args]
    try:
        return subprocess.run(command, check=True, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              stdin=subprocess.DEVNULL, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        raise ValueError("无法读取本地 Git 对象，请核对仓库、基准引用及历史完整性") from None


def revision(root, ref):
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./~^-]{0,254}", ref) or ".." in ref:
        raise ValueError("--base 仅支持本地分支、标签、提交或祖先引用")
    if git(root, "rev-parse", "--show-prefix").strip() or not (root / ".git").exists():
        raise ValueError("Git 比较需指定仓库根目录")
    oid = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
        raise ValueError("无法确认基准提交")
    return oid.decode("ascii")


def commits(root, base=None, message=None):
    if message is not None:
        subjects = [message.splitlines()[0] if message else ""]
    else:
        start = revision(root, base)
        raw = git(root, "log", "--no-merges", "--no-notes", "--no-show-signature", "-z", "--format=%s", start + "..HEAD")
        subjects = [s.decode("utf-8", "replace") for s in raw.split(b"\0")[:-1]]
    invalid = [i for i, s in enumerate(subjects, 1) if not SUBJECT.fullmatch(s)]
    return {"checked": len(subjects), "invalid_positions": invalid, "check_exit_code": int(bool(invalid or not subjects))}


def monitored(path):
    parts = PurePosixPath(path).parts
    if not parts or parts[-1].lower() == ".mcp.json" or path in AGENT_GUARDRAIL_PATHS:
        return False
    return not any(p in IGNORE or p.lower().startswith((".env", "cmake-build-")) for p in parts) and (
        parts[:2] != (".github", "skills") and parts[:2] != (".husky", "_")
    )


def tree(root, oid):
    before = {}
    for record in git(root, "ls-tree", "-rlz", oid).split(b"\0"):
        if not record:
            continue
        meta, path = record.split(b"\t", 1)
        mode, kind, blob, size = meta.split()
        rel = path.decode("utf-8")
        if mode.startswith(b"100") and kind == b"blob" and monitored(rel):
            before[rel] = (blob.decode("ascii"), int(size))
    return before


def dependencies(text):
    try:
        body = json.loads(text or "{}")
        return {(group, name, str(version)) for group in ("dependencies", "devDependencies", "peerDependencies",
                                                         "optionalDependencies")
                for name, version in body.get(group, {}).items()}
    except (ValueError, AttributeError, RecursionError):
        return None


def increased(regex, old, new):
    def selected(text):
        return Counter(line.strip() for line in text.splitlines() if regex.search(line))
    return bool(selected(new) - selected(old))


def python_code(text):
    """去掉样例字符串和文档字符串，保留真正的检查豁免注释。"""
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        return tokenize.untokenize(t._replace(string="''") if t.type == tokenize.STRING else t for t in tokens)
    except (tokenize.TokenError, SyntaxError, ValueError):
        return text


def review_change(rel, old, new):
    """局部启发式仅产生复核项，不把静态文本变化定性为缺陷。"""
    path = PurePosixPath(rel)
    if path.suffix.lower() == ".py":
        old, new = python_code(old), python_code(new)
    if TEST.search(rel) and path.suffix.lower() in SOURCE:
        if increased(SKIP, old, new):
            yield finding("change.skip", rel, "出现新的跳过测试标记，核对理由与恢复期限。")
        if old and (not new or len(ASSERT.findall(old)) > len(ASSERT.findall(new))):
            yield finding("change.assertions", rel, "测试文件消失或断言标记减少，请检查移动、重构与契约覆盖。")
    if path.suffix.lower() in SOURCE and increased(SUPPRESS, old, new):
        yield finding("change.suppression", rel, "新增静态检查豁免，请核对范围、依据和到期日。")
    if path.name == "package.json":
        a, b = dependencies(old), dependencies(new)
        if a is None or b is None or b - a:
            yield finding("change.dependencies", rel, "依赖新增、版本变化或清单无法比较，请核对锁文件和来源。")
    if rel.startswith(".github/workflows/") or path.name in {"package.json", ".gitlab-ci.yml", "Jenkinsfile",
                                                             "azure-pipelines.yml", "bitbucket-pipelines.yml"}:
        if not new.strip() or increased(BYPASS, old, new):
            yield finding("change.gate", rel, "检查入口消失或出现新的忽略失败标记，请核对实际退出条件。")


def same_blob(content, oid):
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    digest.update(b"blob %d\0" % len(content))
    digest.update(content)
    return digest.hexdigest() == oid


def changes(root, ref, issues):
    oid = revision(root, ref)
    if any(record.startswith(b"S ") for record in git(root, "ls-files", "-t", "-z", "--cached").split(b"\0")):
        raise ValueError("增量比较需要完整检出，请核对 sparse-checkout 或 skip-worktree")
    before = tree(root, oid)
    tracked = {p.decode("utf-8") for p in git(root, "ls-files", "-z", "--cached", "--others",
                                              "--exclude-standard").split(b"\0") if p}
    after = {rel for rel in paths(root, []) & tracked if monitored(rel)}
    changed = {}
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
        if not (TEST.search(rel) or path.suffix.lower() in SOURCE or rel.startswith(".github/workflows/")
                or path.name in {"package.json", ".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml",
                                 "bitbucket-pipelines.yml"}):
            continue
        if size > MAX_BYTES or len(current) > MAX_BYTES or size > budget:
            skipped += 1
            continue
        budget -= size
        original = git(root, "cat-file", "blob", blob) if blob else b""
        if b"\0" in original or b"\0" in current:
            skipped += 1
            continue
        issues.extend(review_change(rel, original.decode("utf-8-sig", "replace"), current.decode("utf-8-sig", "replace")))
    if skipped:
        issues.append(finding("change.incomplete", ".", f"{skipped} 项超过比较预算或为二进制，需按模块核实。"))
    return {"base_commit": oid, "files": changed, "skipped": skipped}
