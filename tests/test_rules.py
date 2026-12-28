"""规则语义、到期边界和混合技术栈的最小回归样例。"""
import json
import subprocess
import sys
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

if __package__:
    from .skill_modules import SCRIPTS, inventory, rules
else:
    from skill_modules import SCRIPTS, inventory, rules


class RuleTests(unittest.TestCase):
    def compare(self, primary, other="", today=None):
        changes = [("AGENTS.md", None, primary.encode()), ("CONSTRAINTS.md", None, other.encode())]
        return rules.inspect(Path("."), {"docs": [], "modules": {}, "notes": []}, changes, today=today)

    def test_bilingual_equivalents_disagreements_and_exceptions(self):
        pairs = (
            ("package-manager", "使用 pnpm", "Use pnpm", "禁止使用 pnpm"),
            ("py-manager", "使用 uv", "Use uv", "禁止使用 uv"),
            ("js-test-runner", "使用 vitest", "Use vitest", "使用 jest"),
            ("py-test-runner", "使用 pytest", "Use pytest", "使用 unittest"),
            ("py-typechecker", "使用 mypy", "Use mypy", "使用 pyright"),
            ("js-module", "必须使用 ESM", "Use ESM", "使用 CommonJS"),
            ("commit-style", "使用约定式提交", "Follow Conventional Commits", "禁止使用约定式提交"),
            ("commit-signing", "必须签名提交", "Require signed commits", "禁止签名提交"),
            ("merge-strategy", "合并策略必须使用 squash", "Pull requests must use squash", "合并策略必须使用 rebase"),
            ("test-layout", "测试放在同级 __tests__ 目录", "Tests live in __tests__", "测试统一放在 tests 目录"),
            ("file-lines", "每个文件最多 120 行", "File length at most 120 lines", "单文件最多 100 行"),
            ("claude-mode", "CLAUDE.md 只引用 AGENTS.md", "CLAUDE.md only imports AGENTS.md", "CLAUDE.md 保存完整规范"),
        )
        for key, primary, same, different in pairs:
            expected = "review" if key == "file-lines" else "conflict"
            for candidate, kind in ((same, "duplicate"), (different, expected),
                                    ("仅在旧版模块中" + different, "review"), ("并非" + different, "review")):
                with self.subTest(key=key, candidate=candidate):
                    data = self.compare(primary, candidate)
                    self.assertEqual([(f["key"], f["kind"]) for f in data["findings"]], [(key, kind)])

    def test_modality_is_local_to_the_sentence(self):
        for first, second in (("必须使用 pnpm。", "建议小步提交。"), ("Use pnpm.", "Prefer small changes.")):
            for sep in (" ", "\n"):
                for a, b in ((first, second), (second, first)):
                    self.assertEqual(self.compare(a + sep + b, "Use npm.")["counts"]["conflict"], 1)
        self.assertEqual(self.compare("If migrating, use pnpm.", "Use npm.")["counts"]["review"], 1)
        self.assertEqual(self.compare("Prefer pnpm. Use pnpm.", "Use npm.")["counts"]["conflict"], 1)

    def test_comparison_budget_is_scoped(self):
        independent = [rules.Rule("package-manager", "npm", "AGENTS.md", 1, f"m{n}") for n in range(1001)]
        self.assertFalse(list(rules.relevant_pairs(independent)))
        same = [rules.Rule("package-manager", "npm", "AGENTS.md", n, ".", weak=True) for n in range(1001)]
        with self.assertRaises(ValueError):
            list(rules.relevant_pairs(same))

    def test_duplicate_locations_are_bounded(self):
        data = self.compare("Use npm.\n" * 60, "Use pnpm.")
        self.assertLess(len(json.dumps(data, indent=2)), 100000)
        self.assertEqual(len(data["rules"]), 61)
        self.assertGreater(data["counts"]["conflict"], 0)
        self.assertEqual(data["counts"]["duplicate"], 1)

    def test_signing_synonyms(self):
        groups = {
            "required": (
                "必须签名提交", "提交必须签名", "禁止未签名提交", "不得提交未签名的提交",
                "Require signed commits.", "Never allow unsigned commits.", "Unsigned commits are forbidden.",
                "Commits must be signed.", "Reject unsigned commits.",
            ),
            "optional": (
                "不强制签名提交", "提交签名可选", "提交无需签名", "Commit signing is optional.",
                "Do not require signed commits.", "Commit signing is not required.",
            ),
            "forbidden": (
                "禁止签名提交", "禁止使用 GPG 签名提交", "Signed commits are forbidden.",
                "Do not sign commits.", "Commits must not be signed.",
            ),
        }
        for state, expressions in groups.items():
            for expression in expressions:
                with self.subTest(expression=expression):
                    data = self.compare(expressions[0], expression)
                    self.assertEqual(data["counts"], {"duplicate": 1, "review": 0, "conflict": 0})
                    self.assertEqual(data["rules"][1]["value"], state)
            for other, alternatives in groups.items():
                if state != other:
                    with self.subTest(state=state, other=other):
                        self.assertEqual(self.compare(expressions[0], alternatives[0])["counts"]["conflict"], 1)

    def test_signing_conditional_or_unclear(self):
        for conditional in ("仅在旧版模块中禁止签名提交", "如果没有密钥，提交签名可选",
                            "When testing, commit signing is optional.", "Signed commits are not forbidden."):
            with self.subTest(conditional=conditional):
                counts = self.compare("Require signed commits.", conditional)["counts"]
                self.assertEqual(counts, {"duplicate": 0, "review": 1, "conflict": 0})

    def test_metadata_and_expiry_boundary(self):
        tag = "<!-- pg-rule: release.check = waived; owner=@team/ci ; expires=2028-02-29 -->"
        for now, expired in ((date(2028, 2, 28), False), (date(2028, 2, 29), False), (date(2028, 3, 1), True)):
            with self.subTest(now=now):
                data = self.compare(tag, today=now)
                self.assertEqual(bool(data["expired"]), expired)
                self.assertEqual(data["rules"][0]["owner"], "@team/ci")
        for bad in ("owner=@a; owner=@a", "expires=2028-02-29,expires=2028-03-01",
                    "expires=2027-02-29", "owner=@a;;expires=2028-02-29", "owner=@a;", "owner=@", ";;"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.compare(f"<!-- pg-rule: release.check = waived; {bad} -->")


class InventoryTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_js_ts_module_extensions(self):
        for ext, lang in (("mjs", "JS"), ("cjs", "JS"), ("mts", "TS"), ("cts", "TS")):
            with self.subTest(ext=ext):
                project = self.root / ext
                project.mkdir()
                name = f"case.test.{ext}"
                (project / name).touch()
                module = inventory.scan(project)["modules"]["."]
                self.assertEqual(module["test_count"], 1)
                self.assertEqual(module["tests"], [name])
                self.assertEqual(module["sources"], {lang: name})

    def test_shared_config_directory(self):
        def check(mode, *flags, expected=0):
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-B", str(SCRIPTS / "govern.py"), mode, str(self.root), *flags],
                capture_output=True, encoding="utf-8", timeout=15,
            )
            self.assertEqual(result.returncode, expected, result.stderr + result.stdout)

        def preset(generator):
            config = {"version": 3, "configurePresets": [{"name": "dev", "generator": generator}]}
            (self.root / "CMakePresets.json").write_text(json.dumps(config), encoding="utf-8")

        def tool(limit):
            (self.root / "pyproject.toml").write_text(f"[tool.ruff]\nline-length={limit}\n", encoding="utf-8")

        (self.root / "CMakeLists.txt").touch()
        tool(120)
        self.assertEqual(inventory.scan(self.root)["modules"]["."]["config_sha256"],
                         inventory.inspect_pyproject(self.root, "pyproject.toml", [])[1])
        preset("Ninja")
        check("generate", "--write")
        check("audit", "--check")
        preset("Unix Makefiles")
        check("audit", "--check", expected=1)
        check("update", "--check", expected=1)
        check("update", "--write")
        check("update", "--check")
        tool(100)
        check("update", "--check", expected=1)

    def test_pyproject_multiline_and_cross_version_digest(self):
        body = (
            '[project]\n'
            'name = "demo"\n'
            'description = """\n'
            '[tool.mypy]\n'
            'fake = true\n'
            '"""\n'
            '[tool.ruff]\n'
            'ignore = [\'\"""\'] # [tool.bandit]\n'
            'line-length = 100\n'
            'tool.pytest.ini_options.testpaths = ["tests"]\n'
        )
        (self.root / "pyproject.toml").write_text(body, encoding="utf-8")
        notes_py311 = []
        tools_py311, digest_py311 = inventory.inspect_pyproject(self.root, "pyproject.toml", notes_py311)
        self.assertEqual(tools_py311, ["ruff"])
        self.assertEqual(notes_py311, [])
        # 单行里嵌套三引号不应吞掉后续节
        (self.root / "pyproject.toml").write_text(
            '[project]\nname = "demo"\ndesc = """\n[tool.mypy]\n"""\n'
            '[tool.ruff]\nignore = [\'\"""\']\n[tool.pytest.ini_options]\naddopts = "-q"\n',
            encoding="utf-8",
        )
        t_with, d_with = inventory.inspect_pyproject(self.root, "pyproject.toml", [])
        with mock.patch.object(inventory, "_tomllib", None):
            t_fallback, d_fallback = inventory.inspect_pyproject(self.root, "pyproject.toml", [])
        self.assertEqual(t_with, ["pytest", "ruff"])
        self.assertEqual(t_fallback, ["pytest", "ruff"])
        self.assertEqual(d_with, d_fallback)

    def test_test_file_excludes_helpers_and_fixtures(self):
        for non_test in ("tests/run_checks.py", "tests/skill_modules.py", "tests/conftest.py",
                         "tests/__init__.py", "tests/fixtures/data.ts", "tests/helpers/mock.go",
                         "tests/setup.ts", "tests/types.d.ts"):
            with self.subTest(non_test=non_test):
                self.assertFalse(inventory.is_test_file(non_test))
        for actual_test in ("tests/test_worker.py", "tests/smoke.rs", "tests/admin.test.ts",
                            "src/it/java/AppIT.java", "x_test.go", "tests/codec_unittest.cc"):
            with self.subTest(actual_test=actual_test):
                self.assertTrue(inventory.is_test_file(actual_test))
