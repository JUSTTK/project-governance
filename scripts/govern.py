"""项目治理文档预览、维护与静态初筛。默认只读。"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from context_audit import BUDGET, audit_data, directory, inspect_links

from inventory import INFO, linked, read, scan
from rules import inspect, report

ROOT = "AGENTS.md"
QA = "CONSTRAINTS.md"
ADAPTERS = {
    "codex": None, "cursor": None, "opencode": None, "windsurf": None,
    "claude": ("CLAUDE.md", "@AGENTS.md"),
    "gemini": ("GEMINI.md", "@./AGENTS.md"),
    "copilot": (".github/copilot-instructions.md",
                "先读取仓库根目录的 [AGENTS.md](../AGENTS.md)，并按目标路径检查目录级规范。"),
}
MARK = "<!-- project-governance:"
END = MARK + "end -->"
BEGIN = re.compile(re.escape(MARK) + r"start sha256=([0-9a-f]{64}) -->")


def code(value):
    """文件名作为数据展示，阻止换行、标签或反引号改变 Markdown 结构。"""
    clean = re.sub(r"[\x00-\x1f`<>|\u2028\u2029]", "?", value)
    return "`" + clean + "`"


def listing(items, limit=8):
    values = list(items)
    text = "、".join(map(code, values[:limit]))
    return text + (f" 等 {len(values)} 项" if len(values) > limit else "")


def commands(mod):
    pm = mod["manager"]
    return [f"{pm} run {name}" if pm else name for name in mod["scripts"]]


def review_points(mod):
    """按已识别的模块列出待核实的具体问题；不把通用建议冒充现有契约。"""
    questions = {
        "Vue": "核实单文件组件类型检查、侦听器销毁和异步状态回滚",
        "React": "核实 Hooks 依赖、Effect 清理、旧请求覆盖与渲染边界",
        "Go": "核实模块目录、构建标签、context 取消和 goroutine 退出",
        "Java": "核实 JDK、事务回滚、资源关闭与集成测试是否实际运行",
        "C": "核实 C 标准、长度与容量、整数转换、指针所有权和失败路径资源释放",
        "C++": "核实编译目标、对象所有权、线程退出和测试注册",
        "Python": "核实解释器、虚拟环境、包导入副作用与测试发现范围",
    }
    points = [questions[stack] for stack in mod["stacks"] if stack in questions]
    manifests = {path.name for path in map(Path, mod["evidence"])}
    if "go.mod" in manifests:
        points.append("对照 CI 确认 `go test ./...` 和 `go vet ./...` 的适用范围")
    if "pom.xml" in manifests:
        points.append("检查 Maven 的 test、verify、profile 与跳过参数")
    if manifests & {"build.gradle", "build.gradle.kts"}:
        points.append("检查 Gradle 的子项目、test 与 check 任务")
    if "C" in mod["stacks"] and "C++" in mod["stacks"]:
        points.append("按目标确认 C / C++ 语言模式、链接约定与跨边界释放责任")
    if "Makefile" in manifests:
        points.append("从 Makefile 与 CI 确认编译器、目标平台和实际测试目标")
    if "CMakeLists.txt" in manifests:
        points.append("核对 CMake preset、构建目录与 CTest 用例数量")
    if "Python" in mod["stacks"]:
        points.append("从 CI 确认 pytest、unittest 或其他运行器及静态检查工具")
    return points


def render(inv, target):
    """生成可重复推导的事实，项目特有的人工决策留在区块之外。"""
    agent = target == ROOT
    lines = ["## 项目工作入口" if agent else "## 质量检查依据", ""]
    if agent:
        lines.append("修改前先读目标目录及祖先目录的适用规则。跨模块改动先核对依赖方向与公开接口。")
        related = [p for p in ("ARCHITECTURE.md", "CONTRIBUTING.md", QA) if p in inv["docs"]]
        if related:
            lines.append("相关约定见 " + listing(related) + "。")
        nested = [p for p in inv["docs"] if p.endswith("/AGENTS.md") or p.endswith("AGENTS.override.md")]
        if nested:
            lines.append("局部规则见 " + listing(nested) + "。")
    else:
        lines.append("以下为静态线索。核对实际脚本、参数和运行环境后再执行，完成时区分通过、失败和未验证。")
        lines.append("验证改动影响的行为和失败路径。不要为通过检查而静默跳过测试、扩大忽略范围或放宽阈值。")
        lines.append("- CI 入口　" + (listing(inv["ci"]) or "未识别，核对外部流水线"))
        lines.append("- 工具配置　" + (listing(inv["configs"]) or "核对清单内配置与上级工具链"))
    lines.append("")
    for index, (key, mod) in enumerate(inv["modules"].items()):
        if agent and index >= 12:
            lines.append(f"共 {len(inv['modules'])} 个模块，已列前 12 个。按目标目录查阅构建清单和局部规范。")
            break
        tags = " / ".join(mod["stacks"])
        line = "- " + code(key) + " · " + tags + " — "
        if agent:
            line += listing(mod["evidence"] or mod["sources"].values())
        else:
            if mod["scripts"]:
                line += ("候选命令 " if mod["manager"] else "脚本名 ") + listing(commands(mod), 16) + "。"
            else:
                line += "从构建配置和 CI 核对命令。"
            line += ("测试样例 " + listing(mod["tests"], 1)) if mod["tests"] else "未匹配常见测试命名，需核实。"
        lines.append(line)
        if not agent and "scripts_sha256" in mod:
            lines.append("  <!-- scripts-sha256=" + mod["scripts_sha256"] + " -->")
        if not agent and (points := review_points(mod)):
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
            os.link(tmp, path)
        else:
            if safe(root, rel).read_bytes() != before:
                raise ValueError(f"{rel} 已变化，请重新预览")
            tmp.chmod(stat.S_IMODE(path.stat().st_mode))
            os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def plan(args, root, inv):
    targets = {}
    if args.mode == "adapt":
        if not read(safe(root, ROOT)).strip():
            raise ValueError("需要非空根 AGENTS.md")
        for name in dict.fromkeys(args.targets.split(",")):
            if name not in ADAPTERS:
                raise ValueError("未知目标 " + name)
            adapter = ADAPTERS[name]
            if adapter:
                targets[adapter[0]] = adapter[1]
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
            preview = block(render(inv, rel))
            section = preview.replace("\n", newline)
            if region:
                new = old[:region.start()] + section + old[region.end():]
            else:
                intro = old if old else ("# 项目协作规范" if rel == ROOT else "# 软件质量约束")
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
    print("- 流水线　" + (listing(data["ci"]) or "未识别"))
    print("- 质量工具　" + (listing(data["configs"]) or "未识别独立配置"))
    print("- 规则与文档　" + (listing(data["policy"]["documents"]) or "未识别"))
    print("- 宿主专用规则（只索引路径，需按客户端核对）　" + (listing(data["native_rules"]) or "未识别"))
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
        for point in mod["review_points"]:
            print("- 待核实　" + point)
    print("\n## 需确认\n")
    for item in data["issues"]:
        loc = item["source"] + (f":{item['line']}" if item["line"] else "")
        label = "错误" if item["level"] == "error" else "复核"
        print("-", label, code(item["id"]), code(loc), code(item["message"]))
        if item.get("cycle"):
            print("  -", " → ".join(map(code, item["cycle"])))
    if not data["issues"]:
        print("未发现文档或扫描问题。仍需检查业务约束和实际执行结果。")
    report(data["policy"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["scan", "audit", "generate", "update", "adapt", "conflicts"])
    parser.add_argument("root", type=Path)
    flags = parser.add_mutually_exclusive_group()
    flags.add_argument("--write", action="store_true", help="应用与预览相同的文档计划")
    flags.add_argument("--check", action="store_true", help="存在待写差异时返回 1")
    parser.add_argument("--adopt", action="store_true", help="向未受管的现有文档末尾追加独立区块")
    parser.add_argument("--only", choices=["agents", "constraints", "both"], default="both")
    parser.add_argument("--targets", help="逗号分隔，可选 " + ",".join(ADAPTERS))
    parser.add_argument("--candidate", type=Path, help="只读比较拟新增的 Markdown 片段")
    parser.add_argument("--target", help="候选拟加入的仓库相对规范路径，默认 AGENTS.md")
    parser.add_argument("--json", action="store_true", help="audit 或 conflicts 输出完整 JSON")
    parser.add_argument("--scope", help="audit 估算 Codex 项目指令的相对工作目录，不缩小全仓检查范围")
    parser.add_argument("--budget", type=int, help="audit 使用的 Codex 项目指令字节预算，默认 32768")
    parser.add_argument("--strict", action="store_true", help="将待复核差异和未匹配候选行也列为阻断")
    args = parser.parse_args()
    root = args.root.resolve(strict=True)
    if not root.is_dir():
        parser.error("项目路径必须为目录")
    if (args.mode == "adapt") != bool(args.targets):
        parser.error("仅 adapt 需要 --targets")
    if args.mode not in ("generate", "update") and (args.adopt or args.only != "both"):
        parser.error("--adopt 和 --only 用于 generate 或 update")
    if args.mode == "scan" and (args.write or args.check):
        parser.error("扫描只输出结果")
    if args.mode == "audit" and args.write:
        parser.error("audit 只读")
    if args.mode != "audit" and (args.scope is not None or args.budget is not None):
        parser.error("--scope 和 --budget 仅用于 audit")
    if args.budget is not None and args.budget <= 0:
        parser.error("--budget 必须是正整数")
    if args.mode not in ("audit", "conflicts") and args.json:
        parser.error("--json 仅用于 audit 或 conflicts")
    if args.mode != "conflicts" and (args.candidate or args.target):
        parser.error("--candidate、--target 仅用于 conflicts")
    if args.mode == "conflicts" and args.write:
        parser.error("conflicts 仅读取和比较规范")
    if args.strict and not (args.check or args.write):
        parser.error("--strict 需要 --check 或 --write")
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
    if args.mode != "scan":
        changes = []
        if not args.json and inv["notes"] and args.mode != "audit":
            print("待确认", json.dumps(inv["notes"], ensure_ascii=False))
        if args.mode in ("generate", "update", "adapt"):
            changes = plan(args, root, inv)
        result = inspect(root, inv, changes, candidate)
        blocked = result["counts"]["conflict"] or (args.strict and (
            result["counts"]["review"] or result["unmatched_candidate_lines"]))
        if args.mode == "audit":
            scope = directory(root, args.scope or ".")
            data = audit_data(root, inv, scope, args.budget or BUDGET, extract, render, review_points, commands)
            data["policy"] = result
            failed = any(item["level"] == "error" or args.strict for item in data["issues"])
            status = 3 if blocked else int(failed)
            data["check_exit_code"] = status
            if args.json:
                print(json.dumps(data, ensure_ascii=False, indent=2))
            else:
                audit(data)
            return status if args.check else 0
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
