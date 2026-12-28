"""将仓库静态线索与调用者显式提供的运行、审批记录分开。"""

import re
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

from inventory import is_ci_file, linked, read, safe_read
from yaml_text import uncomment as _uncomment

GATES = ("tests", "lint", "types", "architecture", "security", "commit", "ownership")
RULES = {
    "js-test-runner": "tests", "py-test-runner": "tests", "test-layout": "tests",
    "py-typechecker": "types", "commit-style": "commit", "commit-signing": "commit",
    "merge-strategy": "commit",
}
PY_TOOLS = {
    "pytest": "tests", "ruff": "lint", "flake8": "lint", "black": "lint", "isort": "lint",
    "pyright": "types", "basedpyright": "types", "mypy": "types",
    "importlinter": "architecture", "bandit": "security",
}
CONFIGS = {
    "tests": ("pytest.ini", "vitest.config.", "jest.config.", "playwright.config.", "cypress.config."),
    "lint": ("ruff.toml", ".ruff.toml", ".flake8", "eslint.config.", ".eslintrc", ".oxlint", "biome.json",
             ".golangci.", ".clang-tidy", "checkstyle.xml", "detekt.", "clippy.toml", ".clippy.toml"),
    "types": ("mypy.ini", "pyrightconfig.json", "tsconfig"),
    "architecture": (".dependency-cruiser.",),
    "security": ("gitleaks.toml", ".gitleaks.toml", ".semgrep"),
    "commit": ("commitlint.config.", ".commitlintrc"),
}
TASKS = {
    "tests": r"test|unit|integration|e2e|spec",
    "lint": r"lint|fmt|format",
    "types": r"type[-:]?check|tsc|types?",
    "security": r"security|audit",
}
COMMANDS = {
    "tests": r"pytest|unittest|jest|vitest|go test|cargo test|ctest|mvnw? test|gradlew? test",
    "lint": r"ruff (?:check|format)|flake8|eslint|golangci-lint|cargo clippy|biome check",
    "types": r"mypy|(?:based)?pyright|(?:vue-)?tsc",
    "architecture": r"lint-imports|depcruise|dependency-cruiser|depguard",
    "security": r"gitleaks|bandit|semgrep|pip-audit|cargo audit|govulncheck",
    "commit": r"commitlint",
}
YAML_SCRIPT_KEYS = {
    "github": ("run",),
    "circleci": ("run", "command"),
    "azure": ("script", "bash", "pwsh", "powershell"),
}
YAML_LIST_KEYS = {
    "gitlab": ("script", "before_script", "after_script"),
    "bitbucket": ("script",),
}


def _timestamp(value: Any) -> datetime:
    error = "门禁证据时间需要有效的 UTC 时间戳"
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{3}(?:[0-9]{3})?)?(?:Z|\+00:00)", value
    ):
        raise ValueError(error)
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(error) from None


def _validate_binding(root: Path, evidence: dict[str, Any], commit: str | None, scope: str | None) -> None:
    """仅对比调用方明确提供的上下文，不读取 Git 或信任证据自报的提交。"""
    sha = evidence["commit_sha"]
    if (not isinstance(sha, str) or not re.fullmatch(r"[a-fA-F0-9]{40}(?:[a-fA-F0-9]{24})?", sha)
            or not commit or commit.lower() != sha.lower()):
        raise ValueError("v2 门禁证据需要与 --evidence-commit 一致的完整提交 SHA")
    for key in ("provider", "run_id"):
        if not isinstance(evidence[key], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", evidence[key]):
            raise ValueError("v2 门禁证据需要有效的 provider 和 run_id")
    requested = "." if scope is None else scope
    where = PurePosixPath(requested)
    if (requested != evidence["scope"] or str(where) != requested or where.anchor or ".." in where.parts
            or re.search(r"[:\\\x00-\x1f]", requested)):
        raise ValueError("门禁证据需匹配 --evidence-scope 指定的仓库内相对目录")
    path = root
    try:
        for part in where.parts:
            path /= part
            if linked(path) or not path.is_dir():
                raise ValueError("--evidence-scope 不存在或经过链接")
    except OSError:
        raise ValueError("无法读取 --evidence-scope 指定的目录") from None
    collected, expiry = _timestamp(evidence["collected_at"]), _timestamp(evidence["expires_at"])
    if not collected <= datetime.now(timezone.utc) < expiry:
        raise ValueError("门禁证据已过期或尚未生效")


def _records(root: Path, evidence: dict[str, Any] | None,
             commit: str | None, scope: str | None) -> dict[str, dict[str, Any]]:
    """仅接收固定枚举，拒绝附加的原始日志、说明或传入的自评等级。"""
    error = "门禁证据格式错误，请核对 schema_version、gates、result 和 enforced"
    if evidence is not None and not isinstance(evidence, dict):
        raise ValueError(error)
    version = evidence.get("schema_version") if evidence else None
    if version != 2 and (commit is not None or scope is not None):
        raise ValueError("--evidence-commit 和 --evidence-scope 仅适用于 v2 门禁证据")
    if evidence is None:
        return {}
    records = evidence.get("gates")
    if type(version) is not int or version not in (1, 2) or not isinstance(records, dict) or not records:
        raise ValueError(error)
    fields = {"schema_version", "gates"}
    if version == 2:
        fields.update(("commit_sha", "scope", "collected_at", "expires_at", "provider", "run_id"))
    if set(evidence) != fields:
        raise ValueError(error)
    if version == 2:
        _validate_binding(root, evidence, commit, scope)
    for key, item in records.items():
        if key not in GATES or not isinstance(item, dict) or set(item) - {"result", "enforced"}:
            raise ValueError(error)
        if item.get("result") not in ("passed", "failed") or type(item.get("enforced", False)) is not bool:
            raise ValueError(error)
    return records


def _task(name: str) -> str | None:
    for key, pattern in TASKS.items():
        if re.fullmatch(rf"(?:[\w.-]+:)?(?:{pattern})(?:[:_-][\w.:-]+)?", name, re.I):
            return key
    return None


def _configured(inv: dict[str, Any]) -> Iterator[tuple[str, str]]:
    for rel in inv["configs"]:
        for key, starts in CONFIGS.items():
            if PurePosixPath(rel).name.startswith(starts):
                yield key, rel
    for module, mod in inv["modules"].items():
        base = PurePosixPath(module)
        for tool in mod.get("py_tools", []):
            if tool in PY_TOOLS:
                yield PY_TOOLS[tool], str(base / "pyproject.toml")
        for task in mod["scripts"]:
            if gate := _task(task):
                yield gate, str(base / "package.json")
    gov = inv["governance"]
    for rel in gov["ownership"]:
        if rel in ("CODEOWNERS", ".github/CODEOWNERS", "docs/CODEOWNERS") or PurePosixPath(rel).name == "OWNERS":
            yield "ownership", rel
    if ".husky/commit-msg" in gov["hooks"]:
        yield "commit", ".husky/commit-msg"
    for rel in gov["security"]:
        if rel in (".github/dependabot.yml", ".github/dependabot.yaml", "renovate.json", "renovate.json5"):
            yield "security", rel


def _command(text: str) -> str | None:
    """只看直接调用，避免把注释、步骤标题和 echo 的参数当作执行命令。"""
    command = re.sub(r"^(?:npx |uv run |\./)", "", text.strip())
    python = re.match(r"^(?:python(?:3(?:\.\d+)?)?|py)(?:\s+(?:-X\s+utf8|-B))*\s+", command)
    if python:
        script = command[python.end():].removeprefix("./")
        if re.match(r"tests?/(?:run_checks|run_tests|test_[\w.-]+)\.py(?:\s|$)", script):
            return "tests"
        if re.match(r"(?:[\w.-]+/)*govern\.py\s+commits(?:\s|$)", script):
            return "commit"
        if not script.startswith("-m "):
            return None
        command = script[3:].lstrip()
    task = re.match(r"(?:npm|pnpm|yarn|bun) (?:run )?([\w.:-]+)(?:\s|$)", command)
    if task:
        return _task(task[1])
    for key, pattern in COMMANDS.items():
        if re.match(rf"(?:{pattern})(?:\s|$)", command):
            return key
    return None


def _unquote_yaml(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1].strip()
    return value


def _block_commands(lines: list[str], start: int, end: int, folded: bool,
                    normal_indent: int | None) -> Iterator[tuple[int, str, bool]]:
    """折叠标量的相邻同级文本合为一句。空行和额外缩进保留命令边界。"""
    pending: list[str] = []
    first = start
    for index in range(start, end):
        raw = lines[index]
        line = raw.strip()
        indent = len(raw) - len(raw.lstrip())
        if line and normal_indent is None:
            normal_indent = indent
        if folded and line and indent == normal_indent:
            if not pending:
                first = index
            pending.append(line)
            continue
        if pending:
            yield first + 1, _uncomment(" ".join(pending)), True
            pending.clear()
        if line:
            yield index + 1, _uncomment(line), True
    if pending:
        yield first + 1, _uncomment(" ".join(pending)), True


def _yaml_lines(body: str, scalar_keys: tuple[str, ...] = (),
                list_keys: tuple[str, ...] = ()) -> Iterator[tuple[int, str, bool | None]]:
    """识别受支持的标量、列表和块。命令标记为 None 表示需复核的 YAML 语法。"""
    lines = body.splitlines()
    list_indent: int | None = None
    trigger_indent: int | None = None
    event_indent: int | None = None
    number = 0
    while number < len(lines):
        raw = lines[number]
        number += 1
        line = _uncomment(raw)
        if not line:
            continue
        indent = len(raw) - len(raw.lstrip())
        field = re.sub(r"^-\s+", "", line)
        item = field != line
        offset = indent + len(line) - len(field)
        name, separator, value = field.partition(":")
        name, value = _unquote_yaml(name.strip()), value.strip()
        if trigger_indent is not None and (indent < trigger_indent or (indent == trigger_indent and not item)):
            trigger_indent = None
        if name == "on" and separator:
            if not value:
                trigger_indent, event_indent = offset, None
            elif value.startswith("[") and not value.endswith("]"):
                # 多行事件列表只识别简单标量。遇到其他字段立即交回主循环。
                first = number
                parts = [value]
                while number < len(lines) and not parts[-1].endswith("]"):
                    part = _uncomment(lines[number])
                    if ":" in part:
                        break
                    parts.append(part)
                    number += 1
                yield first, "on: " + " ".join(parts), False
                continue
        elif trigger_indent is not None and (item or separator):
            if event_indent is None:
                event_indent = indent
            if indent == event_indent:
                field = "on: " + name
        if list_indent is not None and (indent < list_indent or (indent == list_indent and not item)):
            list_indent = None
        if item and list_indent is not None:
            value, offset, command = field, indent, True
        else:
            command = bool(separator and (name in scalar_keys or name in list_keys))
            if command and name in list_keys and not value:
                list_indent = offset
        if re.fullmatch(r"[|>](?:[-+]?[1-9]?|[1-9][-+])", value):
            start = number
            while number < len(lines):
                following = lines[number]
                if following.strip() and len(following) - len(following.lstrip()) <= offset:
                    break
                number += 1
            if command:
                size = value[1:].strip("+-")
                yield from _block_commands(lines, start, number, value[0] == ">",
                                           offset + int(size) if size else None)
            continue
        if not command:
            yield number, field, False
        elif value:
            if value.startswith(("*", "&", "!", "[", "{", "|", ">", "${{")):
                yield number, "", None
            else:
                yield number, _unquote_yaml(value), True


def _jenkins_lines(body: str) -> Iterator[tuple[int, str, bool]]:
    """提取 Jenkinsfile 中常见 sh/bat 单行与三引号块命令，不执行 Groovy。"""
    quote: str | None = None
    for number, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if quote is not None:
            if quote in line:
                before = line.split(quote, 1)[0].strip()
                if before:
                    yield number, before, True
                quote = None
            else:
                yield number, line, True
            continue
        multi = re.match(r"""^(?:sh|bat)\s*(?:\(\s*script\s*:\s*)?('''|\"\"\")(.*)$""", line)
        if multi:
            delim, rest = multi[1], multi[2]
            if delim in rest:
                inner = rest.split(delim, 1)[0].strip()
                if inner:
                    yield number, inner, True
            else:
                quote = delim
                if rest.strip():
                    yield number, rest.strip(), True
            continue
        single = re.match(r"""^(?:sh|bat)\s*(?:\(\s*script\s*:\s*)?(['"])([^'"]+)\1""", line)
        if single:
            yield number, single[2].strip(), True


def _risk(text: str, command: bool | None, kind: str) -> str | None:
    if command is None:
        return "ci.unverified"
    if command:
        if re.search(r"\|\|\s*(?:true|exit\s+0)\b|--passWithNoTests\b", _uncomment(text, hide_quotes=True)):
            return "ci.failure_ignored"
        return None
    if kind == "github":
        if match := re.match(r"""uses:\s*["']?[\w.-]+/[\w./-]+@([^\s"'#]+)""", text):
            if not re.fullmatch("[0-9a-fA-F]{40}", match[1]):
                return "ci.action_tag"
        if re.match(r"permissions:\s*write-all\b", text):
            return "ci.write_all"
        key, sep, value = text.partition(":")
        if sep and _unquote_yaml(key.strip()) == "on":
            events = value.strip()
            if events.startswith(("*", "&", "{")) or (events.startswith("[") and not events.endswith("]")):
                return "ci.unverified"
            if any(_unquote_yaml(event.strip()) == "pull_request_target"
                   for event in events.strip("[]").split(",")):
                return "ci.pull_request_target"
        if re.match(r"continue-on-error:\s*true\b", text):
            return "ci.failure_ignored"
    elif kind == "gitlab" and re.match(r"allow_failure:\s*true\b", text):
        return "ci.failure_ignored"
    elif kind == "azure" and re.match(r"continueOnError:\s*true\b", text):
        return "ci.failure_ignored"
    return None


def _ci_kind(rel: str) -> str | None:
    if not is_ci_file(rel):
        return None
    if re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", rel):
        return "github"
    return {
        ".gitlab-ci.yml": "gitlab",
        ".circleci/config.yml": "circleci",
        "azure-pipelines.yml": "azure",
        "bitbucket-pipelines.yml": "bitbucket",
        "Jenkinsfile": "jenkins",
    }.get(rel)


def _ci(root: Path, inv: dict[str, Any]) -> tuple[dict[str, set[str]], list[dict[str, Any]]]:
    paths: dict[str, set[str]] = {key: set() for key in GATES}
    review: list[dict[str, Any]] = []
    for rel in inv["ci"]:
        kind = _ci_kind(rel)
        if not kind:
            continue
        try:
            body = safe_read(root, rel, read)
        except (OSError, ValueError):
            review.append({"id": "ci.unreadable", "source": rel, "line": 0})
            continue
        seen: set[str] = set()
        entries = (_jenkins_lines(body) if kind == "jenkins"
                   else _yaml_lines(body, YAML_SCRIPT_KEYS.get(kind, ()), YAML_LIST_KEYS.get(kind, ())))
        for n, text, command in entries:
            if command and (key := _command(text)):
                paths[key].add(rel)
            risk = _risk(text, command, kind)
            if risk and risk not in seen:
                review.append({"id": risk, "source": rel, "line": n})
                seen.add(risk)
    return paths, review


def assess(root: Path, inv: dict[str, Any], policy: dict[str, Any],
           evidence: dict[str, Any] | None = None, *,
           evidence_commit: str | None = None, evidence_scope: str | None = None) -> list[dict[str, Any]]:
    """按类别汇总证据强度，等级不代表通过，CI 线索不代表执行。"""
    records = _records(root, evidence, evidence_commit, evidence_scope)
    declared: dict[str, set[str]] = {key: set() for key in GATES}
    configs: dict[str, set[str]] = {key: set() for key in GATES}
    expired = {(r["source"], r["line"], r["key"]) for r in policy["expired"]}
    for rule in policy["rules"]:
        if rule["draft"] or rule["evidence"] or rule["weak"]:
            continue
        if (rule["source"], rule["line"], rule["key"]) in expired:
            continue
        key = RULES.get(rule["key"])
        if rule["key"].startswith("gate.") and rule["value"] == "required":
            key = rule["key"][5:]
        if key in declared:
            declared[key].add(rule["source"])
    for key, path in _configured(inv):
        configs[key].add(path)
    ci, review = _ci(root, inv)
    gates: list[dict[str, Any]] = []
    for key in GATES:
        record = records.get(key, {})
        level = 2 if configs[key] or ci[key] else int(bool(declared[key]))
        confidence = "direct" if ci[key] else ("none", "declaration", "configured")[level]
        if record:
            level = 4 if record.get("enforced") else 3
            confidence = "bound" if evidence_commit else "reported"
        gates.append({
            "id": key, "level": level, "sources": sorted(declared[key] | configs[key] | ci[key]),
            "declarations": sorted(declared[key]), "configs": sorted(configs[key]), "ci_sources": sorted(ci[key]),
            "external": bool(record), "result": record.get("result"), "enforced": record.get("enforced"),
            "confidence": confidence, "evidence_scope": (evidence_scope or ".") if confidence == "bound" else None,
            "ci_review": review if key == "security" else [],
        })
    return gates
