# project-governance 软件质量约束

本文件记录本仓库必须保护的工程不变量、验证入口与门禁阶段。

| 范围与触发条件 | 必须保护的结果 | 快速验证与全量命令 / 行为测试 | 阶段 | 基线、负责人与到期例外 | 依据 |
| --- | --- | --- | --- | --- | --- |
| `scripts/` 任意改动 | 仅用 Python 3.10+ 标准库，默认只读、原子写入、防符号/硬链接与路径穿越、不泄露敏感内容 | 单测 `python -X utf8 -B -m unittest tests.test_govern.Cases.<name> -v`；全量 `python -X utf8 -B -m unittest discover -s tests -v` | 本地 / CI | 零跳过、零第三方依赖；禁止通过弱化既有断言让测试变绿 | [tests/test_govern.py](tests/test_govern.py)、[.github/workflows/ci.yml](.github/workflows/ci.yml) |
| `SKILL.md` 与 `references/` 改动 | `SKILL.md` ≤ 50 行；所有本地相对链接有效；与脚本参数及退出码语义一致 | `python -X utf8 -B scripts/govern.py audit . --scope . --check`、`conflicts . --check`、`update . --check` | 本地 / CI | 无失效链接、无循环导入、无未同步受管区漂移 | [SKILL.md](SKILL.md)、[references/practices.md](references/practices.md) |
| 命令行、安装包或报告变化 | 保留原命令、退出码和 [v2 审计输出契约](references/audit.schema.json)（保留全部 v1 字段并保持指纹稳定），只在显式比较时调用本地 Git | `python -X utf8 -B scripts/govern.py doctor . --check` 与 `python -X utf8 -B tests/run_checks.py` | 本地 / CI | 空集、跳过、硬错误或到期例外不得通过隐式基线放行 | [命令契约](references/cli.md)、[增量测试](tests/test_incremental.py) |

<!-- pg-rule: gate.architecture = required -->


<!-- project-governance:start sha256=9f447c35b2db8dcc2881f914c4faa69b3530b24a2d2d5480e0c4d62f65dee6e8 -->
## 质量检查依据

以下为静态线索。核对实际脚本、参数和运行环境后再执行，优先用单文件或局部用例做快速验证，完成时区分通过、失败和未验证。
验证改动影响的行为和失败路径。禁止为通过检查而静默跳过测试、弱化或改写既有断言、扩大忽略范围或放宽阈值；修改既有断言须说明契约变更依据。
- CI 入口　`.github/workflows/ci.yml`
  <!-- ci-sha256=fd23e7c9f2477fc5f53a32bc35fa6eaf8cb7ce8f6f655f6319f4bc2c2040b905 -->
- 工具配置　`.github/dependabot.yml`
- 变更与安全治理　`.github/CODEOWNERS`、`.github/pull_request_template.md`、`.github/dependabot.yml`、`SECURITY.md`

- `.` · Python — 从构建配置和 CI 核对命令。Python 工具节 `coverage`、`mypy`、`ruff`。测试样例 `tests/test_architecture.py` 等 8 项
  <!-- config-sha256=684070dbfd7e02e3b25d095c566ef337e5551331ea0abb0207986c7bbe2a0262 -->
  - 待核实　核实解释器、虚拟环境、包导入副作用、类型检查与测试发现范围。从 CI 确认 pytest/unittest、单测 `-k` 入口及 ruff/mypy/pyright 范围。
<!-- project-governance:end -->
