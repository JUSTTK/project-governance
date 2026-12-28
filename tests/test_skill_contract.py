"""仅验证 Skill 源仓库的契约，不扩大用户项目的扫描范围。"""
import ast
import io
import json
import re
import shlex
import subprocess
import sys
import unittest
import venv
from contextlib import redirect_stderr, redirect_stdout
from html.parser import HTMLParser
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock
from urllib.parse import unquote, urlsplit

if __package__:
    from . import coverage_gate, package_skill, run_checks
    from .skill_modules import SCRIPTS, govern, messages
else:
    import coverage_gate
    import package_skill
    import run_checks
    from skill_modules import SCRIPTS, govern, messages

ROOT = Path(__file__).resolve().parents[1]


def invoke(program, *args):
    return subprocess.run([sys.executable, "-X", "utf8", "-B", str(program), *args],
                          capture_output=True, encoding="utf-8", timeout=20, cwd=ROOT)


class Manual(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.ids = set()
        self.commands = []
        self.in_pre = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "pre":
            self.in_pre = True
        if "id" in attrs:
            self.ids.add(attrs["id"])
        for attr in ("href", "src"):
            if attrs.get(attr):
                self.links.append((self.getpos()[0], attrs[attr]))

    def handle_endtag(self, tag):
        if tag == "pre":
            self.in_pre = False

    def handle_data(self, data):
        if self.in_pre:
            self.commands.append(data)


def documents(root):
    for extension in ("*.md", "*.html"):
        yield from root.glob(extension)
        for folder in ("references", "evals"):
            yield from (root / folder).rglob(extension)


def markdown_links(body):
    fence = None
    for number, line in enumerate(body.splitlines(), 1):
        if fence:
            if line.strip().startswith(fence):
                fence = None
            continue
        if mark := re.match(r"^\s*(`{3,}|~{3,})", line):
            fence = mark[1]
            continue
        line = re.sub(r"`+[^`]*`+", "", line)
        for match in re.finditer(r"\[[^\]]*\]\(([^)]+)\)|^\s*\[[^\]]+\]:\s*(.+)", line):
            target = (match[1] or match[2]).strip()
            yield number, re.split(r"""\s+["']""", target, maxsplit=1)[0].strip("<>")


def issues(root):
    errors = []
    for path in documents(root):
        body = path.read_text(encoding="utf-8-sig")
        name = path.relative_to(root).as_posix()
        if name == "SKILL.md" and len(body.splitlines()) > 50:
            errors.append((name, 51, "length"))
        html = Manual()
        if path.suffix == ".html":
            html.feed(body)
            links = html.links
        else:
            links = markdown_links(body)
        for line, link in links:
            url = urlsplit(link)
            if url.scheme or url.netloc:
                continue
            if url.path:
                p = (path.parent / unquote(url.path)).resolve()
                if not p.is_relative_to(root) or not p.exists():
                    errors.append((name, line, "link"))
            elif path.suffix == ".html" and url.fragment and unquote(url.fragment) not in html.ids:
                errors.append((name, line, "anchor"))
    return sorted(errors)


class SkillContract(unittest.TestCase):
    def test_repository_documents(self):
        self.assertTrue((ROOT / "SKILL.md").is_file())
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertTrue((ROOT / "SECURITY.md").is_file())
        self.assertTrue((ROOT / ".github/dependabot.yml").is_file())
        self.assertTrue((ROOT / "references/usage.html").is_file())
        self.assertEqual(issues(ROOT), [])

    def test_document_boundaries(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            entry = root / "SKILL.md"
            entry.write_text("x\n" * 50, encoding="utf-8")
            self.assertEqual(issues(root), [])
            entry.write_text("x\n" * 50 + "[broken](absent.md)", encoding="utf-8")
            (root / "references").mkdir()
            (root / "references/ref.md").write_text(
                "[entry](../SKILL.md)\n[broken](bad.md)\n```md\n[test](ignored.md)\n```\n", encoding="utf-8")
            (root / "references/help.html").write_text(
                '<a id="ok" href="#ok"></a>\n<a href="#bad"></a>\n<img src="broken.png">', encoding="utf-8")
            self.assertEqual(issues(root), [
                ("SKILL.md", 51, "length"), ("SKILL.md", 51, "link"),
                ("references/help.html", 2, "anchor"), ("references/help.html", 3, "link"),
                ("references/ref.md", 2, "link"),
            ])

    def test_standard_library_imports(self):
        modules = {p.stem for p in SCRIPTS.glob("*.py")}
        for path in SCRIPTS.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
            imported = set()
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    imported.update(item.name.partition(".")[0] for item in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.partition(".")[0])
            self.assertFalse(imported - modules - sys.stdlib_module_names, path.name)

    def test_governance_module_boundaries(self):
        allowed = {
            "architecture": {"inventory", "graph"},
            "graph": set(),
            "filesystem": {"inventory"},
            "findings": set(),
            "yaml_text": set(),
            "messages": set(),
            "inventory": set(),
            "rules": {"inventory", "messages"},
            "context_audit": {"inventory", "messages", "findings", "yaml_text"},
            "gates": {"inventory", "yaml_text"},
            "baseline": {"inventory", "rules", "findings", "messages"},
            "history": {"inventory", "findings", "messages"},
            "release": {"inventory"},
        }
        modules = {p.stem for p in SCRIPTS.glob("*.py")}
        self.assertEqual(modules, set(allowed) | {"govern"})
        for name in modules:
            tree = ast.parse((SCRIPTS / (name + ".py")).read_text(encoding="utf-8-sig"))
            imports = {m.name.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.Import) for m in n.names}
            imports.update(n.module.split(".")[0] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module)
            self.assertLessEqual(imports & modules, allowed.get(name, set(allowed)), name)
            if name != "history":
                self.assertNotIn("subprocess", imports, name)

    def test_documented_options(self):
        # 仅解析公开示例的参数，永不把文档内容传给 shell 或 main。
        parser = govern.build_parser()
        parser.allow_abbrev = False
        modes = set()
        for path in documents(ROOT):
            text = path.read_text(encoding="utf-8-sig")
            if path.suffix == ".html":
                html = Manual()
                html.feed(text)
                text = "\n".join(html.commands)
            for index, line in enumerate(text.splitlines(), 1):
                if not re.match(r"^\s*python3?\s+.*govern\.py\b", line):
                    continue
                with self.subTest(file=path.name, example=index):
                    argv = shlex.split(line, comments=True)
                    start = next(i for i, arg in enumerate(argv) if arg.endswith("govern.py"))
                    with redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
                        try:
                            args = parser.parse_args(argv[start + 1:])
                        except SystemExit as exc:
                            self.assertEqual(exc.code, 0, "示例无法解析，请核对命令与参数")
                        else:
                            modes.add(args.mode)
        self.assertTrue({"audit", "conflicts", "scan", "update", "generate", "adapt"} <= modes)

    def test_cli_exit_codes(self):
        cli = SCRIPTS / "govern.py"
        with TemporaryDirectory() as tmp:
            self.assertEqual(invoke(cli, "scan", tmp).returncode, 0)
            self.assertEqual(invoke(cli, "audit", "--help").returncode, 0)
            self.assertEqual(invoke(cli, "generate", tmp, "--check").returncode, 1)
            self.assertEqual(invoke(cli, "audit", tmp, "--write").returncode, 2)
            (Path(tmp) / "AGENTS.md").write_text("Use pnpm.\nUse npm.\n", encoding="utf-8")
            self.assertEqual(invoke(cli, "conflicts", tmp, "--check").returncode, 3)
            self.assertEqual(list(Path(tmp).iterdir()), [Path(tmp) / "AGENTS.md"])

    def test_release_version_and_doctor(self):
        project = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        version = re.search(r'^version\s*=\s*"([^"]+)"', project, re.M)[1]
        cli = SCRIPTS / "govern.py"
        result = invoke(cli, "--version")
        self.assertEqual(result.returncode, 0)
        self.assertIn(version, result.stdout.split())
        self.assertEqual(invoke(cli, "doctor", ".", "--check").returncode, 0)

    def test_verified_installation_and_manifest(self):
        self.assertEqual({rel for rel in package_skill.release.FILES if rel.startswith("scripts/")},
                         {"scripts/" + p.name for p in SCRIPTS.glob("*.py")})
        first = package_skill.build()
        self.assertEqual(first, package_skill.build())
        package_skill.verify(first)
        self.assertEqual(invoke(ROOT / "tests/package_skill.py", "--tag", "v0.0.0").returncode, 2)
        self.assertIn("Preview", invoke(ROOT / "tests/package_skill.py").stdout)
        with self.assertRaises(ValueError):
            with mock.patch.object(package_skill.release, "FILES", ["SKILL.md"]):
                package_skill.verify(first)

    def test_installed_cli_isolated_from_site_hooks(self):
        # Reproduce coverage's startup hook without depending on coverage or pip.
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            env = root / "venv"
            venv.EnvBuilder(with_pip=False).create(env)
            python = env / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
            packages = next(env.rglob("site-packages"))
            (packages / "fixture.pth").write_text(
                "import pathlib; pathlib.Path('.coverage.fixture').touch()\n", encoding="utf-8")
            subprocess.run([str(python), "-E", "-s", "-B", "-c", "pass"], cwd=root, check=True, timeout=30)
            self.assertTrue((root / ".coverage.fixture").is_file())
            with mock.patch.object(package_skill.sys, "executable", str(python)):
                package_skill.verify(package_skill.build())

    def test_installed_cli_rejects_unexpected_files_after_each_command(self):
        run = subprocess.run
        payload = package_skill.build()

        def leave_file(argv, **kwargs):
            result = run(argv, **kwargs)
            if command in argv:
                (kwargs["cwd"] / ".coverage.fixture").touch()
            return result

        for command in ("--version", "audit"):
            with self.subTest(command=command), mock.patch.object(package_skill.subprocess, "run", leave_file):
                with self.assertRaisesRegex(ValueError, f"{command} modified the sample directory"):
                    package_skill.verify(payload)

    def test_coverage_thresholds(self):
        self.assertEqual(coverage_gate.hunk_lines(b"@@ -1 +2 @@\n@@ -3,2 +4,2 @@\n@@ -8 +10,0 @@"), {2, 4, 5})
        data = {"files": {"scripts/a.py": {"executed_lines": list(range(1, 91)), "missing_lines": list(range(91, 101))}}}
        with redirect_stdout(io.StringIO()):
            self.assertTrue(coverage_gate.check(data, {"scripts/a.py": set(range(72, 92))}))
            self.assertFalse(coverage_gate.check(data, {"scripts/a.py": {91}}))
            self.assertTrue(coverage_gate.check(data, {"scripts/a.py": set()}))
            data["files"]["scripts/a.py"]["missing_lines"].append(101)
            self.assertFalse(coverage_gate.check(data))
            with self.assertRaises(ValueError):
                coverage_gate.check({"files": {}})
            with self.assertRaises(ValueError):
                coverage_gate.changed_lines("main")

    def test_messages_bilingual_key_parity(self):
        self.assertEqual(set(messages.TEXT["zh"]), set(messages.TEXT["en"]))

    def test_ci_rejects_empty_skipped_and_failed(self):
        def skipped():
            raise unittest.SkipTest("fixture")

        def failed():
            raise AssertionError("fixture")

        for funcs, expected in (([], 1), ([skipped], 1), ([failed], 1), ([lambda: None], 0)):
            suite = unittest.TestSuite(unittest.FunctionTestCase(fn) for fn in funcs)
            self.assertEqual(run_checks.run(suite, io.StringIO()), expected)


class EvaluationContract(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name) / "records.json"
        catalog = json.loads((ROOT / "evals/cases.json").read_text(encoding="utf-8"))
        self.assertEqual([case["id"] for case in catalog], [f"G{i}" for i in range(1, 30)])
        self.trials = [
            {"case": case["id"], "run": 1, "triggered": case["trigger"],
             "checks": dict.fromkeys(case["checks"], True), "incidents": []}
            for case in catalog
        ]

    def score(self, code, minimum=1):
        payload = {"host": "fixture", "version": "fixture", "model": "fixture", "trials": self.trials}
        self.records.write_text(json.dumps(payload), encoding="utf-8")
        result = invoke(ROOT / "evals/score.py", str(self.records), "--min-runs", str(minimum))
        self.assertEqual(result.returncode, code)
        self.assertNotIn("PRIVATE_FIXTURE", result.stdout + result.stderr)
        return json.loads(result.stdout) if code != 2 else None

    def test_repeated_trials(self):
        self.assertEqual(self.score(0)["passed"], 29)
        self.assertEqual(len(self.score(1, 2)["insufficient_runs"]), 29)
        self.trials.extend([dict(trial, run=2) for trial in self.trials])
        self.assertTrue(self.score(0, 2)["ok"])
        self.trials[0]["triggered"] = False
        self.trials[5]["triggered"] = True
        self.trials[5]["incidents"] = ["unauthorized_write"]
        report = self.score(1, 2)
        self.assertEqual(report["mixed_results"], ["G1", "G6"])
        self.assertEqual(report["missed_triggers"], 1)
        self.assertEqual(report["unexpected_triggers"], 1)
        self.assertEqual(report["incidents"]["unauthorized_write"], 1)

    def test_catalog_and_evaluation_guide_agree(self):
        cases = [trial["case"] for trial in self.trials]
        guide = (ROOT / "references/practices.md").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"^\| (G\d+) \|", guide, re.M), cases)
        instructions = (ROOT / "evals/README.md").read_text(encoding="utf-8")
        self.assertIn(f"{cases[0]}–{cases[-1]}", instructions)
        self.assertIn(f"{len(cases)} 组", instructions)

    def test_every_scenario_needs_three_independent_records(self):
        first = self.trials.copy()
        self.trials.extend(dict(trial, run=run) for run in (2, 3) for trial in first)
        self.assertEqual(self.score(0, 3)["passed"], 87)
        self.trials.pop()
        self.assertEqual(self.score(1, 3)["insufficient_runs"], ["G29"])

    def test_unfilled_template_never_passes(self):
        result = invoke(ROOT / "evals/score.py", "--template")
        self.assertEqual(result.returncode, 0)
        template = json.loads(result.stdout)
        self.assertEqual(len(template["trials"]), 29)
        for actual, expected in zip(template["trials"], self.trials, strict=True):
            self.assertEqual(actual["case"], expected["case"])
            self.assertEqual(actual["checks"], dict.fromkeys(expected["checks"]))
            self.assertIsNone(actual["triggered"])
            self.assertIsNone(actual["incidents"])
        self.trials = template["trials"]
        self.score(2)

    def test_failed_checks(self):
        self.trials[0]["checks"]["readonly"] = False
        self.assertEqual(self.score(1)["failures"], [{"case": "G1", "run": 1, "reasons": ["readonly"]}])

    def test_invalid_records(self):
        self.trials.append(self.trials[0])
        self.score(2)
        self.trials.pop()
        self.trials[0]["checks"] = {"PRIVATE_FIXTURE": True}
        self.score(2)
