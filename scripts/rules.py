"""对比可定位的项目约定。只输出归一化的证据，不转录整行仓库内容。"""
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import date
from itertools import combinations
from pathlib import PurePosixPath as Path

from inventory import LOCKS, PY_LOCKS, read

TAG = re.compile(
    r"<!--\s*pg-rule:\s*([a-z][a-z0-9._-]{0,63})\s*(!?=)\s*([a-z0-9][a-z0-9._+/-]{0,79})"
    r"(?:\s*[;,]\s*(.+?))?\s*-->"
)
META_PAIR = re.compile(r"^(expires|owner)=([^\s;,]+)$")
OWNER_RE = re.compile(r"^@?[a-zA-Z0-9][a-zA-Z0-9._/-]{0,63}$")
TOOLS = r"(?<![a-z0-9_-])(pnpm|npm|yarn|bun)(?![a-z0-9_-])"
PY_TOOLS = r"(?<![a-z0-9_-])(uv|poetry|pdm|pipenv|pip)(?![a-z0-9_-])"
JS_RUNNERS = r"(?<![a-z0-9_-])(vitest|jest|mocha)(?![a-z0-9_-])"
PY_RUNNERS = r"(?<![a-z0-9_-])(pytest|unittest)(?![a-z0-9_-])"
PY_TYPERS = r"(?<![a-z0-9_-])(basedpyright|pyright|mypy)(?![a-z0-9_-])"
NEG = r"禁止|禁用|不使用|不允许|不能|不得|不引入|不要|严禁|不采用|must not|do not|don't|never|forbid(?:den)?|ban(?:ned)?"
USE = r"使用|采用|引入|启用|选用|安装|依赖|统一用|改用|use|install|require|enable|adopt|prefer"
SOFT = re.compile(
    r"并非|不是不|不能不|不得不|不禁止|没有禁止|"
    r"\b(?:not (?:forbidden|prohibited|banned|disallowed)|(?:not|never) (?:not|forbid|ban|reject|disallow|prohibit))\b|"
    r"建议|推荐|尽量|可以|宜使用|优先|默认|例外|除非|除外|(?<!不)允许|可选|如果|情况下|仅在|当.+时|时[，,]|"
    r"例如|示例|历史|旧版|曾经|迁移|考虑|避免|可能|无需|不必|不要求|不强制|不推荐|"
    r"\b(?:if|when|except|unless|may|should|prefer|recommended?|example|legacy|optional|could|can)\b|[?？]"
)
SIGN_SUBJECT = re.compile(
    r"(?P<unsigned>未(?:经)?签名的?提交|无签名的?提交|\bunsigned commits?\b)|"
    r"签名的?提交|提交(?:必须|需要|无需|不必|可选|禁止|不得|不要求|不强制)?签名|"
    r"\b(?:signed commits?|commit signing|sign (?:all |every |your )?commits?|commits? (?:must|should) (?:not )?be signed)\b"
)
SIGN_OPTIONAL = re.compile(
    r"不强制|不要求|无需|不必|可选|\b(?:optional|not (?:required|mandatory)|(?:do not|don't|does not) require)\b"
)
SIGN_BAN = re.compile(
    r"(?:必须)?(?:禁止|禁用|不允许|不能|不得|不使用|不要|严禁|拒绝)(?:使用|开启|启用)?|"
    r"\b(?:must not|do not|don't|never|forbid(?:den)?|ban(?:ned)?|(?:must )?reject(?:ed)?|"
    r"prohibit(?:ed)?|not allowed|disallow(?:ed)?)(?: use| enable| allow)?\b"
)
SIGN_REQUIRE = re.compile(
    r"必须|要求|需要|开启|强制|使用|启用|\b(?:must|require[ds]?|enforce[ds]?|mandatory|use|enable|should)\b"
)
ROOT_GITHUB_DOCS = {
    ".github/copilot-instructions.md",
    ".github/CONTRIBUTING.md",
    ".github/SECURITY.md",
}
LABELS = {"conflict": "阻断", "review": "复核", "duplicate": "重复"}
HINTS = {
    "conflict": "暂停写入，核对双方依据后保留一条有效约定",
    "review": "核对范围、条件和例外，保留原文直到确认",
    "duplicate": "沿用已有条款或引用，避免重复追加",
}


@dataclass(frozen=True)
class Rule:
    key: str
    value: str
    source: str
    line: int
    scope: str
    weak: bool = False
    draft: bool = False
    evidence: bool = False
    expires: str | None = None
    owner: str | None = None

    def location(self):
        return self.source + (f":{self.line}" if self.line else "")


def parse_meta(raw_meta, source, line):
    expires = None
    owner = None
    if not raw_meta:
        return expires, owner
    for token in re.split(r"\s*[;,]\s*|\s+", raw_meta.strip()):
        match = META_PAIR.fullmatch(token)
        if not match:
            raise ValueError(f"{source}:{line} pg-rule 元数据格式错误，仅支持 expires=YYYY-MM-DD 与 owner=@team")
        key, val = match[1], match[2]
        if key == "expires":
            if expires is not None or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", val):
                raise ValueError(f"{source}:{line} pg-rule expires 必须为合法 YYYY-MM-DD 日期")
            try:
                date.fromisoformat(val)
            except ValueError as exc:
                raise ValueError(f"{source}:{line} pg-rule expires 日期无效") from exc
            expires = val
        elif key == "owner":
            if owner is not None or not OWNER_RE.fullmatch(val):
                raise ValueError(f"{source}:{line} pg-rule owner 格式错误")
            owner = val
    return expires, owner


def signing_rule(text):
    """先区分签名与未签名，再解析约束。非强制与禁止签名含义不同。"""
    subject = SIGN_SUBJECT.search(text)
    if not subject:
        return None
    remaining, optional = SIGN_OPTIONAL.subn(" ", text)
    positive, bans = SIGN_BAN.subn(" ", remaining)
    banned = bool(bans)
    required = bool(SIGN_REQUIRE.search(positive))
    if not (banned or required or optional):
        return None
    unsigned = bool(subject["unsigned"])
    # 复杂否定或多个对象不宜直接阻断。可选词本身不代表条件或建议。
    uncertain = (
        optional + bans + required > 1 or (optional and unsigned)
        or SIGN_SUBJECT.search(text, subject.end())
        or "不是" in text
    )
    if optional:
        value = "optional"
    elif banned:
        value = "required" if unsigned else "forbidden"
    else:
        value = "forbidden" if unsigned else "required"
    return value, bool(uncertain or SOFT.search(remaining))


def match_single_tool(text, pattern, role_hint, weak):
    found = re.findall(pattern, text)
    if len(found) != 1:
        return None
    tool = found[0]
    match = re.search(pattern, text)
    prefix = text[:match.start()]
    suffix = text[match.end():]
    neg = re.search(r"(?:" + NEG + r")\s*(?:" + USE + r")?\s*$", prefix)
    positive = re.search(r"(?:" + USE + r"|" + role_hint + r")\s*(?:为|是|[:：=]|is)?\s*$", prefix)
    if neg or positive or re.search(r"^\s*(?:管理依赖|作为包管理器|作为测试框架|做类型检查|is required|is mandatory)", suffix):
        return ("!" if neg else "") + tool, weak
    return None


def recognize(text):
    """只归一化有限的通用工程表达。自然语言中的条件、建议和历史事实降级为待复核。"""
    text = text.lower().replace("`", "").replace("**", "").strip()
    if not text or len(text) > 1200:
        return
    scoped = bool(re.search(r"\b[\w.-]+/[\w.-]+/|仅限|对于|模块中", text))
    weak = bool(SOFT.search(text) or scoped)

    # 1. JS/TS 包管理器
    managers = re.findall(TOOLS, text)
    if len(managers) == 1:
        pm = managers[0]
        prefix = text[:re.search(TOOLS, text).start()]
        neg = re.search(r"(?:" + NEG + r")\s*(?:" + USE + r")?\s*$", prefix)
        positive = re.search(r"(?:" + USE + r"|包管理器|package manager|packagemanager)\s*(?:为|是|[:：=]|is)?\s*$", prefix)
        suffix = text.split(pm, 1)[1]
        if neg or positive or re.search(r"^\s*(?:管理依赖|作为包管理器|is required)", suffix):
            yield "package-manager", ("!" if neg else "") + pm, weak
        elif re.fullmatch(r"(?:[-*+]\s*)?(?:.+、)?" + TOOLS + r"(?:\s+\d[\d.]*)?", text):
            yield "package-manager", pm, weak

    # 2. Python 依赖管理器
    if matched := match_single_tool(text, PY_TOOLS, r"python\s*包管理器|python\s*依赖管理|依赖管理工具|python package manager", weak):
        yield "py-manager", matched[0], matched[1]

    # 3. JS/TS 测试框架
    if matched := match_single_tool(text, JS_RUNNERS, r"测试框架|测试运行器|test runner|test framework", weak):
        yield "js-test-runner", matched[0], matched[1]

    # 4. Python 测试框架
    if matched := match_single_tool(text, PY_RUNNERS, r"测试框架|测试运行器|test runner|test framework", weak):
        yield "py-test-runner", matched[0], matched[1]

    # 5. Python 类型检查器
    if matched := match_single_tool(text, PY_TYPERS, r"类型检查器|静态类型检查|type\s*checker", weak):
        yield "py-typechecker", matched[0], matched[1]

    # 6. JS/TS 模块规范 (ESM vs CommonJS)
    has_esm = bool(re.search(r"(?<![a-z0-9_-])(?:esm|es\s*modules?)(?![a-z0-9_-])", text))
    has_cjs = bool(re.search(r"(?<![a-z0-9_-])(?:cjs|commonjs)(?![a-z0-9_-])", text))
    if has_esm != has_cjs:
        neg = re.search(NEG, text)
        if neg or re.search(USE + r"|必须|必选|统一|only|required|mandatory", text):
            val = "esm" if has_esm else "cjs"
            yield "js-module", ("!" if neg else "") + val, weak

    # 7. 提交信息规范 (Conventional Commits)
    if re.search(r"conventional commits?|约定式提交|语义化提交", text):
        neg = re.search(NEG, text)
        if neg or re.search(USE + r"|必须|遵循|遵守|强制|follow|enforce|required|mandatory", text):
            yield "commit-style", "!conventional" if neg else "conventional", weak

    # 8. 提交签名规范 (GPG / SSH Commit Signing)
    if matched := signing_rule(text):
        yield "commit-signing", matched[0], matched[1] or scoped

    # 9. PR 合并策略 (Squash / Rebase / Merge)
    if re.search(r"合并策略|合并方式|合并\s*pr|merge strategy|pr merge|pull request", text):
        modes = [m for m, pat in (
            ("squash", r"\bsquash(?:\s+and\s+merge)?\b|压缩合并"),
            ("rebase", r"\brebase(?:\s+and\s+merge)?\b|变基合并"),
            ("merge", r"\bmerge\s+commit\b|普通合并"),
        ) if re.search(pat, text)]
        if len(modes) == 1:
            neg = re.search(NEG, text)
            if neg or re.search(USE + r"|必须|仅|只|统一|only|require|mandatory", text):
                yield "merge-strategy", ("!" if neg else "") + modes[0], weak

    # 10. 测试文件布局
    if re.search(r"测试|tests?\b", text) and re.search(r"放|存放|位于|统一在|置于|目录|place|live|under|put|in |colocat", text):
        local = "__tests__" in text or "同级" in text or "colocat" in text
        central = re.search(r"(?:[ /在入至到])(?:根目录的?)?/?tests(?:/|\b|目录|下)", text)
        if bool(local) != bool(central) and not re.search(NEG, text):
            yield "test-layout", "colocated" if local else "central", weak

    # 11. 单文件行数限制
    if re.search(r"单文件|每个文件|每文件|文件行数|per file|file length", text):
        limit = re.search(
            r"(?:上限(?:为)?|不能超过|不得超过|不超过|最多|限制为|允许|at most|max(?:imum)?(?: of)?|<=|≤)\s*(\d+)\s*(逻辑行|行|logical lines|lines)",
            text,
        )
        if limit:
            logical = limit[2] in ("逻辑行", "logical lines")
            yield "file-lines", limit[1] + ("-logical" if logical else "-raw"), weak

    # 12. CLAUDE.md 适配模式
    if "claude.md" in text:
        if re.search(r"(?:只|仅|only).{0,12}(?:引用|导入|包含|import|reference|@agents\.md)", text):
            yield "claude-mode", "import", weak
        elif re.search(r"完整规范|规则副本|复制.*规则|full rules|copy rules", text):
            yield "claude-mode", "import" if re.search(NEG + "|不保存|不复制", text) else "copy", weak


def parse(rel, body, draft, unknown):
    scope = "." if rel in ROOT_GITHUB_DOCS else str(Path(rel).parent)
    source = "候选→" + rel if draft else rel
    fence = None
    comment = False
    if (Path(rel).name == "CLAUDE.md" and body.strip()
            and body.strip().lower() not in {"@agents.md", "@./agents.md"}):
        yield Rule("claude-mode", "custom", source, 1, scope, True, draft, True)
    for n, raw in enumerate(body.splitlines(), 1):
        line = raw.strip()
        if fence:
            if re.fullmatch(re.escape(fence[0]) + "{" + str(len(fence)) + ",}", line):
                fence = None
            continue
        if marker := re.match(r"^(`{3,}|~{3,})", line):
            fence = marker[1]
            continue
        if not line or line.startswith(">"):
            continue
        if comment:
            comment = "-->" not in line
            continue
        if line.startswith("<!--"):
            if re.match(r"<!--\s*pg-rule\b", line):
                tag = TAG.fullmatch(line)
                if not tag:
                    raise ValueError(f"{source}:{n} pg-rule 格式错误，请独占一行并检查键值")
                expires, owner = parse_meta(tag[4], source, n)
                yield Rule(tag[1], ("!" if tag[2] == "!=" else "") + tag[3], source, n, scope,
                           draft=draft, expires=expires, owner=owner)
            else:
                comment = "-->" not in line
            continue
        if line.startswith("#") and not draft:
            continue
        if line.lower() in {"@agents.md", "@./agents.md"} and Path(rel).name == "CLAUDE.md":
            yield Rule("claude-mode", "import", source, n, scope, draft=draft, evidence=True)
            continue
        # 受管质量文档中的命令有明确模块归属，按模块核对拟建议的工具（兼容中英文模板）。
        if Path(rel).name == "CONSTRAINTS.md":
            cmd = re.match(
                r"^- `([^`]+)` · [^`]+ — (?:候选命令 |Candidate commands )`(pnpm|npm|yarn|bun) run ",
                line,
            )
            if cmd and not Path(cmd[1]).is_absolute() and ".." not in Path(cmd[1]).parts:
                yield Rule("package-manager", cmd[2], source, n, str(Path(scope) / cmd[1]), draft=draft, evidence=True)
                continue
        seen = set()
        head = line.lower()[:2000]
        soft = bool(SOFT.search(head))
        for part in re.split(
            r"[。；;！]|(?<=\w)\.(?=\s)|[，,](?=\s*(?:禁止|不得|必须|使用|采用|不要|不使用|must|use|do not|never))",
            line,
        ):
            for key, value, weak in recognize(part):
                if (key, value) not in seen:
                    contextual = bool(SOFT.search(SIGN_OPTIONAL.sub(" ", head))) if key == "commit-signing" else soft
                    yield Rule(key, value, source, n, scope, weak or contextual, draft)
                    seen.add((key, value))
        if draft and not seen:
            unknown.append(n)


def compare(a, b):
    """同一单值键在相交目录中才可比较。两个不同的禁用值可同时成立。"""
    same = a.scope == b.scope
    if not same and Path(a.scope) not in Path(b.scope).parents and Path(b.scope) not in Path(a.scope).parents:
        return
    if a.value == b.value:
        if same and not (a.weak or b.weak):
            return "duplicate", "同范围同值"
        return
    if "!" in (a.value[0], b.value[0]) and a.value.lstrip("!") != b.value.lstrip("!"):
        return
    if not same:
        return "review", "父子目录可能存在局部例外"
    names = {Path(r.source.removeprefix("候选→")).name for r in (a, b)}
    if names == {"AGENTS.override.md", "AGENTS.md"}:
        return "review", "Codex 同目录优先使用非空 override，核对其他宿主是否仍读基础文件"
    if a.weak or b.weak:
        return "review", "含建议、条件或推断证据"
    if a.key == "file-lines":
        return "review", "行数阈值或统计口径不同，核实能否同时满足"
    return "conflict", "同范围单值互斥或同一值被要求和禁止"


def inspect(root, inv, changes=(), candidate=None, today=None):
    """使用拟写入的完整结果复核所有已发现文档，候选只作为新增片段参与比较。"""
    today = today or date.today()
    overlays = {rel: new.decode("utf-8-sig") for rel, _, new in changes}
    docs = sorted(set(inv["docs"]) | set(overlays))
    rules, unknown = [], []
    for rel in docs:
        body = overlays[rel] if rel in overlays else read(root / rel)
        rules.extend(parse(rel, body, False, unknown))
    for scope, mod in inv["modules"].items():
        if pm := mod.get("manager"):
            manifest = str(Path(scope) / "package.json")
            origin = mod.get("manager_source", manifest)
            rules.append(Rule("package-manager", pm, origin, 0, scope, Path(origin).name in LOCKS, evidence=True))
        if py_pm := mod.get("py_manager"):
            origin = mod.get("py_manager_source", str(Path(scope) / "pyproject.toml"))
            rules.append(Rule("py-manager", py_pm, origin, 0, scope, Path(origin).name in PY_LOCKS, evidence=True))
    if candidate:
        rules.extend(parse(candidate[0], candidate[1], True, unknown))
    expired = [asdict(r) for r in rules if r.expires and date.fromisoformat(r.expires) < today]
    groups = defaultdict(list)
    # 执行证据已与既有约定吻合时，保留 JSON 明细，避免按入口数量重复报告同一差异。
    explicit = {(r.key, r.value, r.scope) for r in rules if not (r.weak or r.draft or r.evidence)}
    claude_overrides = {r.scope for r in rules if r.key == "claude-mode" and r.value != "import"}
    for rule in rules:
        if rule.evidence and not rule.draft:
            scopes = [rule.scope]
            if rule.key == "claude-mode" and rule.value == "import":
                for parent in Path(rule.scope).parents:
                    if scopes[-1] in claude_overrides:
                        break
                    scopes.append(str(parent))
            if any((rule.key, rule.value, s) in explicit for s in scopes):
                continue
        groups[rule.key].append(rule)
    findings = []
    for key, group in sorted(groups.items()):
        if len(group) > 1000:
            raise ValueError(f"{key} 规则过多，请按模块检查")
        for a, b in combinations(group, 2):
            result = compare(a, b)
            if not result:
                continue
            kind, why = result
            if (key == "claude-mode" and "custom" in (a.value, b.value)
                    and (a.evidence and b.evidence or "import" not in (a.value, b.value))):
                continue
            if kind == "duplicate" and (a.evidence or b.evidence):
                continue
            findings.append({"kind": kind, "key": key, "reason": why, "left": asdict(a),
                             "right": asdict(b), "action": HINTS[kind]})
            if len(findings) > 3000:
                raise ValueError("规则组合过多，请按模块检查")
    counts = Counter(f["kind"] for f in findings)
    return {
        "documents": docs,
        "rules": [asdict(r) for r in rules],
        "counts": {k: counts[k] for k in LABELS},
        "findings": findings,
        "expired": expired,
        "unmatched_candidate_lines": unknown,
        "notes": inv["notes"],
    }


def report(data, as_json=False):
    if as_json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return
    print("\n## 规范冲突检查\n")
    print(f"检查 {len(data['documents'])} 份规范及清单证据，识别 {len(data['rules'])} 条。"
          + "，".join(f"{LABELS[k]} {n}" for k, n in data["counts"].items()) + "。")
    for k, label in LABELS.items():
        for item in data["findings"]:
            if item["kind"] != k:
                continue
            a, b = Rule(**item["left"]), Rule(**item["right"])
            def fmt(r):
                return re.sub(r"[\x00-\x1f`<>]", "?", f"{r.location()} [{r.scope}] {r.value}")
            print(f"- **{label}** `{a.key}`　`{fmt(a)}` ↔ `{fmt(b)}`。{item['reason']}。{item['action']}。")
    for item in data.get("expired", []):
        r = Rule(**item)
        owner = f" ({r.owner})" if r.owner else ""
        print(f"- **已过期** `{r.key}`　`{r.location()} [{r.scope}] {r.value}` 到期日 `{r.expires}`{owner}。请复核是否继续延期或清理。")
    if data["unmatched_candidate_lines"]:
        print("- 未识别的候选行，请逐条复核：", ", ".join(map(str, data["unmatched_candidate_lines"])))
    print("\n仅覆盖已识别的表达。请复核条件、实际作用域及未匹配条款。")
