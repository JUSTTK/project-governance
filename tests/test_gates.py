import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __package__:
    from .skill_modules import SCRIPTS, gates, inventory, rules
else:
    from skill_modules import SCRIPTS, gates, inventory, rules


class GateTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, rel, body):
        path = self.root / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="utf-8")

    def assess(self, evidence=None, **binding):
        inv = inventory.scan(self.root)
        data = gates.assess(self.root, inv, rules.inspect(self.root, inv), evidence, **binding)
        self.assertEqual([item["id"] for item in data], list(gates.GATES))
        return {item["id"]: item for item in data}

    def test_default_and_declared(self):
        self.file("tests/test_app.py", "raise RuntimeError('must never import')")
        self.file("nested/CODEOWNERS", "* @demo")
        self.file("SECURITY.md", "# Contacts")
        self.file(".changeset/config.json", "{}")
        self.assertTrue(all(item["level"] == 0 for item in self.assess().values()))
        self.file("AGENTS.md", "必须遵循 Conventional Commits。\n建议使用 pytest\n"
                  "<!-- pg-rule: gate.lint = required; expires=2001-01-01 -->\n"
                  "<!-- pg-rule: gate.architecture = required -->")
        data = self.assess()
        self.assertEqual(data["commit"]["level"], 1)
        self.assertEqual(data["architecture"]["declarations"], ["AGENTS.md"])
        self.assertEqual(data["tests"]["level"], 0)
        self.assertEqual(data["lint"]["level"], 0)

    def test_configured_not_executed(self):
        self.file("pyproject.toml", "[tool.ruff]\n[tool.importlinter]\n")
        self.file("web/package.json", json.dumps({"scripts": {
            "test:unit": "echo MUST_NOT_DISCLOSE", "type-check": "tsc", "lint:fix": "eslint --fix",
        }}))
        self.file(".github/CODEOWNERS", "* @team\n")
        self.file(".husky/commit-msg", "MUST_NOT_DISCLOSE")
        self.file("tools/.gitleaks.toml", "MUST_NOT_DISCLOSE")
        with patch.object(subprocess, "run", side_effect=AssertionError("unexpected command")):
            data = self.assess()
        self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))
        for gate in data.values():
            self.assertEqual(gate["level"], 2, gate)
            self.assertFalse(gate["external"])
            self.assertIsNone(gate["result"])
            self.assertIsNone(gate["enforced"])
        self.assertEqual(data["lint"]["configs"], ["pyproject.toml"])
        self.assertEqual(data["types"]["sources"], ["web/package.json"])

    def test_ci_heuristics_never_claim_a_run(self):
        path = ".github/workflows/ci.yml"
        self.file(path, """on: pull_request_target
permissions: write-all
jobs:
  checks:
    steps:
      - uses: actions/checkout@v4
      - name: pytest
        run: |
          # mypy .
          echo "mypy ."
          python -X utf8 -B -m unittest discover -s tests
          npm run lint || true # MUST_NOT_DISCLOSE
      - run: npx commitlint
      - run: lint-imports
      - run: pip-audit
""")
        data = self.assess()
        self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))
        self.assertEqual(data["types"]["level"], 0)
        for key in ("tests", "lint", "commit", "security", "architecture"):
            self.assertEqual(data[key]["ci_sources"], [path])
            self.assertEqual(data[key]["level"], 2)
        self.assertEqual(
            [(item["id"], item["line"]) for item in data["security"]["ci_review"]],
            [("ci.pull_request_target", 1), ("ci.write_all", 2), ("ci.action_tag", 6), ("ci.failure_ignored", 12)],
        )

    def test_pinned_action_and_quoted_command(self):
        self.file(".github/workflows/ci.yaml", "steps:\n  - uses: actions/checkout@" + "a" * 40 +
                  "\n  - run: echo 'pytest'\n  - run: python -m mypy src\n")
        data = self.assess()
        self.assertFalse(data["security"]["ci_review"])
        self.assertEqual(data["tests"]["level"], 0)
        self.assertEqual(data["types"]["level"], 2)
        with patch("gates.read", side_effect=OSError("MUST_NOT_DISCLOSE")):
            data = self.assess()
        self.assertEqual(data["security"]["ci_review"][0]["id"], "ci.unreadable")
        self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))

    def test_direct_python_entrypoints(self):
        path = ".github/workflows/verify.yml"
        self.file(path, "steps:\n  - run: python -X utf8 -B tests/run_checks.py\n"
                  "  - run: python3.12 scripts/govern.py commits . --check\n"
                  "  - run: python scripts/wrapper.py pytest\n")
        data = self.assess()
        self.assertEqual(data["tests"]["ci_sources"], [path])
        self.assertEqual(data["commit"]["ci_sources"], [path])
        self.assertIsNone(gates._command("python scripts/wrapper.py pytest"))
        self.assertIsNone(gates._command("python scripts/govern.py audit ."))

    def test_block_styles_preserve_command_boundaries(self):
        path = ".github/workflows/ci.yml"
        for style, expected in ((">", 0), (">-", 0), (">2-", 0), ("|", 2), ("|+", 2), ("|+2", 2)):
            with self.subTest(style=style):
                self.file(path, f"steps:\n  - run: {style} # comment\n      echo\n      pytest\n")
                self.assertEqual(self.assess()["tests"]["level"], expected)
        self.file(path, "steps:\n  - run: >\n      echo\n\n      pytest\n  - run: >-\n      ruff\n      check .\n")
        data = self.assess()
        self.assertEqual(data["tests"]["confidence"], "direct")
        self.assertEqual(data["lint"]["ci_sources"], [path])
        self.file(".gitlab-ci.yml", "job:\n  script: |\n    pytest\n    ruff check .\n  after_script:\n    - >\n      echo\n      mypy\n")
        data = self.assess()
        for key in ("tests", "lint"):
            self.assertIn(".gitlab-ci.yml", data[key]["ci_sources"])
        self.assertEqual(data["types"]["level"], 0)

    def test_quoted_commands_comments_and_unsupported_yaml(self):
        self.file(".github/workflows/check.yml", """steps:
  - run: "pytest" # || true
  - run: 'ruff check .' # --passWithNoTests
  - run: |
      echo '# ignored || true'
      mypy # || true
  - run: *MUST_NOT_DISCLOSE
  - name: |
      run: pip-audit
""")
        data = self.assess()
        for key in ("tests", "lint", "types"):
            self.assertEqual(data[key]["level"], 2)
        self.assertEqual(data["security"]["level"], 0)
        self.assertEqual([r["id"] for r in data["security"]["ci_review"]], ["ci.unverified"])
        self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))
        self.file(".github/workflows/check.yml", "steps:\n  - run: echo '#text' || true\n")
        self.assertEqual(self.assess()["security"]["ci_review"][0]["id"], "ci.failure_ignored")

    def test_github_event_order_and_quotes(self):
        path = ".github/workflows/test.yml"
        for trigger in ("on: [push, pull_request_target]", "on: ['pull_request_target', push]",
                        "on: [push,\n  pull_request_target,\n  pull_request]",
                        '"on": [push, "pull_request_target"] # comment', "on: 'pull_request_target'",
                        "on:\n  - push\n  - pull_request_target", "on:\n  pull_request_target:\n    branches: [main]"):
            with self.subTest(trigger=trigger):
                self.file(path, trigger + "\n")
                reviews = self.assess()["security"]["ci_review"]
                self.assertEqual([r["id"] for r in reviews], ["ci.pull_request_target"])
        self.file(path, "on: [push, pull_request] # pull_request_target\nname: pull_request_target\n")
        self.assertEqual(self.assess()["security"]["ci_review"], [])
        self.file(path, "on:\n  push:\n    branches:\n      - pull_request_target\n")
        self.assertEqual(self.assess()["security"]["ci_review"], [])

    def test_unverified_events_do_not_consume_later_steps(self):
        path = ".github/workflows/test.yml"
        for trigger in ("on: [push,\n  pull_request", "on: *MUST_NOT_DISCLOSE", "on: {push: {}}"):
            with self.subTest(trigger=trigger):
                self.file(path, trigger + "\nsteps:\n  - run: pytest\n")
                data = self.assess()
                self.assertEqual(data["security"]["ci_review"], [
                    {"id": "ci.unverified", "line": 1, "source": path},
                ])
                self.assertEqual(data["tests"]["ci_sources"], [path])
                self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))

    def test_escaped_quotes_and_folded_list_items(self):
        path = ".gitlab-ci.yml"
        self.file(path, r'''job:
  script:
    - >-
      echo "MUST_NOT_DISCLOSE \" || true"
      pytest
    - |2
      ruff check .
      mypy
''')
        data = self.assess()
        self.assertEqual(data["tests"]["level"], 0)
        self.assertEqual(data["security"]["ci_review"], [])
        for name in ("lint", "types"):
            self.assertEqual(data[name]["ci_sources"], [path])
        self.assertNotIn("MUST_NOT_DISCLOSE", json.dumps(data))
        self.file(path, 'job:\n  script:\n    - echo "A \\" B" || true\n')
        self.assertEqual(self.assess()["security"]["ci_review"], [
            {"id": "ci.failure_ignored", "line": 3, "source": path},
        ])

    def test_reported_execution_independent_of_outcome(self):
        data = self.assess({"schema_version": 1, "gates": {
            "tests": {"result": "failed", "enforced": True},
            "commit": {"result": "passed", "enforced": False},
            "ownership": {"result": "passed"},
        }})
        self.assertEqual(data["tests"]["level"], 4)
        self.assertEqual(data["tests"]["result"], "failed")
        self.assertTrue(data["tests"]["external"])
        self.assertEqual(data["commit"]["level"], 3)
        self.assertFalse(data["commit"]["enforced"])
        self.assertEqual(data["ownership"]["level"], 3)
        self.assertIsNone(data["ownership"]["enforced"])
        self.assertEqual(data["ownership"]["sources"], [])
        self.assertEqual(data["tests"]["confidence"], "reported")
        self.assertIsNone(data["tests"]["evidence_scope"])

    def test_bound_evidence_requires_matching_context_and_freshness(self):
        self.file("apps/web/README.md", "")
        now = datetime.now(timezone.utc).replace(microsecond=0)
        record = {
            "schema_version": 2, "commit_sha": "a" * 40, "scope": "apps/web",
            "provider": "github-actions", "run_id": "1147",
            "collected_at": (now - timedelta(minutes=2)).isoformat().replace("+00:00", "Z"),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
            "gates": {"tests": {"result": "failed", "enforced": True}},
        }
        context = {"evidence_commit": "a" * 40, "evidence_scope": "apps/web"}
        with patch.object(subprocess, "run", side_effect=AssertionError("unexpected command")):
            result = self.assess(record, **context)
        self.assertEqual(result["tests"]["confidence"], "bound")
        self.assertEqual(result["tests"]["evidence_scope"], "apps/web")
        self.assertEqual(result["tests"]["result"], "failed")
        self.assertEqual(result["tests"]["level"], 4)
        self.assertEqual(result["types"]["confidence"], "none")
        self.assertIsNone(result["types"]["evidence_scope"])
        root = dict(record, scope=".", commit_sha="c" * 64)
        self.assertEqual(self.assess(root, evidence_commit="c" * 64)["tests"]["evidence_scope"], ".")
        for changes in ({"commit_sha": "b" * 40}, {"scope": "."}, {"provider": ""},
                        {"run_id": "MUST_NOT_DISCLOSE\n"}, {"extra": "MUST_NOT_DISCLOSE"},
                        {"expires_at": now.isoformat()}, {"collected_at": record["expires_at"]},
                        {"collected_at": "not-a-date"}, {"expires_at": "2099-01-01T00:00:00"},
                        {"expires_at": "2099-02-30T00:00:00Z"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError) as caught:
                self.assess(dict(record, **changes), **context)
            self.assertNotIn("MUST_NOT_DISCLOSE", str(caught.exception))
        for bad_scope in ("", "/apps/web", "../", "apps/../apps/web", "absent", "apps/web/README.md"):
            with self.subTest(scope=bad_scope), self.assertRaises(ValueError):
                self.assess(dict(record, scope=bad_scope), evidence_commit="a" * 40, evidence_scope=bad_scope)
        with self.assertRaises(ValueError):
            self.assess(record)
        legacy = {"schema_version": 1, "gates": record["gates"]}
        for source in (None, legacy):
            for kwargs in ({"evidence_scope": "."}, {"evidence_commit": "a" * 40}):
                with self.subTest(source=source, binding=kwargs), self.assertRaises(ValueError):
                    self.assess(source, **kwargs)

    def test_evidence_validity_interval_boundaries(self):
        now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        record = {
            "schema_version": 2, "commit_sha": "a" * 64, "scope": ".",
            "provider": "ci", "run_id": "run-1",
            "collected_at": "2030-01-01T00:00:00.000Z",
            "expires_at": "2030-01-01T00:00:00.000001+00:00",
            "gates": {"tests": {"result": "passed"}},
        }
        with patch.object(gates, "datetime", wraps=datetime) as clock:
            clock.now.return_value = now
            self.assertEqual(self.assess(record, evidence_commit="A" * 64)["tests"]["confidence"], "bound")
            for delta in (-1, 1):
                clock.now.return_value = now + timedelta(microseconds=delta)
                with self.subTest(delta=delta), self.assertRaises(ValueError):
                    self.assess(record, evidence_commit="a" * 64)

    def test_bound_evidence_cli(self):
        self.file("web/package.json", "{}")
        now = datetime.now(timezone.utc)
        report = self.root / "evidence.json"
        record = {
            "schema_version": 2, "commit_sha": "b" * 40, "scope": "web",
            "provider": "github-actions", "run_id": "MUST_NOT_DISCLOSE",
            "collected_at": (now - timedelta(minutes=2)).isoformat(),
            "expires_at": (now + timedelta(hours=1)).isoformat(),
            "gates": {"tests": {"result": "passed", "enforced": True}},
        }
        command = [sys.executable, "-X", "utf8", "-B", str(SCRIPTS / "govern.py"), "audit",
                   str(self.root), "--json", "--check", "--evidence", str(report)]
        for expected, commit, scope, outcome in (
            (0, "b" * 40, "web", "passed"), (1, "b" * 40, "web", "failed"),
            (2, "a" * 40, "web", "passed"), (2, "b" * 40, ".", "passed"),
        ):
            with self.subTest(expected=expected, scope=scope, outcome=outcome):
                record["gates"]["tests"]["result"] = outcome
                self.file(report.name, json.dumps(record))
                result = subprocess.run([*command, "--evidence-commit", commit, "--evidence-scope", scope],
                                        capture_output=True, encoding="utf-8", timeout=20)
                self.assertNotIn("MUST_NOT_DISCLOSE", result.stderr + result.stdout)
                self.assertEqual(result.returncode, expected)
                if expected == 2:
                    self.assertFalse(result.stdout)
                    continue
                data = json.loads(result.stdout)
                gate = next(item for item in data["gates"] if item["id"] == "tests")
                self.assertEqual((gate["level"], gate["confidence"], gate["evidence_scope"]), (4, "bound", "web"))
                self.assertEqual("gate.failed" in [i["id"] for i in data["issues"]], outcome == "failed")
        self.file(report.name, json.dumps(dict(record, gates={"tests": {"result": "passed", "enforced": True}})))
        command.remove("--json")
        for lang, label in (("zh", "外部证据范围"), ("en", "Evidence scope")):
            with self.subTest(lang=lang):
                result = subprocess.run([*command, "--lang", lang, "--evidence-commit", "b" * 40,
                                         "--evidence-scope", "web"], capture_output=True, encoding="utf-8", timeout=20)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout.count(label + " `web`"), 1)
                self.assertNotIn("MUST_NOT_DISCLOSE", result.stderr + result.stdout)

    def test_multi_ci_platforms(self):
        self.file(".gitlab-ci.yml", """stages: [test]
unit:
  allow_failure: true
  script:
    - pytest tests/
    - ruff check .
""")
        self.file(".circleci/config.yml", """jobs:
  build:
    steps:
      - run:
          name: typecheck
          command: mypy scripts
""")
        self.file("azure-pipelines.yml", """steps:
  - script: npm run security
    continueOnError: true
""")
        self.file("bitbucket-pipelines.yml", """pipelines:
  default:
    - step:
        script:
          - lint-imports
""")
        self.file("Jenkinsfile", """pipeline {
  stages {
    stage('Commit') {
      steps {
        sh 'npx commitlint --from HEAD~1'
      }
    }
  }
}
""")
        data = self.assess()
        self.assertEqual(data["tests"]["ci_sources"], [".gitlab-ci.yml"])
        self.assertEqual(data["lint"]["ci_sources"], [".gitlab-ci.yml"])
        self.assertEqual(data["types"]["ci_sources"], [".circleci/config.yml"])
        self.assertEqual(data["security"]["ci_sources"], ["azure-pipelines.yml"])
        self.assertEqual(data["architecture"]["ci_sources"], ["bitbucket-pipelines.yml"])
        self.assertEqual(data["commit"]["ci_sources"], ["Jenkinsfile"])
        reviews = {(item["source"], item["id"]) for item in data["security"]["ci_review"]}
        self.assertIn((".gitlab-ci.yml", "ci.failure_ignored"), reviews)
        self.assertIn(("azure-pipelines.yml", "ci.failure_ignored"), reviews)

    def test_invalid_evidence_redacted(self):
        for record in ({"result": "MUST_NOT_DISCLOSE"}, {"result": []}, {"enforced": True},
                       {"result": "passed", "logs": "MUST_NOT_DISCLOSE"}, {"result": "failed", "enforced": 1}):
            with self.subTest(record=record), self.assertRaises(ValueError) as caught:
                self.assess({"schema_version": 1, "gates": {"lint": record}})
            self.assertNotIn("MUST_NOT_DISCLOSE", str(caught.exception))
        for evidence in ([], {}, {"schema_version": 1, "gates": {}},
                         {"schema_version": True, "gates": {"tests": {"result": "passed"}}},
                         {"schema_version": 1, "gates": {"other": {"result": "passed"}}}):
            with self.subTest(evidence=evidence), self.assertRaises(ValueError):
                self.assess(evidence)
