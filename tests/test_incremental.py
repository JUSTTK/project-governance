"""使用隔离 Git 仓库、只读 CLI 和最小样例验证 v1 兼容边界。"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from .skill_modules import SCRIPTS, history
else:
    from skill_modules import SCRIPTS, history

ROOT = SCRIPTS.parent
ENTRY = SCRIPTS / "govern.py"


class Incremental(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.put("AGENTS.md", "Sample")
        self.put("pyproject.toml", "[tool.ruff]\nline-length = 110")
        self.put("tests/test_example.py", "def test_ok():\n    assert True\n")
        self.put(".github/workflows/test.yml", "name: test\n")

    def put(self, name, body):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        return str(path)

    def run_cli(self, mode, *args, expected=0, root=None):
        result = subprocess.run([sys.executable, "-X", "utf8", "-B", str(ENTRY), mode, str(root or self.root),
                                 *args], capture_output=True, encoding="utf-8", timeout=30)
        self.assertNotIn("PRIVATE_MARKER", result.stdout + result.stderr)
        self.assertEqual(result.returncode, expected, result.stderr)
        if "--json" in args and expected != 2:
            return json.loads(result.stdout)
        return result.stdout

    def audit(self, *args, expected=0):
        return self.run_cli("audit", "--check", "--json", *args, expected=expected)

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                        "-c", "core.autocrlf=false", *args], cwd=self.root, env=env, check=True,
                       timeout=15, capture_output=True)

    def init(self):
        self.git("init", "--quiet")
        self.git("add", ".")
        self.git("commit", "-qm", "test: first")

    def test_configurable_commit_types_and_breaking_titles(self):
        opts = ("--json", "--check", "--message-file", self.put("msg", "feat(core)!: change contract"))
        self.assertEqual(self.run_cli("commits", *opts, "--types", "feat,fix")["breaking_positions"], [1])
        self.assertEqual(self.run_cli("commits", *opts, "--types", "fix", expected=1)["invalid_positions"], [1])
        self.run_cli("commits", *opts, "--types", "feat,", expected=2)

    def test_ambiguous_test_moves_do_not_suppress_review(self):
        for invalid in ("def test_broken(", "def test_a(): pass\ndef test_a(): pass"):
            self.assertFalse(any(history._test_moves(invalid, "")))

    def test_baseline_only_with_explicit_ratchet(self):
        self.put(".claude/settings.json", "PRIVATE_MARKER")
        initial = self.audit()
        self.assertEqual(initial["issues"][0]["id"], "guardrail.review")
        path = self.put("prior.json", initial)
        opts = ("--baseline", path, "--strict")
        same = self.audit(*opts, expected=1)
        self.assertEqual(same["comparison"], {"new": 0, "absent": 0, "existing": 1})
        self.audit(*opts, "--new-only")
        self.put(".mcp.json", "PRIVATE_MARKER")
        changed = self.audit(*opts, "--new-only", expected=1)
        self.assertEqual(changed["comparison"]["new"], 1)
        self.put("AGENTS.md", "[bad](missing.md)")
        prior = self.put("prior.json", self.audit(expected=1))
        data = self.audit("--baseline", prior, "--new-only", "--strict", expected=1)
        self.assertTrue(next(i for i in data["issues"] if i["id"] == "ref.missing")["blocking"])
        self.audit("--new-only", expected=2)
        self.audit("--baseline", self.put("prior.json", dict(initial, filtered=True)), expected=2)

    def test_exceptions(self):
        self.put(".mcp.json", "PRIVATE_MARKER")
        issue = self.audit()["issues"][0]
        entry = {"fingerprint": issue["fingerprint"], "owner": "@maintainer", "expires": "2099-01-01",
                 "reason": "PRIVATE_MARKER"}
        path = self.put("waive.json", {"schema_version": 2, "exceptions": [entry]})
        args = ("--strict", "--exceptions", path)
        data = self.audit(*args)
        self.assertEqual(data["issues"][0]["severity"], "info")
        self.assertFalse(data["issues"][0]["blocking"])
        self.put(path, {"schema_version": 2, "exceptions": [dict(entry, expires="2001-01-01")]})
        self.assertIn("exception.expired", {i["id"] for i in self.audit(*args, expected=1)["issues"]})
        self.put(path, {"schema_version": 2, "exceptions": [entry, entry]})
        self.audit(*args, expected=2)
        self.put(path, {"schema_version": 1, "exceptions": [entry]})
        self.audit(*args, expected=2)
        self.put("AGENTS.md", "[bad](missing.md)")
        issue = next(i for i in self.audit(expected=1)["issues"] if i["id"] == "ref.missing")
        self.put(path, {"schema_version": 2, "exceptions": [dict(entry, fingerprint=issue["fingerprint"])]})
        self.audit(*args, expected=2)

    def test_stable_fingerprint_across_line_shifts_and_lang(self):
        self.put("GEMINI.md", "@../../outside.md\n@.git/private.md\n")
        first = self.audit()
        self.assertEqual(first["schema_version"], 2)
        refs1 = [i for i in first["issues"] if i["id"] == "ref.unverified"]
        self.assertEqual(len(refs1), 2)
        self.assertNotEqual(refs1[0]["fingerprint"], refs1[1]["fingerprint"])
        self.assertNotIn("outside", json.dumps(first))
        self.put("GEMINI.md", "\n\n# Header\n\n@../../outside.md\n@.git/private.md\n")
        shifted = self.audit("--lang", "en")
        refs2 = [i for i in shifted["issues"] if i["id"] == "ref.unverified"]
        self.assertEqual([i["fingerprint"] for i in refs1], [i["fingerprint"] for i in refs2])
        self.assertEqual([i["line"] for i in refs2], [5, 6])
        prior = self.put("prior.json", first)
        self.audit("--baseline", prior, "--new-only", "--strict", "--lang", "en")
        self.audit("--baseline", self.put("old_v1.json", dict(first, schema_version=1)), expected=2)

    def test_evidence_and_schema(self):
        path = self.put("records.json", {"schema_version": 1, "gates": {"tests": {"result": "failed", "enforced": True}}})
        result = self.audit("--evidence", path, expected=1)
        self.assertIn("gate.failed", [i["id"] for i in result["issues"]])
        self.assertEqual(next(g for g in result["gates"] if g["id"] == "tests")["level"], 4)
        spec = json.loads((ROOT / "references/audit.schema.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(spec["required"]), set(result))
        self.assertEqual(result["schema_version"], spec["properties"]["schema_version"]["const"])
        self.assertEqual(set(result["baseline_contract"]), set(spec["properties"]["baseline_contract"]["required"]))
        graph_schema = spec["properties"]["architecture"]["properties"]["graph"]
        self.assertLessEqual(set(graph_schema["properties"]), set(result["architecture"]["graph"]))
        levels = spec["properties"]["gates"]["items"]["properties"]["confidence"]["enum"]
        self.assertTrue(all(item["confidence"] in levels for item in result["gates"]))
        for bad in ("null", '{"gates":{}, "gates":{}}', "PRIVATE_MARKER", '{"PRIVATE_MARKER":true}'):
            self.put(path, bad)
            self.audit("--evidence", path, expected=2)
        self.run_cli("scan", "--baseline", path, expected=2)

    def test_nested_drift(self):
        self.put("app/go.mod", "module example")
        self.run_cli("generate", "--write", root=self.root / "app")
        self.audit()
        self.put("app/lib/Cargo.toml", "")
        result = self.audit(expected=1)
        self.assertIn(("doc.drift", "app/AGENTS.md"), [(i["id"], i["source"]) for i in result["issues"]])
        self.run_cli("update", "--write", root=self.root / "app")
        self.audit()

    def test_summary_reports_total_before_truncating_samples(self):
        for n in range(4):
            self.put(f"tests/test_input_{n}.py", "")
        mod = self.audit()["modules"]["."]
        self.assertEqual((mod["test_count"], len(mod["tests"])), (5, 3))
        self.assertIn("等 5 项", self.run_cli("generate", "--lang", "zh"))
        self.assertIn("(+4 more)", self.run_cli("generate", "--lang", "en"))

    def test_delta(self):
        self.put("other/package.json", {"packageManager": "npm@10"})
        self.put("other/sample.test.js", "")
        self.put(".mcp.json", "PRIVATE_MARKER")
        self.put(".env", "PRIVATE_MARKER")
        self.init()
        self.put(".mcp.json", "PRIVATE_MARKER2")
        self.put(".env", "PRIVATE_MARKER2")
        self.put("tests/test_example.py", "@unittest.skip('PRIVATE_MARKER')\ndef test_ok(): pass\n")
        self.put(".github/workflows/test.yml", "continue-on-error: true\n")
        self.put("package.json", {"dependencies": {"new": "1.0"}, "scripts": {"test": "echo PRIVATE_MARKER"}})
        self.put("feature.py", "x = 1 # noqa\n")
        self.git("add", "feature.py")
        self.assertFalse(history.monitored(".mcp.json"))
        self.assertFalse(history.monitored(".env"))
        data = self.audit("--changed-only")
        self.assertNotIn("other", data["modules"])
        self.assertNotIn(".mcp.json", data["changes"]["files"])
        self.assertNotIn(".env", data["changes"]["files"])
        self.assertEqual(data["changes"]["files"]["feature.py"], "added")
        self.assertLessEqual({"change.skip", "change.assertions", "change.gate", "change.dependencies",
                              "change.suppression"}, {i["id"] for i in data["issues"]})
        self.audit("--base", "HEAD", "--strict", expected=1)
        self.audit("--base", "nonexistent", expected=2)
        self.git("update-index", "--skip-worktree", "feature.py")
        self.audit("--changed-only", expected=2)

    def test_changed_only_keeps_blocking(self):
        self.put("sub/AGENTS.md", "[bad](absent.txt)")
        self.init()
        report = self.audit("--changed-only", expected=1)
        self.assertEqual(report["changes"]["files"], {})
        self.assertIn("ref.missing", {i["id"] for i in report["issues"]})

    def test_python_fixtures_are_not_active_skips(self):
        samples = 'fixture = "@unittest.skip(code)"\nsource = "x = 1 # noqa"\n'
        self.assertEqual(list(history.review_change("test_a.py", "", samples)), [])
        active = "@unittest.skip('temporary')\ndef test_it(): pass  # noqa: E704\n"
        self.assertEqual([i["id"] for i in history.review_change("test_a.py", "", active)],
                         ["change.skip", "change.suppression"])

    def test_subjects(self):
        self.init()
        self.git("commit", "--allow-empty", "-qm", "PRIVATE_MARKER")
        self.git("commit", "--allow-empty", "-qm", "feat(api)!: compatible test")
        args = ("--check", "--json")
        result = self.run_cli("commits", *args, "--base", "HEAD~2", expected=1)
        self.assertEqual(result["invalid_positions"], [2])
        self.run_cli("commits", *args, "--base", "HEAD~1")
        self.run_cli("commits", *args, "--base", "HEAD", expected=1)
        self.run_cli("commits", *args, "--message-file", self.put("msg", "fix: test\n\nPRIVATE_MARKER"))
        self.run_cli("commits", *args, "--message-file", self.put("msg", "PRIVATE_MARKER"), expected=1)
        self.run_cli("commits", *args, "--write", expected=2)

    def test_history_and_message_use_same_first_line(self):
        self.init()
        for message, expected in (("fix:\nPRIVATE_MARKER", 1), ("fix(api)!: first\nPRIVATE_MARKER", 0)):
            with self.subTest(expected=expected):
                self.git("commit", "--allow-empty", "-qm", message)
                opts = ("--check", "--json")
                local = self.run_cli("commits", *opts, "--message-file", self.put("msg", message), expected=expected)
                history_report = self.run_cli("commits", *opts, "--base", "HEAD~1", expected=expected)
                self.assertEqual(local, history_report)

    def test_multiline_dependency_boundaries(self):
        sample = ('[project]\ndependencies = [\n "pydantic[email]",  # ]\n'
                  ' "client @ https://example.invalid/a#sha256=PRIVATE_MARKER",\n "ruff==0.15"\n]\n')
        self.put("pyproject.toml", sample)
        self.init()
        self.put("pyproject.toml", sample.replace("# ]", "# updated comment"))
        self.audit("--strict", "--changed-only")
        for old, new in (("0.15", "0.16"), ("PRIVATE_MARKER", "updated")):
            with self.subTest(new=new):
                self.put("pyproject.toml", sample.replace(old, new))
                report = self.audit("--strict", "--changed-only", expected=1)
                self.assertIn("change.dependencies", [i["id"] for i in report["issues"]])

    def test_toml_non_dependency_text_and_incomplete_arrays(self):
        deps = '[project]\ndependencies = ["demo; python_version >= \\"3.10\\""]\n'
        doc = 'description = """\n[project.optional-dependencies]\ndev = ["not-a-dependency"]\n"""\n'
        self.assertEqual(list(history.review_change("pyproject.toml", deps, deps + doc)), [])
        for broken in ('dependencies = ["bad"', 'dependencies = ["bad]', 'dependencies = []]'):
            warnings = list(history.review_change("pyproject.toml", deps, "[project]\n" + broken))
            self.assertIn("change.dependencies", [i["id"] for i in warnings])

    def test_conditional_skips_and_real_comments(self):
        self.init()
        original = "def test_ok():\n    assert True\n"
        self.put("tests/test_example.py", "# @unittest.skip('temporary')\n" + original)
        self.audit("--strict", "--changed-only")
        for name in ("skipIf", "skipUnless"):
            body = f"import unittest\n@unittest.{name}(True, 'PRIVATE_MARKER')\n" + original
            self.put("tests/test_example.py", body)
            report = self.audit("--strict", "--changed-only", expected=1)
            self.assertEqual([i["id"] for i in report["issues"]], ["change.skip"])
        comment = "# assert x\n" + original
        self.assertEqual(list(history.review_change("test_a.py", comment, original)), [])
        self.assertEqual([i["id"] for i in history.review_change("test_a.py", "", "# noqa: E123\n")],
                         ["change.suppression"])

    def test_relocated_tests_cannot_hide_weakened_assertions(self):
        keep = "def test_keep():\n    assert value\n"
        move = "def test_move():\n    assert data\n    assert data.ok\n"
        self.put("tests/test_example.py", keep + move)
        self.init()
        self.put("tests/test_new.py", move)
        self.put("tests/test_example.py", keep)
        self.audit("--strict", "--changed-only")
        self.put("tests/test_example.py", keep.replace("assert value", "pass"))
        report = self.audit("--strict", "--changed-only", expected=1)
        self.assertIn("change.assertions", [i["id"] for i in report["issues"]])
        self.put("tests/test_example.py", keep)
        self.put("tests/test_new.py", move.replace("assert data.ok", "assert True"))
        report = self.audit("--strict", "--changed-only", expected=1)
        self.assertIn("change.assertions", [i["id"] for i in report["issues"]])

    def test_class_test_relocation_requires_a_new_copy_per_deletion(self):
        method = "    def test_moved(self):\n        self.assertTrue(value)\n"
        for source in ("a", "b"):
            self.put(f"tests/test_{source}.py", "import unittest\nclass Original(unittest.TestCase):\n" + method)
        self.init()
        for source in ("a", "b"):
            (self.root / f"tests/test_{source}.py").unlink()
        target = "from unittest import TestCase\nclass NewGroup(TestCase):\n" + method
        self.put("tests/test_new.py", target)
        self.put("tests/test_other.py", "class Helper:\n" + method)
        report = self.audit("--strict", "--changed-only", expected=1)
        self.assertIn("change.assertions", [i["id"] for i in report["issues"]])
        self.put("tests/test_other.py", "")
        self.audit("--strict", "--changed-only", expected=1)
        self.put("tests/test_other.py", target)
        self.audit("--strict", "--changed-only")

    def test_different_install(self):
        self.put("SKILL.md", "PRIVATE_MARKER")
        result = self.run_cli("doctor", "--check", "--json", expected=1)
        self.assertIn("SKILL.md", result["different"])
        self.assertIn("scripts/govern.py", result["missing"])
        self.assertIn("LICENSE", result["missing"])
        self.assertFalse(result["same_location"])

    def test_multi_stack_dependency_and_ci_bypass_changes(self):
        cases = (
            ("pyproject.toml", "[project]\ndependencies = ['a==1']\n",
             "[project]\ndependencies = ['a==1', 'PRIVATE_MARKER==2']\n", "change.dependencies"),
            ("requirements.txt", "click==8.0\n", "click==8.0\nPRIVATE_MARKER==1.0\n", "change.dependencies"),
            ("go.mod", "module demo\nrequire (\n\tgolang.org/x/sys v0.1.0\n)\n",
             "module demo\nrequire (\n\tgolang.org/x/sys v0.1.0\n\tPRIVATE_MARKER v1.0.0\n)\n", "change.dependencies"),
            ("Cargo.toml", "[dependencies]\nserde = '1'\n",
             "[dependencies]\nserde = '1'\nPRIVATE_MARKER = '2'\n", "change.dependencies"),
            ("pom.xml", "<dependencies></dependencies>",
             "<dependencies><dependency><artifactId>PRIVATE_MARKER</artifactId></dependency></dependencies>",
             "change.dependencies"),
            ("build.gradle.kts", "dependencies {\n}\n",
             'dependencies {\n    implementation("com.demo:PRIVATE_MARKER:1.0")\n}\n', "change.dependencies"),
            (".circleci/config.yml", "jobs:\n  t:\n    steps:\n      - run: pytest\n",
             "jobs:\n  t:\n    steps:\n      - run: pytest || true\n", "change.gate"),
            ("azure-pipelines.yml", "steps:\n  - script: pytest\n",
             "steps:\n  - script: pytest\n    continueOnError: true\n", "change.gate"),
        )
        for rel, old, new, expected_id in cases:
            with self.subTest(rel=rel):
                found = list(history.review_change(rel, old, new))
                self.assertIn(expected_id, [i["id"] for i in found])
                self.assertNotIn("PRIVATE_MARKER", json.dumps(found))

    def test_git_error_diagnostics_redacted(self):
        cases = (
            (subprocess.CalledProcessError(128, ["git"], stderr=b"fatal: detected dubious ownership in PRIVATE_MARKER"),
             "safe.directory"),
            (subprocess.CalledProcessError(128, ["git"], stderr=b"fatal: not a git repository PRIVATE_MARKER"),
             "Git 仓库"),
            (subprocess.CalledProcessError(128, ["git"], stderr=b"fatal: ambiguous argument PRIVATE_MARKER: unknown revision"),
             "基准引用"),
            (subprocess.TimeoutExpired(["git"], 30), "超时"),
        )
        for exc, expected in cases:
            with self.subTest(expected=expected):
                msg = history._git_error(exc)
                self.assertIn(expected, msg)
                self.assertNotIn("PRIVATE_MARKER", msg)
