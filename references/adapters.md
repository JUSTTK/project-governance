# 多 Agent 适配

分别验证“发现 Skill”与“读取项目规范”。本目录遵循 [Agent Skills](https://agentskills.io/home) 格式。其他支持者可把整个 `project-governance` 目录放入其已配置的技能目录，保留脚本相对路径。对于只接受项目指令的工具，直接使用生成的 Markdown；无需安装本 Skill 才能阅读规范。

## 最小入口

| `--targets` 名称 | 预期行为及限制 |
| --- | --- |
| `codex` | 复用 [AGENTS.md](https://developers.openai.com/codex/guides/agents-md/)。检查工作目录、祖先层级、`AGENTS.override.md` 和上下文截断。不要生成 `CODEX.md` 充当默认入口。 |
| `claude` | 缺失时新建 `CLAUDE.md`，仅含 `@AGENTS.md`。[Claude Code](https://code.claude.com/docs/en/memory) 的原生发现与导入受版本影响，检查是否重复加载。确定性门禁（hooks/permissions）另核对 `.claude/settings.json`。 |
| `gemini` | 缺失时新建 `GEMINI.md`，使用 `@./AGENTS.md`。若 [Gemini CLI](https://geminicli.com/docs/cli/gemini-md/) 已通过 `context.fileName` 读取 `AGENTS.md`，跳过此目标。 |
| `copilot` | 缺失时新建 `.github/copilot-instructions.md`（按 `--lang` 选用中/英文引导句），以相对链接提示读取根规范。链接仅作导航，按[不同宿主的支持矩阵](https://docs.github.com/en/copilot/reference/custom-instructions-support)校验。无法跟随链接时将必要规则压缩进原生文件，并维护来源。 |
| `cursor` | 复用 `AGENTS.md`。仅在所用客户端确需路径匹配时，按其当前规则格式添加 `.cursor/rules/*.mdc` 并确认 frontmatter（`description`/`globs`/`alwaysApply`）有效。 |
| `opencode` | 复用 [AGENTS.md](https://opencode.ai/docs/instructions/)，核实工作区和发现时机。 |
| `windsurf` | 使用支持 `AGENTS.md` 的版本。其他版本按其规则配置单独核实和映射。 |

此表描述生成策略。不能由文件存在断言客户端已经加载。未列出的工具先确认其有效规则文件、配置方式和目录作用域，按目标宿主提供最薄入口，不生成未经证实的文件名。需要同步一套既有规则系统时，沿用项目现有的生成源，避免再引入一套同步器。

## 七个宿主的通用调用示例

以下示例都是同一个只读任务。不同宿主仅调用方式不同。技能路径相对于仓库根目录。复制完整的 `project-governance` 文件夹，确保其下直接是 `SKILL.md`。适配项目入口不会安装 Skill。

### [Codex](https://developers.openai.com/codex/skills/)

项目路径 `.agents/skills/project-governance/SKILL.md`。输入 `$` 后选择 `project-governance`。如果个人目录已安装此技能，通常无需再放置项目级副本。

```text
$project-governance 扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [Claude Code](https://code.claude.com/docs/en/skills)

项目路径 `.claude/skills/project-governance/SKILL.md`。在项目会话中使用斜杠命令，若未出现，先检查目录与技能开关。

```text
/project-governance 扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [Gemini CLI](https://geminicli.com/docs/cli/skills/)

项目路径 `.gemini/skills/project-governance/SKILL.md`。用 `/skills` 核对发现状态，再通过自然语言点名。按当前客户端提示激活。

```text
请使用 project-governance。扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [GitHub Copilot](https://docs.github.com/en/copilot/concepts/agents/about-agent-skills)

项目路径 `.github/skills/project-governance/SKILL.md`。选择支持 Agent Skills 且能读取仓库的 Copilot 环境，在任务描述中点名。

```text
请使用 project-governance。扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [Cursor](https://cursor.com/docs/context/skills)

项目路径 `.cursor/skills/project-governance/SKILL.md`。在 Agent 聊天中输入 `/` 并选择技能。若当前界面无该选择器，直接点名并附上 `SKILL.md`。

```text
/project-governance 扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [Windsurf](https://docs.windsurf.com/windsurf/cascade/skills)

项目路径 `.windsurf/skills/project-governance/SKILL.md`。在支持技能的会话中按名称请求。当前文档亦列出 `.agents/skills/` 共享目录，按客户端选择一处即可。

```text
请使用 project-governance。扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

### [OpenCode](https://opencode.ai/docs/skills/)

项目路径 `.opencode/skills/project-governance/SKILL.md`。在会话中明确要求加载技能，核对项目权限允许使用该技能。

```text
请加载 project-governance。扫描当前项目，找出已有规范、提交与安全供应链检查和质量门禁，列出冲突、重复、过期例外与缺失项。给出项目规范的修改建议和依据，只在对话里展示，不创建或修改任何文件。
```

## 切换任务

保留上面对应客户端的调用方式，把任务正文替换为下面任意一条。默认只预览，不追加、不保存。写入前先检查冲突。命令片段放在 `govern.py` 之后。

### 生成规范 · 只看草案

```text
请预览根目录 AGENTS.md 的生成结果。保留手写正文，不追加自动维护区，不写文件。
```

对应 `generate . --only agents`。缺少文件时展示草案（按 `--lang auto|zh|en` 选择模板语言）。纯手写文件保持原样。已有自动维护区时预览该区的变化。

### 生成规范 · 创建或刷新并保存

```text
请把项目规范写入根目录 AGENTS.md。文件不存在就创建，已有自动维护区就只刷新该区。如果是纯手写文件，保持原样。不要修改其他文件。
```

对应 `generate . --only agents --write`。检查通过后，创建缺失的文件或保存自动维护区的变化。纯手写文件会跳过。

### 手写规范 · 只预览追加效果

```text
请保留现有 AGENTS.md 的全部手写内容，展示在文末追加一段由 Skill 自动维护的内容会是什么样。只预览，不保存。
```

对应 `update . --only agents --adopt`。纯手写文件只展示要追加的部分。文件不存在则跳过，已有自动维护区则预览刷新结果。

### 手写规范 · 追加并保存

```text
请保留现有 AGENTS.md 的全部手写内容，在文末追加一段由 Skill 自动维护的内容并保存。如果已有自动维护区，就只刷新该区。文件不存在时跳过。
```

对应 `update . --only agents --adopt --write`。检查通过后，首次在文末追加一个自动维护区。以后只刷新原区，不会重复追加。

### 日常更新 · 只刷新已有自动区

```text
请只更新并保存根目录 AGENTS.md 中已有的自动维护区，保留区块外的文字。文件或自动维护区不存在时跳过，不新建、不追加。
```

对应 `update . --only agents --write`。已有自动维护区且内容有变化时才写入。无需再次要求追加。

### 多 Agent 适配 · 预览规则入口

```text
请检查当前仓库已有的 Agent 规则入口，预览如何让支持的 Agent 复用同一份根规范。列出可复用、待补充和需要复核的文件，不写入。
```

对应 `adapt . --targets codex,claude,gemini,copilot,cursor,windsurf,opencode`。列出入口复用与补缺计划。缺少非空的根 `AGENTS.md` 时，先说明需要准备的规范。

参见[自然语言与参数对照](workflow.md)和[冲突检查](conflicts.md)。专用规则目录和宿主全局指令需按实际客户端额外检查。

## 诊断加载范围与确定性护栏

从项目根目录运行 `audit . --scope <相对工作目录> --json`。区分“文件存在”“按默认规则可能加载”“当前宿主已确认加载”。只有最后一项能说明真实会话的行为。

- **Codex 目录链与预算**：逐级检查默认文件名，每层优先非空 `AGENTS.override.md`。查看 `context.selected`、`shadowed`、`bytes` 和 `budget`。同时检查根指令非空行数是否超过建议上限（250 行，`context.bloat`）以避免注意力稀释。
- **导入与本地链接**：从 `CLAUDE.md`、`GEMINI.md` 出发跟踪独占一行的本地 `@路径.md`（最多深入 16 层、额外读取 200 份文件），跳过代码围栏、行内代码和注释。普通 Markdown 互链不算循环导入；非 Markdown 本地路径链接也会验活。新建适配入口若引入可检测的循环，整批写入前阻断，包括让已有文档间的环路首次可达。规则头的空字符串、空列表和单独注释不能作为有效元数据，Cursor 的 `alwaysApply: false` 是有效的布尔声明。
- **多入口漂移检测**：若存在根 `AGENTS.md`，而 `CLAUDE.md`、`GEMINI.md` 或 `.github/copilot-instructions.md` 维护较长独立正文且未引用 `AGENTS.md`，`audit` 会触发 `context.multi_entry` 复核提示。
- **原生规则与 frontmatter 校验**：`native_rules` 单独列出根 `.claude/CLAUDE.md`、`.claude/rules/**/*.md`、`.github/instructions/**/*.instructions.md`、`.cursor/rules/**/*.mdc` 和 `.windsurf/rules/**/*.md`。脚本在不输出正文的前提下校验 `.mdc`（`description`/`globs`/`alwaysApply`）、`.instructions.md`（`applyTo`）和 `.claude/rules/*.md`（frontmatter 闭合与 `paths`），避免路径规则静默失效。
- **项目级 Agent 确定性护栏与 MCP**：`governance.agent_guardrails` 仅索引项目根 `.claude/settings.json`、`.cursor/hooks.json`、`.mcp.json`、`.vscode/mcp.json`、`.codex/config.toml`、`.gemini/settings.json` 的存在性并触发 `guardrail.review`（绝不输出内容或凭据）。由 Agent 在人工审计时核对：是否通过 `PreToolUse`/`PostToolUse`/`Stop` 等钩子强制执行格式、测试或危险命令拦截，是否存在过宽权限放通或未经评审的外部 MCP 工具。不要把个人设置上传到报告中。

## 核验

1. 保留现有原生规则与嵌套目录约定。没有根规范时先按用户范围生成或指定已有规范，避免创建空指针。脚本不覆写已有入口。若入口已存在但指向错误，按用户要求手动修复，检查反向引用和循环导入。
2. 用仓库根目录和实际工作子目录各做一次只读探测。让宿主说出当前任务适用的命令、规则路径及一条真实例外，和源文件比对。仅有静态检查时报告“已生成，未实机验证”。
3. 若子目录未自动加载，在根规则加明确的路径与前置阅读说明；确需宿主专用内容时只补差异。不要复制所有业务规范到每个工具，也不要更改个人全局权限或 MCP 设置。
