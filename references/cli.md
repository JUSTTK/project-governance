# CLI 和兼容性约定

以当前 Skill 的 `scripts/govern.py` 为入口。命令中的 `<skill>` 换成可信安装目录。Python 3.10+ 即可运行常规检查。只有显式使用 Git 比较和历史提交检查时才需要本机 Git。任何命令都不会安装依赖、发起提交或自行保存报告。

## 版本与安装包

```sh
python -X utf8 -B "<skill>/scripts/govern.py" --version
python -X utf8 -B "<skill>/scripts/govern.py" doctor "<skill>" --check --json
python -X utf8 -B "<skill>/scripts/govern.py" doctor "<另一安装目录>" --check --json
```

由当前版本比较指定副本的入口、脚本、参考文档和 Agent 元数据，不导入副本。报告区分同目录、缺失和内容不一致，忽略 UTF-8 BOM 和 CRLF 差异。版本空值表示无法判定。检查范围为 [发布清单](../scripts/release.py) 中的必需文件。它能发现缺件和副本漂移，不能验证上游身份或发现所有额外文件。只比较显式路径，不遍历个人设置。安装前在可信源码目录运行自检，然后对目标再运行一次。保留用户自定义文件和原版本，以便回退。

## 提交标题

```sh
python -X utf8 -B "<skill>/scripts/govern.py" commits . --base origin/main --check --json
python -X utf8 -B "<skill>/scripts/govern.py" commits . --message-file "<消息文件>" --check
```

仅在项目采用约定式提交时使用。两种来源互斥。前者检查本地基准之后 HEAD 可达的非合并提交，从最新开始按 1 编号。后者检查消息首行，适合 commit-msg 或准备好的 squash 消息。只检查 `type(scope)!: description` 的标题骨架，scope 和 ! 可省略。默认允许自定义类型。可传入 `--types feat,fix,docs` 限制可用类型。历史与消息文件都使用第一物理行，`breaking_positions` 仅列出标题带 `!` 的有效提交序号。正文、破坏性变更说明、签名、平台规则由 [变更审查](change-management.md) 单独核对。输出数量、破坏性变更标记序号和违规序号，不回显标题。空范围和违规遇到 --check 都退出 1。

## 工作区比较

```sh
python -X utf8 -B "<skill>/scripts/govern.py" audit . --base origin/main --changed-only --json
python -X utf8 -B "<skill>/scripts/govern.py" audit . --changed-only --strict --check
```

- `--base` 使用本地 Git 分支、标签、提交或祖先引用，对照该提交与当前工作区的最终内容，包含暂存、未暂存和未忽略的新增文件。同一路径只报告最终结果。未指定基准的 `--changed-only` 使用 HEAD。先确保基准已在本地且正确，工具不 fetch、不 checkout、不调用目标脚本或自定义差异过滤器。
- 只在完整检出的仓库根使用。路径沿用扫描器排除项，另外排除环境文件和护栏配置。比较普通文件内容，忽略常见换行转换，不解析重命名、权限变化或 LFS。超过单文件 8 MB 或总读取预算 256 MB 的内容可标为 unverified。风险提示仅比较 1 MB 内文本，未完整检查会提示 change.incomplete。
- `changes.files` 记录路径及变化类型。对测试跳过、断言标记减少、静态检查豁免、六类 CI 吞错与多技术栈依赖清单变化（`package.json`、`pyproject.toml`、`requirements*.txt`、`go.mod`、`Cargo.toml`、`pom.xml`、`build.gradle*`、`libs.versions.toml`）提供启发式复核。重构、移动和注释可能触发提示，条件分支和间接命令也可能漏检。需核实真实变更和执行结果。
- `--changed-only` 聚焦变化路径、直接归属模块和全局问题，仍保留全部阻断项、策略与门禁。它不改变退出码。全库的 `--scope` 仅用于 Codex 指令链估算。

## 对照报告和例外

```sh
python -X utf8 -B "<skill>/scripts/govern.py" audit . --baseline-json
python -X utf8 -B "<skill>/scripts/govern.py" audit . --baseline prior.json --json
python -X utf8 -B "<skill>/scripts/govern.py" audit . --baseline prior.json --new-only --strict --check
python -X utf8 -B "<skill>/scripts/govern.py" audit . --exceptions exceptions.json --strict --check
python -X utf8 -B "<skill>/scripts/govern.py" audit . --lang en --check
```

先在可信版本上检查完整 `audit --json`，审阅每项发现。可保留该报告，也可在相同代码、`--scope` 和 `--budget` 下运行 `audit --baseline-json`，由调用方把输出存为受保护的 UTF-8 文件。该命令仅输出精简基线（`kind=project-governance.baseline`、版本、比较参数、问题与循环边指纹），不保存文件。它不与 `--json`、Git 对照、外部门禁、例外或已有基线混用。精简输出仍超过 1 MB 时，按模块重新采集并单独使用各模块的基线。

`--baseline` 同时接受这两种格式。拒绝已过滤、未完整采集、范围或预算不同、策略或指纹版本不匹配的基线。`baseline_contract` 记录这些参数，`tool_version` 供追溯。1.x 生成的完整 v2 报告在范围和预算一致、无扫描缺口且不含旧环路时可继续使用。v1 报告或缺少循环边的旧报告需要在**原基准提交**用新工具重建并复核，避免直接把当前变更纳入基线。

普通指纹使用 `id`、`source`、`level` 和稳定语义键，忽略行号和展示语言。`arch.cycle` 按[全部环内依赖边](architecture.md)比较。`comparison.absent` 按旧问题指纹统计，删边导致的分量变化也可能令旧指纹消失。政策冲突与门禁等级另外查看 `policy` 和 `gates`。

默认对照只标 new 和 existing。只有显式 `--new-only --strict --check` 才允许已有普通复核提示通过。可放行类别限定为 context.bloat、context.multi_entry、context.budget、guardrail.review、native.frontmatter、test.unknown、ci.unknown、ref.unverified 和 arch.cycle。审批基线时核对实际配置，指纹不含原文，不能证明原配置未变。硬错误、规则复核或冲突、到期项、扫描不完整、新增风险和外部失败均不可借此放行。

例外文件使用如下格式（`schema_version: 2`）。将占位指纹换成审计中具体问题的 64 位 fingerprint。每个指纹仅出现一次，仅限以上普通复核类别。到期当天仍有效，次日按本地日期提示过期。未匹配项只计数，理由不写入报告。不要在清单中放入日志或密钥。

```json
{"schema_version":2,"exceptions":[{"fingerprint":"<fingerprint>","owner":"@team","expires":"2030-01-31","reason":"迁移跟踪单 GOV-42"}]}
```

基线、例外和[外部门禁证据](quality-gates.md)需为 UTF-8 JSON 对象，最大 1 MB，拒绝重复键。应从受保护版本或可信流水线取得，避免直接采纳同一 PR 提供的放行决定。

## 输出与升级

- 版本 2 的 [audit JSON Schema](audit.schema.json) 保留全部 v1 字段并允许新增字段，同时将 `issues[].fingerprint` 升级为不受行号与报告语言影响的稳定指纹。消费端按 schema_version 选择解析器，忽略未知字段，避免解析展示文案。`audit` 与 `conflicts` 支持 `--lang auto|zh|en` 切换报告语言（默认 `zh`）。tool_version 表示运行工具版本。旧版 v1 基线与例外清单需在当前版本重新生成。
- 调用本地 Git 时隔离全局配置（`GIT_CONFIG_GLOBAL`），若在容器或跨用户环境中触发目录属主校验（`safe.directory`），CLI 会给出明确诊断而不回显原始错误流。
- 退出码 0 表示命令正常完成，默认报告模式仍可能含风险。检查模式下 1 表示存在差异或检查失败，2 表示输入、读取或处理错误，3 表示规则阻断并优先于 1。处理错误写到标准错误流，不保证提供 JSON。
- 升级后先预览 update。单来源摘要算法保持兼容，混合配置、测试扩展名、排除测试辅助脚本和目录索引可能导致预期漂移。按目录核对后再授权写入，回退时一并恢复对应版本的受管文档，避免手工改摘要。

## 文件更新与恢复

受管文档写入前按 UTF-8 编码后的最终大小检查，含 BOM 和原换行，单文件最多 1,000,000 字节。整批检查通过后先在目标目录暂存并同步全部内容，发布前再次检查并发修改。已有文件用原子替换，新文件使用不可覆盖的硬链接创建，Windows 还支持不可覆盖的重命名。无法安全创建时返回 2。

每个文件独立发布。发布中途失败时，按已写入的路径和工作区差异检查进度，保留他人并发修改，重新预览剩余文件后按授权继续。不要把多文件更新当成单个事务。
