"""项目治理文档预览、维护与静态初筛。默认只读。"""
import argparse
import errno
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

import baseline
import gates
import history
from context_audit import BUDGET, audit_data, directory, finding, inspect_links
from inventory import INFO, linked, read, scan
from release import VERSION, doctor
from rules import inspect, report

ROOT = "AGENTS.md"
QA = "CONSTRAINTS.md"
ADAPTERS = {
    "codex": None,
    "cursor": None,
    "opencode": None,
    "windsurf": None,
    "claude": ("CLAUDE.md", "@AGENTS.md"),
    "gemini": ("GEMINI.md", "@./AGENTS.md"),
    "copilot": (".github/copilot-instructions.md", None),
}
COPILOT_TEXT = {
    "zh": "先读取仓库根目录的 [AGENTS.md](../AGENTS.md)，并按目标路径检查目录级规范。",
    "en": "Read the repository root [AGENTS.md](../AGENTS.md) first, and check directory-level rules along the target path.",
}
MARK = "<!-- project-governance:"
END = MARK + "end -->"
BEGIN = re.compile(re.escape(MARK) + r"start sha256=([0-9a-f]{64}) -->")
LINK_FALLBACK_ERRNOS = {
    errno.EPERM,
    errno.EXDEV,
    errno.EACCES,
    getattr(errno, "ENOTSUP", -1),
    getattr(errno, "EOPNOTSUPP", -1),
}


def code(value):
    """文件名作为数据展示，阻止换行、标签或反引号改变 Markdown 结构。"""
    clean = re.sub(r"[\x00-\x1f`<>|\u2028\u2029]", "?", value)
    return "`" + clean + "`"


def listing(items, limit=8, lang="zh", total=None):
    values = list(items)
    sep = "、" if lang == "zh" else ", "
    text = sep.join(map(code, values[:limit]))
    count = len(values) if total is None else total
    if count > limit:
        text += f" 等 {count} 项" if lang == "zh" else f" (+{count - limit} more)"
    return text


def commands(mod):
    pm = mod["manager"]
    return [f"{pm} run {name}" if pm else name for name in mod["scripts"]]


def detect_lang(root, inv):
    """根据仓库已有根文档语言自动判断中英文；无文档时默认中文。"""
    candidates = [p for p in (ROOT, QA, "README.md", "CONTRIBUTING.md") if (root / p).is_file()]
    saw_english = False
    for rel in candidates:
        try:
            sample = read(root / rel)[:4000]
        except (OSError, ValueError):
            continue
        if re.search(r"[\u4e00-\u9fff]", sample):
            return "zh"
        if len(re.findall(r"[A-Za-z]", sample)) >= 20:
            saw_english = True
    return "en" if saw_english else "zh"


def review_points(mod, lang="zh"):
    """按已识别的模块列出待核实的具体问题；不把通用建议冒充现有契约。"""
    questions_zh = {
        "Vue": "核实单文件组件类型检查、侦听器销毁和异步状态回滚",
        "React": "核实 Hooks 依赖、Effect 清理、旧请求覆盖与渲染边界",
        "Go": "核实模块目录、构建标签、context 取消、goroutine 退出与竞态/模糊测试",
        "Java": "核实 JDK、事务回滚、资源关闭与集成测试是否实际运行",
        "Kotlin": "核实 Kotlin 协程取消、空安全边界、Gradle 任务与静态分析配置",
        "Rust": "核实 MSRV、unsafe 边界、错误传播与 cargo clippy/test 门禁",
        "C": "核实 C 标准、长度与容量、整数转换、指针所有权、Sanitizer 和失败路径资源释放",
        "C++": "核实编译目标、对象所有权、线程退出、Sanitizer 和测试注册",
        "Python": "核实解释器、虚拟环境、包导入副作用、类型检查与测试发现范围",
    }
    questions_en = {
        "Vue": "Verify SFC type-checking, watcher cleanup, and async state rollback",
        "React": "Verify Hook dependencies, Effect cleanup, stale request handling, and rendering boundaries",
        "Go": "Verify module roots, build tags, context cancellation, goroutine shutdown, and race/fuzz tests",
        "Java": "Verify JDK toolchain, transaction rollback, resource closing, and integration test execution",
        "Kotlin": "Verify coroutine cancellation, null-safety boundaries, Gradle tasks, and static analysis",
        "Rust": "Verify MSRV, unsafe boundaries, error propagation, and cargo clippy/test gates",
        "C": "Verify C standard, buffer bounds, integer conversions, pointer ownership, sanitizers, and cleanup paths",
        "C++": "Verify build targets, ownership/RAII, thread shutdown, sanitizers, and test registration",
        "Python": "Verify interpreter, virtualenv, import side effects, type checking, and test discovery",
    }
    questions = questions_en if lang == "en" else questions_zh
    points = [questions[stack] for stack in mod["stacks"] if stack in questions]
    manifests = {path.name for path in map(Path, mod["evidence"])}
    if lang == "en":
        if "go.mod" in manifests:
            points.append("Check CI scope for `go test ./...`, targeted `-run`, and `go vet ./...`")
        if "Cargo.toml" in manifests:
            points.append("Check CI scope for `cargo test`, `cargo clippy --all-targets`, and `cargo fmt --check`")
        if "pom.xml" in manifests:
            points.append("Check Maven test, verify, profiles, and skip flags")
        if manifests & {"build.gradle", "build.gradle.kts"}:
            points.append("Check Gradle subprojects, test, check, and static analysis tasks")
        if "C" in mod["stacks"] and "C++" in mod["stacks"]:
            points.append("Confirm per-target C/C++ language mode, linkage, and cross-boundary ownership")
        if "Makefile" in manifests:
            points.append("Confirm compiler, target platform, and test targets from Makefile and CI")
        if "CMakeLists.txt" in manifests:
            points.append("Verify CMake presets, build directories, and non-zero CTest case count")
        if "Python" in mod["stacks"]:
            points.append("Confirm pytest/unittest runner, targeted `-k` loop, and ruff/mypy/pyright from CI")
    else:
        if "go.mod" in manifests:
            points.append("对照 CI 确认 `go test ./...`、单测 `-run` 与 `go vet ./...` 的适用范围")
        if "Cargo.toml" in manifests:
            points.append("对照 CI 确认 `cargo test`、`cargo clippy --all-targets` 与 `cargo fmt --check` 的范围")
        if "pom.xml" in manifests:
            points.append("检查 Maven 的 test、verify、profile 与跳过参数")
        if manifests & {"build.gradle", "build.gradle.kts"}:
            points.append("检查 Gradle 的子项目、test、check 与静态分析任务")
        if "C" in mod["stacks"] and "C++" in mod["stacks"]:
            points.append("按目标确认 C / C++ 语言模式、链接约定与跨边界释放责任")
        if "Makefile" in manifests:
            points.append("从 Makefile 与 CI 确认编译器、目标平台和实际测试目标")
        if "CMakeLists.txt" in manifests:
            points.append("核对 CMake preset、构建目录与 CTest 用例数量")
        if "Python" in mod["stacks"]:
            points.append("从 CI 确认 pytest/unittest、单测 `-k` 入口及 ruff/mypy/pyright 范围")
    return points


def governance_summary(inv, lang="zh"):
    gov = inv.get("governance") or {}
    items = []
    for key in ("ownership", "hooks", "commit", "templates", "security"):
        items.extend(gov.get(key, []))
    return listing(items, 8, lang)


def render(inv, target, lang="zh"):
    """生成可重复推导的事实，项目特有的人工决策留在区块之外。"""
    agent = target == ROOT
    if lang == "en":
        lines = ["## Project Entrypoint" if agent else "## Quality Verification Basis", ""]
        if agent:
            lines.append("Read applicable rules in the target and ancestor directories before editing. Verify dependency boundaries and public contracts for cross-module changes.")
            related = [p for p in ("ARCHITECTURE.md", "CONTRIBUTING.md", "SECURITY.md", QA) if p in inv["docs"]]
            if related:
                lines.append("Related docs: " + listing(related, lang=lang) + ".")
            if gov_text := governance_summary(inv, lang):
                lines.append("Change governance & hooks: " + gov_text + ".")
            nested = [p for p in inv["docs"] if p.endswith("/AGENTS.md") or p.endswith("AGENTS.override.md")]
            if nested:
                lines.append("Scoped rules: " + listing(nested, lang=lang) + ".")
        else:
            lines.append("Static clues only. Verify actual scripts, arguments, and environment before running; prefer targeted single-file tests for fast loops, and distinguish passed, failed, and unverified checks.")
            lines.append("Verify changed behaviors and failure paths. Never silently skip tests, weaken or rewrite existing assertions, widen ignore lists, or relax thresholds to pass checks; assertion changes must cite the contract change.")
            lines.append("- CI entrypoints: " + (listing(inv["ci"], lang=lang) or "none detected; check external pipelines"))
            if "ci_sha256" in inv:
                lines.append("  <!-- ci-sha256=" + inv["ci_sha256"] + " -->")
            lines.append("- Tooling configs: " + (listing(inv["configs"], lang=lang) or "check manifests and parent toolchains"))
            if gov_text := governance_summary(inv, lang):
                lines.append("- Governance & security: " + gov_text)
        lines.append("")
        for index, (key, mod) in enumerate(inv["modules"].items()):
            if agent and index >= 12:
                lines.append(f"{len(inv['modules'])} modules total (showing first 12). Inspect local manifests and scoped rules per directory.")
                break
            tags = " / ".join(mod["stacks"])
            line = "- " + code(key) + " · " + tags + " — "
            if agent:
                line += listing(mod["evidence"] or mod["sources"].values(), lang=lang)
            else:
                if mod["scripts"]:
                    prefix = "Candidate commands " if mod["manager"] else "Script names "
                    line += prefix + listing(commands(mod), 16, lang=lang) + ". "
                else:
                    line += "Verify commands from build manifests and CI. "
                if mod.get("py_tools"):
                    line += "Python tools " + listing(mod["py_tools"], 8, lang=lang) + ". "
                if mod.get("presets"):
                    line += "CMake presets " + listing(mod["presets"], 8, lang=lang) + ". "
                line += ("Test samples " + listing(mod["tests"], 1, lang, mod["test_count"])) if mod["tests"] else "No common test naming matched; verify."
            lines.append(line)
            if not agent and "scripts_sha256" in mod:
                lines.append("  <!-- scripts-sha256=" + mod["scripts_sha256"] + " -->")
            if not agent and "config_sha256" in mod:
                lines.append("  <!-- config-sha256=" + mod["config_sha256"] + " -->")
            if not agent and (points := review_points(mod, lang)):
                lines.append("  - Verify: " + "; ".join(points) + ".")
        if not inv["modules"]:
            lines.append("No supported modules detected yet; verify from build documentation.")
        return "\n".join(lines).rstrip()

    lines = ["## 项目工作入口" if agent else "## 质量检查依据", ""]
    if agent:
        lines.append("修改前先读目标目录及祖先目录的适用规则。跨模块改动先核对依赖方向与公开接口。")
        related = [p for p in ("ARCHITECTURE.md", "CONTRIBUTING.md", "SECURITY.md", QA) if p in inv["docs"]]
        if related:
            lines.append("相关约定见 " + listing(related, lang=lang) + "。")
        if gov_text := governance_summary(inv, lang):
            lines.append("变更审批与钩子见 " + gov_text + "。")
        nested = [p for p in inv["docs"] if p.endswith("/AGENTS.md") or p.endswith("AGENTS.override.md")]
        if nested:
            lines.append("局部规则见 " + listing(nested, lang=lang) + "。")
    else:
        lines.append("以下为静态线索。核对实际脚本、参数和运行环境后再执行，优先用单文件或局部用例做快速验证，完成时区分通过、失败和未验证。")
        lines.append("验证改动影响的行为和失败路径。禁止为通过检查而静默跳过测试、弱化或改写既有断言、扩大忽略范围或放宽阈值；修改既有断言须说明契约变更依据。")
        lines.append("- CI 入口　" + (listing(inv["ci"], lang=lang) or "未识别，核对外部流水线"))
        if "ci_sha256" in inv:
            lines.append("  <!-- ci-sha256=" + inv["ci_sha256"] + " -->")
        lines.append("- 工具配置　" + (listing(inv["configs"], lang=lang) or "核对清单内配置与上级工具链"))
        if gov_text := governance_summary(inv, lang):
            lines.append("- 变更与安全治理　" + gov_text)
    lines.append("")
    for index, (key, mod) in enumerate(inv["modules"].items()):
        if agent and index >= 12:
            lines.append(f"共 {len(inv['modules'])} 个模块，已列前 12 个。按目标目录查阅构建清单和局部规范。")
            break
        tags = " / ".join(mod["stacks"])
        line = "- " + code(key) + " · " + tags + " — "
        if agent:
            line += listing(mod["evidence"] or mod["sources"].values(), lang=lang)
        else:
            if mod["scripts"]:
                line += ("候选命令 " if mod["manager"] else "脚本名 ") + listing(commands(mod), 16, lang=lang) + "。"
            else:
                line += "从构建配置和 CI 核对命令。"
            if mod.get("py_tools"):
                line += "Python 工具节 " + listing(mod["py_tools"], 8, lang=lang) + "。"
            if mod.get("presets"):
                line += "CMake preset " + listing(mod["presets"], 8, lang=lang) + "。"
            line += ("测试样例 " + listing(mod["tests"], 1, lang, mod["test_count"])) if mod["tests"] else "未匹配常见测试命名，需核实。"
        lines.append(line)
        if not agent and "scripts_sha256" in mod:
            lines.append("  <!-- scripts-sha256=" + mod["scripts_sha256"] + " -->")
        if not agent and "config_sha256" in mod:
            lines.append("  <!-- config-sha256=" + mod["config_sha256"] + " -->")
        if not agent and (points := review_points(mod, lang)):
            lines.append("  - 待核实　" + "。".join(points) + "。")
    if not inv["modules"]:
        lines.append("尚未识别有支持证据的模块，需从构建说明核实。")
    return "\n".join(lines).rstrip()


def block(body):
    digest = hashlib.sha256(body.encode()).hexdigest()
    return f"{MARK}start sha256={digest} -->\n{body}\n{END}"


def extract(text):
    """拒绝不完整、重复或被手工改动的受管区。"""
    if MARK not in text:
        return None
    line = r"(?:\r\n|\n)"
    match = re.search("^" + BEGIN.pattern + line + "(.*?)" + line + re.escape(END) + r"(?=\r?$)",
                      text, re.M | re.S)
    if text.count(MARK) != 2 or not match or match[0].replace("\r\n", "\n") != block(match[2].replace("\r\n", "\n")):
        raise ValueError("标记异常或受管区有人工作改动，先人工核对差异")
    return match


def safe(root, rel):
    """仅允许固定目标，拒绝重定向到项目外的路径与大小写混写。"""
    root = Path(root).resolve(strict=True)
    path = root
    for part in Path(rel).parts:
        if path.is_dir() and any(p.name.casefold() == part.casefold() and p.name != part for p in path.iterdir()):
            raise ValueError(f"{rel} 存在文件名大小写冲突")
        path = path / part
        if os.path.lexists(path) and linked(path):
            raise ValueError(f"{rel} 包含链接或联接点")
    if not path.resolve().is_relative_to(root):
        raise ValueError("目标越过项目根目录")
    if path.exists() and (not path.is_file() or path.stat().st_size > 1000000 or path.stat().st_nlink > 1):
        raise ValueError(f"{rel} 不是可安全更新的普通文件")
    return path


def replace_file(root, rel, before, after):
    """同目录原子替换，保存前再检查是否出现并发改动。"""
    path = safe(root, rel)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        stream.write(after)
    try:
        if before is None:
            try:
                os.link(tmp, path)
            except OSError as exc:
                if exc.errno not in LINK_FALLBACK_ERRNOS:
                    raise
                safe(root, rel)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                fd = os.open(path, flags, 0o666)
                with os.fdopen(fd, "wb") as handle:
                    handle.write(after)
        else:
            if safe(root, rel).read_bytes() != before:
                raise ValueError(f"{rel} 已变化，请重新预览")
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def plan(args, root, inv, lang="zh"):
    targets = {}
    if args.mode == "adapt":
        if not read(safe(root, ROOT)).strip():
            raise ValueError("需要非空根 AGENTS.md")
        for name in dict.fromkeys(args.targets.split(",")):
            if name not in ADAPTERS:
                raise ValueError("未知目标 " + name)
            adapter = ADAPTERS[name]
            if adapter:
                content = COPILOT_TEXT[lang] if name == "copilot" else adapter[1]
                targets[adapter[0]] = content
            else:
                print(f"{name} 复用 AGENTS.md，请检查宿主发现范围")
    else:
        docs = {"agents": (ROOT,), "constraints": (QA,), "both": (ROOT, QA)}
        targets = dict.fromkeys(docs[args.only])
        if QA in targets and args.mode == "generate" and QA not in inv["docs"]:
            inv["docs"].append(QA)
    changes = []
    for rel, adapter in targets.items():
        path = safe(root, rel)
        before = path.read_bytes() if path.exists() else None
        old = before.decode("utf-8-sig") if before else ""
        if "\x00" in old:
            raise ValueError(f"{rel} 不是 UTF-8 文本")
        newline = "\r\n" if "\r\n" in old else "\n"
        if adapter:
            if before is not None:
                print(rel, "已有入口，保留并核对" if old.strip() != adapter else "一致")
                continue
            new = adapter + "\n"
            preview = adapter
        else:
            try:
                region = extract(old)
            except ValueError as err:
                raise ValueError(f"{rel} {err}") from err
            if before is None and args.mode == "update":
                print(rel, "不存在，更新时跳过")
                continue
            if before is not None and not region and not args.adopt:
                print(rel, "手写文档，保持原样。可人工补丁或明确用 --adopt 追加")
                continue
            doc_lang = lang
            if region and args.lang == "auto":
                doc_lang = "en" if region[2].startswith(("## Project ", "## Quality ")) else "zh"
            preview = block(render(inv, rel, doc_lang))
            section = preview.replace("\n", newline)
            if region:
                new = old[:region.start()] + section + old[region.end():]
            else:
                if old:
                    intro = old
                elif doc_lang == "en":
                    intro = "# Project Collaboration Guidelines" if rel == ROOT else "# Software Quality Constraints"
                else:
                    intro = "# 项目协作规范" if rel == ROOT else "# 软件质量约束"
                new = intro + newline * 2 + section + newline
        after = (b"\xef\xbb\xbf" if before and before.startswith(b"\xef\xbb\xbf") else b"") + new.encode()
        if after == before:
            print(rel, "一致")
        else:
            changes.append((rel, before, after))
            print("\n", rel, " · 新增" if before is None else " · 更新受管区", "\n", preview, sep="")
    return changes


def audit(data):
    print("# 项目治理初筛\n\n仅静态检查，未运行项目脚本。未匹配表示待核实。\n")
    print("- 工具版本", VERSION)
    print("\n## 门禁证据\n")
    for gate in data["gates"]:
        origin = "外部记录" if gate["external"] else "静态线索"
        enforcement = {True: "强制", False: "非强制", None: "强制状态未知"}[gate["enforced"]]
        print("-", gate["id"], f"L{gate['level']}", origin, gate["result"] or "执行未知", enforcement,
              listing(gate["sources"]))
        for note in gate.get("ci_review", []):
            print("  - 复核", code(note["id"]), code(f"{note['source']}:{note['line']}"))
    if "changes" in data:
        delta = data["changes"]
        print("\n## 变更范围\n")
        print("- 基准", code(delta["base_commit"]), "未完整比较", delta["skipped"])
        for rel, status in delta["files"].items():
            print("-", status, code(rel))
    if "comparison" in data:
        counts = data["comparison"]
        print(f"- 问题对照　新增 {counts['new']}，已有 {counts['existing']}，本次未见 {counts['absent']}")
    if "unmatched_exceptions" in data:
        print("- 未匹配例外", data["unmatched_exceptions"])
    print("\n## 项目线索\n")
    print("- 流水线　" + (listing(data["ci"]) or "未识别"))
    print("- 质量工具　" + (listing(data["configs"]) or "未识别独立配置"))
    print("- 规则与文档　" + (listing(data["policy"]["documents"]) or "未识别"))
    gov = data.get("governance") or {}
    gov_parts = []
    for key, label in (
        ("ownership", "所有权"),
        ("hooks", "钩子"),
        ("commit", "提交规范"),
        ("templates", "PR 模板"),
        ("security", "安全供应链"),
        ("env_examples", "环境示例"),
        ("agent_guardrails", "Agent 护栏"),
        ("adrs", "ADR"),
    ):
        if gov.get(key):
            gov_parts.append(f"{label}: {listing(gov[key], 4)}")
    print("- 变更与安全治理　" + ("；".join(gov_parts) if gov_parts else "未识别，核对分支保护与外部配置"))
    print("- 宿主专用规则（只索引路径并校验 frontmatter，需按客户端核对）　" + (listing(data["native_rules"]) or "未识别"))
    chain = data["context"]
    print("\n## Codex 项目指令 ·", code(chain["scope"]))
    print(f"\n按默认文件名估算 {chain['bytes']} / {chain['budget']} 字节。未读取全局设置，未验证实际加载。")
    for entry in chain["selected"]:
        suffix = " · 可能截断或跳过" if entry["over_budget"] else ""
        print("-", code(entry["path"]), entry["bytes"], "字节" + suffix)
    if chain["shadowed"]:
        print("- 同目录 override 优先，基础文件未选用　" + listing(chain["shadowed"]))
    if data["imports"]:
        print("\n## 文档导入\n")
        for edge in data["imports"]:
            print("-", code(f"{edge['source']}:{edge['line']}"), "→", code(edge["target"]))
    for key, mod in data["modules"].items():
        print("\n##", code(key), " / ".join(mod["stacks"]))
        print("- 依据　" + listing(mod["evidence"] or mod["sources"].values()))
        print("- 测试线索　", mod["test_count"], listing(mod["tests"]))
        print("- 候选脚本　" + (listing(mod["commands"], 16) or "查阅构建配置及 CI"))
        if mod.get("py_tools"):
            print("- Python 工具节　" + listing(mod["py_tools"]))
        if mod.get("presets"):
            print("- CMake presets　" + listing(mod["presets"]))
        for point in mod["review_points"]:
            print("- 待核实　" + point)
    print("\n## 需确认\n")
    for item in data["issues"]:
        loc = item["source"] + (f":{item['line']}" if item["line"] else "")
        label = {"error": "错误", "warning": "告警", "review": "复核", "info": "提示"}[item["severity"]]
        print("-", label, item.get("state", ""), code(item["id"]), code(loc), code(item["message"]))
        if "exception" in item:
            print("  - 已豁免", code(item["exception"]["owner"]), item["exception"]["expires"])
        if item.get("cycle"):
            print("  -", " → ".join(map(code, item["cycle"])))
    if not data["issues"]:
        print("未发现文档或扫描问题。仍需检查业务约束和实际执行结果。")
    report(data["policy"])


def build_parser():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version="project-governance " + VERSION)
    parser.add_argument("mode", choices=["scan", "audit", "generate", "update", "adapt", "conflicts", "doctor", "commits"])
    parser.add_argument("root", type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true", help="应用与预览相同的文档计划")
    flags.add_argument("--check", action="store_true", help="存在待写差异时返回 1")
    parser.add_argument("--adopt", action="store_true", help="向未受管的现有文档末尾追加独立区块")
    parser.add_argument("--only", choices=["agents", "constraints", "both"], default="both")
    parser.add_argument("--lang", choices=["auto", "zh", "en"], default="auto", help="生成与适配模板语言，默认随项目文档自动判断")
    parser.add_argument("--targets", help="逗号分隔，可选 " + ",".join(ADAPTERS))
    parser.add_argument("--candidate", type=Path, help="只读比较拟新增的 Markdown 片段")
    parser.add_argument("--target", help="候选拟加入的仓库相对规范路径，默认 AGENTS.md")
    parser.add_argument("--json", action="store_true", help="audit、conflicts、doctor 或 commits 输出 JSON")
    parser.add_argument("--evidence", type=Path, help="audit 补充外部执行与强制证据 JSON")
    parser.add_argument("--base", help="audit 比较本地 Git 基准到工作区，commits 检查基准到 HEAD")
    parser.add_argument("--changed-only", action="store_true", help="audit 聚焦改动模块，默认基准 HEAD，保留阻断项")
    parser.add_argument("--baseline", type=Path, help="audit 对照上一次未过滤的审计 JSON")
    parser.add_argument("--new-only", action="store_true", help="对已记录的普通复核项放行，要求 --baseline --strict --check")
    parser.add_argument("--exceptions", type=Path, help="audit 加载经审核的限期复核豁免 JSON")
    parser.add_argument("--message-file", type=Path, help="commits 单条提交消息文件，仅读取标题做检查")
    parser.add_argument("--scope", help="audit 估算 Codex 项目指令的相对工作目录，不缩小全仓检查范围")
    parser.add_argument("--budget", type=int, help="audit 使用的 Codex 项目指令字节预算，默认 32768")
    parser.add_argument("--strict", action="store_true", help="将待复核差异、过期规则和未匹配候选行也列为阻断")
    return parser


def run_audit(args, root, inv, policy, blocked):
    scope = directory(root, args.scope or ".")
    data = audit_data(root, inv, scope, args.budget or BUDGET, extract, render, review_points, commands, policy=policy)
    data.update(tool_version=VERSION, policy=policy)
    evidence = baseline.load_json(args.evidence) if args.evidence else None
    data["gates"] = gates.assess(root, inv, policy, evidence)
    for gate in data["gates"]:
        if gate["result"] == "failed":
            data["issues"].append(finding("gate.failed", ".", f"外部记录中 {gate['id']} 未通过。", level="error"))
    if args.base is not None or args.changed_only:
        data["changes"] = history.changes(root, args.base if args.base is not None else "HEAD", data["issues"])
    prior = baseline.load_json(args.baseline) if args.baseline else None
    waivers = baseline.load_json(args.exceptions) if args.exceptions else None
    baseline.annotate(data, prior, waivers)
    for issue in data["issues"]:
        known = args.new_only and issue["state"] == "existing" and issue["id"] in baseline.WAIVABLE
        issue["blocking"] = issue["level"] == "error" or (args.strict and "exception" not in issue and not known)
    status = 3 if blocked else int(any(item["blocking"] for item in data["issues"]))
    data["check_exit_code"] = status
    if args.changed_only:
        baseline.filter_changed(data)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        audit(data)
    return status if args.check else 0


def diagnostics(args, root, parser):
    if args.mode == "doctor":
        data = doctor(root)
    else:
        if (args.base is not None) == (args.message_file is not None):
            parser.error("commits 必须选择 --base 或 --message-file 其中一项")
        data = history.commits(root, args.base, read(args.message_file) if args.message_file else None)
    data.update(schema_version=1, tool_version=VERSION)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("project-governance", VERSION)
        for key, value in data.items():
            print("-", key, value)
    return data["check_exit_code"] if args.check else 0


def main():
    parser = build_parser()
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        parser.error("项目路径必须为目录")
    if (args.mode == "adapt") != bool(args.targets):
        parser.error("仅 adapt 需要 --targets")
    if args.mode not in ("generate", "update") and (args.adopt or args.only != "both"):
        parser.error("--adopt 和 --only 用于 generate 或 update")
    if args.mode not in ("generate", "update", "adapt") and args.lang != "auto":
        parser.error("--lang 仅用于 generate、update 或 adapt")
    if args.mode == "scan" and (args.write or args.check):
        parser.error("扫描只输出结果")
    if args.mode == "audit" and args.write:
        parser.error("audit 只读")
    if args.mode != "audit" and (args.scope is not None or args.budget is not None):
        parser.error("--scope 和 --budget 仅用于 audit")
    if args.budget is not None and args.budget <= 0:
        parser.error("--budget 必须是正整数")
    if args.mode not in ("audit", "conflicts", "commits", "doctor") and args.json:
        parser.error("--json 仅用于 audit、conflicts、commits 或 doctor")
    if args.mode != "audit" and (args.evidence or args.baseline or args.changed_only or args.exceptions):
        parser.error("--evidence、--baseline、--changed-only、--exceptions 仅用于 audit")
    if args.new_only and not (args.mode == "audit" and args.baseline and args.strict and args.check):
        parser.error("--new-only 需要 audit --baseline --strict --check")
    if args.mode not in ("audit", "commits") and args.base is not None:
        parser.error("--base 仅用于 audit 或 commits")
    if args.mode != "commits" and args.message_file:
        parser.error("--message-file 仅用于 commits")
    if args.mode != "conflicts" and (args.candidate or args.target):
        parser.error("--candidate、--target 仅用于 conflicts")
    if args.mode == "conflicts" and args.write:
        parser.error("conflicts 仅读取和比较规范")
    if args.strict and not (args.check or args.write):
        parser.error("--strict 需要 --check 或 --write")
    if args.mode in ("commits", "doctor"):
        if args.strict or args.write:
            parser.error("commits、doctor 只读，不支持 --strict 或 --write")
        return diagnostics(args, root, parser)
    candidate = None
    if args.target and not args.candidate:
        parser.error("--target 需要 --candidate")
    if args.candidate:
        path = Path(args.target or ROOT)
        if path.anchor or ".." in path.parts or path.name not in INFO:
            parser.error("--target 必须是当前项目内的规范相对路径")
        safe(root, path)
        body = read(args.candidate)
        if not body.strip():
            parser.error("候选片段为空")
        candidate = (path.as_posix(), body)
    inv = scan(root)
    inv.update(tool_version=VERSION, schema_version=1)
    if args.mode != "scan":
        changes = []
        if not args.json and inv["notes"] and args.mode != "audit":
            print("待确认", json.dumps(inv["notes"], ensure_ascii=False))
        if args.mode in ("generate", "update", "adapt"):
            lang = detect_lang(root, inv) if args.lang == "auto" else args.lang
            changes = plan(args, root, inv, lang)
        result = inspect(root, inv, changes, candidate)
        result.update(tool_version=VERSION, schema_version=1)
        blocked = result["counts"]["conflict"] or (args.strict and (
            result["counts"]["review"] or result["unmatched_candidate_lines"] or result.get("expired")))
        if args.mode == "audit":
            return run_audit(args, root, inv, result, blocked)
        report(result, args.json)
        if args.mode == "adapt" and changes:
            overlay = {name: new.decode("utf-8-sig") for name, _, new in changes}
            docs = {name: read(root / name) for name in inv["docs"]}
            findings, _ = inspect_links(root, {**docs, **overlay})
            for item in findings:
                if set(item.get("cycle", [])) & overlay.keys():
                    print("入口会引入循环导入：", " → ".join(map(code, item["cycle"])))
                    blocked = True
        if blocked and (args.check or args.write):
            if not args.json:
                print("规范检查未通过，本次未写入任何文件。", file=sys.stderr)
            return 3
        if args.write:
            for rel, old, new in changes:
                replace_file(root, rel, old, new)
                print("已写入", rel)
        return int(bool(changes) and args.check)
    print(json.dumps(inv, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as error:
        print("无法完成，请核对已输出的文件状态：", error, file=sys.stderr)
        sys.exit(2)
