<div align="center">

# project-governance

**让编码 Agent 共用项目规范，审查每次变更引入的新问题。**

Share repository rules across coding agents and check what changed since your last review.

<p>
  <a href="https://github.com/JUSTTK/project-governance/actions/workflows/ci.yml"><img src="https://github.com/JUSTTK/project-governance/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white" alt="Python 3.10+" />
  <img src="https://img.shields.io/badge/dependencies-stdlib%20only-2EA043" alt="Python standard library" />
  <img src="https://img.shields.io/badge/agents-7%20adapters-6E40C9" alt="7 Coding Agents" />
  <img src="https://img.shields.io/badge/stacks-9%20stacks-0969DA" alt="9 Tech Stacks" />
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue" alt="MIT License" /></a>
</p>

[简体中文](#简体中文) · [English](#english) · [Skill](SKILL.md) · [离线交互手册 / Offline guide](references/usage.html) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md)

</div>

## 简体中文

**v2.0.0** 用于接手已有项目、维护团队规范和检查变更。它从仓库中提取可定位的证据，预览 `AGENTS.md` 与 `CONSTRAINTS.md` 的更新，并能在 CI 中按已审核的基线检查新增问题。

[首次使用](#首次使用) · [维护规范](#维护规范) · [增量审查](#增量审查) · [报告与退出码](#报告与退出码) · [升级与开发](#升级与开发)

| 想做什么 | 命令 | 详细说明 |
| --- | --- | --- |
| 了解项目和质量风险 | `scan`、`audit` | [审计报告](references/audit.md) · [证据等级](references/quality-gates.md) |
| 检查规则并维护根文档 | `conflicts`、`generate`、`update` | [冲突判定](references/conflicts.md) · [维护流程](references/workflow.md) |
| 接入其他客户端或排查安装差异 | `adapt`、`doctor` | [客户端适配](references/adapters.md) · [副本诊断](references/cli.md) |
| 检查提交标题 | `commits` | [提交与发布](references/change-management.md) |

### 首次使用

CLI 使用 **Python 3.10+** 标准库。扫描和审计不会执行或导入目标项目代码。检查 Git 历史和工作区差异还需要本地 Git。Skill 不会安装钩子、修改项目 CI、提交代码或自行保存报告。

#### 安装

以下示例使用 Codex 项目级安装。除“升级与开发”一节外，均在**目标仓库根目录**运行。已有可信副本时直接使用其路径。首次安装可任选一种方式。

- 将可信安装包解压到 `.agents/skills/`，确认入口为 `.agents/skills/project-governance/SKILL.md`。保留文件夹内的脚本和参考文档。
- 需要从源码安装时，可在目标仓库运行以下命令。它会创建本地副本，内容随远程默认分支变化。

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

#### 第一次只读审计

在 Codex 会话中输入下面的提示，或直接运行后面的 CLI 命令。其他客户端的调用方式见[多 Agent 适配](references/adapters.md)。本地打开 [usage.html](references/usage.html) 可以离线试配参数和复制提示。

```text
$project-governance 只读审查这个仓库。列出冲突和过期规则，标明哪些测试与 CI 门禁
只有静态配置依据，并给出证据路径和下一步验证方法。只在对话中展示，不写文件。
```

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py --version
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py scan .
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --scope . --check
```

`scan` 列出模块、技术栈、测试文件和依赖图。`audit` 默认输出中文报告，加 `--lang en` 切换英文，加 `--json` 获取结构化结果。`--scope src` 只改变 Codex 指令链的估算起点，其余检查仍覆盖整个仓库。默认指令预算为 32,768 字节。

可识别 Vue、React、Go、Java、Kotlin、Rust、C、C++、Python 及混合项目。报告分别列出测试、Lint、类型、架构、安全、提交和所有权七项门禁的证据。

### 维护规范

先检查冲突，再预览两份根文档。`AGENTS.md` 指向项目入口和适用规则，`CONSTRAINTS.md` 记录质量约束、验收方法和例外。

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py conflicts . --check
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py generate . --lang auto
```

**确认预览后再写入**。下面第一条命令会创建缺失文档或刷新受管区，第二条只检查是否还存在待更新内容。

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py generate . --lang auto --write
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py update . --check
```

| 目标 | 操作 |
| --- | --- |
| 保留纯手写文档 | 默认跳过。要在文末追加受管区，先预览 `update . --only agents --adopt`，确认后对同一命令加 `--write` |
| 评审草案 | `conflicts . --candidate draft.md --target src/AGENTS.md --check` 按实际目标目录比对，不合入草案 |
| 复用根规范 | Codex、Cursor、Windsurf、OpenCode 复用 `AGENTS.md`，实际加载顺序按客户端核实 |
| 补齐缺失入口 | 根规范非空后预览 `adapt . --targets claude,gemini,copilot`，确认后加 `--write`，分别面向 Claude Code、Gemini CLI、GitHub Copilot |

写入前整批预检和暂存，逐文件原子发布。中途失败时先核对已写路径和实际差异，再预览剩余操作。参阅[维护流程](references/workflow.md)和[冲突判定](references/conflicts.md)。

### 增量审查

**本次改了什么？** `--base` 读取本地 Git 基准，`audit` 比较该提交与当前工作区，含未提交改动。`--changed-only` 聚焦展示变更范围并保留阻断项，单独使用时基准为 `HEAD`。`commits` 只检查基准至 `HEAD` 的非合并提交。以下示例要求本地已存在 `origin/main`。

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --base origin/main --changed-only --json --check
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py commits . --base origin/main --check
```

采用约定式提交的项目也可用 `commits . --message-file message.txt --check` 校验拟提交消息的第一行。`--types feat,fix,docs` 可限制类型，`breaking_positions` 标出有效标题中含 `!` 的位置。

**哪些问题是新增的？** `--baseline` 比较审核过的问题指纹。以下两步在不同版本上进行。

1. 在可信基准提交上运行 `audit . --json` 并审核发现。对同一份代码运行下面的命令，将标准输出以 UTF-8 保存为受保护的 `prior.json`。精简基线包含比较参数和指纹。基线输入上限为 1 MB，CLI 仅输出到终端。

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --baseline-json
```

2. 在待审版本上使用相同的 `--scope` 和 `--budget`，从可信位置读取该文件。仅已记录且允许放行的普通复核项可以通过。不要用待审变更自己生成的基线批准它。

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --baseline prior.json --new-only --strict --check
```

### 报告与退出码

| 先看什么 | 如何判断 |
| --- | --- |
| `issues` 与 `policy` | 按来源定位问题和冲突。`--strict` 配合 `--check` 将待复核项也纳入阻断。`--exceptions` 仅适用于允许豁免的复核项，需记录指纹、负责人、到期日和理由 |
| `architecture.graph` | Python、JS/TS 和 Go 按全部环内边比较。采集上限为 2,000 个文件和 20,000 条去重依赖边。`cycles` 最多展示 20 组代表路径。`arch.incomplete` 表示采集有缺口，严格检查失败，不能据此排除环路 |
| `gates` | L0 未识别，L1 有声明，L2 有配置或 CI 调用线索。L3 执行记录和 L4 强制执行记录来自外部，结果单看 `result`。`failed` 会阻断检查 |

例如，基线已有 A ↔ B 和 A ↔ C，本次加入 B → C。即使报告仍展示 A → B → A，`new_edges` 也会列出新增边。详见[架构分析](references/architecture.md)与[质量审计](references/audit.md)。

使用 [v2 外部证据](references/quality-gates.md)时，向 `audit . --check` 传入 `--evidence evidence.json --evidence-commit "<完整提交号>" --evidence-scope apps/web`。提交号应从可信流水线独立取得，目录默认 `.`。CLI 核对提交、目录和 UTC 有效期，平台身份、工作区是否匹配及实际强制状态仍需复核。v1 证据无这些绑定，不能与绑定参数混用。

| 退出码 | 在检查模式中的含义 |
| --- | --- |
| `0` | 检查通过。未加 `--check` 的报告即使有发现也可能返回 0 |
| `1` | 存在待写差异或检查失败。提交范围为空也会返回 1 |
| `2` | 参数、输入、读取或处理错误。先查看标准错误 |
| `3` | 规则阻断，优先于 1。写入模式下也会阻断有冲突的计划 |

### 升级与开发

工具版本 `2.0.0` 沿用[审计 Schema v2](references/audit.schema.json)。**对于 Schema v1 报告或缺少环内边的旧环路报告，请在原基准提交上重建基线**，并用新指纹复核相关例外。工具 1.x 生成的完整 v2 报告若不含旧环路，且范围、预算一致、采集完整，仍可沿用。保留旧副本和手写内容，先预览 `update`。参阅[兼容说明](references/cli.md)。

以下命令仅在**可信的 Skill 源码仓库根目录**运行。先将 `../app` 换成目标仓库路径。`doctor` 对照发布清单检查指定副本，不导入或同步该副本。在源码目录使用 `doctor .` 只能检查本份源码。

```sh
python -X utf8 -B scripts/govern.py doctor ../app/.agents/skills/project-governance --check --json
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --strict --check
```

- [CI](.github/workflows/ci.yml) 在 Ubuntu 和 Windows 上测试 Python 3.10、3.12、3.15，拒绝空测试集和跳过项。另运行 Ruff、Mypy，要求脚本行覆盖率 ≥90%，PR 和合并队列变更行覆盖率 ≥95%，分支覆盖率单独报告。
- [打包脚本](tests/package_skill.py) 默认预览。`python -X utf8 -B tests/package_skill.py --write` 解压验证、运行安装版 CLI，并将 ZIP 和 SHA-256 保存至 `dist/`。同名内容不同会拒绝覆盖。发布作业在推送匹配版本的 `v*` 标签且前置检查通过后创建 GitHub Release。
- [Agent 行为评估](evals/README.md) 有 G1–G29 共 29 组场景。真实客户端试验独立记录，单元测试和评分器自检不能替代这些试验。

更多审查指南 · [技术栈](references/stacks.md) · [测试有效性](references/testing.md) · [可靠性](references/reliability.md) · [变更管理](references/change-management.md) · [评估设计](references/practices.md)

---

## English

**v2.0.0** helps teams understand an unfamiliar repository, maintain shared rules and review changes. It points to evidence in the repository, previews updates to `AGENTS.md` and `CONSTRAINTS.md`, and lets CI check for new findings against a reviewed baseline.

[Quick start](#quick-start) · [Maintain rules](#maintain-rules) · [Review changes](#review-changes) · [Reports and exit codes](#reports-and-exit-codes) · [Upgrade and develop](#upgrade-and-develop)

| Goal | Commands | Reference |
| --- | --- | --- |
| Understand the project and its risks | `scan`, `audit` | [Audit reports](references/audit.md) · [Evidence levels](references/quality-gates.md) |
| Check rules and maintain root documents | `conflicts`, `generate`, `update` | [Conflict rules](references/conflicts.md) · [Workflow](references/workflow.md) |
| Add clients or diagnose installation drift | `adapt`, `doctor` | [Client adapters](references/adapters.md) · [Copy checks](references/cli.md) |
| Check commit subjects | `commits` | [Commits and releases](references/change-management.md) |

### Quick start

The CLI uses the **Python 3.10+** standard library. Scans and audits never import or run the target project's code. Comparing a worktree or inspecting commit history also requires local Git. The skill does not install hooks, change CI, commit code or save reports on its own.

#### Install

Run all examples before “Upgrade and develop” from the **target repository root**. The examples use a project-level Codex installation. If you already have a trusted copy, substitute its path. For a new installation, choose one option.

- Extract a trusted package into `.agents/skills/`. Check that `.agents/skills/project-governance/SKILL.md` exists and keep the bundled scripts and references together.
- To install from source, clone the default branch into the target project. Its contents may change over time.

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

#### Run a read-only audit

Use the following prompt in Codex or run the CLI commands below. See [client adapters](references/adapters.md) for other hosts. Open [usage.html](references/usage.html) locally for an offline command builder and sample prompts.

```text
$project-governance Audit this repository without modifying files. Identify conflicting or expired rules.
Show which tests and CI gates have only static evidence. Give the relevant paths and next verification steps.
Keep the report in this conversation.
```

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py --version
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py scan .
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --scope . --lang en --check
```

`scan` lists modules, stacks, test files and the dependency graph. `audit` defaults to Chinese. Use `--lang en` for English and `--json` for structured output. `--scope src` only sets the starting directory for estimating the Codex instruction chain. Other checks still cover the entire repository. The default instruction budget is 32,768 bytes.

The scanner recognizes Vue, React, Go, Java, Kotlin, Rust, C, C++, Python and mixed repositories. The report grades evidence for seven gates covering tests, lint, types, architecture, security, commits and ownership.

### Maintain rules

Check conflicts, then preview the two root documents. `AGENTS.md` points to project entry points and applicable rules. `CONSTRAINTS.md` records quality requirements, acceptance checks and exceptions.

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py conflicts . --lang en --check
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py generate . --lang auto
```

**Review the preview before writing**. The first command creates missing documents or refreshes managed sections. The second checks for remaining drift without writing.

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py generate . --lang auto --write
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py update . --check
```

| Goal | Action |
| --- | --- |
| Preserve handwritten documents | They are skipped by default. To append a managed section, preview `update . --only agents --adopt` and add `--write` to that same command after approval |
| Review a draft | `conflicts . --candidate draft.md --target src/AGENTS.md --check` compares rules in the intended scope without merging the draft |
| Reuse root rules | Codex, Cursor, Windsurf and OpenCode reuse `AGENTS.md`. Check actual loading order in each client |
| Add missing entry points | With a nonempty root file, preview `adapt . --targets claude,gemini,copilot` for Claude Code, Gemini CLI and GitHub Copilot. Add `--write` after review |

The CLI checks and stages the batch before publishing each file atomically. If publication stops partway through, review the written paths and diff, then preview what remains. See the [maintenance workflow](references/workflow.md) and [conflict rules](references/conflicts.md).

### Review changes

**What changed?** `--base` names a local Git revision. `audit` compares it with the current worktree, including uncommitted changes. `--changed-only` focuses the report on changed paths while retaining blocking findings. Its default base is `HEAD`. `commits` checks non-merge commits from the base to `HEAD`. The following examples require a local `origin/main` reference.

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --base origin/main --changed-only --lang en --json --check
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py commits . --base origin/main --check
```

Projects using Conventional Commits can run `commits . --message-file message.txt --check` on the first line of a proposed message. `--types feat,fix,docs` restricts types. `breaking_positions` lists valid subjects marked with `!` by position.

**Which findings are new?** `--baseline` compares reviewed issue fingerprints. Run the next two steps on different revisions.

1. At a trusted base revision, review the full `audit . --json` report. Run the following command against the same code and save its standard output as a protected UTF-8 file named `prior.json`. The compact baseline contains comparison settings and fingerprints. The CLI writes to standard output only. The baseline input limit is 1 MB.

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --baseline-json
```

2. At the candidate revision, load the protected file using the same `--scope` and `--budget`. Only eligible review findings already on record may pass. Keep the baseline independent of the proposed change.

```sh
python -X utf8 -B .agents/skills/project-governance/scripts/govern.py audit . --baseline prior.json --new-only --strict --check --lang en
```

### Reports and exit codes

| Inspect | Interpretation |
| --- | --- |
| `issues` and `policy` | Locate evidence and conflicts. With `--check`, `--strict` also blocks review items. `--exceptions` applies only to eligible findings and requires a fingerprint, owner, expiry and reason |
| `architecture.graph` | Cycle detection compares every cyclic edge in the static Python, JS/TS and Go graphs. Collection is capped at 2,000 source files and 20,000 distinct edges. `cycles` displays up to 20 representative paths. `arch.incomplete` means collection was incomplete and fails a strict check |
| `gates` | L0 unknown, L1 declared, L2 configuration or CI call. L3 execution and L4 enforcement are externally reported. Check `result` separately. A `failed` record blocks a check |

For example, if the baseline contains A ↔ B and A ↔ C, adding B → C triggers a new finding. The representative cycle may still be A → B → A, but `new_edges` identifies the added edge. See [architecture analysis](references/architecture.md) and [quality audits](references/audit.md).

For [v2 external evidence](references/quality-gates.md), add `--evidence evidence.json --evidence-commit "<full-sha>" --evidence-scope apps/web` to `audit . --check`. Obtain the expected SHA independently from trusted CI. The scope defaults to `.`. The CLI checks the commit, directory and UTC validity window. Verify the provider, worktree and actual enforcement independently. Unbound v1 evidence cannot be combined with binding flags.

| Exit | Meaning in check mode |
| --- | --- |
| `0` | Passed. Without `--check` a report may return 0 even when it contains findings |
| `1` | Pending changes, a failed check or an empty commit range |
| `2` | Invalid input, read or processing error. Inspect standard error |
| `3` | Policy block. Takes precedence over 1 and also prevents conflicting writes |

### Upgrade and develop

Tool version `2.0.0` uses [audit schema v2](references/audit.schema.json). **For schema v1 reports or legacy cycle reports missing cyclic edges, rebuild the baseline at the original base revision.** Reassess affected exceptions using the new fingerprints. A full v2 report from tool version 1.x remains usable if it has no legacy cycles, collection was complete and both scope and budget match. Preserve the previous installation and manual edits, then preview `update` before writing. See [compatibility notes](references/cli.md).

Run the following only from a **trusted skill source checkout**. Replace `../app` with the target repository path. `doctor` checks the installed copy against the release manifest without importing or synchronizing that copy. `doctor .` in the source checkout only checks the checkout itself.

```sh
python -X utf8 -B scripts/govern.py doctor ../app/.agents/skills/project-governance --check --json
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --strict --check --lang en
```

- [CI](.github/workflows/ci.yml) tests Python 3.10, 3.12 and 3.15 on Ubuntu and Windows, rejects empty suites and skipped tests, and runs Ruff and Mypy. Line coverage must reach 90% overall and 95% on lines changed in PRs and merge groups. Branch coverage is reported separately.
- [Packaging](tests/package_skill.py) defaults to a preview. `python -X utf8 -B tests/package_skill.py --write` verifies the extracted copy and its CLI, then saves the ZIP and SHA-256 under `dist/`. It refuses to replace different content with the same name. A matching `v*` tag push creates a GitHub Release once prerequisite checks pass.
- [Agent evaluations](evals/README.md) cover 29 scenarios, G1–G29. Record live client trials separately from unit tests and scorer checks.

Further reading · [Technology stacks](references/stacks.md) · [Test effectiveness](references/testing.md) · [Reliability](references/reliability.md) · [Change management](references/change-management.md) · [Evaluation design](references/practices.md)
