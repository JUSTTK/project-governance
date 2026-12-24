"""只读静态架构线索与模块级依赖图采集。仅输出路径、模块边与环路，不执行代码或回显源码。"""
import ast
import json
import re
from collections import Counter, defaultdict, deque
from pathlib import Path, PurePosixPath
from typing import Any

from inventory import TEST_DIR, is_test_file, safe_read

MAX_SOURCE_FILES = 2000
MAX_NODES = 60
MAX_EDGES = 300
MAX_CYCLES = 20
MAX_LIST = 16

CONTRACT_NAME = re.compile(
    r"(?:^.+\.(?:proto|graphql|gql|schema\.json)$|"
    r"^(?:openapi|swagger)(?:[._-][\w.-]+)?\.(?:ya?ml|json)$)",
    re.I,
)
MIGRATION_SEGMENTS = {"migrations", "migrate", "flyway"}
LAYER_NAMES = {
    "domain", "application", "infrastructure", "infra", "ports", "adapters",
    "controllers", "controller", "services", "service", "repositories", "repository",
    "handlers", "handler", "routes", "routers", "models", "entities", "usecases",
    "use_cases", "core", "plugins", "modules", "features", "components", "stores",
    "api", "cmd", "pkg", "internal",
}
SAFE_WORKSPACE = re.compile(r"^[\w./*@!-]+$")
JS_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs", ".vue")
JS_SUFFIXES = set(JS_EXTENSIONS)
TSCONFIG_NAMES = ("tsconfig.json", "jsconfig.json", "tsconfig.app.json")
JS_IMPORT = re.compile(
    r"""(?:^|[\s;{}()=,:])(?:import(?:\s+type)?\s+(?:[\w*{}\s,$]+\s+from\s+)?|"""
    r"""export\s+(?:\*(?:\s+as\s+\w+)?|\{[^}]*\})\s+from\s+|"""
    r"""(?:require|import)\s*\(\s*)["']([^"'\r\n]+)["']""",
    re.M,
)
VUE_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script>", re.I | re.S)
GO_MODULE = re.compile(r"^\s*module\s+([^\s]+)", re.M)
GO_SINGLE_IMPORT = re.compile(r'^\s*import\s+(?:[\w._]+\s+)?"([^"\r\n]+)"', re.M)
GO_BLOCK_IMPORT = re.compile(r"^\s*import\s*\((.*?)\)", re.M | re.S)
GO_IMPORT_STR = re.compile(r'"([^"\r\n]+)"')
PY_ALL = re.compile(r"^__all__\s*(?::[^=]+)?=", re.M)


def _read_optional(root: Path, rel: str) -> str | None:
    try:
        return safe_read(root, rel)
    except (OSError, ValueError):
        return None


def _is_test_area(rel: str) -> bool:
    return is_test_file(rel) or bool(TEST_DIR.search(rel))


def _strip_c_comments(body: str, raw_backtick: bool = False) -> str:
    """移除 // 与 /* */ 注释并保留引号字符串；支持 JS 转义反引号与 Go 原始反引号串。"""
    out: list[str] = []
    i, n = 0, len(body)
    while i < n:
        ch = body[i]
        if ch in ('"', "'", "`"):
            quote = ch
            allow_escape = not (raw_backtick and quote == "`")
            out.append(ch)
            i += 1
            while i < n:
                c = body[i]
                out.append(c)
                if c == "\\" and allow_escape and i + 1 < n:
                    out.append(body[i + 1])
                    i += 2
                    continue
                if c == quote:
                    i += 1
                    break
                i += 1
            continue
        if ch == "/" and i + 1 < n:
            nxt = body[i + 1]
            if nxt == "/":
                end = body.find("\n", i + 2)
                if end == -1:
                    break
                out.append("\n")
                i = end + 1
                continue
            if nxt == "*":
                end = body.find("*/", i + 2)
                if end == -1:
                    break
                out.append("\n" * body[i:end + 2].count("\n"))
                i = end + 2
                continue
        out.append(ch)
        i += 1
    return "".join(out)


def _parse_jsonc(body: str) -> dict[str, Any] | None:
    """容错解析含注释和尾逗号的 tsconfig/jsconfig，仅返回 dict 对象。"""
    clean = _strip_c_comments(body)
    # 仅移除不在字符串内的尾逗号
    out: list[str] = []
    i, n = 0, len(clean)
    while i < n:
        ch = clean[i]
        if ch == '"':
            out.append(ch)
            i += 1
            while i < n:
                c = clean[i]
                out.append(c)
                if c == "\\" and i + 1 < n:
                    out.append(clean[i + 1])
                    i += 2
                    continue
                if c == '"':
                    i += 1
                    break
                i += 1
            continue
        if ch == ",":
            j = i + 1
            while j < n and clean[j] in " \t\r\n":
                j += 1
            if j < n and clean[j] in "}]":
                i += 1
                continue
        out.append(ch)
        i += 1
    try:
        data = json.loads("".join(out))
    except (ValueError, RecursionError):
        return None
    return data if isinstance(data, dict) else None


def _load_package_jsons(root: Path, files: set[str]) -> dict[str, dict[str, Any]]:
    result: dict[str, dict[str, Any]] = {}
    for rel in sorted(files):
        if PurePosixPath(rel).name != "package.json":
            continue
        body = _read_optional(root, rel)
        if not body:
            continue
        try:
            data = json.loads(body)
        except (ValueError, RecursionError):
            continue
        if isinstance(data, dict):
            result[rel] = data
    return result


def _resolve_rel_posix(base_dir: str, rel_ref: str) -> str | None:
    parts = list(PurePosixPath(base_dir).parts)
    if parts == ["."]:
        parts = []
    for part in PurePosixPath(rel_ref.replace("\\", "/")).parts:
        if part == ".":
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
            continue
        parts.append(part)
    return "/".join(parts) if parts else "."


def _load_ts_paths(root: Path, files: set[str]) -> dict[str, tuple[str, dict[str, list[str]]]]:
    """提取每个目录 tsconfig/jsconfig 的 baseUrl 与 paths 别名映射（含浅层本地 extends）。"""
    configs: dict[str, tuple[str, dict[str, list[str]]]] = {}

    def read_opts(rel: str, depth: int = 0) -> tuple[str | None, dict[str, list[str]]]:
        if depth > 3 or rel not in files:
            return None, {}
        body = _read_optional(root, rel)
        parsed = _parse_jsonc(body) if body else None
        if not parsed:
            return None, {}
        base_url: str | None = None
        paths_map: dict[str, list[str]] = {}
        parent_ref = parsed.get("extends")
        if isinstance(parent_ref, str) and parent_ref.startswith((".", "/")):
            cand = parent_ref if parent_ref.endswith(".json") else parent_ref + ".json"
            parent_rel = _resolve_rel_posix(str(PurePosixPath(rel).parent), cand)
            if parent_rel and parent_rel in files:
                base_url, paths_map = read_opts(parent_rel, depth + 1)
        opts = parsed.get("compilerOptions")
        if isinstance(opts, dict):
            if isinstance(opts.get("baseUrl"), str) and opts["baseUrl"].strip():
                base_url = opts["baseUrl"].strip()
            raw_paths = opts.get("paths")
            if isinstance(raw_paths, dict):
                for alias, targets in raw_paths.items():
                    if isinstance(alias, str) and isinstance(targets, list):
                        clean = [t.strip() for t in targets if isinstance(t, str) and t.strip()]
                        if clean:
                            paths_map[alias] = clean
        return base_url, paths_map

    for rel in sorted(files):
        name = PurePosixPath(rel).name
        if name not in TSCONFIG_NAMES:
            continue
        folder = str(PurePosixPath(rel).parent)
        if folder in configs:
            continue
        base_url, paths_map = read_opts(rel)
        if base_url or paths_map:
            configs[folder] = (base_url or ".", paths_map)
    return configs


def _valid_workspace(entry: str) -> str | None:
    val = entry.strip().strip("\"'")
    if not val or ".." in PurePosixPath(val).parts or not SAFE_WORKSPACE.fullmatch(val):
        return None
    return val


def _collect_workspaces(root: Path, files: set[str], packages: dict[str, dict[str, Any]]) -> list[str]:
    found: list[str] = []
    for rel in sorted(files):
        name = PurePosixPath(rel).name
        if name == "package.json":
            ws = packages.get(rel, {}).get("workspaces")
            items = ws.get("packages") if isinstance(ws, dict) else ws
            if isinstance(items, list):
                found.extend(clean for raw in items if isinstance(raw, str) and (clean := _valid_workspace(raw)))
        elif name == "pnpm-workspace.yaml":
            found.extend(_parse_pnpm_workspace(_read_optional(root, rel) or ""))
        elif name == "Cargo.toml":
            found.extend(_parse_cargo_workspace(_read_optional(root, rel) or ""))
        elif name == "go.work":
            found.extend(_parse_go_work(_read_optional(root, rel) or ""))
    return list(dict.fromkeys(found))[:MAX_LIST]


def _parse_pnpm_workspace(body: str) -> list[str]:
    found: list[str] = []
    in_packages = False
    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("packages:"):
            in_packages = True
            continue
        if in_packages:
            if line.startswith("- "):
                if clean := _valid_workspace(line[2:]):
                    found.append(clean)
            elif not raw_line.startswith((" ", "\t")):
                in_packages = False
    return found


def _parse_cargo_workspace(body: str) -> list[str]:
    in_ws = collecting = False
    buf: list[str] = []
    for raw_line in body.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line:
            continue
        if line.startswith("["):
            in_ws = line == "[workspace]"
            collecting = False
            continue
        if in_ws and re.match(r"^members\s*=", line):
            collecting = True
            buf.append(line.split("=", 1)[1])
            if "]" in line:
                collecting = False
        elif collecting:
            buf.append(line)
            if "]" in line:
                collecting = False
    return [clean for raw in re.findall(r"""["']([^"']+)["']""", " ".join(buf)) if (clean := _valid_workspace(raw))]


def _parse_go_work(body: str) -> list[str]:
    found: list[str] = []
    in_use = False
    for raw_line in body.splitlines():
        line = raw_line.split("//", 1)[0].strip()
        if not line:
            continue
        if line.startswith("use ("):
            in_use = True
            continue
        if in_use:
            if line.startswith(")"):
                in_use = False
            elif clean := _valid_workspace(line):
                found.append(clean)
        elif line.startswith("use "):
            if clean := _valid_workspace(line[4:]):
                found.append(clean)
    return found


def _collect_assets(files: set[str], packages: dict[str, dict[str, Any]]) -> tuple[list[str], list[str], list[str], list[str]]:
    contracts: list[str] = []
    migrations: set[str] = set()
    boundaries: set[str] = set()
    layers: set[str] = set()
    for rel in sorted(files):
        p = PurePosixPath(rel)
        parts = p.parts
        test_area = _is_test_area(rel)
        if not test_area and CONTRACT_NAME.fullmatch(p.name):
            contracts.append(rel)
        if not test_area:
            for idx, part in enumerate(parts[:-1]):
                low = part.lower()
                if low in MIGRATION_SEGMENTS:
                    migrations.add("/".join(parts[:idx + 1]))
                elif low == "versions" and idx > 0 and parts[idx - 1].lower() == "alembic":
                    migrations.add("/".join(parts[:idx + 1]))
                if low == "internal":
                    boundaries.add("/".join(parts[:idx + 1]) + "/")
                if low in LAYER_NAMES:
                    layers.add(low)
        if p.name == "package.json" and "exports" in packages.get(rel, {}):
            boundaries.add(f"{rel}#exports")
    return contracts[:MAX_LIST], sorted(migrations)[:MAX_LIST], sorted(boundaries)[:MAX_LIST], sorted(layers)[:MAX_LIST]


def _owner_module(rel: str, manifest_roots: set[str]) -> str:
    for parent in PurePosixPath(rel).parents:
        key = str(parent)
        if key in manifest_roots:
            return key
    return "."


def _python_index(py_files: list[str], manifest_roots: set[str]) -> dict[str, dict[str, str]]:
    """按每个清单模块及常见源码根建立模块名到仓库相对路径的静态索引。"""
    index: dict[str, dict[str, str]] = defaultdict(dict)
    for rel in py_files:
        owner = _owner_module(rel, manifest_roots)
        sub = rel if owner == "." else rel[len(owner) + 1:]
        sub_path = PurePosixPath(sub)
        candidates = [sub_path]
        if sub_path.parts and sub_path.parts[0] in {"src", "lib", "scripts"} and len(sub_path.parts) > 1:
            candidates.append(PurePosixPath(*sub_path.parts[1:]))
        for cand in candidates:
            stem_parts = list(cand.parts[:-1]) + ([cand.stem] if cand.stem != "__init__" else [])
            if stem_parts:
                index[owner].setdefault(".".join(stem_parts), rel)
    return index


def _resolve_py_module(mod_name: str, table: dict[str, str]) -> str | None:
    parts = mod_name.split(".")
    while parts:
        name = ".".join(parts)
        if name in table:
            return table[name]
        parts.pop()
    return None


def _resolve_py_sibling(rel_dir: PurePosixPath, mod_name: str, file_set: set[str]) -> str | None:
    probe = rel_dir.joinpath(*mod_name.split("."))
    for cand in (f"{probe.as_posix()}.py", f"{probe.as_posix()}/__init__.py"):
        clean = cand.removeprefix("./")
        if clean in file_set:
            return clean
    return None


def _python_edges(
    root: Path,
    py_files: list[str],
    manifest_roots: set[str],
    boundaries: list[str],
) -> tuple[list[tuple[str, str]], int]:
    index = _python_index(py_files, manifest_roots)
    file_set = set(py_files)
    edges: list[tuple[str, str]] = []
    skipped = 0
    for rel in py_files:
        body = _read_optional(root, rel)
        if body is None:
            skipped += 1
            continue
        try:
            tree = ast.parse(body)
        except (SyntaxError, ValueError, RecursionError):
            skipped += 1
            continue
        if PurePosixPath(rel).name == "__init__.py" and PY_ALL.search(body):
            entry = f"{rel}#__all__"
            if entry not in boundaries and len(boundaries) < MAX_LIST:
                boundaries.append(entry)
        owner = _owner_module(rel, manifest_roots)
        table = index.get(owner, {})
        rel_dir = PurePosixPath(rel).parent
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    target = _resolve_py_module(alias.name, table) or _resolve_py_sibling(rel_dir, alias.name, file_set)
                    if target and target != rel:
                        edges.append((rel, target))
            elif isinstance(node, ast.ImportFrom):
                if node.level > 0:
                    base = rel_dir
                    for _ in range(node.level - 1):
                        if not base.parts:
                            break
                        base = base.parent
                    prefix = base.joinpath(*node.module.split(".")) if node.module else base
                    probes: list[PurePosixPath] = [prefix]
                    for alias in node.names:
                        if alias.name != "*":
                            probes.append(prefix / alias.name)
                    for probe in probes:
                        for cand in (f"{probe.as_posix()}.py", f"{probe.as_posix()}/__init__.py"):
                            clean = cand.removeprefix("./")
                            if clean in file_set and clean != rel:
                                edges.append((rel, clean))
                                break
                elif node.module:
                    target = _resolve_py_module(node.module, table) or _resolve_py_sibling(rel_dir, node.module, file_set)
                    if target and target != rel:
                        edges.append((rel, target))
                    else:
                        for alias in node.names:
                            if alias.name != "*":
                                sub_name = f"{node.module}.{alias.name}"
                                sub_target = _resolve_py_module(sub_name, table) or _resolve_py_sibling(rel_dir, sub_name, file_set)
                                if sub_target and sub_target != rel:
                                    edges.append((rel, sub_target))
    return edges, skipped


def _resolve_js_path(base: str, file_set: set[str]) -> str | None:
    if base in file_set:
        return base
    stem = re.sub(r"\.[cm]?js$", "", base)
    for root_cand in dict.fromkeys((base, stem)):
        for ext in JS_EXTENSIONS:
            if (cand := root_cand + ext) in file_set:
                return cand
            if (idx := f"{root_cand}/index{ext}") in file_set:
                return idx
    return None


def _resolve_js_relative(src: str, spec: str, file_set: set[str]) -> str | None:
    resolved = _resolve_rel_posix(str(PurePosixPath(src).parent), spec)
    if not resolved or resolved == ".":
        return None
    return _resolve_js_path(resolved, file_set)


def _resolve_js_alias(
    src: str,
    spec: str,
    ts_configs: dict[str, tuple[str, dict[str, list[str]]]],
    file_set: set[str],
) -> str | None:
    for parent in PurePosixPath(src).parents:
        folder = str(parent)
        if folder not in ts_configs:
            continue
        base_url, paths_map = ts_configs[folder]
        root_dir = _resolve_rel_posix(folder, base_url) or folder
        for pattern, replacements in paths_map.items():
            if "*" in pattern:
                pre, suf = pattern.split("*", 1)
                if spec.startswith(pre) and spec.endswith(suf) and len(spec) >= len(pre) + len(suf):
                    matched = spec[len(pre):len(spec) - len(suf) if suf else len(spec)]
                    for rep in replacements:
                        candidate = rep.replace("*", matched, 1)
                        resolved = _resolve_rel_posix(root_dir, candidate)
                        if resolved and (hit := _resolve_js_path(resolved, file_set)):
                            return hit
            elif spec == pattern:
                for rep in replacements:
                    resolved = _resolve_rel_posix(root_dir, rep)
                    if resolved and (hit := _resolve_js_path(resolved, file_set)):
                        return hit
        if base_url != "." or not spec.startswith("@"):
            resolved = _resolve_rel_posix(root_dir, spec)
            if resolved and (hit := _resolve_js_path(resolved, file_set)):
                return hit
        break
    return None


def _js_workspace_packages(packages: dict[str, dict[str, Any]]) -> dict[str, str]:
    pkgs: dict[str, str] = {}
    for rel, data in packages.items():
        if isinstance(data.get("name"), str) and data["name"].strip():
            pkgs[data["name"].strip()] = str(PurePosixPath(rel).parent)
    return pkgs


def _js_edges(
    root: Path,
    js_files: list[str],
    packages: dict[str, dict[str, Any]],
    ts_configs: dict[str, tuple[str, dict[str, list[str]]]],
) -> tuple[list[tuple[str, str]], list[tuple[str, str]], int]:
    """返回 (文件级边, 工作区跨包模块边, 跳过计数)。"""
    file_set = set(js_files)
    pkgs = _js_workspace_packages(packages)
    file_edges: list[tuple[str, str]] = []
    pkg_edges: list[tuple[str, str]] = []
    skipped = 0
    for rel in js_files:
        body = _read_optional(root, rel)
        if body is None:
            skipped += 1
            continue
        if rel.lower().endswith(".vue"):
            scripts = VUE_SCRIPT.findall(body)
            if not scripts:
                continue
            body = "\n".join(scripts)
        clean = _strip_c_comments(body, raw_backtick=False)
        for match in JS_IMPORT.finditer(clean):
            spec = match[1].strip()
            if spec.startswith(("./", "../")):
                target = _resolve_js_relative(rel, spec, file_set)
                if target and target != rel:
                    file_edges.append((rel, target))
                continue
            if ts_configs:
                alias_target = _resolve_js_alias(rel, spec, ts_configs, file_set)
                if alias_target and alias_target != rel:
                    file_edges.append((rel, alias_target))
                    continue
            if pkgs:
                parts = spec.split("/")
                pkg_name = "/".join(parts[:2]) if spec.startswith("@") and len(parts) >= 2 else parts[0]
                if pkg_name in pkgs:
                    pkg_edges.append((rel, pkgs[pkg_name]))
    return file_edges, pkg_edges, skipped


def _go_edges(root: Path, go_files: list[str], all_files: set[str]) -> tuple[list[tuple[str, str]], int]:
    modules: list[tuple[str, str]] = []
    for rel in sorted(all_files):
        if PurePosixPath(rel).name != "go.mod":
            continue
        mod_body = "\n".join(line.split("//", 1)[0] for line in (_read_optional(root, rel) or "").splitlines())
        if m := GO_MODULE.search(mod_body):
            modules.append((m[1].strip("\"'"), str(PurePosixPath(rel).parent)))
    modules.sort(key=lambda item: len(item[0]), reverse=True)
    if not modules:
        return [], 0
    go_dirs = {str(PurePosixPath(f).parent) for f in go_files}
    edges: list[tuple[str, str]] = []
    skipped = 0
    for rel in go_files:
        body = _read_optional(root, rel)
        if body is None:
            skipped += 1
            continue
        clean = _strip_c_comments(body, raw_backtick=True)
        imports = list(GO_SINGLE_IMPORT.findall(clean))
        for block in GO_BLOCK_IMPORT.findall(clean):
            imports.extend(GO_IMPORT_STR.findall(block))
        src_pkg = str(PurePosixPath(rel).parent)
        for spec in imports:
            for mod_path, mod_dir in modules:
                if spec == mod_path or spec.startswith(mod_path + "/"):
                    suffix = spec[len(mod_path):].lstrip("/")
                    target = str(PurePosixPath(mod_dir) / suffix) if suffix else mod_dir
                    if target in go_dirs and target != src_pkg:
                        edges.append((src_pkg, target))
                    break
    return edges, skipped


def _unit_name(rel: str, manifest_roots: set[str], granularity: str) -> str:
    p = PurePosixPath(rel)
    if granularity == "module":
        return str(p.parent) if p.stem in {"__init__", "index"} else str(p.with_suffix(""))
    owner = _owner_module(rel, manifest_roots)
    if len(manifest_roots) > 1 and owner != ".":
        return owner
    directory = str(p.parent)
    parts = PurePosixPath(directory).parts
    if len(parts) > 3:
        return "/".join(parts[:3])
    return directory


def _collapse_file_edges(
    file_edges: list[tuple[str, str]],
    pkg_edges: list[tuple[str, str]],
    manifest_roots: set[str],
) -> set[tuple[str, str]]:
    """按清单模块独立判定目录级/模块级粒度，避免无关子目录折叠扁平模块。"""
    cross_owners = {_owner_module(src, manifest_roots) for src, _ in pkg_edges}
    for src, dst in file_edges:
        if str(PurePosixPath(src).parent) != str(PurePosixPath(dst).parent):
            cross_owners.add(_owner_module(src, manifest_roots))
            cross_owners.add(_owner_module(dst, manifest_roots))
    result: set[tuple[str, str]] = set()
    for src, dst in file_edges:
        gran_src = "dir" if _owner_module(src, manifest_roots) in cross_owners else "module"
        gran_dst = "dir" if _owner_module(dst, manifest_roots) in cross_owners else "module"
        u = _unit_name(src, manifest_roots, gran_src)
        v = _unit_name(dst, manifest_roots, gran_dst)
        if u != v:
            result.add((u, v))
    for src, dst_mod in pkg_edges:
        u = _unit_name(src, manifest_roots, "dir")
        if u != dst_mod:
            result.add((u, dst_mod))
    return result


def _allocate_budget(buckets: dict[str, list[str]], limit: int) -> tuple[dict[str, list[str]], int]:
    """按语言公平分配源码文件预算，避免多语言仓库中靠后的语言被饿死。"""
    chosen: dict[str, list[str]] = {k: [] for k in buckets}
    active = [k for k, items in buckets.items() if items]
    remaining = limit
    while active and remaining > 0:
        share = max(1, remaining // len(active))
        next_active: list[str] = []
        for key in active:
            if remaining <= 0:
                break
            already = len(chosen[key])
            take = min(share, len(buckets[key]) - already, remaining)
            if take > 0:
                chosen[key].extend(buckets[key][already:already + take])
                remaining -= take
            if len(chosen[key]) < len(buckets[key]):
                next_active.append(key)
        active = next_active
    capped = sum(len(buckets[k]) - len(chosen[k]) for k in buckets)
    return chosen, capped


def _tarjan_scc(nodes: list[str], adj: dict[str, list[str]]) -> list[list[str]]:
    index_counter = 0
    indices: dict[str, int] = {}
    lowlink: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    sccs: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = lowlink[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)
        for w in adj.get(v, ()):
            if w not in indices:
                strongconnect(w)
                lowlink[v] = min(lowlink[v], lowlink[w])
            elif w in on_stack:
                lowlink[v] = min(lowlink[v], indices[w])
        if lowlink[v] == indices[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                sccs.append(sorted(comp))

    for node in nodes:
        if node not in indices:
            strongconnect(node)
    return sccs


def _normalize_cycle(path: list[str]) -> tuple[str, ...]:
    core = path[:-1]
    idx = min(range(len(core)), key=lambda i: core[i])
    rotated = core[idx:] + core[:idx]
    return tuple(rotated) + (rotated[0],)


def _find_cycles(nodes: list[str], adj: dict[str, list[str]]) -> list[list[str]]:
    found: set[tuple[str, ...]] = set()
    for scc in _tarjan_scc(nodes, adj):
        members = set(scc)
        for start in scc:
            if len(found) >= MAX_CYCLES:
                break
            queue: deque[list[str]] = deque([[start]])
            visited = {start}
            while queue:
                path = queue.popleft()
                tail = path[-1]
                for nxt in adj.get(tail, ()):
                    if nxt not in members:
                        continue
                    if nxt == start:
                        found.add(_normalize_cycle(path + [start]))
                        queue.clear()
                        break
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append(path + [nxt])
    return [list(c) for c in sorted(found)][:MAX_CYCLES]


def _summarize_graph(unit_edges: set[tuple[str, str]], languages: list[str],
                     files_analyzed: int, skipped: int, budget_capped: int) -> dict[str, Any]:
    """先在全量模块边上计算环路、入度与出度指标，再对输出节点和边列表做确定性截断。"""
    all_edges = sorted(unit_edges)
    all_nodes = sorted({n for edge in all_edges for n in edge})
    adj: dict[str, list[str]] = defaultdict(list)
    in_deg: Counter[str] = Counter()
    out_deg: Counter[str] = Counter()
    for u, v in all_edges:
        adj[u].append(v)
        out_deg[u] += 1
        in_deg[v] += 1

    cycles = _find_cycles(all_nodes, adj)
    roots = [n for n in all_nodes if in_deg[n] == 0 and out_deg[n] > 0][:MAX_LIST]
    leaves = [n for n in all_nodes if out_deg[n] == 0 and in_deg[n] > 0][:MAX_LIST]
    fan_in_top = [[n, c] for n, c in sorted(in_deg.items(), key=lambda x: (-x[1], x[0]))[:8]]

    truncated = budget_capped > 0 or len(all_nodes) > MAX_NODES or len(all_edges) > MAX_EDGES
    if len(all_nodes) > MAX_NODES:
        cycle_nodes = {n for c in cycles for n in c}
        ranked = sorted(all_nodes, key=lambda n: (n not in cycle_nodes, -(in_deg[n] + out_deg[n]), n))
        keep = set(ranked[:MAX_NODES])
        out_nodes = sorted(keep)
        out_edges = [(u, v) for u, v in all_edges if u in keep and v in keep][:MAX_EDGES]
    else:
        out_nodes = all_nodes
        out_edges = all_edges[:MAX_EDGES]

    return {
        "languages": languages,
        "files_analyzed": files_analyzed,
        "files_skipped": skipped,
        "truncated": truncated,
        "nodes": out_nodes,
        "edges": [list(edge) for edge in out_edges],
        "cycles": cycles,
        "roots": roots,
        "leaves": leaves,
        "fan_in_top": fan_in_top,
    }


def analyze(root: Path, inv: dict[str, Any], files: set[str] | None = None) -> dict[str, Any]:
    """生成只读架构画像：契约、迁移、工作区、边界、分层线索与模块级依赖图。"""
    all_files = set(files) if files is not None else set()
    manifest_roots = set(inv.get("modules", {}))
    packages = _load_package_jsons(root, all_files)
    ts_configs = _load_ts_paths(root, all_files)
    contracts, migrations, boundaries, layer_clues = _collect_assets(all_files, packages)
    workspaces = _collect_workspaces(root, all_files, packages)

    prod_files = sorted(f for f in all_files if not _is_test_area(f))
    buckets = {
        "Python": [f for f in prod_files if f.lower().endswith(".py")],
        "JS/TS": [f for f in prod_files if PurePosixPath(f).suffix.lower() in JS_SUFFIXES],
        "Go": [f for f in prod_files if f.lower().endswith(".go")],
    }
    allocated, budget_capped = _allocate_budget(buckets, MAX_SOURCE_FILES)
    skipped = budget_capped

    languages: list[str] = []
    unit_edges: set[tuple[str, str]] = set()
    if allocated["Python"]:
        languages.append("Python")
        py_edges, py_skip = _python_edges(root, allocated["Python"], manifest_roots, boundaries)
        skipped += py_skip
        unit_edges.update(_collapse_file_edges(py_edges, [], manifest_roots))
    if allocated["JS/TS"]:
        languages.append("JS/TS")
        js_file_edges, js_pkg_edges, js_skip = _js_edges(root, allocated["JS/TS"], packages, ts_configs)
        skipped += js_skip
        unit_edges.update(_collapse_file_edges(js_file_edges, js_pkg_edges, manifest_roots))
    if allocated["Go"]:
        languages.append("Go")
        go_pkg_edges, go_skip = _go_edges(root, allocated["Go"], all_files)
        skipped += go_skip
        unit_edges.update(go_pkg_edges)

    files_analyzed = sum(len(v) for v in allocated.values())
    return {
        "contracts": contracts,
        "migrations": migrations,
        "workspaces": workspaces,
        "boundaries": sorted(boundaries)[:MAX_LIST],
        "layer_clues": layer_clues,
        "graph": _summarize_graph(unit_edges, languages, files_analyzed, skipped, budget_capped),
    }
