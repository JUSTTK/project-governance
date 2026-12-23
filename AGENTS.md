# project-governance 协作规范

本仓库提供可跨多 Agent 复用的项目规范与质量治理 Skill。

## 改动前置与核心不变量

- **零第三方依赖**：[scripts/](scripts/) 仅允许使用 Python 3.10+ 标准库，扫描和审计阶段严禁执行目标项目代码或导入目标项目模块。
- **入口精简**：[SKILL.md](SKILL.md) 保持在 50 行以内，只做任务路由与决策边界；详细规范放在 [references/](references/)，脆弱文件操作收敛到脚本。
- **默认只读与防泄露**：所有写入必须显式带 `--write`；绝不在 JSON/Markdown 报告或错误消息中回显 `.env`、项目脚本正文、Agent 护栏或宿主规则原文。
- **测试与验证入口**：
  - 单用例快速验证：`python -X utf8 -B -m unittest tests.test_govern.Cases.<test_name> -v`
  - 全量回归测试：`python -X utf8 -B -m unittest discover -s tests -v`
  - CI 验收：`python -X utf8 -B tests/run_checks.py` 拒绝空集和跳过项。增量测试依赖 Git，只在临时仓库构造历史。
  - 自身治理自检：`python -X utf8 -B scripts/govern.py audit . --scope . --check`
- **提交与变更规范**：遵循约定式提交（Conventional Commits）；修改规则抽取或扫描逻辑须同步补充最小回归样例与 [references/usage.html](references/usage.html) 说明。
- 使用 `unittest` 作为测试框架，详见质量约束 [CONSTRAINTS.md](CONSTRAINTS.md) 与设计依据 [references/practices.md](references/practices.md)。


<!-- project-governance:start sha256=3b370ef236f5b3323644d98fcbd6886630ac88e9b3039bae840cc31ecbc515a9 -->
## 项目工作入口

修改前先读目标目录及祖先目录的适用规则。跨模块改动先核对依赖方向与公开接口。
相关约定见 `SECURITY.md`、`CONSTRAINTS.md`。
变更审批与钩子见 `.github/CODEOWNERS`、`.github/pull_request_template.md`、`.github/dependabot.yml`、`SECURITY.md`。

- `.` · Python — `pyproject.toml`
<!-- project-governance:end -->
