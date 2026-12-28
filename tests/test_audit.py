"""审计上下文加载、文档健康、链接校验、双语报告与单次遍历缓存回归测试。"""
import io
import json
import subprocess
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

if __package__:
    from .skill_modules import SCRIPTS, baseline, govern, inventory
else:
    from skill_modules import SCRIPTS, baseline, govern, inventory

ENTRY = SCRIPTS / "govern.py"


class AuditCases(unittest.TestCase):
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

    def audit(self, *opts, rc=0):
        return json.loads(self.cli("audit", "--json", *opts, rc=rc))

    def test_compact_and_full_baseline_contract(self):
        self.file("AGENTS.md", "Use npm.\n" * 60)
        self.file("pyproject.toml", "[project]")
        self.file("tests/test_a.py", "def test_ok(): pass")
        self.file(".github/workflows/ci.yml", "name: Demo")
        self.file("sub/.keep")
        full = self.cli("audit", "--budget", "12", "--json")
        slim = self.cli("audit", "--budget", "12", "--baseline-json")
        self.assertLess(len(slim), len(full))
        self.assertNotIn("policy", json.loads(slim))
        self.assertLess(len(full.encode()), 1_000_000)
        for contents in (full, slim):
            prior = self.file("prior.json", contents)
            flags = ("--check", "--strict", "--new-only", "--baseline", str(prior))
            self.assertEqual(self.audit(*flags, "--budget", "12")["comparison"]["new"], 0)
            self.cli("audit", *flags, "--budget", "1", rc=2)
            self.cli("audit", *flags, "--budget", "12", "--scope", "sub", rc=2)
        for field, value in (("analysis_complete", False), ("policy_version", 2), ("fingerprint_version", 9)):
            invalid = json.loads(slim)
            invalid["baseline_contract"][field] = value
            self.file("prior.json", json.dumps(invalid))
            self.cli("audit", *flags, "--budget", "12", rc=2)
        self.cli("audit", "--baseline-json", "--json", rc=2)
        self.file("broken.py", "def broken(")
        self.cli("audit", "--baseline-json", rc=2)

    def test_invalid_baseline_is_never_a_pass(self):
        self.file("AGENTS.md", "Sample")
        report = self.audit()
        contract = report["baseline_contract"]
        legacy = dict(report)
        del legacy["baseline_contract"]
        self.assertEqual(baseline.previous(legacy, contract), {item["fingerprint"] for item in report["issues"]})
        for problem in ({"id": []}, {"id": "arch.incomplete"}, {"id": "arch.cycle"}, {"id": "test.unknown"}):
            with self.assertRaises(ValueError):
                baseline.previous(dict(legacy, issues=[problem]), contract)
        with mock.patch.object(baseline, "MAX_BYTES", 40), self.assertRaises(ValueError):
            baseline.compact(report)
        invalid = dict(report, issues=[{"id": "arch.cycle", "fingerprint": "a" * 64}])
        with self.assertRaises(ValueError):
            baseline.annotate(report, invalid)

    def test_cycle_reduction_with_compact_baseline(self):
        self.file("AGENTS.md", "App")
        self.file("pyproject.toml", "[project]")
        self.file("tests/test_a.py", "def test_ok(): pass")
        self.file(".github/workflows/ci.yml", "name: Demo")
        self.file("a.py", "import b, c")
        self.file("b.py", "import a, c")
        self.file("c.py", "import a")
        path = self.file("base.json", self.cli("audit", "--baseline-json"))
        self.file("b.py", "import a")
        opts = ("--check", "--strict", "--new-only", "--baseline", str(path))
        result = self.audit(*opts)
        self.assertEqual(result["comparison"]["new"], 0)
        self.assertEqual(result["issues"][0]["new_edge_count"], 0)
        self.file("c.py", "import a, b")
        result = self.audit(*opts, rc=1)
        self.assertEqual(result["issues"][0]["new_edges"], [["c.py", "b.py"]])
        self.assertIn("→", self.cli("audit", *opts, rc=1))

    def test_governance_and_env_examples(self):
        self.file(".github/CODEOWNERS", "* @core\n")
        self.file(".github/pull_request_template.md", "## Summary\n")
        self.file(".husky/pre-commit", "pnpm lint\n")
        self.file(".husky/_/husky.sh", "internal\n")
        self.file("commitlint.config.cjs", "module.exports = {}\n")
        self.file("SECURITY.md", "Report privately.\n")
        self.file(".gitleaks.toml", "title = 'gitleaks'\n")
        self.file(".env.example", "API_URL=https://example.com\n")
        self.file(".env", "SUPER_SECRET=123\n")
        self.file(".env.local", "LOCAL_SECRET=456\n")
        self.file(".claude/settings.json", '{"hooks":{"Stop":[{"command":"SECRET_CMD"}]}}')
        self.file(".mcp.json", '{"mcpServers":{"x":{"token":"SECRET_MCP"}}}')
        self.file("docs/adr/0001-arch.md", "# ADR\n")
        data = self.audit()
        gov = data["governance"]
        self.assertEqual(gov["ownership"], [".github/CODEOWNERS"])
        self.assertEqual(gov["templates"], [".github/pull_request_template.md"])
        self.assertEqual(gov["hooks"], [".husky/pre-commit"])
        self.assertEqual(gov["commit"], ["commitlint.config.cjs"])
        self.assertEqual(set(gov["security"]), {".gitleaks.toml", "SECURITY.md"})
        self.assertEqual(gov["env_examples"], [".env.example"])
        self.assertEqual(gov["adrs"], ["docs/adr/0001-arch.md"])
        self.assertEqual(set(gov["agent_guardrails"]), {".claude/settings.json", ".mcp.json"})
        raw = json.dumps(data, ensure_ascii=False)
        for secret in ("SUPER_SECRET", "LOCAL_SECRET", "SECRET_CMD", "SECRET_MCP"):
            self.assertNotIn(secret, raw)
        self.assertIn("guardrail.review", {i["id"] for i in data["issues"]})

    def test_refs_and_non_md_links(self):
        self.file("tsconfig.json", "{}")
        self.file(".editorconfig", "root = true\n")
        self.file(".github/workflows/ci.yml", "name: ci\n")
        self.file("scripts/run.py", "print('ok')\n")
        self.file(
            "AGENTS.md",
            "[ok-cfg](tsconfig.json)\n[ok-dot](.editorconfig)\n[ok-ci](.github/workflows/ci.yml)\n"
            "[ok-dir](scripts/)\n[old](not-here.md)\n[bad-cfg](missing.json)\n",
        )
        self.file("package.json", "{")
        data = self.audit("--check", rc=1)
        missing = [(i["source"], i["line"]) for i in data["issues"] if i["id"] == "ref.missing"]
        self.assertEqual(missing, [("AGENTS.md", 5), ("AGENTS.md", 6)])
        self.cli("audit", "--write", rc=2)
        self.cli("update", "--write")
        self.assertFalse((self.root / "CONSTRAINTS.md").exists())

    def test_doc_health_bloat_and_multi_entry(self):
        self.file("AGENTS.md", "\n".join(f"- rule {i}" for i in range(260)) + "\n")
        self.file("CLAUDE.md", "\n".join(f"- duplicate rule {i}" for i in range(25)) + "\n")
        data = self.audit()
        ids = {(i["id"], i["source"]) for i in data["issues"]}
        self.assertIn(("context.bloat", "AGENTS.md"), ids)
        self.assertIn(("context.multi_entry", "CLAUDE.md"), ids)

    def test_context_scope(self):
        self.file("AGENTS.md", "根规则")
        self.file("web/AGENTS.md", "使用 npm")
        self.file("web/AGENTS.override.md", "使用 pnpm")
        self.file("web/nested/AGENTS.override.md", "   ")
        self.file("web/nested/AGENTS.md", "子目录")
        self.file("server/AGENTS.md", "服务器")
        data = self.audit("--scope", "web/nested", "--budget", "10", "--check")
        ctx = data["context"]
        names = [r["path"] for r in ctx["selected"]]
        self.assertEqual(names, ["AGENTS.md", "web/AGENTS.override.md", "web/nested/AGENTS.md"])
        self.assertEqual(ctx["shadowed"], ["web/AGENTS.md"])
        self.assertEqual(ctx["bytes"], sum((self.root / n).stat().st_size for n in names))
        self.assertTrue(ctx["selected"][1]["over_budget"])
        self.assertEqual(data["policy"]["counts"]["review"], 1)
        self.assertTrue(data["static_only"])
        self.assertIn("context.budget", {i["id"] for i in data["issues"]})
        self.audit("--check", "--strict", rc=3)
        self.cli("audit", "--scope", "..", rc=2)
        self.cli("audit", "--budget", "0", rc=2)
        self.cli("generate", "--scope", "web", rc=2)

    def test_native_inventory_and_frontmatter(self):
        names = [
            ".claude/CLAUDE.md",
            ".claude/rules/ui/input.md",
            ".github/instructions/web.instructions.md",
            ".cursor/rules/ui.mdc",
            ".windsurf/rules/docs.md",
        ]
        for name in names:
            self.file(name, "MUST_NOT_APPEAR")
        self.file(".claude/skills/tool/SKILL.md")
        self.file(".claude/settings.json", '{"secret":"MUST_NOT_APPEAR"}')
        data = self.audit()
        self.assertEqual(set(data["native_rules"]), set(names))
        self.assertNotIn("MUST_NOT_APPEAR", json.dumps(data))
        fm_sources = {i["source"] for i in data["issues"] if i["id"] == "native.frontmatter"}
        self.assertEqual(fm_sources, {".cursor/rules/ui.mdc", ".github/instructions/web.instructions.md"})
        self.file(".cursor/rules/ui.mdc", "---\ndescription: UI rules\nglobs: src/ui/**\n---\nbody\n")
        self.file(".github/instructions/web.instructions.md", "---\napplyTo: '**/*.ts'\n---\nbody\n")
        self.file(".claude/rules/ui/input.md", "---\npaths:\n  - src/ui/**\n---\nbody\n")
        data2 = self.audit()
        self.assertFalse([i for i in data2["issues"] if i["id"] == "native.frontmatter"])

    def test_empty_native_values(self):
        for rel, field in ((".cursor/rules/page.mdc", "description: "),
                           (".github/instructions/web.instructions.md", 'applyTo: ""'),
                           (".claude/rules/lib.md", "paths: [] # empty")):
            self.file(rel, f"---\n{field}\n---\n")
        self.assertEqual(len([i for i in self.audit()["issues"] if i["id"] == "native.frontmatter"]), 3)
        self.file(".cursor/rules/page.mdc", "---\nalwaysApply: false\n---\n")
        self.file(".github/instructions/web.instructions.md", "---\napplyTo: 'src/ #x/**' # pattern\n---\n")
        self.file(".claude/rules/lib.md", "---\npaths:\n  - ''\n  - # blank\n---\n")
        self.assertEqual([i["source"] for i in self.audit()["issues"] if i["id"] == "native.frontmatter"],
                         [".claude/rules/lib.md"])

    def test_adapter_reachable_cycle(self):
        self.file("AGENTS.md", "@docs/one.md")
        self.file("docs/one.md", "@two.md")
        self.file("docs/two.md", "@one.md")
        self.audit("--check")
        self.cli("adapt", "--targets", "claude,gemini", "--write", rc=3)
        for target in ("CLAUDE.md", "GEMINI.md"):
            self.assertFalse((self.root / target).exists())

    def test_import_check(self):
        self.file("CLAUDE.md", "@./AGENTS.md")
        self.file("AGENTS.md", "@./docs/first.md\n[other](CLAUDE.md)\n```md\n@absent.md\n[a](no.md)\n```")
        self.file("docs/first.md", "@../CLAUDE.md")
        data = self.audit("--check", rc=1)
        errors = [i for i in data["issues"] if i["level"] == "error"]
        self.assertEqual([x["id"] for x in errors], ["ref.cycle"])
        self.assertEqual(errors[0]["cycle"][0], errors[0]["cycle"][-1])
        self.assertEqual(len(data["imports"]), 3)
        self.file("docs/first.md", "[entry](../CLAUDE.md)")
        self.audit("--check")
        self.file("docs/first.md", "@missing.md")
        self.assertTrue(any(i["id"] == "ref.missing" and i["source"] == "docs/first.md" and i["line"] == 1
                            for i in self.audit("--check", rc=1)["issues"]))

    def test_adapter_preflight_cycle(self):
        self.file("AGENTS.md", "@docs/shared.md")
        self.file("docs/shared.md", "@../CLAUDE.md")
        self.cli("adapt", "--targets", "gemini,claude", "--write", rc=3)
        self.assertFalse((self.root / "GEMINI.md").exists())
        self.assertFalse((self.root / "CLAUDE.md").exists())

    def test_audit_drift_and_integrity(self):
        self.file("a.c")
        self.cli("generate", "--write")
        self.file("other/go.mod")
        self.assertIn("doc.drift", {i["id"] for i in self.audit("--check", rc=1)["issues"]})
        self.cli("update", "--write")
        self.audit("--check")
        path = self.root / "AGENTS.md"
        path.write_bytes(path.read_bytes().replace(b"## ", b"## edit "))
        self.assertIn("doc.integrity", {i["id"] for i in self.audit("--check", rc=1)["issues"]})

    def test_private_refs(self):
        self.file("GEMINI.md", "@../../outside.md\n@.git/private.md\n@https://example.com/README.md")
        data = self.audit("--check")
        self.assertEqual(data["imports"], [])
        self.assertTrue(all("outside" not in str(item) for item in data["issues"]))
        self.audit("--check", "--strict", rc=1)
        self.assertEqual(self.audit()["check_exit_code"], 0)

    def test_large_workspace(self):
        for n in range(25):
            self.file(f"pkg{n:02d}/go.mod")
        self.cli("generate", "--write")
        self.assertNotIn("pkg24", (self.root / "AGENTS.md").read_text(encoding="utf8"))
        self.assertIn("pkg24", (self.root / "CONSTRAINTS.md").read_text(encoding="utf8"))
        self.assertEqual(len(self.audit("--check")["modules"]), 25)

    def test_review_is_not_execution(self):
        self.file("AGENTS.md", "root")
        self.file("package.json", '{"scripts":{"test":"echo MUST_NOT_DISCLOSE"}}')
        self.file("pnpm-lock.yaml")
        self.file(".github/workflows/test.yml")
        self.file("sample.test.ts")
        data = self.audit("--check")
        self.assertEqual(data["modules"]["."]["commands"], ["pnpm run test"])
        self.assertNotIn("MUST_NOT_DISCLOSE", str(data))
        self.audit("--check", "--strict", rc=1)

    def test_bilingual_audit_report(self):
        self.file("README.md", "# Service\n\nThis repository contains Python services and tests.\n")
        self.file("AGENTS.md", "[broken](missing.md)\n")
        self.file("pyproject.toml", "[project]\nname='svc'\n")
        en_md = self.cli("audit", "--lang", "en")
        self.assertIn("# Project Governance Screening", en_md)
        self.assertIn("## Gate Evidence", en_md)
        self.assertIn("## Rule Conflict Check", en_md)
        self.assertIn("Local Markdown target does not exist", en_md)
        auto_md = self.cli("audit", "--lang", "auto")
        self.assertIn("# Project Governance Screening", auto_md)
        default_md = self.cli("audit")
        self.assertIn("# 项目治理初筛", default_md)

    def test_audit_walks_root_only_once_with_nested_managed_docs(self):
        self.file("AGENTS.md", "root")
        self.file("sub/go.mod", "module sub")
        subprocess.run([sys.executable, "-X", "utf8", "-B", str(ENTRY), "generate", str(self.root / "sub"), "--write"],
                       check=True, capture_output=True, encoding="utf-8", timeout=15)
        with mock.patch.object(govern, "paths", wraps=inventory.paths) as walk_root, \
                mock.patch.object(inventory, "paths", wraps=inventory.paths) as walk_inv:
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = govern.main(["audit", str(self.root), "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(walk_root.call_count, 1)
        self.assertEqual(walk_inv.call_count, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
