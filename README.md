<div align="center">

# project-governance

**让编码 Agent 动手前先读懂项目规矩 · 零依赖 · 默认只读 · 跨 7 大 Agent 复用**

*Give coding agents deterministic repository rules, conflict-checked governance docs, and evidence-graded quality audits — zero dependencies, read-only by default.*

<p>
  <a href="https://github.com/JUSTTK/project-governance/actions/workflows/ci.yml"><img src="https://github.com/JUSTTK/project-governance/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/dependencies-stdlib%20only-2EA043" alt="Zero Dependencies" />
  <img src="https://img.shields.io/badge/agents-7%20supported-6E40C9" alt="7 Coding Agents" />
  <img src="https://img.shields.io/badge/stacks-9%20languages-0969DA" alt="9 Tech Stacks" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License" /></a>
</p>

<p>
  <strong><a href="#简体中文">简体中文</a></strong> · <strong><a href="#english">English</a></strong>
</p>

<p>
  <a href="SKILL.md">Skill 入口</a> ·
  <a href="references/usage.html">离线交互手册</a> ·
  <a href="references/adapters.md">多 Agent 适配</a> ·
  <a href="references/cli.md">CLI 与 Schema 契约</a> ·
  <a href="references/quality-gates.md">门禁证据等级</a> ·
  <a href="SECURITY.md">安全策略</a> ·
  <a href="CHANGELOG.md">变更记录</a>
</p>

</div>

---

```mermaid
flowchart LR
    A["1. 只读扫描<br/>scan / audit"] --> B["2. 冲突与门禁初筛<br/>conflicts / L0-L4 gates"]
    B --> C{"3. 预览确认<br/>--adopt / --write"}
    C -->|受管区原子写入| D["4. 单一真源<br/>AGENTS.md · CONSTRAINTS.md"]
    D --> E["5. 多 Agent 复用<br/>Codex · Claude · Gemini · Copilot · Cursor · Windsurf · OpenCode"]
    D --> F["6. CI / 增量棘轮<br/>--base · --baseline · --new-only"]
```

---

## 简体中文

> [!IMPORTANT]
> **默认只读与职责边界**：本 Skill 负责维护规范文档（`AGENTS.md`、`CONSTRAINTS.md` 与多宿主入口）以及静态审计/冲突检查，让 Agent 明确规矩、跑对测试、不弱化既有断言。它**不会**自动安装或修改 Git Hooks、CI 或项目依赖，也**不会**在 `git commit` 时自动拦截；需与项目自身的 Hooks、CI 和 `CODEOWNERS` 配合形成强门禁闭环。

### ✨ 核心亮点

| 能力 | 说明 |
| --- | --- |
| 🔒 **默认只读与零泄露** | 显式传入 `--write` 才落盘，同目录原子替换并校验并发改动；拦截路径穿越、符号/硬链接与 Windows 联接点；报告只输出摘要，绝不回显 `.env`、脚本正文或护栏原文 |
| ⚡ **零第三方依赖** | 命令行工具仅依赖 Python 3.10+ 标准库，无需联网或装包，扫描与审计阶段严禁执行或导入目标仓库代码 |
| 🛡️ **证据分级与增量棘轮** | 将七类质量门禁按 **L0 未识别 → L1 声明 → L2 静态配置/CI → L3 外部执行 → L4 平台强制** 分级；v2 问题指纹不受行号偏移与 `--lang` 切换影响，支持 `--baseline --new-only` 渐进治理存量 |
| 🧩 **多 Agent 单一真源** | 统一维护根目录 `AGENTS.md` 与 `CONSTRAINTS.md`，按需为 Codex、Claude Code、Gemini CLI、GitHub Copilot、Cursor、Windsurf、OpenCode 生成或复用精简入口，并检测循环导入与 frontmatter 异常 |
| 🌐 **全链路中英双语** | 支持 Vue、React、Go、Java、Kotlin、Rust、C、C++、Python 及混合 Monorepo；受管模板、审计报告与冲突报告均支持 `--lang auto\|zh\|en` |
| 🧭 **六大 CI 与静态架构图** | 静态识别 6 大 CI 平台（GitHub Actions / GitLab / CircleCI / Azure / Bitbucket / Jenkinsfile）门禁线索，并采集契约、工作区、边界与 Python/JS-TS/Go 模块级依赖图及循环依赖，支撑架构思想提取与渐进演进选型 |

### 🚀 快速开始

#### 1. 安装 Skill（以 Codex 项目级为例）

在**目标仓库根目录**执行（若已安装同名 Skill，先核对版本避免重复副本）：

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

> [!TIP]
> 也可以下载仓库 ZIP 并解压为 `project-governance/`（确保 `SKILL.md` 位于目录顶层）。打开本地 [references/usage.html](references/usage.html) 即可离线使用交互式命令生成器与 7 个客户端的提示词模板；其余客户端安装路径见 [适配说明](references/adapters.md)。

#### 2. 在 Agent 会话中只读起步

```text
$project-governance 扫描当前项目，检查代码规范、测试有效性、提交与安全供应链门禁。
列出冲突、重复、过期例外、缺失项及证据路径，预览需要补充的规范。
只在对话里展示，不修改文件。
```

#### 3. 或直接运行命令行（全部只读）

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" audit . --scope . --json --check
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents --lang auto
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

### 🧰 命令一览

| 命令 | 核心能力 | 常用参数 |
| --- | --- | --- |
| `scan` | 扫描模块、9 类技术栈、构建清单、测试、CI/配置摘要、治理安全资产与静态架构依赖图（JSON） | 只读 |
| `audit` | 静态审计指令加载链、行数膨胀、多入口漂移、frontmatter、失效链接、CI/受管区漂移、过期规则与门禁等级 | `--scope` `--budget` `--lang` `--json` `--check` `--strict` `--base` `--changed-only` `--baseline` `--new-only` `--exceptions` `--evidence` |
| `conflicts` | 比对现有规范或候选草案，输出阻断/复核/重复项、过期规则与未匹配行 | `--candidate` `--target` `--lang` `--json` `--check` `--strict` |
| `generate` | 预览或生成 `AGENTS.md`、`CONSTRAINTS.md`（缺失可新建，纯手写默认跳过） | `--only` `--lang` `--adopt` `--write` `--check` `--strict` |
| `update` | 仅刷新已有文档中的自动维护区，严格保留区块外手写正文（缺失文件跳过） | `--only` `--lang` `--adopt` `--write` `--check` `--strict` |
| `adapt` | 为指定 Agent 复用根 `AGENTS.md` 或补齐缺失入口，写入前拦截循环导入 | `--targets` `--lang` `--write` `--check` `--strict` |
| `commits` | 按本地 Git 范围或消息文件校验约定式提交标题，只输出数量与违规序号 | `--base` `--message-file` `--json` `--check` |
| `doctor` | 只读核对运行版本与目标安装目录的必需文件，识别缺件与副本漂移 | `--json` `--check` |

### 🔍 变更审查与增量门禁

默认审计不依赖 Git；显式指定 Git 基准时仅读取本机 Git 对象，不执行仓库钩子或过滤器。

```sh
python -X utf8 -B scripts/govern.py --version
python -X utf8 -B scripts/govern.py doctor . --check
python -X utf8 -B scripts/govern.py audit . --changed-only --json
python -X utf8 -B scripts/govern.py audit . --base origin/main --check
python -X utf8 -B scripts/govern.py commits . --base origin/main --check
```

- **基线棘轮**：先人工复核存量并保存 `audit --json`（v2 Schema，见 [audit.schema.json](references/audit.schema.json)），再用 `--baseline prior.json --new-only --strict --check` 严格拦截新增问题，同时放行已备案的普通复核项。
- **限期例外**：通过 `--exceptions` 为逐条问题提供 `owner`、`expires`（`YYYY-MM-DD`）与 `reason`，硬错误和规范冲突不可豁免。
- **外部门禁证据**：静态分析最高给到 **L2**；接入可信的 `--evidence` 后可记录 **L3（已执行）** / **L4（已强制）**，且外部 `failed` 记录在 `--check` 下直接阻断。详见 [CLI 与版本契约](references/cli.md) 和 [门禁证据等级](references/quality-gates.md)。

<details>
<summary><strong>写入控制、检查边界与退出码说明（点击展开）</strong></summary>

#### 如何控制写入

| 意图 | 参数组合 |
| --- | --- |
| 只预览计划，跳过纯手写规范 | 默认（无写入参数） |
| 写入允许的改动，仍跳过纯手写规范 | `--write` |
| 保留手写正文，预览在文末追加受管区 | `--adopt` |
| 保留手写正文，在文末追加受管区并保存 | `--adopt --write` |

> 仅 `generate` 和 `update` 支持 `--adopt`；已有受管区时只刷新原区。详见 [维护流程](references/workflow.md)。

#### 退出码契约

| 退出码 | 含义 |
| --- | --- |
| `0` | 命令正常完成（默认预览模式含提示仍返回 `0`） |
| `1` | `--check` 模式下存在待写差异、失效本地链接、循环导入、CI/受管区漂移、摘要异常或外部失败 |
| `2` | 参数错误、文件不可读、路径安全拦截、基线/例外格式不合法或 Git 读取错误 |
| `3` | 存在规范阻断冲突（或 `--strict` 下的待复核差异、已过期 `pg-rule`、未匹配候选行），优先级高于 `1` |

#### 诊断项目指令加载

```text
$project-governance 请从根目录分析我当前工作目录的规则加载顺序。
列出被同级文件遮盖的规则、超出预算或行数过长的文件、原生规则 frontmatter 异常和循环导入。
把推断和客户端已验证的结果分开，只读报告。
```

`audit . --scope src --json` 中的 `--scope` 仅改变 Codex 项目指令链的估算目录（默认预算 `32768` 字节，可用 `--budget` 覆盖），其余全仓检查保持不变。详见 [质量审计清单](references/audit.md) 与 [技术栈检查表](references/stacks.md)。

</details>

<details>
<summary><strong>本地开发、回归测试与行为评估（点击展开）</strong></summary>

在本仓库根目录运行（零第三方依赖；增量测试在临时目录隔离使用 Git）：

```sh
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --check
```

- CI 验收入口 [tests/run_checks.py](tests/run_checks.py) 会拒绝空测试集与任何跳过的用例，并核对 `SKILL.md` 50 行上限、全部本地链接与文档 CLI 示例。
- GitHub Actions 矩阵覆盖 Ubuntu / Windows × Python 3.10 / 3.12 / 3.15，另独立运行哈希锁定的 Ruff、Mypy 与非阻断覆盖率报告，由 Dependabot 定期追踪工具更新。
- 真实 Agent 会话行为评估请按 [设计与评估方法](references/practices.md) 执行 G1–G19，并使用 [离线评分器](evals/README.md) 汇总脱敏记录。

</details>

### 📚 文档导航

| 文档 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | 精简任务路由与操作边界入口（≤ 50 行） |
| [references/usage.html](references/usage.html) | 离线交互手册、7 客户端提示词与命令行试配器 |
| [references/adapters.md](references/adapters.md) | Codex / Claude Code / Gemini CLI / Copilot / Cursor / Windsurf / OpenCode 适配说明 |
| [references/workflow.md](references/workflow.md) · [references/conflicts.md](references/conflicts.md) | 规范分层维护流程与冲突比对、`pg-rule` 标记语法 |
| [references/audit.md](references/audit.md) · [references/quality-gates.md](references/quality-gates.md) | 审计报告字段、质量审计清单与 L0–L4 门禁证据分级 |
| [references/cli.md](references/cli.md) · [references/audit.schema.json](references/audit.schema.json) | 增量比较、v2 稳定指纹、基线/例外格式与 JSON Schema |
| [references/stacks.md](references/stacks.md) · [references/architecture.md](references/architecture.md) · [references/testing.md](references/testing.md) · [references/reliability.md](references/reliability.md) · [references/change-management.md](references/change-management.md) | 技术栈、架构边界、测试有效性、生产回退与变更治理专项指引 |

---

## English

> [!IMPORTANT]
> **Read-Only Default & Scope Boundary**: This skill maintains governance docs (`AGENTS.md`, `CONSTRAINTS.md`, and multi-host entrypoints) and runs static audits and rule-conflict checks so coding agents follow repository conventions, run the right tests, and never weaken assertions. It **never** auto-installs or edits Git hooks, CI workflows, or dependencies, and does **not** block `git commit` on its own — pair it with repository hooks, CI, and `CODEOWNERS` for hard enforcement.

### ✨ Highlights

| Capability | Details |
| --- | --- |
| 🔒 **Read-Only & Secret-Safe** | Writes only with explicit `--write` via atomic same-directory replacement with concurrent-edit checks; blocks path traversal, symlinks, hardlinks, and Windows junctions; never echoes `.env`, script bodies, or guardrail contents |
| ⚡ **Zero Runtime Dependencies** | Bundled CLI uses only the Python 3.10+ standard library — offline-ready, never imports or executes target repository code during scanning or auditing |
| 🛡️ **Evidence-Graded Gates & Ratcheting** | Classifies 7 quality gates from **L0 (unknown)** to **L4 (enforced)**; v2 issue fingerprints stay stable across line shifts and `--lang` switches, enabling `--baseline --new-only` ratcheting |
| 🧩 **Single Source Across 7 Agents** | Keeps root `AGENTS.md` + `CONSTRAINTS.md` as source of truth and reuses or scaffolds thin entrypoints for Codex, Claude Code, Gemini CLI, GitHub Copilot, Cursor, Windsurf, and OpenCode with import-cycle and frontmatter checks |
| 🌐 **Polyglot & Bilingual** | Supports Vue, React, Go, Java, Kotlin, Rust, C, C++, Python, and mixed monorepos; supports `--lang auto\|zh\|en` across templates, audit reports, and conflict reports |
| 🧭 **6 CI Platforms & Static Arch Graph** | Extracts gate clues across 6 CI platforms (GitHub Actions, GitLab, CircleCI, Azure, Bitbucket, Jenkinsfile) plus contracts, workspaces, boundaries, and Python/JS-TS/Go module dependency graphs & cycles to guide architecture discovery and evolution |

### 🚀 Quick Start

#### 1. Install the Skill (Codex Project-Level Example)

Run from the **target repository root** (check for an existing installation first to avoid duplicates):

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

> [!TIP]
> You can also extract the repository ZIP as `project-governance/` so `SKILL.md` sits at the directory root. Open [references/usage.html](references/usage.html) locally for an offline interactive command builder; installation paths for all 7 clients are listed in [Agent Adapters](references/adapters.md).

#### 2. Start Read-Only in an Agent Session

```text
$project-governance Scan this repository and audit coding standards, test effectiveness, commit conventions, and supply-chain security gates.
List conflicts, duplicates, expired exceptions, gaps, and evidence paths, and preview recommended rule updates.
Display the report in chat only without modifying any files.
```

#### 3. Or Run the CLI Directly (All Read-Only)

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" audit . --scope . --lang en --json --check
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --lang en --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents --lang auto
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

### 🧰 Command Reference

| Command | Purpose | Key Flags |
| --- | --- | --- |
| `scan` | JSON inventory of modules, 9 stacks, manifests, tests, CI/config digests, governance/security assets, and static architecture clues | Read-only |
| `audit` | Static audit of instruction chains, line bloat, multi-entry drift, native-rule frontmatter, local links, CI/managed-section drift, expired rules, and gate levels | `--scope` `--budget` `--lang` `--json` `--check` `--strict` `--base` `--changed-only` `--baseline` `--new-only` `--exceptions` `--evidence` |
| `conflicts` | Compares existing rules or a candidate draft and reports blocking conflicts, review items, duplicates, expired tags, and unmatched lines | `--candidate` `--target` `--lang` `--json` `--check` `--strict` |
| `generate` | Previews or creates/refreshes `AGENTS.md` and `CONSTRAINTS.md` (creates missing files; skips handwritten docs by default) | `--only` `--lang` `--adopt` `--write` `--check` `--strict` |
| `update` | Refreshes existing managed sections while preserving all handwritten text outside the markers (skips missing files) | `--only` `--lang` `--adopt` `--write` `--check` `--strict` |
| `adapt` | Reuses root `AGENTS.md` or creates missing thin agent entrypoints after import-cycle preflight checks | `--targets` `--lang` `--write` `--check` `--strict` |
| `commits` | Validates Conventional Commit subjects from a message file or local Git range without echoing titles | `--base` `--message-file` `--json` `--check` |
| `doctor` | Read-only comparison between the running skill copy and a target install directory | `--json` `--check` |

### 🔍 Incremental Audits & Quality Gates

Standard audits do not require Git. Explicit Git ranges read local Git objects only without invoking repository hooks, checkout, or filters.

```sh
python -X utf8 -B scripts/govern.py --version
python -X utf8 -B scripts/govern.py doctor . --check
python -X utf8 -B scripts/govern.py audit . --changed-only --lang en --json
python -X utf8 -B scripts/govern.py audit . --base origin/main --lang en --check
python -X utf8 -B scripts/govern.py commits . --base origin/main --check
```

- **Baseline Ratcheting**: Save a reviewed full v2 report (`audit --json`, schema in [audit.schema.json](references/audit.schema.json)), then run `--baseline prior.json --new-only --strict --check` to block newly introduced issues while allowing recorded review items. Fingerprints stay stable across line shifts and `--lang` switches.
- **Time-Bound Exceptions**: Pass `--exceptions` with `fingerprint`, `owner`, `expires` (`YYYY-MM-DD`), and `reason`. Hard errors and policy conflicts can never be waived.
- **External Gate Evidence**: Static analysis caps at **L2**. Supply trusted `--evidence` to record **L3 (executed)** or **L4 (enforced)** outcomes; external `failed` records fail `--check`. See [CLI Contract](references/cli.md) and [Quality Gates](references/quality-gates.md).

<details>
<summary><strong>Write Controls, Exit Codes & Instruction Diagnostics (Click to Expand)</strong></summary>

#### Write Control Matrix

| Goal | Flags |
| --- | --- |
| Preview plan only; skip handwritten docs | Default (no write flags) |
| Save allowed changes; keep skipping handwritten docs | `--write` |
| Keep handwritten text and preview appending a managed section | `--adopt` |
| Keep handwritten text, append a managed section, and save | `--adopt --write` |

> Only `generate` and `update` accept `--adopt`. Existing managed sections are refreshed in place. See [Workflow](references/workflow.md).

#### Exit Code Contract

| Code | Meaning |
| --- | --- |
| `0` | Completed cleanly (preview mode returns `0` even when suggestions exist) |
| `1` | `--check` failed due to pending diffs, broken links, import cycles, CI/managed-section drift, tampered digests, or failed external gates |
| `2` | Invalid arguments, unreadable files, path-safety rejection, malformed baseline/exceptions, or Git error |
| `3` | Policy conflict block (or review items / expired `pg-rule` / unmatched candidate lines under `--strict`); takes precedence over `1` |

#### Diagnosing Instruction Loading

```text
$project-governance Analyze the project instruction loading order for my current working directory from the repository root.
List rules shadowed by same-directory overrides, files exceeding budget or line limits, invalid native-rule frontmatter, and import cycles.
Separate static estimates from host-verified behavior. Read-only report only.
```

`--scope src` in `audit . --scope src --json` only changes the Codex instruction-chain estimation directory (default budget `32768` bytes, overridable via `--budget`); full-repository checks still run across the root. See [Quality Audit](references/audit.md) and [Stack Checklists](references/stacks.md).

</details>

<details>
<summary><strong>Development, Regression Tests & Agent Evals (Click to Expand)</strong></summary>

Run from the repository root (zero third-party Python dependencies; incremental tests run Git inside temporary directories):

```sh
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --check
```

- [tests/run_checks.py](tests/run_checks.py) fails on empty suites or skipped tests, and contract tests verify the 50-line `SKILL.md` cap, local links, CLI examples, version parity, module boundaries, and stdlib-only imports.
- GitHub Actions runs across Ubuntu / Windows × Python 3.10 / 3.12 / 3.15, plus hash-pinned Ruff, Mypy, and a non-blocking coverage job with Dependabot tracking updates.
- For live agent evaluations, run scenarios G1–G19 from [Practices & Evals](references/practices.md) and score sanitized logs with [evals/README.md](evals/README.md).

</details>

---

<div align="center">

Released under the [MIT License](LICENSE) · Security disclosures in [SECURITY.md](SECURITY.md)

</div>
