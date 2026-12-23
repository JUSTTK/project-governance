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
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from context_audit import finding
from inventory import AGENT_GUARDRAIL_PATHS, IGNORE, MAX_BYTES, is_test_file, linked, paths
from messages import text

SUBJECT = re.compile(r"[a-zA-Z][\w-]*(?:\([^\r\n()]+\))?!?: \S.*")
SKIP = re.compile(r"@(?:unittest\.)?skip\b|@Disabled\b|@Ignore\b|(?:it|describe|test)\.skip\b|pytest\.mark\.skip|t\.Skip\(")
ASSERT = re.compile(r"\b(?:assert\w*|expect|require)\b")
BYPASS = re.compile(r"\|\|\s*(?:true\b|exit\s+0\b|:)|--passWithNoTests\b|continue-on-error:\s*true\b|allow_failure:\s*true\b")
SUPPRESS = re.compile(r"#\s*(?:noqa|type:\s*ignore)|@ts-(?:ignore|nocheck)|//\s*nolint|eslint-disable")
SOURCE = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".mts", ".cts", ".go", ".rs", ".java", ".kt",
          ".c", ".cpp", ".cc", ".cxx", ".vue"}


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


def git(root: Path, *args: str) -> bytes:
    # 只查本机对象，不调用 diff、checkout、项目过滤器、fsmonitor 或网络。
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ALLOW_PROTOCOL="",
               GIT_NO_LAZY_FETCH="1", GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    binary = shutil.which("git.exe" if os.name == "nt" else "git")
    if not binary or Path(binary).resolve().is_relative_to(root):
        raise ValueError("需要仓库外的 Git 可执行文件")
    command = [binary, "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(root), *args]
    try:
        return subprocess.run(command, check=True, env=env, capture_output=True,
                              stdin=subprocess.DEVNULL, timeout=30).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise ValueError(_git_error(exc)) from None


def revision(root: Path, ref: str) -> str:
    if not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_./~^-]{0,254}", ref) or ".." in ref:
        raise ValueError("--base 仅支持本地分支、标签、提交或祖先引用")
    if git(root, "rev-parse", "--show-prefix").strip() or not (root / ".git").exists():
        raise ValueError("Git 比较需指定仓库根目录")
    oid = git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    if not re.fullmatch(rb"[0-9a-f]{40}|[0-9a-f]{64}", oid):
        raise ValueError("无法确认基准提交")
    return oid.decode("ascii")


def commits(root: Path, base: str | None = None, message: str | None = None) -> dict[str, Any]:
    if message is not None:
        subjects = [message.splitlines()[0] if message else ""]
    else:
        assert base is not None
        start = revision(root, base)
        raw = git(root, "log", "--no-merges", "--no-notes", "--no-show-signature", "-z", "--format=%s", start + "..HEAD")
        subjects = [s.decode("utf-8", "replace") for s in raw.split(b"\0")[:-1]]
    invalid = [i for i, s in enumerate(subjects, 1) if not SUBJECT.fullmatch(s)]
    return {"checked": len(subjects), "invalid_positions": invalid, "check_exit_code": int(bool(invalid or not subjects))}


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
        if increased(SKIP, old, new):
            yield finding("change.skip", rel, text(lang, "change.skip"))
        if old and (not new or len(ASSERT.findall(old)) > len(ASSERT.findall(new))):
            yield finding("change.assertions", rel, text(lang, "change.assertions"))
    if path.suffix.lower() in SOURCE and increased(SUPPRESS, old, new):
        yield finding("change.suppression", rel, text(lang, "change.suppression"))
    if path.name == "package.json":
        a, b = dependencies(old), dependencies(new)
        if a is None or b is None or b - a:
            yield finding("change.dependencies", rel, text(lang, "change.dependencies"))
    if rel.startswith(".github/workflows/") or path.name in {"package.json", ".gitlab-ci.yml", "Jenkinsfile",
                                                             "azure-pipelines.yml", "bitbucket-pipelines.yml"}:
        if not new.strip() or increased(BYPASS, old, new):
            yield finding("change.gate", rel, text(lang, "change.gate"))


def same_blob(content: bytes, oid: str) -> bool:
    digest = hashlib.new("sha1" if len(oid) == 40 else "sha256", usedforsecurity=False)
    digest.update(b"blob %d\0" % len(content))
    digest.update(content)
    return digest.hexdigest() == oid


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
        if not (is_test_file(rel) or path.suffix.lower() in SOURCE or rel.startswith(".github/workflows/")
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
        issues.extend(review_change(rel, original.decode("utf-8-sig", "replace"),
                                    current.decode("utf-8-sig", "replace"), lang=lang))
    if skipped:
        issues.append(finding("change.incomplete", ".", text(lang, "change.incomplete", skipped=skipped)))
    return {"base_commit": oid, "files": changed, "skipped": skipped}
