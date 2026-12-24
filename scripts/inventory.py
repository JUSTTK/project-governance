"""只读仓库证据采集。只读取必要的清单，不导入项目代码。"""
import hashlib
import importlib
import json
import os
import re
import stat
import sys
from collections.abc import Callable
from pathlib import Path, PurePosixPath
from typing import Any

_tomllib: Any = importlib.import_module("tomllib") if sys.version_info >= (3, 11) else None

IGNORE = set("""
.git .hg .svn .idea .vscode .venv venv env __pycache__ .pytest_cache .mypy_cache
.ruff_cache .tox .nox .cache .next .nuxt .output .gradle .mvn .yarn .pnpm-store
node_modules vendor third_party external build dist out target coverage site-packages
.agents .codex .claude .gemini .cursor .windsurf .devin .opencode .kiro .worktrees
""".split())
MARKERS = {
    "go.mod": "Go", "go.work": "Go",
    "Cargo.toml": "Rust",
    "pom.xml": "Maven", "build.gradle": "Gradle", "build.gradle.kts": "Gradle",
    "CMakeLists.txt": "CMake", "meson.build": "Meson",
    "pyproject.toml": "Python", "requirements.txt": "Python", "setup.py": "Python",
    "setup.cfg": "Python", "Pipfile": "Python", "package.json": "JS/TS",
}
LOCKS = {"pnpm-lock.yaml": "pnpm", "package-lock.json": "npm", "yarn.lock": "yarn",
         "bun.lock": "bun", "bun.lockb": "bun"}
PY_LOCKS = {"uv.lock": "uv", "poetry.lock": "poetry", "pdm.lock": "pdm", "Pipfile.lock": "pipenv"}
INFO = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md", "CONSTRAINTS.md",
        "ARCHITECTURE.md", "CONTRIBUTING.md", "SECURITY.md", "copilot-instructions.md"}
ENV_EXAMPLES = {".env.example", ".env.sample", ".env.template", ".env.schema"}
CHECK_SCRIPT = re.compile(
    r"^(?:check|lint|typecheck|type[-:]?check|tsc|format|fmt|test|spec|e2e|"
    r"build|verify|audit|security|codegen|ci|validate|qa|knip)(?:[:_-][a-z0-9._-]+)*$"
    r"|^[a-z0-9._-]+:(?:check|lint|type|types|typecheck|format|fmt|test|unit|e2e|"
    r"integration|ci|verify|audit|coverage|build)$",
    re.I,
)
SKIP_SCRIPT_TOKEN = re.compile(
    r"(?:^|[:_-])(?:watch|dev|serve|start|fix|write|debug|preview|clean|release|publish|deploy)(?:$|[:_-])",
    re.I,
)
STUB_SCRIPT = re.compile(r"^(?::|true|exit\s+0|echo\s+.+)$", re.I)
SWALLOW_SCRIPT = re.compile(
    r"\|\|\s*(?:true|:|exit\s+0)\b|;\s*(?:true|exit\s+0)\s*$|--passWithNoTests\b|-DskipTests\b|-Dmaven\.test\.skip\b",
    re.I,
)
EXTENSIONS = {
    ".vue": "Vue", ".jsx": "JSX", ".tsx": "JSX", ".java": "Java", ".kt": "Kotlin",
    ".rs": "Rust", ".c": "C", ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++",
    ".go": "Go", ".py": "Python", ".ts": "TS", ".js": "JS",
    ".mts": "TS", ".cts": "TS", ".mjs": "JS", ".cjs": "JS",
}
TEST_DIR = re.compile(r"(?:^|/)(?:__tests__|tests?|specs?|e2e|integration|src/test|src/it)/")
TEST_HELPER_DIR = re.compile(
    r"(?:^|/)(?:fixtures?|helpers?|mocks?|stubs?|fakes?|factories|support|utils?|testdata|__fixtures__|__mocks__)/",
    re.I,
)
TEST_HELPER_STEM = re.compile(
    r"^(?:__init__|conftest|run_checks|run_tests|setup|setup_tests|setuptests|helpers?|utils?|mocks?|fixtures?|index|types|mod)$"
    r"|\.(?:setup|helper|mock|fixture)$",
    re.I,
)
TEST_NAME = re.compile(
    r"(?:^|/)test_[^/]+\.(?:py|c|C|cc|cpp|cxx|rs)$|"
    r"(?:(?:_test|_spec|_unittest)\.(?:go|py|c|C|cc|cpp|cxx|rs)|"
    r"(?:Tests?|IT|Spec|TestCase)\.(?:java|kt)|"
    r"\.(?:spec|test|e2e|cy)\.(?:[cm]?[jt]sx?|vue))$",
)
TEST = re.compile(TEST_DIR.pattern + "|" + TEST_NAME.pattern)
PY_TOOL_SECTIONS = {
    "pytest", "ruff", "mypy", "pyright", "basedpyright", "coverage", "flake8",
    "black", "isort", "bandit", "importlinter", "pdm", "poetry", "uv", "hatch", "tox",
}
AGENT_GUARDRAIL_PATHS = (
    ".claude/settings.json",
    ".cursor/hooks.json",
    ".mcp.json",
    ".vscode/mcp.json",
    ".codex/config.toml",
    ".gemini/settings.json",
)
CONFIG_PATTERN = re.compile(
    r"(?:\.?oxlint.+|\.?eslintrc.*|eslint\.config\..+|oxfmt\.config\..+|biome\.jsonc?|"
    r"\.?prettierrc.*|prettier\.config\..+|tsconfig.*\.json|vitest\.config\..+|"
    r"jest\.config\..+|playwright\.config\..+|cypress\.config\..+|knip\.jsonc?|"
    r"\.dependency-cruiser\..+|turbo\.json|nx\.json|pnpm-workspace\.yaml|"
    r"\.clang-tidy|\.clang-format|\.golangci\..+|checkstyle\.xml|detekt\.ya?ml|"
    r"rustfmt\.toml|\.rustfmt\.toml|clippy\.toml|\.clippy\.toml|Cargo\.lock|"
    r"ruff\.toml|\.ruff\.toml|mypy\.ini|pyrightconfig\.json|pytest\.ini|tox\.ini|\.flake8|"
    r"uv\.lock|poetry\.lock|pdm\.lock|CMakePresets\.json|Makefile|Taskfile\.ya?ml|Justfile|"
    r"mvnw|gradlew|libs\.versions\.toml|\.editorconfig|\.gitattributes|"
    r"sonar-project\.properties|\.?gitleaks\.toml|\.semgrep.*|renovate\.json5?|"
    r"dependabot\.ya?ml|\.pre-commit-config\.ya?ml|\.?lefthook\.ya?ml|commitlint\.config\..+|\.commitlintrc.*)"
)
MAX_BYTES = 1_000_000
CI_FILES = {
    ".gitlab-ci.yml",
    "Jenkinsfile",
    "azure-pipelines.yml",
    ".circleci/config.yml",
    "bitbucket-pipelines.yml",
}


def is_ci_file(rel: str) -> bool:
    """统一识别受监控的 CI 流水线路径，供扫描、门禁与增量审查复用。"""
    return rel in CI_FILES or (
        rel.startswith(".github/workflows/")
        and rel.endswith((".yml", ".yaml"))
        and not rel.rsplit("/", 1)[-1].startswith(".env")
    )


def is_test_file(rel: str) -> bool:
    """识别常见测试文件，排除测试目录下的辅助模块、运行器和夹具目录。"""
    if TEST_NAME.search(rel):
        return True
    if not TEST_DIR.search(rel) or TEST_HELPER_DIR.search(rel):
        return False
    path = PurePosixPath(rel)
    suffix = path.suffix.lower()
    # Python 与 Go 的测试发现严格依赖文件名，目录内其余文件通常是辅助脚本。
    if suffix in {".py", ".go"} or path.name.lower().endswith(".d.ts"):
        return False
    return not TEST_HELPER_STEM.search(path.stem)


def linked(path: Path) -> bool:
    """跳过符号链接及 Windows 目录联接点。"""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 1024)


def read(path: Path) -> str:
    """拒绝设备、管道、链接及异常大的文件。"""
    if linked(path) or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError(f"无法安全读取 {path.name}")
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError(f"不支持二进制文件 {path.name}")
    return data.decode("utf-8-sig")


def safe_read(root: Path, rel: str, reader: Callable[[Path], str] = read) -> str:
    """按相对路径逐段拦截链接后再读取文件，避免越出项目根或经软链跳转。"""
    parts = PurePosixPath(rel).parts
    if not parts or PurePosixPath(rel).is_absolute() or ".." in parts:
        raise ValueError(f"无法安全读取 {rel}")
    path = root
    for part in parts:
        path /= part
        if linked(path):
            raise ValueError(f"无法安全读取 {path.name}")
    return reader(path)


def paths(root: Path, notes: list[str]) -> set[str]:
    """不跨入嵌套仓库或依赖目录。记录可能影响结论的盲点。"""
    files: set[str] = set()
    errors: list[OSError] = []
    for folder, dirs, names in os.walk(root, onerror=errors.append):
        parent = Path(folder)
        if parent != root and (".git" in dirs or ".git" in names):
            notes.append(f"嵌套仓库另扫 {parent.relative_to(root).as_posix()}")
            dirs.clear()
            continue
        if parent == root / ".github" and "skills" in dirs:
            dirs.remove("skills")
        if parent == root / ".husky" and "_" in dirs:
            dirs.remove("_")
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and not d.startswith("cmake-build-")
                         and not linked(parent / d))
        for name in names:
            path = parent / name
            if (name.startswith(".env") and name.lower() not in ENV_EXAMPLES) or linked(path) or not path.is_file():
                continue
            files.add(path.relative_to(root).as_posix())
            if len(files) > 150000:
                raise ValueError("扫描超过 15 万个文件，请按模块运行")
    if errors:
        notes.append(f"{len(errors)} 个目录不可读")
    return files


def package(root: Path, rel: str, notes: list[str]) -> dict[str, Any]:
    try:
        obj = json.loads(read(root / rel))
        if not isinstance(obj, dict):
            raise ValueError
        return obj
    except (OSError, ValueError, RecursionError):
        notes.append(f"无法解析 {rel}，未推测脚本")
        return {}


def is_check_script(name: str) -> bool:
    return bool(CHECK_SCRIPT.match(name)) and not bool(SKIP_SCRIPT_TOKEN.search(name))


def manager(where: PurePosixPath, files: set[str], packages: dict[str, dict[str, Any]]) -> tuple[str | None, str | None]:
    """优先使用最近的 packageManager 或唯一锁文件。"""
    for base in (where, *where.parents):
        declared = packages.get(str(base), {}).get("packageManager")
        if isinstance(declared, str):
            tool = declared.split("@")[0]
            return (tool, str(base / "package.json")) if tool in LOCKS.values() else (None, None)
        tools = {pm: str(base / key) for key, pm in LOCKS.items() if str(base / key) in files}
        if tools:
            return next(iter(tools.items())) if len(tools) == 1 else (None, None)
    return None, None


def py_manager(where: PurePosixPath, files: set[str]) -> tuple[str | None, str | None]:
    """从最近目录的 Python 锁文件推断依赖管理工具。"""
    for base in (where, *where.parents):
        tools = {pm: str(base / key) for key, pm in PY_LOCKS.items() if str(base / key) in files}
        if tools:
            return next(iter(tools.items())) if len(tools) == 1 else (None, None)
    return None, None


def _advance_toml_multiline(line: str, state: str | None) -> str | None:
    """按 TOML 字符串与注释词法更新多行字符串状态，避免单行嵌套引号误触发。"""
    i, n = 0, len(line)
    while i < n:
        if state is not None:
            if state == '"""' and line[i] == "\\":
                i += 2
                continue
            if line.startswith(state, i):
                state = None
                i += 3
                continue
            i += 1
            continue
        ch = line[i]
        if ch == "#":
            break
        if line.startswith('"""', i):
            state = '"""'
            i += 3
        elif line.startswith("'''", i):
            state = "'''"
            i += 3
        elif ch == '"':
            i += 1
            while i < n:
                if line[i] == "\\":
                    i += 2
                elif line[i] == '"':
                    i += 1
                    break
                else:
                    i += 1
        elif ch == "'":
            end = line.find("'", i + 1)
            i = n if end == -1 else end + 1
        else:
            i += 1
    return state


def _scan_pyproject_sections(raw: str) -> dict[str, list[str]]:
    """跨 Python 版本一致地提取已知 `[tool.*]` 节及点分键文本，供摘要计算使用。"""
    sections: dict[str, list[str]] = {}
    active: str | None = None
    multiline: str | None = None
    for line in raw.splitlines():
        if multiline is not None:
            if active:
                sections[active].append(line)
            multiline = _advance_toml_multiline(line, multiline)
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        header = re.match(r"^\[\[?\s*([^\]#\n]+?)\s*\]\]?\s*(?:#.*)?$", stripped)
        if header:
            parts = [p.strip().strip("\"'") for p in header[1].strip().split(".")]
            if len(parts) >= 2 and parts[0] == "tool" and parts[1] in PY_TOOL_SECTIONS:
                active = parts[1]
                sections.setdefault(active, []).append(f"[{'.'.join(parts)}]")
            else:
                active = None
            continue
        if active:
            sections[active].append(stripped)
        else:
            dotted = re.match(r'^tool\.([A-Za-z0-9_-]+)(?:\.[A-Za-z0-9_.-]+)?\s*=', stripped)
            if dotted and dotted[1] in PY_TOOL_SECTIONS:
                sections.setdefault(dotted[1], []).append(stripped)
        multiline = _advance_toml_multiline(line, None)
    return sections


def inspect_pyproject(root: Path, rel: str, notes: list[str]) -> tuple[list[str], str | None]:
    """Python 3.11+ 借 tomllib 校准确认工具节，摘要与 Python 3.10 保持一致。"""
    try:
        raw = read(root / rel).replace("\r\n", "\n").replace("\r", "\n")
    except (OSError, ValueError):
        notes.append(f"无法读取 {rel}，未提取 Python 工具节")
        return [], None
    sections = _scan_pyproject_sections(raw)
    if _tomllib is not None:
        try:
            parsed = _tomllib.loads(raw)
        except ValueError:
            notes.append(f"无法解析 {rel}，未提取 Python 工具节")
            return [], None
        tool_table = parsed.get("tool")
        found = sorted(k for k in tool_table if k in PY_TOOL_SECTIONS) if isinstance(tool_table, dict) else []
    else:
        found = sorted(sections)
    if not found:
        return [], None
    raw_digest = hashlib.sha256(raw.encode()).hexdigest()
    digest_map = {k: sections.get(k, [raw_digest]) for k in found}
    payload = json.dumps(digest_map, sort_keys=True, ensure_ascii=False).encode()
    return found, hashlib.sha256(payload).hexdigest()


def inspect_cmake_presets(root: Path, rel: str, notes: list[str]) -> tuple[list[str], str | None]:
    """仅提取 CMake preset 名称列表及摘要，不回显路径或环境变量值。"""
    try:
        data = json.loads(read(root / rel))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        notes.append(f"无法解析 {rel}，未提取 CMake preset")
        return [], None
    names: list[str] = []
    for section in ("configurePresets", "testPresets"):
        items = data.get(section)
        if isinstance(items, list):
            for entry in items:
                if isinstance(entry, dict) and isinstance(entry.get("name"), str) and entry["name"].strip():
                    names.append(entry["name"].strip())
    unique = list(dict.fromkeys(names))
    if not unique:
        return [], None
    payload = json.dumps(data, sort_keys=True).encode()
    return unique[:8], hashlib.sha256(payload).hexdigest()


def digest_files(root: Path, rels: list[str], notes: list[str], label: str) -> str | None:
    if not rels:
        return None
    parts: dict[str, str] = {}
    for rel in sorted(rels):
        try:
            normalized = read(root / rel).replace("\r\n", "\n").replace("\r", "\n")
            parts[rel] = hashlib.sha256(normalized.encode()).hexdigest()
        except (OSError, ValueError):
            notes.append(f"无法安全读取 {rel}，{label} 摘要未覆盖此文件")
    if not parts:
        return None
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def module_record() -> dict[str, Any]:
    return {"evidence": [], "stacks": [], "scripts": [], "manager": None, "tests": [], "sources": {}}


def native_rules(root: Path, files: set[str], notes: list[str]) -> list[str]:
    """只索引厂商规则文件名，不遍历个人设置、凭据或 Skill 安装目录。"""
    result = sorted(p for p in files if p.startswith(".github/instructions/")
                    and p.endswith(".instructions.md"))
    for folder, suffix in ((".claude", ".md"), (".cursor", ".mdc"), (".windsurf", ".md")):
        base = root / folder
        if not base.is_dir() or linked(base):
            continue
        if folder == ".claude" and (base / "CLAUDE.md").is_file() and not linked(base / "CLAUDE.md"):
            result.append(".claude/CLAUDE.md")
        rules = base / "rules"
        if not rules.is_dir() or linked(rules):
            continue
        for name in sorted(paths(rules, notes)):
            if name.endswith(suffix):
                result.append(f"{folder}/rules/{name}")
    return sorted(result)


def agent_guardrails(root: Path) -> list[str]:
    """仅检测项目级 Agent 确定性护栏/MCP 配置文件是否存在，不读取也不回显内容。"""
    found: list[str] = []
    for rel in AGENT_GUARDRAIL_PATHS:
        path = root
        ok = True
        for part in PurePosixPath(rel).parts:
            path = path / part
            if not path.exists() or linked(path):
                ok = False
                break
        if ok and path.is_file():
            found.append(rel)
    return sorted(found)


def collect_governance(root: Path, files: set[str]) -> dict[str, list[str]]:
    ownership: list[str] = []
    templates: list[str] = []
    hooks: list[str] = []
    commit: list[str] = []
    security: list[str] = []
    env_examples: list[str] = []
    adrs: list[str] = []
    for rel in sorted(files):
        p = PurePosixPath(rel)
        name = p.name
        lower = name.lower()
        if name in {"CODEOWNERS", "OWNERS"}:
            ownership.append(rel)
        if lower == "pull_request_template.md" or (
            rel.lower().startswith((".github/pull_request_template/", ".gitlab/merge_request_templates/"))
            and lower.endswith(".md")
        ):
            templates.append(rel)
        if (
            rel.startswith(".husky/")
            or name in {".pre-commit-config.yaml", ".pre-commit-config.yml", "lefthook.yml", "lefthook.yaml", ".lefthook.yml"}
        ):
            hooks.append(rel)
        if re.fullmatch(
            r"(?:commitlint\.config\..+|\.commitlintrc.*|\.czrc|\.cz\.json|\.releaserc.*|release-please-config\.json)",
            name,
        ) or rel == ".changeset/config.json":
            commit.append(rel)
        if (
            name in {"SECURITY.md", ".gitleaks.toml", "gitleaks.toml", "renovate.json", "renovate.json5"}
            or rel in {".github/dependabot.yml", ".github/dependabot.yaml"}
            or name.startswith(".semgrep")
        ):
            security.append(rel)
        if lower in ENV_EXAMPLES:
            env_examples.append(rel)
        if re.match(r"^(?:docs/)?adrs?/[^/]+\.md$", rel, re.I):
            adrs.append(rel)
    return {
        "ownership": ownership,
        "templates": templates,
        "hooks": hooks,
        "commit": commit,
        "security": security,
        "env_examples": env_examples,
        "adrs": adrs[:12],
        "agent_guardrails": agent_guardrails(root),
    }


def scan(root: Path, files: set[str] | None = None, notes: list[str] | None = None) -> dict[str, Any]:
    notes = [] if notes is None else notes
    files = paths(root, notes) if files is None else files
    modules: dict[str, dict[str, Any]] = {}
    packages: dict[str, dict[str, Any]] = {}
    for rel in sorted(files):
        path = PurePosixPath(rel)
        if path.name not in MARKERS:
            continue
        key = str(path.parent)
        mod = modules.setdefault(key, module_record())
        mod["evidence"].append(rel)
        if path.name == "package.json":
            pkg = packages[key] = package(root, rel, notes)
            deps: set[str] = set()
            for field in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
                if isinstance(pkg.get(field), dict):
                    deps.update(pkg[field])
            for dep, label in (("vue", "Vue"), ("nuxt", "Vue"), ("react", "React"), ("next", "React")):
                if dep in deps:
                    mod["stacks"].append(label)
            scripts = pkg.get("scripts")
            if isinstance(scripts, dict):
                mod["scripts"] = sorted(
                    k for k, v in scripts.items()
                    if isinstance(v, str) and v.strip() and is_check_script(k)
                )
                if mod["scripts"]:
                    values = {name: scripts[name] for name in mod["scripts"]}
                    payload = json.dumps(values, sort_keys=True).encode()
                    mod["scripts_sha256"] = hashlib.sha256(payload).hexdigest()
                for name in mod["scripts"]:
                    body = scripts[name].strip()
                    if STUB_SCRIPT.fullmatch(body):
                        notes.append(f"{rel} 的 {name} 可能是占位脚本，核实其退出条件")
                    elif SWALLOW_SCRIPT.search(body):
                        notes.append(f"{rel} 的 {name} 包含忽略失败或空测试通过参数，核实门禁有效性")
        elif path.name == "pyproject.toml":
            tools, digest = inspect_pyproject(root, rel, notes)
            if tools:
                mod["py_tools"] = tools
            if digest:
                mod["config_sha256"] = digest
        mod["stacks"].append(MARKERS[path.name])
    manifest_roots = set(modules)
    for rel in sorted(files):
        path = PurePosixPath(rel)
        if path.name == "CMakePresets.json":
            key = str(path.parent)
            if key in modules:
                presets, digest = inspect_cmake_presets(root, rel, notes)
                if presets:
                    modules[key]["presets"] = presets
                if digest:
                    if python_digest := modules[key].get("config_sha256"):
                        sources = {"pyproject.toml": python_digest, "CMakePresets.json": digest}
                        digest = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
                    modules[key]["config_sha256"] = digest
        lang = "C++" if path.suffix == ".C" else EXTENSIONS.get(path.suffix.lower())
        if not lang:
            continue
        makefile = None
        for parent in path.parents:
            key = str(parent)
            if key in manifest_roots:
                break
            candidate = str(parent / "Makefile")
            if lang in {"C", "C++"} and candidate in files:
                makefile = candidate
                break
        mod = modules.setdefault(key, module_record())
        if makefile and not mod["evidence"]:
            mod["evidence"].append(makefile)
        if is_test_file(rel):
            mod["tests"].append(rel)
        mod["sources"].setdefault(lang, rel)
    for key, mod in modules.items():
        mod["test_count"] = len(mod["tests"])
        mod["tests"] = mod["tests"][:3]
        tags = set(mod["stacks"])
        tags.update(set(mod["sources"]) & {"Vue", "Java", "Kotlin", "Rust", "C", "C++", "Go"})
        if not tags:
            tags.update(mod["sources"])
        if key in packages:
            mod["manager"], mod["manager_source"] = manager(PurePosixPath(key), files, packages)
            if not mod["manager"]:
                notes.append(f"{key} 包管理器不确定，核实后再执行脚本")
        if "Python" in tags:
            pm, pm_src = py_manager(PurePosixPath(key), files)
            if pm:
                mod["py_manager"] = pm
                mod["py_manager_source"] = pm_src
        mod["stacks"] = sorted(tags)
    native = native_rules(root, files, notes)
    native_set = set(native)
    docs = sorted(f for f in files if PurePosixPath(f).name in INFO and f not in native_set)
    ci = sorted(f for f in files if is_ci_file(f))
    ci_sha256 = digest_files(root, ci, notes, "CI")
    configs = sorted(f for f in files if CONFIG_PATTERN.fullmatch(PurePosixPath(f).name))
    governance = collect_governance(root, files)
    result: dict[str, Any] = {
        "modules": dict(sorted(modules.items())),
        "docs": docs,
        "ci": ci,
        "configs": configs,
        "governance": governance,
        "native_rules": native,
        "notes": notes,
        "files_considered": len(files),
    }
    if ci_sha256:
        result["ci_sha256"] = ci_sha256
    return result
