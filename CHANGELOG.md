# 变更记录

## 2.0.0（工作区版本）

- 架构检查按文件和模块的完整环内边比较，采集不完整时阻断严格检查。含旧环路的基线须在原基准提交上重建，按新指纹重新审核例外。审计输出仍为 Schema v2。
- 新增精简基线、范围与预算校验、v2 门禁证据绑定、可配置提交类型和首行一致性检查。修复句子强度、重复规则、YAML 证据、跨文件测试迁移与依赖变更识别。
- 文档先整批预检和暂存，再逐文件原子发布。无法安全创建时停止。修复适配入口新增可达环路和超限输出。
- 增加安装包独立验收、发布校验摘要、总体与变更行覆盖率门禁，行为评估扩展至 G29。详见[升级与恢复](references/cli.md)。

## 1.0.0（历史工作区版本）

本次合并原计划中的多个阶段，未分别发布中间版本。

- 修正候选作用域指引、签名与双重否定、JS/TS 测试扩展名、混合配置摘要、子目录受管区漂移、新建文件 umask 权限（避免 POSIX 下落为 `0600`）及中文比例语言检测。签名字段新增 `forbidden`，明确区分禁止和可选。到期日当天仍有效。
- 升级审计 JSON Schema 至 v2（保留全部 v1 字段），将问题指纹改为基于稳定标识与语义键，不受行号偏移或 `--lang` 语言切换影响；同时为 `audit` 与 `conflicts` 增加 `--lang auto|zh|en` 双语报告支持。
- 扩展门禁静态分析至 GitHub Actions、GitLab CI、CircleCI、Azure Pipelines、Bitbucket Pipelines 与 `Jenkinsfile`；排除测试目录下的运行器、夹具与辅助脚本；优化扫描与文档缓存以减少重复目录遍历；在 Python 3.11+ 使用 `tomllib` 校准 `pyproject.toml` 解析同时保持与 Python 3.10 摘要一致；细化本地 Git 失败诊断（如容器 `safe.directory` 属主冲突）且不回显原始错误流。
- 重构 CLI 为 `argparse` 子命令并抽离共享双语文案模块 `scripts/messages.py`，为全部脚本补充类型注解。新增 `LICENSE`（MIT）、`SECURITY.md` 与 `.github/dependabot.yml`，CI 接入哈希锁定的 `ruff`、`mypy` 与非阻断覆盖率报告。
- 新增只读静态架构分析模块 `scripts/architecture.py`（零第三方依赖、不回显源码）：采集契约、迁移、工作区与封装边界线索，为 Python/JS-TS（含 `tsconfig`/`jsconfig` 路径别名）/Go 生成模块级静态依赖图、稳定内核与循环依赖（`arch.cycle`，纳入可豁免/棘轮集合并在 `--changed-only` 中精准保留改动相关环路），采用多语言公平预算与全量图先算后截断；同步升级 [references/architecture.md](references/architecture.md) 覆盖架构设计思想提取、最小足够复杂度选型建议与渐进演进指南。
- 统一 `inventory.safe_read` 与 `inventory.is_ci_file` 单一真源；增量历史对比升级为单次 `git cat-file --batch` 批量读取，扩展依赖变更复核覆盖 Python/Go/Rust/Java/Kotlin 清单，补齐 CircleCI 与 Azure `continueOnError` 门禁变更检测；将 `LICENSE` 纳入 `doctor` 资产校验。
- 补充架构、测试、变更、生产就绪和回退指南，行为评估增加到 G1–G19。新增零跳过验收、文档契约测试和独立 CI 检查。

更新时先检查安装副本和受管区预览。仓库自用 CI 需要 Git，Linux 静态检查与覆盖率单独使用哈希锁定的工具集，Skill 运行脚本保持零第三方 Python 依赖。
