# 新旧规范的冲突检查

用项目自己的规则约束候选。先在仓库根目录执行，再决定是否更新。以下示例使用本机 Codex 个人安装路径，在 PowerShell 或 Bash 中运行。其他宿主替换为实际的 `scripts/govern.py` 路径。

## 只读比对

```sh
python -X utf8 -B "$HOME/.codex/skills/project-governance/scripts/govern.py" conflicts .
python -X utf8 -B "$HOME/.codex/skills/project-governance/scripts/govern.py" conflicts . --check --json
python -X utf8 -B "$HOME/.codex/skills/project-governance/scripts/govern.py" conflicts . --candidate "./draft.md" --target "src/native/AGENTS.md" --check --strict
```

第一条列出现状，第二条给 CI 输出 JSON，第三条模拟把已有的草案片段加入指定目录。草案是单独的 UTF-8 文本，建议按每行一条编写，放在临时目录，使用普通文件名。路径相对当前工作目录或使用绝对路径。不要把候选命名成会被扫描的现有规则文件。`--target` 是相对扫描根的目标规范路径，默认为 `AGENTS.md`，文件可以尚未创建。目标目录决定规则的作用范围。候选只参与比较，不会自动写入。替换旧句时会同时看到新旧两条，需说明替代原因。

## 如何判断

1. 列出原文及候选的主体、动作、限制、触发条件、对象、范围、强制性、例外、到期日、依据和验证方式。规范文档的明确要求优先于示例、推断和通用建议。用户已明确的变更按指定范围执行。代码与既有决策不一致时先报告偏差。不同宿主的实际加载顺序逐一核对。
2. 同范围禁止和强制互斥时撤回候选。若两份既有文档互相矛盾，找架构决策、测试、CI 或负责人已确认的例外，证据不足时给出待裁决的最小选项。避免用文件时间、出现次数或“更严格”直接决定优先级。
3. 父子范围先确认是否授权例外，核对条件和真实消费者。兄弟目录一般互不影响。相同目标的重复要求引用已有条款。只有验收标准和例外也一致时才合并。遇到已过期规则或未匹配项仍需逐项比较。
4. 有冲突时保留既有条款，不写有争议的候选。用户已裁决或明确要求修订过期规则时，按确认范围做精确补丁。不能用手工改写绕过门禁。复跑 `conflicts --check`，对照实际 diff 和项目检查。无需新增副本、审批文件或提交。
5. 给出可复核的结果。示例表格中的行号仅作演示。

| 原条款 | 候选或其他依据 | 判定 | 推荐处置 |
| --- | --- | --- | --- |
| AGENTS.md:8 禁止使用 npm | draft.md:1 使用 npm 管理依赖 | 同一作用域冲突 | 撤回候选，沿用根包管理器约定 |
| AGENTS.md:10 必须遵循 Conventional Commits | draft.md:2 禁止使用 Conventional Commits | 同一作用域冲突 | 核对 commitlint 与发布流水线，保留单一提交规范 |
| AGENTS.md:12 使用 pnpm | web/AGENTS.md:4 使用 npm | 复核 | 查 web 的独立构建配置与例外授权 |
| AGENTS.md:15 单文件最多 800 逻辑行 | 草案要求最多 300 行 | 复核 | 核对统计口径、基线、适用范围与门禁阶段 |
| AGENTS.md:20 测试就近放置 | 候选要求同级 `__tests__` | 可能重复 | 核实适用测试类型，优先引用原文 |

## 规则加载差异

同一目录的 `AGENTS.md` 和 `AGENTS.override.md` 对同一项取值不同，脚本会提示复核。Codex 默认优先读取非空 override，其他宿主仍可能加载基础文件。使用 `audit --scope` 核对目录链。候选计划牵涉其他文档或构建配置时，仍逐项比较，不能把 override 理解为对所有工具的全面豁免。详见[宿主说明](adapters.md)。

## 脚本覆盖与扩展

扫描目录下的 `AGENTS.md`、`AGENTS.override.md`、`CLAUDE.md`、`GEMINI.md`、`CONSTRAINTS.md`、`ARCHITECTURE.md`、`CONTRIBUTING.md`、`SECURITY.md` 和 `copilot-instructions.md`。以文件所在目录为作用域，根 `.github/copilot-instructions.md`、`.github/CONTRIBUTING.md`、`.github/SECURITY.md` 归入根 `.`。单独传子目录不会读取祖先，检查局部候选时优先从根使用 `--target`。按 `inventory.py` 的扫描范围排除依赖、嵌套仓库及部分工具目录。全局设置、其他厂商专用规则、链接文档、CI 逻辑和代码实现由 Agent 补查。

内置 12 类跨语言通用工程表达。用 `--json` 检查实际抽取结果。JS/TS 与 Python 包管理器可对照最近的 `package.json` 或唯一锁文件（锁文件仅作复核线索）。生成的质量文档（兼容中英文模板）若明确建议了与现有要求冲突的包管理器，会在写入前阻断。`CLAUDE.md` 的实际导入作为执行证据。代码围栏、引用块、普通独立 HTML 注释等会跳过。跨行条件、表格、复杂否定、词义、嵌套范围、语言版本与业务条件可能误报或漏报。

| 键 | 常用值 | 处理 |
| --- | --- | --- |
| `package-manager` | `pnpm`、`npm`、`yarn`、`bun` | 同目录单值互斥，禁止某一工具不等于要求另一工具 |
| `py-manager` | `uv`、`poetry`、`pdm`、`pipenv`、`pip` | 同目录单值互斥，并对照 `uv.lock`/`poetry.lock`/`pdm.lock` 复核 |
| `js-test-runner` | `vitest`、`jest`、`mocha` | JS/TS 测试框架单值互斥 |
| `py-test-runner` | `pytest`、`unittest` | Python 测试框架单值互斥 |
| `py-typechecker` | `mypy`、`pyright`、`basedpyright` | Python 类型检查器单值互斥 |
| `js-module` | `esm`、`cjs` | ES Modules 与 CommonJS 显式要求/禁用互斥 |
| `commit-style` | `conventional`、`!conventional` | 约定式提交（Conventional Commits）要求与禁用互斥 |
| `commit-signing` | `required`、`optional`、`forbidden` | 区分必须签名、允许自行决定、禁止签名 |
| `merge-strategy` | `squash`、`rebase`、`merge` | PR 合并策略单值互斥 |
| `test-layout` | `colocated`、`central` | 同级 `__tests__` 和集中 `tests` 的明确规定 |
| `file-lines` | `800-logical`、`300-raw` | 阈值或口径有差异时复核 |
| `claude-mode` | `import`、`copy` | 仅导入与保存完整副本互斥 |

“禁止未签名提交”和 “Require signed commits” 都要求签名。“不强制签名提交”和 “Commit signing is optional” 都允许自行决定。“禁止签名提交”则明确要求不签名。三种要求在同一范围、同一条件下取值不一致会阻断。遇到带条件的例外、复杂否定或多个对象，复核实际语义。无法用自然语言明确表达时，可用下方标记直接声明 `commit-signing = required` 等值。

项目特有的框架、架构或临时例外决策，由维护者在对应规范的手写区加入独占一行的 `pg-rule` 标记，原文照常保留。支持可选元数据 `expires=YYYY-MM-DD` 与 `owner=@team`，各至多一次，推荐用分号分隔，不允许空项。到期日按运行环境本地日期计算，当天仍有效，次日开始提示过期。下面仅为示例，不默认要求采用这些取值。

```markdown
本模块的 C 源文件使用 C17，且前端不引入 vue-router。
<!-- pg-rule: native.c-standard = c17 -->
<!-- pg-rule: build.tool != cmake -->
<!-- pg-rule: ui.router != vue-router -->
<!-- pg-rule: legacy.auth-bypass = allowed; expires=2026-06-30; owner=@security-team -->
```

同一目录中另有 `<!-- pg-rule: native.c-standard = c11 -->` 会阻断。`=` 声明唯一值，`!=` 排除一个值，两个不同排除项可共存。键以小写英文字母开头，最多 64 字符，后续允许小写字母、数字、点、下划线、连字符。值以小写字母或数字开头，最多 80 字符，可另含点、加号、斜杠、下划线和连字符。`expires` 须为合法 `YYYY-MM-DD` 日期，过期后将在 `conflicts`、`audit` 的 `expired` / `policy.expired` 中提示，并在 `--strict` 下阻断。格式错误返回 2。标记会出现在 JSON 输出中，切勿放密钥或个人信息。

## 门禁和输出

- `conflicts`、`audit` 以及普通预览默认只报告。`audit --check` 的附加规则见[审计表](audit.md)。`generate`、`update`、`adapt` 在写入前把计划结果与整个扫描范围的文档一起检查。`--only` 只缩小写入范围。已有冲突也会阻断。如果受管区摘要异常等预检先失败，单独执行 `conflicts` 查看规则。
- `conflicts --check` 及三个可写命令的 `--check` 或 `--write` 遇明确冲突返回 3，检查发生在首个文件写入之前。加 `--strict` 还拦截复核差异、已过期 `pg-rule` 规则和候选中整行未识别的正文。重复条款仅提示，不自动删除。`--strict` 无法证明每句话都匹配，也不检查所有既有文本是否被解析。
- 退出码 0 表示所选命令正常完成，1 表示 `--check` 发现待写入差异，2 表示用法、文件或处理错误，3 表示规范阻断（优先于 1）。直接编辑器修改不受脚本拦截。
- JSON 包含 `documents`、`rules`、`counts`、`findings`、`expired`、`unmatched_candidate_lines` 和 `notes`。`findings` 下的 `left`、`right` 提供 `source`、`line`、`scope`、`key`、`value`、`weak`、`draft`、`evidence`、`expires` 和 `owner`。候选行号计自草案首行，`line` 为 0 表示清单或锁文件级证据。自动化读取退出码、`counts` 和 `expired`，结合 `notes` 评估盲区。

## 句子与重复规则

中文句号、分号和常见英文句末分隔符划分独立要求，后一句建议不降低前一句强制要求的优先级。逗号连接的条件与后果仍需一起判断。相同文件内同作用域、同取值、同负责人和到期日的强规则只展示一组重复提示，`rules` 保留所有原始位置。比较范围只包含当前作用域和祖先，互不相交的目录不占用同一组比较预算。
