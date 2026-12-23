"""只读仓库证据采集。只读取必要的清单，不导入项目代码。"""
import hashlib
import json
import os
import re
import stat
from pathlib import Path, PurePosixPath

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
TEST = re.compile(
    r"(?:^|/)(?:__tests__|tests?|specs?|e2e|integration|src/test|src/it)/|"
    r"(?:^|/)test_[^/]+\.(?:py|c|C|cc|cpp|cxx|rs)$|"
    r"(?:(?:_test|_spec|_unittest)\.(?:go|py|c|C|cc|cpp|cxx|rs)|"
    r"(?:Tests?|IT|Spec|TestCase)\.(?:java|kt)|"
    r"\.(?:spec|test|e2e|cy)\.(?:[cm]?[jt]sx?|vue))$",
)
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


def linked(path):
    """跳过符号链接及 Windows 目录联接点。"""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 1024)


def read(path):
    """拒绝设备、管道、链接及异常大的文件。"""
    if linked(path) or not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError(f"无法安全读取 {path.name}")
    data = path.read_bytes()
    if b"\0" in data:
        raise ValueError(f"不支持二进制文件 {path.name}")
    return data.decode("utf-8-sig")


def paths(root, notes):
    """不跨入嵌套仓库或依赖目录。记录可能影响结论的盲点。"""
    files = set()
    errors = []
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


def package(root, rel, notes):
    try:
        obj = json.loads(read(root / rel))
        if not isinstance(obj, dict):
            raise ValueError
        return obj
    except (OSError, ValueError, RecursionError):
        notes.append(f"无法解析 {rel}，未推测脚本")
        return {}


def is_check_script(name):
    return bool(CHECK_SCRIPT.match(name)) and not bool(SKIP_SCRIPT_TOKEN.search(name))


def manager(where, files, packages):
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


def py_manager(where, files):
    """从最近目录的 Python 锁文件推断依赖管理工具。"""
    for base in (where, *where.parents):
        tools = {pm: str(base / key) for key, pm in PY_LOCKS.items() if str(base / key) in files}
        if tools:
            return next(iter(tools.items())) if len(tools) == 1 else (None, None)
    return None, None


def inspect_pyproject(root, rel, notes):
    """按跨版本一致的纯标准库规则提取已知 Python 质量/测试工具节名及摘要（兼容 Python 3.10+）。"""
    try:
        raw = read(root / rel).replace("\r\n", "\n").replace("\r", "\n")
    except (OSError, ValueError):
        notes.append(f"无法读取 {rel}，未提取 Python 工具节")
        return [], None
    sections = {}
    active = None
    multiline = None
    for line in raw.splitlines():
        if multiline:
            if multiline in line:
                multiline = None
            if active:
                sections[active].append(line)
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
        for quote in ('"""', "'''"):
            if line.count(quote) % 2 == 1:
                multiline = quote
                break
    found = sorted(sections)
    if not found:
        return [], None
    payload = json.dumps({k: sections[k] for k in found}, sort_keys=True, ensure_ascii=False).encode()
    return found, hashlib.sha256(payload).hexdigest()


def inspect_cmake_presets(root, rel, notes):
    """仅提取 CMake preset 名称列表及摘要，不回显路径或环境变量值。"""
    try:
        data = json.loads(read(root / rel))
        if not isinstance(data, dict):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        notes.append(f"无法解析 {rel}，未提取 CMake preset")
        return [], None
    names = []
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


def digest_files(root, rels, notes, label):
    if not rels:
        return None
    parts = {}
    for rel in sorted(rels):
        try:
            normalized = read(root / rel).replace("\r\n", "\n").replace("\r", "\n")
            parts[rel] = hashlib.sha256(normalized.encode()).hexdigest()
        except (OSError, ValueError):
            notes.append(f"无法安全读取 {rel}，{label} 摘要未覆盖此文件")
    if not parts:
        return None
    return hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()


def module_record():
    return {"evidence": [], "stacks": [], "scripts": [], "manager": None, "tests": [], "sources": {}}


def native_rules(root, files, notes):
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


def agent_guardrails(root):
    """仅检测项目级 Agent 确定性护栏/MCP 配置文件是否存在，不读取也不回显内容。"""
    found = []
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


def collect_governance(root, files):
    ownership, templates, hooks, commit, security, env_examples, adrs = [], [], [], [], [], [], []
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


def scan(root):
    notes = []
    files = paths(root, notes)
    modules, packages = {}, {}
    for rel in sorted(files):
        path = PurePosixPath(rel)
        if path.name not in MARKERS:
            continue
        key = str(path.parent)
        mod = modules.setdefault(key, module_record())
        mod["evidence"].append(rel)
        if path.name == "package.json":
            pkg = packages[key] = package(root, rel, notes)
            deps = set()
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
                    # 只输出选定脚本的联合摘要，用于发现同名命令的行为变化。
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
                    # 单来源保留旧摘要，混合模块按配置来源合并，避免同名 preset 的变更被遮盖。
                    if python_digest := modules[key].get("config_sha256"):
                        sources = {"pyproject.toml": python_digest, "CMakePresets.json": digest}
                        digest = hashlib.sha256(json.dumps(sources, sort_keys=True).encode()).hexdigest()
                    modules[key]["config_sha256"] = digest
        # 大写 .C 常按 C++ 翻译单元处理，通用 .h 不推断语言。
        lang = "C++" if path.suffix == ".C" else EXTENSIONS.get(path.suffix.lower())
        if not lang:
            continue
        # 仅原生源码启用 Makefile 分组，避免普通工作区的任务入口切断 JS 包归属。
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
        if TEST.search(rel):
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
    ci = sorted(f for f in files if f in {".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml",
                                         ".circleci/config.yml", "bitbucket-pipelines.yml"}
                or f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")))
    ci_sha256 = digest_files(root, ci, notes, "CI")
    configs = sorted(f for f in files if CONFIG_PATTERN.fullmatch(PurePosixPath(f).name))
    governance = collect_governance(root, files)
    result = {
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
