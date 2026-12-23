import json
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __package__:
    from .skill_modules import gates, inventory, rules
else:
    from skill_modules import gates, inventory, rules


class GateTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, rel, body):
        path = self.root / rel
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(body, encoding="utf-8")

    def assess(self, evidence=None):
        inv = inventory.scan(self.root)
        data = gates.assess(self.root, inv, rules.inspect(self.root, inv), evidence)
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
