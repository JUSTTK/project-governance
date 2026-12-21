"""只读仓库证据采集。只读取必要的清单，不导入项目代码。"""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat

IGNORE = set("""
.git .hg .svn .idea .vscode .venv venv env __pycache__ .pytest_cache .mypy_cache
.ruff_cache .tox .nox .cache .next .nuxt .output .gradle .mvn .yarn .pnpm-store
node_modules vendor third_party external build dist out target coverage site-packages
.agents .codex .claude .gemini .cursor .windsurf .devin .opencode .kiro .worktrees
""".split())
MARKERS = {
    "go.mod": "Go", "go.work": "Go",
    "pom.xml": "Maven", "build.gradle": "Gradle", "build.gradle.kts": "Gradle",
    "CMakeLists.txt": "CMake", "meson.build": "Meson",
    "pyproject.toml": "Python", "requirements.txt": "Python", "setup.py": "Python",
    "setup.cfg": "Python", "Pipfile": "Python", "package.json": "JS/TS",
}
LOCKS = {"pnpm-lock.yaml": "pnpm", "package-lock.json": "npm", "yarn.lock": "yarn",
         "bun.lock": "bun", "bun.lockb": "bun"}
INFO = {"AGENTS.md", "AGENTS.override.md", "CLAUDE.md", "GEMINI.md", "CONSTRAINTS.md",
        "ARCHITECTURE.md", "CONTRIBUTING.md", "copilot-instructions.md"}
CHECKS = {"check", "lint", "typecheck", "check:type", "type-check", "format:check",
          "test", "test:unit", "test:ci", "build", "verify", "api:check", "size:scan",
          "ui:patch:check", "lint:tw", "test:e2e"}
EXTENSIONS = {".vue": "Vue", ".jsx": "JSX", ".tsx": "JSX", ".java": "Java",
              ".c": "C", ".cc": "C++", ".cpp": "C++", ".cxx": "C++", ".hpp": "C++",
              ".go": "Go", ".py": "Python", ".ts": "TS", ".js": "JS"}
TEST = re.compile(r"(?:^|/)(?:__tests__|tests?|src/test)/|(?:^|/)test_[^/]+\.(?:py|c|C|cc|cpp|cxx)$|"
                  r"(?:_test\.(?:go|py|c|C|cc|cpp|cxx)|Tests?\.java|\.(?:spec|test)\.[cm]?[jt]sx?)$")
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
        dirs[:] = sorted(d for d in dirs if d not in IGNORE and not d.startswith("cmake-build-")
                         and not linked(parent / d))
        for name in names:
            path = parent / name
            if name.startswith(".env") or linked(path) or not path.is_file():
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
                mod["scripts"] = sorted(k for k in CHECKS if isinstance(scripts.get(k), str) and scripts[k].strip())
                if mod["scripts"]:
                    # 只输出选定脚本的联合摘要，用于发现同名命令的行为变化。
                    values = {name: scripts[name] for name in mod["scripts"]}
                    payload = json.dumps(values, sort_keys=True).encode()
                    mod["scripts_sha256"] = hashlib.sha256(payload).hexdigest()
                for name in mod["scripts"]:
                    if re.fullmatch(r"(?:true|exit 0|echo\s+.+)", scripts[name].strip(), re.I):
                        notes.append(f"{rel} 的 {name} 可能是占位脚本，核实其退出条件")
        mod["stacks"].append(MARKERS[path.name])
    manifest_roots = set(modules)
    for rel in sorted(files):
        path = PurePosixPath(rel)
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
        tags.update(set(mod["sources"]) & {"Vue", "Java", "C", "C++", "Go"})
        if not tags:
            tags.update(mod["sources"])
        if key in packages:
            mod["manager"], mod["manager_source"] = manager(PurePosixPath(key), files, packages)
            if not mod["manager"]:
                notes.append(f"{key} 包管理器不确定，核实后再执行脚本")
        mod["stacks"] = sorted(tags)
    native = native_rules(root, files, notes)
    native_set = set(native)
    docs = sorted(f for f in files if PurePosixPath(f).name in INFO and f not in native_set)
    ci = sorted(f for f in files if f in {".gitlab-ci.yml", "Jenkinsfile", "azure-pipelines.yml",
                                         ".circleci/config.yml", "bitbucket-pipelines.yml"}
                or f.startswith(".github/workflows/") and f.endswith((".yml", ".yaml")))
    configs = sorted(f for f in files if re.fullmatch(
        r"(?:\.?oxlint.+|\.?eslintrc.*|eslint\.config\..+|oxfmt\.config\..+|tsconfig.*\.json|"
        r"vitest\.config\..+|\.clang-tidy|\.clang-format|\.golangci\..+|checkstyle\.xml|"
        r"ruff\.toml|mypy\.ini|pytest\.ini|tox\.ini|CMakePresets\.json|Makefile|mvnw|gradlew)",
        PurePosixPath(f).name))
    return {"modules": dict(sorted(modules.items())), "docs": docs, "ci": ci,
            "configs": configs, "native_rules": native, "notes": notes, "files_considered": len(files)}
