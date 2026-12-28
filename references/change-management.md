# 提交、评审与合并

先从目标分支的贡献指南、项目配置和发布流程核对实际策略。仓库扫描只提供静态线索。平台设置未知时单列未验证项。审计时不更改分支保护、安装钩子、提交代码或发布新版本。

## 确认检查对象

| 场景 | 最少核实的证据 |
| --- | --- |
| Squash | PR 标题、平台如何生成默认消息、合并者能否修改、最终进入主分支的消息 |
| Rebase | 进入主分支的各条提交，重写历史对签名验证的影响 |
| Merge commit | 普通提交与平台生成的合并提交分别适用的规则 |
| Release | 版本变化、兼容性、发布说明与实际制品能否追溯到同一提交 |
| Revert | 原提交和回退理由，是否需要恢复数据或保留向后兼容逻辑 |

项目采用 [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) 时，确认类型、可选范围、简短行为描述和破坏性变更标识。检查发布工具是否读取最终消息或单独的变更记录。示例 `fix(scan): 识别模块内的 MTS 测试`。签名要求和消息格式分别核验。

`commits --message-file` 和 `commits --base` 都检查消息原始首行。首行只有类型和冒号时，下一行的描述不能补足标题。使用压缩合并的项目还需核对合并时最终采用的消息。

## 核对变更风险

1. **局部且可逆**。文档纠错、无行为变化的局部整理。提供范围、针对性验证和可回退性。
2. **行为变化**。说明可观察的旧行为、新行为、影响模块和失败路径。缺陷修复尽量给出修复前失败、修复后通过的证据。
3. **跨边界或难以恢复**。公开接口、数据迁移、权限、CI、Agent 规则和发布流程变更，核对依赖方、授权审核人、灰度观测、停止条件及回退方案。

鼓励一次变更只解决一个可独立验证的问题。重构和行为变化尽量分离。关联的分步变更写明依赖顺序，确保中间版本可运行或明确如何隔离。

增量审计会检查 TOML 多行依赖列表，包括包含 extras 或 URL 片段的值。Python 测试检查识别条件跳过标记，忽略注释中的跳过和断言示例，同时继续检查真实豁免注释。拆分测试文件时，仅当移走的用例在变更内有一一对应的相同语法树、原文件保留用例及辅助代码的断言数量未下降时，才消除相应的文件级断言减少提示。夹具、导入、测试发现和运行环境仍需通过实际回归验证。

## 审批与门禁复核

- 在目标分支检查所有者文件实际匹配的路径和审核资格，特别是工作流、所有者文件本身、规范、脚本、部署和权限配置。不能用文件存在推断已经强制审批。
- 查平台规则是否要求对应检查成功、所有者审批、新提交后复审。核对可绕过主体、授权原因、期限和审计记录。
- 检查分支、路径和事件过滤器能否覆盖实际合并流程。使用合并队列时核对队列生成的候选提交。记录关键检查是否跳过、失败是否允许继续。
- 用已有的正常通过、违规阻断、工具异常案例复核门禁。需要新建实验时，在有实施授权的隔离项目进行。外部证据传递见[质量门禁](quality-gates.md)。

GitHub 项目可核对[合并消息设置](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/configuring-commit-squashing-for-pull-requests)、[所有者审批](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)和[受保护分支](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches)。

## 按风险裁剪的 PR 模板

```markdown
## 目的与可观察的变化

## 影响范围与设计取舍

## 验证证据
- 局部与回归结果
- 失败路径及未覆盖范围

## 兼容性与数据迁移

## 观测信号、停止条件与回滚

## 关联问题、审批与到期例外
```
