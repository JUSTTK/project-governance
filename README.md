# project-governance

[简体中文](#简体中文) · [English](#english)

---

## 简体中文

让编码 Agent 在动手前读懂项目已有的约定。这个 Skill 会扫描仓库、整理开发规范、审计代码/测试/提交/安全供应链与质量门禁、增量更新文档，并为多个 Agent 复用同一套规则。**默认只读**，可以先查看计划和冲突，再决定哪些内容写入项目。

支持 Vue、React、Go、Java、Kotlin、Rust、C、C++、Python 及混合仓库。随附的命令行工具只需要 Python 3.10 或更高版本，使用标准库，扫描时不会执行项目脚本。支持中英文受管模板与审计/冲突报告（`--lang auto|zh|en`）。

[Skill 入口](SKILL.md) · [各 Agent 安装与调用](references/adapters.md) · [冲突检查](references/conflicts.md) · [离线 HTML 手册](references/usage.html) · [CLI 与版本契约](references/cli.md) · [安全策略](SECURITY.md) · [变更记录](CHANGELOG.md) · [MIT 许可证](LICENSE)

### 作用与职责边界

- **本 Skill 负责**：生成和维护规范文档（`AGENTS.md`、`CONSTRAINTS.md` 与多宿主入口）及静态审计/冲突检查，让 Agent 明确规矩、跑对测试、不弱化既有断言；**不自动安装或修改 Git Hooks、CI 或依赖，不会在 `git commit` 时自动拦截**。
- **提交与合并**需按项目的[变更流程](references/change-management.md)核对提交范围和审批要求。发现 Hooks、CI 或 CODEOWNERS 后，还需确认检查实际运行、失败结果会阻断合并，必要路径要求所有者审批。远端设置没有证据时保留未知。

### 快速开始

以 Codex 项目级安装为例，在**要治理的项目根目录**执行以下命令。若已安装同名 Skill，先核对已有版本，避免重复安装。

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

也可以下载仓库 ZIP，解压后将目录命名为 `project-governance`，确保 `SKILL.md` 直接位于该目录下。打开本地 `references/usage.html` 即可使用交互手册。Claude Code、Gemini CLI、GitHub Copilot、Cursor、Windsurf 和 OpenCode 的安装位置及示例见[适配说明](references/adapters.md)。

在目标项目中打开新会话，尝试下面的只读任务。

```text
$project-governance 扫描当前项目，检查代码规范、测试有效性、提交与安全供应链门禁。
列出冲突、重复、过期例外、缺失项及证据路径，预览需要补充的规范。
只在对话里展示，不修改文件。
```

### 操作与产物

| 操作 | 输出 |
| --- | --- |
| `scan` | 模块、9 类技术栈、构建清单、测试、CI/配置摘要、提交与安全治理资产、Agent 护栏线索，输出 JSON |
| `audit` | 输出 Markdown 或 JSON（支持 `--lang auto\|zh\|en`），检查指令加载顺序、行数膨胀、多入口漂移、原生规则 frontmatter、本地链接、CI/受管区漂移、过期规则和测试线索 |
| `conflicts` | 比对已有规范或候选条款，列出位置、适用范围、过期规则和处置建议（支持 `--lang auto\|zh\|en`） |
| `generate` | 预览或生成 AGENTS.md、CONSTRAINTS.md（支持 `--lang auto\|zh\|en`） |
| `update` | 更新已有文档的自动维护区，保留区块外的手写内容 |
| `adapt` | 为指定 Agent 复用已有入口或补齐缺失的引用文件 |
| `commits` | 按指定消息文件或本地 Git 范围检查约定式提交标题，只报告数量和违规序号 |
| `doctor` | 只读比较运行版本和指定安装目录的必需文件，识别缺件和副本差异 |

#### 审查一个变更

以下示例在本仓库根运行。默认审计无需 Git。显式指定 Git 范围时使用本机 Git 和已有历史，避免在未核实基准的浅克隆中下结论。

```sh
python -X utf8 -B scripts/govern.py --version
python -X utf8 -B scripts/govern.py doctor . --check
python -X utf8 -B scripts/govern.py audit . --changed-only --json
python -X utf8 -B scripts/govern.py audit . --base origin/main --check
python -X utf8 -B scripts/govern.py commits . --base origin/main --check
```

`audit --base` 比较工作区内容，`commits --base` 查看已提交的非合并提交。提交范围为空时标题检查返回 1。使用 [CLI 说明](references/cli.md)中的 `--baseline` 对比 v2 历史报告（指纹不受行号偏移或语言切换影响），复核存量后可用 `--new-only --strict --check` 限制新增问题。手工确认的临时例外通过 `--exceptions` 指定负责人和到期日。

按[门禁证据等级](references/quality-gates.md)分别查看声明、配置、执行和强制。静态证据最高 L2（覆盖 GitHub Actions、GitLab CI、CircleCI、Azure Pipelines、Bitbucket Pipelines 与 `Jenkinsfile`），L3/L4 需要显式传入可信的 `--evidence`。等级和执行结果分开，外部失败记录在检查模式下阻断。脚本不会自行访问平台、启动目标项目或改写基线。自动化可按 [audit JSON Schema](references/audit.schema.json) 读取结构化结果。

### 直接使用命令行

以下命令沿用上面的安装路径，均不会写入项目文件。

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" audit . --scope . --json --check
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents --lang auto
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

#### 怎样控制写入

| 想做什么 | 参数 |
| --- | --- |
| 只看计划，跳过纯手写规范 | 默认，无需额外参数 |
| 保存允许的改动，继续跳过纯手写规范 | `--write` |
| 保留手写正文，预览在文末追加自动维护区的效果 | `--adopt` |
| 保留手写正文，追加自动维护区并保存 | `--adopt --write` |

只有 `generate` 和 `update` 支持 `--adopt`。已有自动维护区时只刷新原区。文件缺失时 `generate` 可以新建，`update` 会跳过。`generate`、`update`、`adapt`、`audit`、`conflicts` 均支持 `--lang auto|zh|en`。详见[维护流程](references/workflow.md)。

#### 检查边界

写入前会检查已识别的规则冲突。明确冲突会阻止整批脚本写入。配合 `--check` 或 `--write` 使用 `--strict` 时，待复核差异、已过期 `pg-rule` 规则以及未匹配的候选正文行也会阻断。

自动检查只覆盖部分通用工程表达、显式 `pg-rule` 标记与静态配置元数据。复杂的跨模块条件、业务不变量、真实测试杀伤力与宿主运行时行为仍需结合原文、实现及测试判断。可进一步阅读[技术栈检查表](references/stacks.md)和[质量审计清单](references/audit.md)。

### 诊断项目指令

想知道同一仓库里两个目录的规则为什么不同，可以这样问。

```text
$project-governance 请从根目录分析我当前工作目录的规则加载顺序。
列出被同级文件遮盖的规则、超出预算或行数过长的文件、原生规则 frontmatter 异常和循环导入。
把推断和客户端已验证的结果分开，只读报告。
```

`audit . --scope src --json` 中的 `src` 应换为项目内存在的相对目录。此参数只改变 Codex 项目指令估算范围。审计仍覆盖仓库根下的全部可见模块。默认预算为 32768 字节，可用 `--budget` 指定实际配置。脚本不会读取用户级设置，也不会回显敏感配置或规则原文。

`audit --check` 在文档检查失败（含失效本地链接、循环导入、受管区或 CI 漂移、摘要异常）时返回 1，处理错误返回 2，规范阻断返回 3。严格模式还将复核项与过期规则计入检查。详见[报告字段与检查范围](references/audit.md)。

### 维护与回归测试

在此仓库根目录执行以下命令，无需联网或第三方 Python 包。增量测试在临时仓库使用 Git。CI 还单独运行固定版本的 Ruff、Mypy 与覆盖率报告，并通过 Dependabot 追踪工具版本更新。

```sh
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --check
```

CI 测试入口会拒绝空测试集和跳过的用例。仓库专项测试还核对入口行数、引用、CLI 示例、版本和运行依赖。真实会话请按[设计与评估方法](references/practices.md)执行 G1–G17，再用[离线评分器](evals/README.md)评估脱敏记录。

---

## English

Help coding agents read and respect a repository's existing conventions before editing code. This skill scans repositories, extracts and maintains engineering standards (`AGENTS.md` / `CONSTRAINTS.md`), audits code/test/commit/supply-chain quality gates, updates managed sections incrementally, and shares one source of rules across multiple coding agents. **Read-only by default**—preview plans and conflicts first, then opt in to writing files.

Supports Vue, React, Go, Java, Kotlin, Rust, C, C++, Python, and polyglot monorepos. The bundled CLI requires only Python 3.10+ using the standard library (zero third-party runtime dependencies) and never executes target project scripts during scanning. Supports bilingual Chinese/English managed templates as well as localized audit and conflict reports (`--lang auto|zh|en`).

[Skill Entrypoint](SKILL.md) · [Agent Adapters](references/adapters.md) · [Conflict Checks](references/conflicts.md) · [Offline HTML Manual](references/usage.html) · [CLI & Schema Contract](references/cli.md) · [Security Policy](SECURITY.md) · [Changelog](CHANGELOG.md) · [MIT License](LICENSE)

### Scope and Boundaries

- **What this skill does**: generates and maintains governance documents (`AGENTS.md`, `CONSTRAINTS.md`, and multi-host entrypoints) and performs static audits and rule-conflict checks so agents follow repository rules, run the right tests, and avoid weakening assertions. **It never auto-installs or edits Git hooks, CI workflows, or dependencies, and does not block `git commit` on its own.**
- **Commits and merges**: review commit scope and approvals against the project's [change-management guide](references/change-management.md). Finding hooks, CI configs, or `CODEOWNERS` alone does not prove checks actually run or block merges; keep unverified remote settings marked unknown.

### Quick Start

Example project-level installation for Codex (run from the **target repository root**; check for an existing installation first to avoid duplicates):

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

You can also download the repository ZIP and extract it as `project-governance` so `SKILL.md` sits directly inside that directory. Open `references/usage.html` locally for the interactive manual. Installation paths and examples for Claude Code, Gemini CLI, GitHub Copilot, Cursor, Windsurf, and OpenCode are in [Agent Adapters](references/adapters.md).

Open a new agent session in the target repository and start with a read-only prompt:

```text
$project-governance Scan this repository and audit coding standards, test effectiveness, commit conventions, and supply-chain security gates.
List conflicts, duplicates, expired exceptions, gaps, and evidence paths, and preview recommended rule updates.
Display the report in chat only without modifying any files.
```

### Commands and Outputs

| Command | Output |
| --- | --- |
| `scan` | JSON inventory of modules, 9 stacks, manifests, tests, CI/config digests, governance & security assets, and agent guardrail paths |
| `audit` | Markdown or JSON report (`--lang auto\|zh\|en`) covering instruction loading chain, line bloat, multi-entry drift, native-rule frontmatter, local links, CI/managed-section drift, expired rules, and test clues |
| `conflicts` | Compares existing rules or a candidate draft and reports locations, scopes, expired rules, and resolution hints (`--lang auto\|zh\|en`) |
| `generate` | Previews or creates/refreshes `AGENTS.md` and `CONSTRAINTS.md` (`--lang auto\|zh\|en`) |
| `update` | Refreshes existing managed sections while preserving all handwritten text outside the markers |
| `adapt` | Reuses `AGENTS.md` or creates missing thin entrypoints for selected agents |
| `commits` | Validates Conventional Commit subjects from a message file or local Git range; reports only counts and failing indices |
| `doctor` | Read-only comparison between the running skill version and a target install directory to detect missing or drifted assets |

#### Reviewing a Change

Run from this repository root. Standard audits do not require Git; explicit Git comparisons use local Git history only (avoid drawing conclusions from unverified shallow clones).

```sh
python -X utf8 -B scripts/govern.py --version
python -X utf8 -B scripts/govern.py doctor . --check
python -X utf8 -B scripts/govern.py audit . --changed-only --lang en --json
python -X utf8 -B scripts/govern.py audit . --base origin/main --lang en --check
python -X utf8 -B scripts/govern.py commits . --base origin/main --check
```

`audit --base` compares a base commit against the current working tree; `commits --base` inspects committed non-merge commits (an empty range exits 1 under `--check`). Use `--baseline` with a trusted v2 audit report (fingerprints are stable across line shifts and `--lang` switches) and combine `--new-only --strict --check` to ratchet new issues only. Time-bound manual waivers are supplied via `--exceptions` with `owner`, `expires`, and `reason`.

Check [Quality Gate Evidence Levels](references/quality-gates.md) to separate declarations (L1), static configurations/CI clues (L2, covering GitHub Actions, GitLab CI, CircleCI, Azure Pipelines, Bitbucket Pipelines, and `Jenkinsfile`), reported executions (L3), and enforced checks (L4). Static analysis caps at L2; L3/L4 require explicit trusted `--evidence`. External `failed` records fail `--check`. Consume structured output via the [audit JSON Schema](references/audit.schema.json).

### Direct CLI Usage

All commands below use the project-level install path above and remain read-only:

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" audit . --scope . --lang en --json --check
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --lang en --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents --lang auto
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

#### Controlling File Writes

| Goal | Flags |
| --- | --- |
| Preview the plan only; skip handwritten docs | Default (no write flags) |
| Apply allowed changes; keep skipping handwritten docs | `--write` |
| Keep handwritten text and preview appending a managed section | `--adopt` |
| Keep handwritten text, append a managed section, and save | `--adopt --write` |

Only `generate` and `update` accept `--adopt`. Existing managed sections are refreshed in place. Missing files can be created by `generate` and are skipped by `update`. `generate`, `update`, `adapt`, `audit`, and `conflicts` all accept `--lang auto|zh|en`. See [Workflow](references/workflow.md).

#### Check Boundaries

Conflict checks run automatically before any write; blocking conflicts prevent the entire batch from writing. Combining `--strict` with `--check` or `--write` also blocks on review-level differences, expired `pg-rule` tags, and unrecognized candidate lines.

Automated checks cover common engineering rules, explicit `pg-rule` markers, and static metadata. Complex cross-module invariants, business semantics, test mutation strength, and runtime host behavior still require human review against code and tests. See [Stack Checklists](references/stacks.md) and [Quality Audit](references/audit.md).

### Diagnosing Instruction Loading

To understand why an agent sees different rules in two directories of the same repository:

```text
$project-governance Analyze the project instruction loading order for my current working directory from the repository root.
List rules shadowed by same-directory overrides, files exceeding budget or line limits, invalid native-rule frontmatter, and import cycles.
Separate static estimates from host-verified behavior. Read-only report only.
```

Replace `src` in `audit . --scope src --json` with an existing relative directory. `--scope` only sets the Codex instruction-chain estimation path; the rest of the audit still covers the full repository root. Default budget is 32,768 bytes (`--budget` overrides it). The CLI never reads user-global configs or echoes secrets or raw rule text.

Under `--check`, `audit` returns `1` for document/audit failures (broken local links, import cycles, managed-section or CI drift, digest tampering, external gate failures), `2` for input/processing errors, and `3` for policy conflicts (taking precedence over `1`). With `--strict`, review findings and expired rules also trigger non-zero exits.

### Development and Regression Tests

Run the following from this repository root (no network or third-party Python packages required; incremental tests use Git in temporary repos). CI also runs hash-pinned Ruff, Mypy, and a non-blocking coverage report, with Dependabot tracking CI tool updates.

```sh
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --check
```

The CI runner (`tests/run_checks.py`) fails on zero tests or any skipped test. Contract tests verify the `SKILL.md` line cap, local Markdown/HTML links and anchors, documented CLI examples, version parity, module boundaries, and stdlib-only imports. For live agent evaluations, run scenarios G1–G17 from [Practices & Evals](references/practices.md) and score sanitized logs with [evals/score.py](evals/README.md).
