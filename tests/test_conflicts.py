"""规则冲突、候选草案、作用域与双语冲突报告回归测试。"""
import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .skill_modules import SCRIPTS
else:
    from skill_modules import SCRIPTS

ENTRY = SCRIPTS / "govern.py"


class ConflictCases(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name) / "示例 repo"
        self.root.mkdir()

    def file(self, rel, value=""):
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(value.encode("utf-8"))
        return p

    def cli(self, cmd, *extra, rc=0):
        p = subprocess.run([sys.executable, "-X", "utf8", "-B", str(ENTRY), cmd, str(self.root), *extra],
                           capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(p.returncode, rc, p.stderr + p.stdout)
        return p.stdout + p.stderr

    def compare(self, *opts, rc=0):
        return json.loads(self.cli("conflicts", "--json", *opts, rc=rc))

    def audit(self, *opts, rc=0):
        return json.loads(self.cli("audit", "--json", *opts, rc=rc))

    def test_block_pipeline(self):
        a = self.file("AGENTS.md", "必须使用 vitest。\n")
        self.file("CONSTRAINTS.md", "Use jest.")
        self.assertIn("js-test-runner", self.cli("audit"))
        for op in ("generate", "update", "adapt"):
            params = ("--targets", "gemini") if op == "adapt" else ("--adopt",)
            self.cli(op, *params, "--write", rc=3)
        self.assertFalse((self.root / "GEMINI.md").exists())
        self.assertEqual(a.read_text(encoding="utf8"), "必须使用 vitest。\n")
        self.cli("generate", "--check", rc=3)

    def test_candidate(self):
        self.file(
            "AGENTS.md",
            "必须遵循 Conventional Commits。\n使用 pnpm\n测试文件放在源文件同级的 `__tests__/` 目录。\n"
            "同级 `CLAUDE.md` 只包含 `@AGENTS.md`。\n单文件允许 800 逻辑行",
        )
        draft = self.file(
            "new.md",
            "禁止使用 Conventional Commits。\n采用npm\n测试统一放在 tests 目录\n"
            "CLAUDE.md 保存完整规范\n单文件不得超过 300 行\n未知的领域约定",
        )
        data = self.compare("--candidate", str(draft), "--check", rc=3)
        self.assertEqual(data["counts"], {"conflict": 4, "review": 1, "duplicate": 0})
        self.assertEqual(data["unmatched_candidate_lines"], [6])
        self.assertEqual({x["right"]["line"] for x in data["findings"]}, set(range(1, 6)))
        self.assertNotIn("未知的领域约定", json.dumps(data, ensure_ascii=False))
        self.assertEqual(self.compare()["counts"]["conflict"], 0)
        self.cli("conflicts", "--write", rc=2)
        self.cli("conflicts", "--target", "../AGENTS.md", "--candidate", str(draft), rc=2)

    def test_universal_rules_and_github_scope(self):
        self.file(
            "AGENTS.md",
            "使用 uv 管理依赖。\n使用 pytest 作为测试框架。\n使用 pyright 做类型检查。\n"
            "统一使用 ESM。\nPR 合并策略必须使用 squash。\n必须开启 GPG 签名提交。\n",
        )
        self.file(
            ".github/CONTRIBUTING.md",
            "使用 poetry 管理依赖。\n使用 unittest。\n使用 mypy。\n"
            "使用 CommonJS。\nPR 合并策略采用 rebase。\n禁止签名提交。\n",
        )
        data = self.compare("--check", rc=3)
        self.assertEqual(data["counts"]["conflict"], 6)
        self.assertTrue(all(f["right"]["scope"] == "." for f in data["findings"]))

    def test_scopes(self):
        self.file("server/AGENTS.md", "禁止使用 jest")
        self.file("client/AGENTS.md", "use jest")
        self.assertFalse(self.compare()["findings"])
        f = self.file("draft.md", "必须使用 jest")
        self.assertEqual(self.compare("--candidate", str(f), "--target", "server/CONSTRAINTS.md")["counts"]["conflict"], 1)
        self.assertEqual(self.compare("--candidate", str(f), "--target", "client/AGENTS.md")["counts"]["duplicate"], 1)
        self.assertEqual(self.compare("--candidate", str(f), "--check")["counts"]["review"], 1)
        self.compare("--candidate", str(f), "--check", "--strict", rc=3)
        self.file("AGENTS.md", "禁止使用 jest")
        self.cli("generate", "--write", "--strict", rc=3)
        self.assertFalse((self.root / "CONSTRAINTS.md").exists())

    def test_soft_rule(self):
        self.file("AGENTS.md", "禁止使用 jest\n```md\nuse jest\n```\n> use jest\n<!--\nuse jest\n-->")
        self.file("CONSTRAINTS.md", "建议使用 jest\n仅在旧版模块中使用 jest")
        self.assertEqual(self.compare("--check")["counts"], {"conflict": 0, "review": 2, "duplicate": 0})
        self.compare("--strict", "--check", rc=3)

    def test_custom_and_expiry(self):
        self.file("AGENTS.md", "<!-- pg-rule: native.c-standard = c17 -->\n<!-- pg-rule: build.tool != cmake -->")
        self.file("CONSTRAINTS.md", "<!-- pg-rule: native.c-standard = c11 -->\n<!-- pg-rule: build.tool != ninja -->")
        self.assertEqual(self.compare("--check", rc=3)["counts"]["conflict"], 1)
        self.file("CONSTRAINTS.md", "<!-- pg-rule: build.tool = cmake -->")
        self.assertEqual(self.compare()["counts"]["conflict"], 1)
        self.file("CONSTRAINTS.md", "<!-- pg-rule: build.tool = meson; expires=2099-12-31; owner=@build-team -->")
        clean = self.compare()
        self.assertFalse(clean["findings"])
        self.assertFalse(clean["expired"])
        self.file("CONSTRAINTS.md", "<!-- pg-rule: legacy.auth = bypass; expires=2020-01-01; owner=@sec -->")
        exp = self.compare("--check")
        self.assertEqual(len(exp["expired"]), 1)
        self.assertEqual(exp["expired"][0]["owner"], "@sec")
        self.compare("--check", "--strict", rc=3)
        audit_data = self.audit("--check")
        self.assertIn("policy.expired", {i["id"] for i in audit_data["issues"]})
        self.audit("--check", "--strict", rc=3)
        self.file("CONSTRAINTS.md", "<!-- pg-rule: legacy.auth = bypass; expires=2026-02-30 -->")
        self.cli("conflicts", "--check", rc=2)
        self.file("CONSTRAINTS.md", "<!-- pg-rule: wrong -->")
        self.cli("generate", "--write", rc=2)

    def test_config(self):
        self.file("AGENTS.md", "禁止使用 npm")
        self.file("package.json", '{"packageManager":"npm@10","scripts":{"lint":"eslint ."}}')
        self.assertEqual(self.compare()["counts"]["conflict"], 1)
        self.cli("generate", "--write", rc=3)
        self.assertFalse((self.root / "CONSTRAINTS.md").exists())
        self.file("package.json", "{}")
        self.file("package-lock.json")
        data = self.compare("--check")
        self.assertEqual(data["counts"]["review"], 1)
        self.assertTrue(any(r["source"] == "package-lock.json" for r in data["rules"]))
        self.file("AGENTS.md", "使用 uv 管理依赖")
        self.file("pyproject.toml", "[project]\nname='x'\n")
        self.file("poetry.lock", "")
        py_data = self.compare("--check")
        self.assertTrue(any(r["key"] == "py-manager" and r["source"] == "poetry.lock" for r in py_data["rules"]))
        self.assertEqual(py_data["counts"]["review"], 1)

    def test_unmatched(self):
        f = self.file("draft.md", "新增的业务规则")
        self.compare("--candidate", str(f), "--check", "--strict", rc=3)
        self.assertEqual(self.compare("--candidate", str(f), "--check")["unmatched_candidate_lines"], [1])

    def test_proposed_adapter(self):
        self.file("AGENTS.md", "CLAUDE.md 需要保存完整规范")
        self.assertFalse(self.compare()["findings"])
        self.cli("adapt", "--targets", "gemini,claude", "--write", rc=3)
        self.assertFalse((self.root / "GEMINI.md").exists())
        self.assertFalse((self.root / "CLAUDE.md").exists())

    def test_live_sample(self):
        self.file("AGENTS.md", "- 包管理器：pnpm\n<!-- pg-rule: ui.router != vue-router -->")
        self.file(".github/copilot-instructions.md", "Do not use pnpm.\n<!-- pg-rule: ui.router = vue-router -->")
        self.assertEqual(self.compare("--check", rc=3)["counts"]["conflict"], 2)

    def test_rule_vs_implementation(self):
        self.file("AGENTS.md", "- Vue 3.5、TypeScript 6、Vite 8、pnpm\n同级 CLAUDE.md 只包含 @AGENTS.md，不保存规则副本。")
        self.file("CLAUDE.md", "@AGENTS.md")
        self.file("package.json", '{"packageManager":"pnpm@10"}')
        self.assertFalse(self.compare()["findings"])
        self.file("CLAUDE.md", "@AGENTS.md\nExtra instructions")
        self.assertEqual(self.compare()["counts"]["review"], 1)
        self.file("draft.md", "使用 npm")
        self.compare("--candidate", str(self.root / "draft.md"), "--check", rc=3)

    def test_negative(self):
        self.file("AGENTS.md", "不允许使用 Conventional Commits\n不允许使用 npm")
        self.file("CONSTRAINTS.md", "必须遵循 Conventional Commits\n采用 npm")
        self.assertEqual(self.compare()["counts"]["conflict"], 2)

    def test_block_proposed_command(self):
        self.file("package-lock.json")
        self.file("package.json", '{"scripts":{"test":"vitest run"}}')
        self.file("AGENTS.md", "禁止使用 npm")
        self.assertEqual(self.compare()["counts"]["review"], 1)
        self.cli("generate", "--write", rc=3)
        self.assertFalse((self.root / "CONSTRAINTS.md").exists())

    def test_supported_sources(self):
        self.file("AGENTS.md", "同级 CLAUDE.md 只包含 @AGENTS.md")
        self.file("CLAUDE.md", "@AGENTS.md")
        self.file("src/CLAUDE.md", "@AGENTS.md")
        draft = self.file("draft.md", "CLAUDE.md 保存完整规范")
        result = self.compare("--candidate", str(draft))
        self.assertEqual(result["counts"], {"conflict": 1, "review": 0, "duplicate": 0})

    def test_bilingual_conflicts_report(self):
        self.file("AGENTS.md", "Use pnpm.\n<!-- pg-rule: legacy.flag = on; expires=2020-01-01; owner=@core -->\n")
        self.file("CONSTRAINTS.md", "Use npm.\n")
        en_md = self.cli("conflicts", "--lang", "en")
        self.assertIn("## Rule Conflict Check", en_md)
        self.assertIn("**blocking**", en_md)
        self.assertIn("**expired**", en_md)


if __name__ == "__main__":
    unittest.main(verbosity=2)
