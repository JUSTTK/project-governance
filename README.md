# project-governance

让编码 Agent 在动手前读懂项目已有的约定。这个 Skill 会扫描仓库、整理开发规范、审计代码/测试/提交/安全供应链与质量门禁、增量更新文档，并为多个 Agent 复用同一套规则。**默认只读**，可以先查看计划和冲突，再决定哪些内容写入项目。

支持 Vue、React、Go、Java、Kotlin、Rust、C、C++、Python 及混合仓库。随附的命令行工具只需要 Python 3.10 或更高版本，使用标准库，扫描时不会执行项目脚本。支持按项目文档自动切换中英文受管模板（`--lang auto|zh|en`）。

[Skill 入口](SKILL.md) · [各 Agent 安装与调用](references/adapters.md) · [冲突检查](references/conflicts.md) · [离线 HTML 手册](references/usage.html) · [CLI 与版本契约](references/cli.md) · [变更记录](CHANGELOG.md)

## 作用与职责边界

- **本 Skill 负责**：生成和维护规范文档（`AGENTS.md`、`CONSTRAINTS.md` 与多宿主入口）及静态审计/冲突检查，让 Agent 明确规矩、跑对测试、不弱化既有断言；**不自动安装或修改 Git Hooks、CI 或依赖，不会在 `git commit` 时自动拦截**。
- **提交与合并**需按项目的[变更流程](references/change-management.md)核对提交范围和审批要求。发现 Hooks、CI 或 CODEOWNERS 后，还需确认检查实际运行、失败结果会阻断合并，必要路径要求所有者审批。远端设置没有证据时保留未知。

## 快速开始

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

## 操作与产物

| 操作 | 输出 |
| --- | --- |
| `scan` | 模块、9 类技术栈、构建清单、测试、CI/配置摘要、提交与安全治理资产、Agent 护栏线索，输出 JSON |
| `audit` | 输出 Markdown 或 JSON，检查指令加载顺序、行数膨胀、多入口漂移、原生规则 frontmatter、本地链接、CI/受管区漂移、过期规则和测试线索 |
| `conflicts` | 比对已有规范或候选条款，列出位置、适用范围、过期规则和处置建议 |
| `generate` | 预览或生成 AGENTS.md、CONSTRAINTS.md（支持 `--lang auto\|zh\|en`） |
| `update` | 更新已有文档的自动维护区，保留区块外的手写内容 |
| `adapt` | 为指定 Agent 复用已有入口或补齐缺失的引用文件 |
| `commits` | 按指定消息文件或本地 Git 范围检查约定式提交标题，只报告数量和违规序号 |
| `doctor` | 只读比较运行版本和指定安装目录的必需文件，识别缺件和副本差异 |

### 审查一个变更

以下示例在本仓库根运行。默认审计无需 Git。显式指定 Git 范围时使用本机 Git 和已有历史，避免在未核实基准的浅克隆中下结论。

```sh
python -X utf8 -B scripts/govern.py --version
python -X utf8 -B scripts/govern.py doctor . --check
python -X utf8 -B scripts/govern.py audit . --changed-only --json
python -X utf8 -B scripts/govern.py audit . --base origin/main --check
python -X utf8 -B scripts/govern.py commits . --base origin/main --check
```

`audit --base` 比较工作区内容，`commits --base` 查看已提交的非合并提交。提交范围为空时标题检查返回 1。使用 [CLI 说明](references/cli.md)中的 `--baseline` 对比历史报告，复核存量后可用 `--new-only --strict --check` 限制新增问题。手工确认的临时例外通过 `--exceptions` 指定负责人和到期日。

按[门禁证据等级](references/quality-gates.md)分别查看声明、配置、执行和强制。静态证据最高 L2，L3/L4 需要显式传入可信的 `--evidence`。等级和执行结果分开，外部失败记录在检查模式下阻断。脚本不会自行访问平台、启动目标项目或改写基线。自动化可按 [audit JSON Schema](references/audit.schema.json) 读取结构化结果。

## 直接使用命令行

以下命令沿用上面的安装路径，均不会写入项目文件。

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" audit . --scope . --json --check
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents --lang auto
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

### 怎样控制写入

| 想做什么 | 参数 |
| --- | --- |
| 只看计划，跳过纯手写规范 | 默认，无需额外参数 |
| 保存允许的改动，继续跳过纯手写规范 | `--write` |
| 保留手写正文，预览在文末追加自动维护区的效果 | `--adopt` |
| 保留手写正文，追加自动维护区并保存 | `--adopt --write` |

只有 `generate` 和 `update` 支持 `--adopt`。已有自动维护区时只刷新原区。文件缺失时 `generate` 可以新建，`update` 会跳过。`generate`、`update`、`adapt` 支持 `--lang auto|zh|en`。详见[维护流程](references/workflow.md)。

### 检查边界

写入前会检查已识别的规则冲突。明确冲突会阻止整批脚本写入。配合 `--check` 或 `--write` 使用 `--strict` 时，待复核差异、已过期 `pg-rule` 规则以及未匹配的候选正文行也会阻断。

自动检查只覆盖部分通用工程表达、显式 `pg-rule` 标记与静态配置元数据。复杂的跨模块条件、业务不变量、真实测试杀伤力与宿主运行时行为仍需结合原文、实现及测试判断。可进一步阅读[技术栈检查表](references/stacks.md)和[质量审计清单](references/audit.md)。

## 诊断项目指令

想知道同一仓库里两个目录的规则为什么不同，可以这样问。

```text
$project-governance 请从根目录分析我当前工作目录的规则加载顺序。
列出被同级文件遮盖的规则、超出预算或行数过长的文件、原生规则 frontmatter 异常和循环导入。
把推断和客户端已验证的结果分开，只读报告。
```

`audit . --scope src --json` 中的 `src` 应换为项目内存在的相对目录。此参数只改变 Codex 项目指令估算范围。审计仍覆盖仓库根下的全部可见模块。默认预算为 32768 字节，可用 `--budget` 指定实际配置。脚本不会读取用户级设置，也不会回显敏感配置或规则原文。

`audit --check` 在文档检查失败（含失效本地链接、循环导入、受管区或 CI 漂移、摘要异常）时返回 1，处理错误返回 2，规范阻断返回 3。严格模式还将复核项与过期规则计入检查。详见[报告字段与检查范围](references/audit.md)。

## 维护与回归测试

在此仓库根目录执行以下命令，无需联网或第三方 Python 包。增量测试在临时仓库使用 Git。CI 还单独运行固定版本的 Ruff。

```sh
python -X utf8 -B -m unittest discover -s tests -v
python -X utf8 -B tests/run_checks.py
python -X utf8 -B scripts/govern.py audit . --scope . --check
```

CI 测试入口会拒绝空测试集和跳过的用例。仓库专项测试还核对入口行数、引用、CLI 示例、版本和运行依赖。真实会话请按[设计与评估方法](references/practices.md)执行 G1–G17，再用[离线评分器](evals/README.md)评估脱敏记录。
