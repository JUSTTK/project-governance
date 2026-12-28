# 质量门禁的证据等级

读 `audit --json` 的 `gates` 时，先看证据来自哪个目录和哪次运行，再判断目标变更受哪些门禁保护。七项静态结果按全仓汇总。一个包有配置，其他包的覆盖情况仍待验证。对 `evidence_scope` 非空的结果，外部执行证据仅适用于该目录。

| level | 可确认的事实 | 仍需核实 |
| --- | --- | --- |
| 0 | 未识别相关声明或配置 | 外部平台、私有工具和未覆盖的语法 |
| 1 | 存在可定位的明确规则 | 实施工具和作用范围 |
| 2 | 找到配置文件、工具节、候选脚本或 CI 调用线索 | 配置有效性、触发条件、实际执行和失败处理 |
| 3 | 调用者提供执行结果 | 是否强制。查看 `enforced` 区分否与未知 |
| 4 | 调用者同时报告已执行和强制阻断 | 复核平台设置、例外和证据时效 |

等级表示证据来自哪个阶段。一次被强制拦截的失败检查可以同时有 `level=4` 和 `result=failed`。本地静态分析最多给出 2 级。外部记录可独立提供，脚本不向平台取证。

`confidence` 区分判断依据。未识别线索为 `none`，明确声明为 `declaration`，检测到配置为 `configured`，静态识别直接 CI 调用为 `direct`。调用方提供的执行记录分为未绑定的 `reported` 和已匹配提交、目录及时间窗口的 `bound`。它们都不证明来源真实或检查成功。

## 如何复核

| id | 典型静态线索 | 要求的补充证据 |
| --- | --- | --- |
| tests | 测试框架、测试配置或任务 | 实际执行范围、用例数、跳过项、故障能否触发失败 |
| lint | Ruff、ESLint 等配置 | 规则、忽略范围、增量检查结果 |
| types | 类型检查工具或 tsconfig | 源文件是否纳入、类型错误是否导致非零退出 |
| architecture | import-linter、dependency-cruiser | [模块边界和反例](architecture.md) |
| security | 密钥检查、依赖更新或扫描配置 | 风险类型和实际覆盖面。依赖更新配置不能证明已扫描密钥 |
| commit | 提交规则、commitlint、commit-msg 钩子 | [合并策略与最终消息](change-management.md) |
| ownership | OWNERS 或 GitHub 常见位置的 CODEOWNERS | 关键路径实际匹配、有效审核人、平台必需审批 |

`sources` 是本地相对路径并集。`declarations` 来自已识别的明确规则，排除候选、弱推断和已过期条款。可以用独占一行的 `<!-- pg-rule: gate.architecture = required -->` 显式声明，其他类别替换最后一段 id。声明不能证明该工具有效。已有争议仍看 `policy`。

`configs` 包括文件名、工具节、候选脚本所在清单。仅存在测试样例、发布配置或安全联系方式不足以证明配置了对应检查。没有配置线索时仍要看 `modules`、`governance` 和 `issues`。

`ci_sources` 静态识别六类常见流水线中的直接命令调用：GitHub Actions（`.github/workflows/*.yml|yaml` 的 `run`）、GitLab CI（`.gitlab-ci.yml` 的 `script`/`before_script`/`after_script`）、CircleCI（`.circleci/config.yml` 的 `run`/`command`）、Azure Pipelines（`azure-pipelines.yml` 的 `script`/`bash`/`pwsh`/`powershell`）、Bitbucket Pipelines（`bitbucket-pipelines.yml` 的 `script`）及 `Jenkinsfile`（`sh`/`bat` 单行与三引号块）。同时检查 GitHub `continue-on-error: true`、GitLab `allow_failure: true` 与 Azure `continueOnError: true`。脚本不解析完整 YAML/Groovy、表达式、锚点别名、包装脚本或远端工作流。其他平台、带空格的工作流文件名及复杂命令请人工确认。CI 的触发分支、执行条件、命令退出码和合并阻断都要另行复核。

YAML 的 `|` 保留换行，`>` 将普通同级相邻文本折叠为空格。空行和额外缩进仍会影响命令边界。脚本支持常见的标量、命令列表以及列表项内的块，并忽略引号外由空白引出的行尾注释。GitHub 触发事件支持单值、行内列表及常见分行写法。复杂的插值、命令续行和嵌套配置仍需核实。

`security.ci_review`（即 id 为 security 的结果中的数组）提供复核提示。每个文件每类最多列第一处的 `source` 和 `line`，不回显原文。这些提示自身不改变退出码。

| id | 复核动作 |
| --- | --- |
| ci.action_tag | 核实远程 Action 的来源，优先固定完整提交 SHA |
| ci.write_all | 按作业缩减权限 |
| ci.pull_request_target | 检查受信任上下文有无执行未审核的 PR 内容 |
| ci.failure_ignored | 检查失败吞没、允许空测试和显式非阻断步骤的原因 |
| ci.unreadable | 无法安全读取，核对文件类型、编码、大小和路径 |
| ci.unverified | 检查未能解释的别名、表达式、行内命令列表或其他超出支持范围的语法 |

## 导入脱敏证据

只有手头已有可信执行记录时才传 `--evidence`。先核对项目、提交、目标分支、运行范围和有效期，在原平台保留审计依据。避免采用待审变更自行提交的证明。文件只传递摘要，不包含日志、命令、用户标识和访问令牌。

```json
{
  "schema_version": 1,
  "gates": {
    "tests": {"result": "passed", "enforced": true},
    "lint": {"result": "failed"},
    "commit": {"result": "passed", "enforced": false}
  }
}
```

```sh
python -X utf8 -B "<skill>/scripts/govern.py" audit . --json --check --evidence "<evidence.json>"
```

只接受上表中的 id，至少提供一项。每项必填 `result`，值为 `passed` 或 `failed`，可选 `enforced` 为布尔值。未提供的结果或强制状态输出 `null`。格式错误返回 2。示例中的 lint 失败会使 `audit --check` 失败，规则冲突阻断仍优先。外部通过记录不会抵消本地发现。

`external=true` 表明调用者提供了这项记录。v1 不绑定提交、范围或时间，禁止与绑定参数混用。只有确认必需检查或所有者审批覆盖对应目标，且存在违规确实被阻断的证据时，才填写 `enforced=true`。不能确认时省略。

## 将证据绑定到提交和目录

v2 的每个文件对应一次运行，所有记录共享提交、范围和有效期。下面的值只展示格式，请用可信平台的实际记录替换。

```json
{
  "schema_version": 2,
  "commit_sha": "1234567890abcdef1234567890abcdef12345678",
  "scope": "apps/web",
  "provider": "github-actions",
  "run_id": "1147",
  "collected_at": "2026-12-20T12:15:00Z",
  "expires_at": "2026-12-21T12:15:00Z",
  "gates": {
    "tests": {"result": "passed", "enforced": true}
  }
}
```

```sh
python -X utf8 -B "<skill>/scripts/govern.py" audit . --check --json --evidence "<evidence.json>" --evidence-commit "<expected-sha>" --evidence-scope apps/web
```

- 从可信的检出或流水线上下文独立取得 `--evidence-commit`。要求 40 或 64 位十六进制完整提交号，脚本不调用 Git 获取它。需要强制使用 v2 时，检查方必须固定传递此参数，防止误用旧记录。
- `--evidence-scope` 默认是仓库根 `.`，也可以指定仓库内存在且未经过链接的目录。证据中的 `scope` 须与之准确匹配。使用 `/` 分隔目录，不带首尾斜线。这与上下文估算参数 `--scope` 相互独立，不会过滤静态审计结果。
- 时间使用 UTC，精确至秒，可带三位或六位小数，以 `Z` 或 `+00:00` 结尾。当前时间须处于 `collected_at` 至 `expires_at` 之间，含起点、不含终点。
- `provider` 和 `run_id` 为 1 至 128 个字符的字符串，首字符为 ASCII 字母或数字，其余也可用点号、下划线与短横线。命令只检查格式，平台身份、运行真实性、分支保护和工作树状态仍需独立复核。
- 缺字段、附加原文、提交不符、目录不符或过期时返回 2。报告只列匹配的证据范围和结论，不输出平台运行元数据。
