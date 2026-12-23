"""将仓库静态线索与调用者显式提供的运行、审批记录分开。"""

import re
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from inventory import linked, read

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


def _records(evidence: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """仅接收固定枚举，拒绝附加的原始日志、说明或传入的自评等级。"""
    if evidence is None:
        return {}
    error = "门禁证据格式错误，请核对 schema_version、gates、result 和 enforced"
    if not isinstance(evidence, dict) or set(evidence) != {"schema_version", "gates"}:
        raise ValueError(error)
    version, records = evidence["schema_version"], evidence["gates"]
    if type(version) is not int or version != 1 or not isinstance(records, dict) or not records:
        raise ValueError(error)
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


def _yaml_lines(body: str, scalar_keys: tuple[str, ...] = (), list_keys: tuple[str, ...] = ()) -> Iterator[tuple[int, str, bool]]:
    """提取常见 YAML 流水线的命令与配置行，不解释模板、锚点或完整 YAML。"""
    block: int | None = None
    list_indent: int | None = None
    for number, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        indent = len(raw) - len(raw.lstrip())
        if block is not None:
            if indent > block:
                yield number, line, True
                continue
            block = None
        if list_indent is not None:
            if indent > list_indent or (indent == list_indent and line.startswith("- ")):
                if line.startswith("- "):
                    item = line[2:].strip()
                    if re.fullmatch(r"[|>][-+]?(?:\s+#.*)?", item):
                        block = indent
                    else:
                        yield number, _unquote_yaml(item), True
                    continue
            else:
                list_indent = None
        field = re.sub(r"^-\s+", "", line)
        matched = False
        for key in scalar_keys:
            if field.startswith(key + ":"):
                value = field[len(key) + 1:].strip()
                if re.fullmatch(r"[|>][-+]?(?:\s+#.*)?", value):
                    block = indent + len(line) - len(field)
                elif value:
                    yield number, _unquote_yaml(value), True
                matched = True
                break
        if matched:
            continue
        for key in list_keys:
            if field.startswith(key + ":"):
                value = field[len(key) + 1:].strip()
                if value:
                    yield number, _unquote_yaml(value), True
                else:
                    list_indent = indent + len(line) - len(field)
                matched = True
                break
        if not matched:
            yield number, field, False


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


def _risk(text: str, command: bool, kind: str) -> str | None:
    if command:
        if re.search(r"\|\|\s*(?:true|exit\s+0)\b|--passWithNoTests\b", text):
            return "ci.failure_ignored"
        return None
    if kind == "github":
        if match := re.match(r"""uses:\s*["']?[\w.-]+/[\w./-]+@([^\s"'#]+)""", text):
            if not re.fullmatch("[0-9a-fA-F]{40}", match[1]):
                return "ci.action_tag"
        if re.match(r"permissions:\s*write-all\b", text):
            return "ci.write_all"
        if re.match(r"(?:on:\s*\[?\s*)?pull_request_target\b", text):
            return "ci.pull_request_target"
        if re.match(r"continue-on-error:\s*true\b", text):
            return "ci.failure_ignored"
    elif kind == "gitlab" and re.match(r"allow_failure:\s*true\b", text):
        return "ci.failure_ignored"
    elif kind == "azure" and re.match(r"continueOnError:\s*true\b", text):
        return "ci.failure_ignored"
    return None


def _ci_kind(rel: str) -> str | None:
    if re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", rel) and not rel.split("/")[-1].startswith(".env"):
        return "github"
    return {
        ".gitlab-ci.yml": "gitlab",
        ".circleci/config.yml": "circleci",
        "azure-pipelines.yml": "azure",
        "bitbucket-pipelines.yml": "bitbucket",
        "Jenkinsfile": "jenkins",
    }.get(rel)


def _safe_read_ci(root: Path, rel: str) -> str:
    path = root
    for part in PurePosixPath(rel).parts[:-1]:
        path /= part
        if linked(path):
            raise ValueError
    return read(root / rel)


def _ci(root: Path, inv: dict[str, Any]) -> tuple[dict[str, set[str]], list[dict[str, Any]]]:
    paths: dict[str, set[str]] = {key: set() for key in GATES}
    review: list[dict[str, Any]] = []
    for rel in inv["ci"]:
        kind = _ci_kind(rel)
        if not kind:
            continue
        try:
            body = _safe_read_ci(root, rel)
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
           evidence: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """按类别汇总证据强度，等级不代表通过，CI 线索不代表执行。"""
    records = _records(evidence)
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
        if record:
            level = 4 if record.get("enforced") else 3
        gates.append({
            "id": key, "level": level, "sources": sorted(declared[key] | configs[key] | ci[key]),
            "declarations": sorted(declared[key]), "configs": sorted(configs[key]), "ci_sources": sorted(ci[key]),
            "external": bool(record), "result": record.get("result"), "enforced": record.get("enforced"),
            "ci_review": review if key == "security" else [],
        })
    return gates
