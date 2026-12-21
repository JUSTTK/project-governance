# project-governance

让编码 Agent 在动手前读懂项目已有的约定。这个 Skill 会扫描仓库、整理开发规范、审计质量检查、增量更新文档，并为多个 Agent 复用同一套规则。**默认只读**，可以先查看计划和冲突，再决定哪些内容写入项目。

支持 Vue、React、Go、Java、C、C++、Python 及混合仓库。随附的命令行工具只需要 Python 3.10 或更高版本，使用标准库，扫描时不会执行项目脚本。

[Skill 入口](SKILL.md) · [各 Agent 安装与调用](references/adapters.md) · [冲突检查](references/conflicts.md) · [离线 HTML 手册](references/usage.html)

## 快速开始

以 Codex 项目级安装为例，在**要治理的项目根目录**执行以下命令。若已安装同名 Skill，先核对已有版本，避免重复安装。

```sh
git clone https://github.com/JUSTTK/project-governance.git .agents/skills/project-governance
```

也可以下载仓库 ZIP，解压后将目录命名为 `project-governance`，确保 `SKILL.md` 直接位于该目录下。打开本地 `references/usage.html` 即可使用交互手册。Claude Code、Gemini CLI、GitHub Copilot、Cursor、Windsurf 和 OpenCode 的安装位置及示例见[适配说明](references/adapters.md)。

在目标项目中打开新会话，尝试下面的只读任务。

```text
$project-governance 扫描当前项目，检查规范、测试和质量门禁。
列出冲突、重复、缺失项及证据路径，预览需要补充的规范。
只在对话里展示，不修改文件。
```

## 操作与产物

| 操作 | 输出 |
| --- | --- |
| `scan` | 模块、技术栈、构建清单、测试与 CI 线索，输出 JSON |
| `audit` | 静态初筛报告，由 Agent 结合实际代码和测试复核 |
| `conflicts` | 比对已有规范或候选条款，列出位置、适用范围和处置建议 |
| `generate` | 预览或生成 AGENTS.md、CONSTRAINTS.md |
| `update` | 更新已有文档的自动维护区，保留区块外的手写内容 |
| `adapt` | 为指定 Agent 复用已有入口或补齐缺失的引用文件 |

## 直接使用命令行

以下命令沿用上面的安装路径，均不会写入项目文件。

```sh
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" scan .
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" conflicts . --check --json
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" generate . --only agents
python -X utf8 -B ".agents/skills/project-governance/scripts/govern.py" update . --only agents --adopt
```

### 怎样控制写入

| 想做什么 | 参数 |
| --- | --- |
| 只看计划，跳过纯手写规范 | 默认，无需额外参数 |
| 保存允许的改动，继续跳过纯手写规范 | `--write` |
| 保留手写正文，预览在文末追加自动维护区的效果 | `--adopt` |
| 保留手写正文，追加自动维护区并保存 | `--adopt --write` |

只有 `generate` 和 `update` 支持 `--adopt`。已有自动维护区时只刷新原区。文件缺失时 `generate` 可以新建，`update` 会跳过。详见[维护流程](references/workflow.md)。

### 检查边界

写入前会检查已识别的规则冲突。明确冲突会阻止整批脚本写入。配合 `--check` 或 `--write` 使用 `--strict` 时，待复核的差异也会阻断。候选比对还会检查未匹配的候选正文行。

自动检查只覆盖部分自然语言表达和显式标记。复杂的跨模块条件、例外和业务约束仍需结合原文、实现及测试判断。可进一步阅读[技术栈检查表](references/stacks.md)和[质量审计清单](references/audit.md)。
