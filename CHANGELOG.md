# 变更记录

## 1.0.0（工作区版本）

本次合并原计划中的多个阶段，未分别发布中间版本。

- 修正候选作用域指引、签名与双重否定、JS/TS 测试扩展名、混合配置摘要、子目录受管区漂移、新建文件 umask 权限（避免 POSIX 下落为 `0600`）及中文比例语言检测。签名字段新增 `forbidden`，明确区分禁止和可选。到期日当天仍有效。
- 升级审计 JSON Schema 至 v2（保留全部 v1 字段），将问题指纹改为基于稳定标识与语义键，不受行号偏移或 `--lang` 语言切换影响；同时为 `audit` 与 `conflicts` 增加 `--lang auto|zh|en` 双语报告支持。
- 扩展门禁静态分析至 GitHub Actions、GitLab CI、CircleCI、Azure Pipelines、Bitbucket Pipelines 与 `Jenkinsfile`；排除测试目录下的运行器、夹具与辅助脚本；优化扫描与文档缓存以减少重复目录遍历；在 Python 3.11+ 使用 `tomllib` 校准 `pyproject.toml` 解析同时保持与 Python 3.10 摘要一致；细化本地 Git 失败诊断（如容器 `safe.directory` 属主冲突）且不回显原始错误流。
- 重构 CLI 为 `argparse` 子命令并抽离共享双语文案模块 `scripts/messages.py`，为全部脚本补充类型注解。新增 `LICENSE`（MIT）、`SECURITY.md` 与 `.github/dependabot.yml`，CI 接入哈希锁定的 `ruff`、`mypy` 与非阻断覆盖率报告。
- 补充架构、测试、变更、生产就绪和回退指南，行为评估增加到 G1–G17。新增零跳过验收、文档契约测试和独立 CI 检查。

更新时先检查安装副本和受管区预览。仓库自用 CI 需要 Git，Linux 静态检查与覆盖率单独使用哈希锁定的工具集，Skill 运行脚本保持零第三方 Python 依赖。
