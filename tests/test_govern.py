"""核心扫描、模板生成、更新、适配与写入安全回归测试。"""
import errno
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import mock

if __package__:
    from .skill_modules import SCRIPTS, filesystem, govern
else:
    from skill_modules import SCRIPTS, filesystem, govern

ENTRY = SCRIPTS / "govern.py"


class Cases(unittest.TestCase):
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

    def test_polyglot(self):
        self.file("pnpm-lock.yaml")
        stacks = {
            "admin": ("package.json", '{"dependencies":{"vue":"^3"}}', "tests/admin.test.ts", "Vue"),
            "app": ("package.json", '{"dependencies":{"react":"18"},"scripts":{"test":"vitest run"}}', "App.test.tsx", "React"),
            "server": ("go.mod", "module acme", "x_test.go", "Go"),
            "business": ("pom.xml", "<project/>", "src/test/java/PriceTest.java", "Java"),
            "mobile": ("build.gradle.kts", "", "src/test/kotlin/CartSpec.kt", "Kotlin"),
            "engine": ("Cargo.toml", "[package]\nname='engine'", "tests/smoke.rs", "Rust"),
            "firmware": ("Makefile", "all:", "driver_test.c", "C"),
            "native": ("CMakeLists.txt", "project(native LANGUAGES CXX)", "tests/codec_unittest.cc", "C++"),
            "jobs": ("pyproject.toml", "[project]", "tests/test_worker.py", "Python"),
        }
        for key, (manifest, body, test, _label) in stacks.items():
            self.file(key + "/" + manifest, body)
            self.file(key + "/" + test)
        self.file("node_modules/ignored/package.json", "{}")
        self.file(".env", "NEVER-OUTPUT")
        self.file(".github/workflows/main.yml", "name: ci\n")
        self.file("native/build/copy/CMakeLists.txt")
        inv = json.loads(self.cli("scan"))
        self.assertEqual(set(inv["modules"]), set(stacks))
        self.assertEqual(inv["ci"], [".github/workflows/main.yml"])
        self.assertIn("ci_sha256", inv)
        for name, (*_, label) in stacks.items():
            self.assertIn(label, inv["modules"][name]["stacks"])
            self.assertEqual(inv["modules"][name]["test_count"], 1)
        self.assertEqual(inv["modules"]["app"]["manager"], "pnpm")
        self.cli("generate", "--write")
        self.cli("generate", "--check")
        self.cli("update", "--check")
        for f in ("AGENTS.md", "CONSTRAINTS.md"):
            body = (self.root / f).read_text(encoding="utf8")
            for *_, label in stacks.values():
                self.assertIn(label, body)
            self.assertNotIn("NEVER-OUTPUT", body)

    def test_gradle_kts_without_kotlin_sources(self):
        self.file("build.gradle.kts", "")
        self.file("src/main/java/App.java", "class App {}")
        self.file("src/it/java/AppIT.java", "class AppIT {}")
        mod = json.loads(self.cli("scan"))["modules"]["."]
        self.assertIn("Java", mod["stacks"])
        self.assertNotIn("Kotlin", mod["stacks"])
        self.assertEqual(mod["test_count"], 1)

    def test_c_only(self):
        self.file("include/codec.h")
        self.file("main.c")
        self.file("test_codec.c")
        self.file("codec_test.c")
        self.file(".github/skills/project-governance/scripts/inventory.py")
        self.file(".devin/skills/project-governance/scripts/inventory.py")
        mod = json.loads(self.cli("scan"))["modules"]["."]
        self.assertEqual(mod["stacks"], ["C"])
        self.assertEqual(mod["test_count"], 2)
        self.assertIn("指针所有权", self.cli("audit"))
        self.cli("generate", "--write")
        qa = (self.root / "CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("指针所有权", qa)
        self.assertNotIn("C++", qa)
        self.cli("update", "--check")

    def test_c_mixed(self):
        self.file("CMakeLists.txt", "project(X LANGUAGES C CXX)")
        self.file("src/parse.c")
        self.file("src/bridge.cpp")
        mod = json.loads(self.cli("scan"))["modules"]["."]
        self.assertEqual(mod["stacks"], ["C", "C++", "CMake"])
        self.assertIn("跨边界", self.cli("audit"))
        self.assertIn("链接约定", self.cli("generate"))

    def test_uppercase_extension(self):
        self.file("legacy.C")
        self.assertEqual(json.loads(self.cli("scan"))["modules"]["."]["stacks"], ["C++"])

    def test_header_only(self):
        self.file("CMakeLists.txt")
        self.file("shared.h")
        self.assertEqual(json.loads(self.cli("scan"))["modules"]["."]["stacks"], ["CMake"])

    def test_make_subproject(self):
        self.file("package.json", '{"dependencies":{"vue":"3"}}')
        self.file("nvr/Makefile")
        self.file("nvr/src/core.c")
        self.file("nvr/extra.ts")
        inv = json.loads(self.cli("scan"))
        self.assertEqual(inv["modules"]["nvr"]["stacks"], ["C"])
        self.assertIn("TS", inv["modules"]["."]["sources"])
        self.assertNotIn("C", inv["modules"]["."]["stacks"])

    def test_semantic_scripts_and_swallow(self):
        self.file("pnpm-lock.yaml")
        self.file("package.json", json.dumps({
            "scripts": {
                "dev": "vite",
                "test:watch": "vitest",
                "lint:fix": "biome check --write",
                "lint:check": "biome check .",
                "test:integration": "vitest run || true",
                "test:unit": "jest --passWithNoTests SECRET_TOKEN",
                "knip": "knip",
            }
        }))
        inv = json.loads(self.cli("scan"))
        scripts = inv["modules"]["."]["scripts"]
        self.assertEqual(scripts, ["knip", "lint:check", "test:integration", "test:unit"])
        notes_text = "\n".join(inv["notes"])
        self.assertIn("test:integration", notes_text)
        self.assertIn("test:unit", notes_text)
        self.assertNotIn("SECRET_TOKEN", json.dumps(inv))

    def test_unmanaged(self):
        a = self.file("AGENTS.md", "\ufeff# 已有\r\n手写内容\r\n")
        self.file("go.mod")
        old = a.read_bytes()
        self.cli("generate")
        self.assertEqual(len(list(self.root.iterdir())), 2)
        self.cli("generate", "--write")
        self.assertEqual(a.read_bytes(), old)
        self.cli("update", "--adopt", "--write")
        self.assertTrue(a.read_bytes().startswith(old))
        a.write_bytes(a.read_bytes() + b"outside\r\n")
        self.file("ARCHITECTURE.md")
        self.cli("update", "--check", rc=1)
        self.cli("update", "--write")
        self.assertTrue(a.read_bytes().endswith(b"outside\r\n"))
        self.assertNotIn(b"\n", a.read_bytes().replace(b"\r\n", b""))
        self.cli("update", "--check")

    def test_tampering(self):
        self.cli("generate", "--write")
        a = self.root / "AGENTS.md"
        q = self.root / "CONSTRAINTS.md"
        keep = a.read_bytes()
        self.file("src/AGENTS.md")
        before = q.read_bytes().replace(b"## ", b"## changed ")
        q.write_bytes(before)
        out = self.cli("update", "--write", rc=2)
        self.assertIn("有人工改动", out)
        self.assertNotIn("有人工作改动", out)
        self.assertEqual(q.read_bytes(), before)
        self.assertEqual(a.read_bytes(), keep)
        q.write_bytes(before.replace(b"project-governance:end", b"broken"))
        self.cli("generate", "--write", rc=2)

    def test_same_name_script(self):
        self.file("package.json", '{"scripts":{"test":"vitest run"}}')
        self.file("package-lock.json")
        self.cli("generate", "--write")
        self.file("package.json", '{"scripts":{"test":"jest"}}')
        preview = self.cli("update", "--check", rc=1)
        self.assertIn("CONSTRAINTS.md", preview)
        self.assertNotIn("jest", preview)
        self.assertNotIn("vitest run", preview)
        self.cli("update", "--write")
        self.cli("update", "--check")
        self.file("package.json", '{"scripts":{"dev":"start","test":"jest"}}')
        self.cli("update", "--check")

    def test_ci_and_config_drift(self):
        self.file(".github/workflows/ci.yml", "name: ci\njobs:\n  test:\n    runs-on: ubuntu-latest\n")
        self.file("pyproject.toml", "[project]\nname='demo'\n[tool.ruff]\nline-length = 100\n")
        self.file("native/CMakeLists.txt", "project(native LANGUAGES CXX)\n")
        self.file("native/CMakePresets.json", json.dumps({
            "version": 3,
            "configurePresets": [{"name": "linux-debug"}],
            "testPresets": [{"name": "unit"}],
        }))
        self.cli("generate", "--write")
        self.cli("audit", "--check")
        self.file(".github/workflows/ci.yml", "name: ci\r\njobs:\r\n  test:\r\n    runs-on: ubuntu-latest\r\n")
        self.cli("audit", "--check")
        self.file(".github/workflows/ci.yml", "name: ci\njobs:\n  test:\n    continue-on-error: true\n")
        self.assertIn("doc.drift", {i["id"] for i in self.audit("--check", rc=1)["issues"]})
        self.cli("update", "--write")
        self.cli("audit", "--check")
        self.file("pyproject.toml", "[project]\r\nname='demo'\r\n[tool.ruff]\r\nline-length = 100\r\n")
        self.cli("audit", "--check")
        self.file("pyproject.toml", "[project]\nname='demo'\n[tool.ruff]\nline-length = 120\n")
        self.cli("update", "--check", rc=1)
        self.cli("update", "--write")
        self.cli("audit", "--check")
        self.file("native/CMakePresets.json", json.dumps({
            "version": 3,
            "configurePresets": [{"name": "linux-release"}],
        }))
        self.cli("update", "--check", rc=1)
        self.cli("update", "--write")
        qa = (self.root / "CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("linux-release", qa)
        self.cli("audit", "--check")

    def test_drift(self):
        self.file("package-lock.json")
        self.file("package.json", '{"scripts":{"lint":"NEVER-OUTPUT"}}')
        self.cli("generate", "--write")
        self.file("package.json", '{"scripts":{"check:type":"NEVER-OUTPUT"}}')
        self.cli("update", "--check", rc=1)
        self.assertIn("CONSTRAINTS.md", self.cli("audit"))
        self.cli("update", "--write")
        body = (self.root / "CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("npm run check:type", body)
        self.assertNotIn("npm run lint", body)
        self.assertNotIn("NEVER-OUTPUT", body)
        self.cli("update", "--check")

    def test_bilingual_lang_auto_and_en(self):
        self.file("README.md", "# Demo Project\n\nThis repository uses Python and TypeScript for backend services. "
                  "Maintained by 张三.\n")
        self.file("package-lock.json")
        self.file("package.json", '{"scripts":{"test":"vitest run"}}')
        self.assertEqual(govern.detect_lang(self.root), "en")
        self.cli("generate", "--write")
        agents = (self.root / "AGENTS.md").read_text(encoding="utf8")
        constraints = (self.root / "CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("## Project Entrypoint", agents)
        self.assertIn("## Quality Verification Basis", constraints)
        self.assertIn("Candidate commands `npm run test`", constraints)
        self.assertIn("Never silently skip tests, weaken or rewrite existing assertions", constraints)
        self.cli("audit", "--check")
        self.cli("adapt", "--targets", "copilot", "--write")
        copilot = (self.root / ".github/copilot-instructions.md").read_text(encoding="utf8")
        self.assertIn("Read the repository root [AGENTS.md](../AGENTS.md)", copilot)
        self.file("AGENTS.md", "Never use npm.\n")
        self.cli("generate", "--only", "constraints", "--lang", "en", "--write", rc=3)
        self.cli("scan", "--lang", "en", rc=2)
        self.file("AGENTS.md", "根规则\n")
        self.assertEqual(govern.detect_lang(self.root), "zh")

    def test_adapt(self):
        self.cli("adapt", "--targets", "claude", rc=2)
        self.file("AGENTS.md", "手动规则")
        c = self.file("CLAUDE.md", "existing")
        args = ("adapt", "--targets", "claude,codex,cursor,windsurf,copilot,gemini,opencode")
        self.cli(*args)
        self.assertEqual(len(list(self.root.iterdir())), 2)
        self.cli(*args, "--write")
        self.assertEqual(c.read_bytes(), b"existing")
        self.assertEqual((self.root / "GEMINI.md").read_bytes(), b"@./AGENTS.md\n")
        self.assertIn("../AGENTS.md", (self.root / ".github/copilot-instructions.md").read_text(encoding="utf8"))
        self.cli(*args, "--check")
        self.cli("adapt", "--targets", "../malicious", "--write", rc=2)

    def test_nested(self):
        self.file("web/AGENTS.md", "keep")
        self.file("web/package.json", '{"scripts":{"test":"echo stub"}}')
        self.file("web/src/App.vue")
        self.file("web/yarn.lock")
        self.file("pnpm-lock.yaml")
        inv = json.loads(self.cli("scan"))
        self.assertEqual(inv["modules"]["web"]["manager"], "yarn")
        self.assertTrue(any("test" in line for line in inv["notes"]))
        self.cli("generate", "--write")
        self.assertIn("web/AGENTS.md", (self.root / "AGENTS.md").read_text(encoding="utf8"))
        self.assertEqual((self.root / "web/AGENTS.md").read_bytes(), b"keep")

    def test_nondestructive_adapter(self):
        self.file("AGENTS.md", "root")
        self.cli("adapt", "--targets", "claude,copilot", "--write")
        self.assertEqual((self.root / "CLAUDE.md").read_bytes(), b"@AGENTS.md\n")
        self.cli("adapt", "--targets", "claude,copilot", "--check")

    def test_safety(self):
        self.file("agents.md", "existing")
        self.cli("generate", "--write", rc=2)
        self.assertFalse((self.root / "CONSTRAINTS.md").exists())

    def test_size_preflight_before_any_write(self):
        path = self.file("CONSTRAINTS.md", ("x" * 99 + "\n") * 9999)
        before = path.read_bytes()
        for flag in ("--check", "--write"):
            self.cli("generate", "--adopt", flag, rc=2)
            self.assertFalse((self.root / "AGENTS.md").exists())
            self.assertEqual(path.read_bytes(), before)

    def test_hardlink(self):
        f = self.file("manual", "existing")
        os.link(f, self.root / "AGENTS.md")
        self.cli("generate", "--adopt", "--write", rc=2)
        self.assertEqual(f.read_bytes(), b"existing")

    def test_new_file_applies_umask_before_link(self):
        modes = []
        real_chmod = Path.chmod

        def capture_chmod(path_self, mode):
            modes.append(mode)
            real_chmod(path_self, mode)

        with mock.patch("filesystem.os.umask", side_effect=[0o022, 0o022]), mock.patch.object(Path, "chmod", capture_chmod):
            govern.replace_file(self.root, "AGENTS.md", None, b"# New\n")
        self.assertEqual(modes, [0o644])
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"# New\n")

    def test_preflight_and_staging_failures_leave_no_partial_documents(self):
        changes = [("AGENTS.md", None, b"one"), ("CONSTRAINTS.md", None, b"two")]
        with mock.patch("filesystem.os.fsync", side_effect=[None, OSError(errno.ENOSPC, "full")]):
            with self.assertRaises(OSError):
                list(filesystem.publish(self.root, changes))
        self.assertEqual(list(self.root.iterdir()), [])
        old = self.file("CONSTRAINTS.md", "edited")
        with self.assertRaises(ValueError):
            list(filesystem.publish(self.root, [changes[0], ("CONSTRAINTS.md", b"original", b"new")]))
        self.assertEqual(list(self.root.iterdir()), [old])
        self.assertEqual(old.read_bytes(), b"edited")

    def test_short_write_and_unsafe_target(self):
        original = filesystem.tempfile.NamedTemporaryFile

        def partial(*args, **kwargs):
            stream = original(*args, **kwargs)
            stream.write = lambda body: 0
            return stream

        with mock.patch.object(filesystem.tempfile, "NamedTemporaryFile", side_effect=partial):
            with self.assertRaises(OSError):
                govern.replace_file(self.root, "AGENTS.md", None, b"complete")
        self.assertEqual(list(self.root.iterdir()), [])
        with self.assertRaises(ValueError):
            filesystem.safe(self.root, "../outside.md")
        self.file("AGENTS.md", "manual")
        with mock.patch.object(filesystem, "linked", return_value=True), self.assertRaises(ValueError):
            filesystem.safe(self.root, "AGENTS.md")

    def test_exclusive_create_fallback(self):
        unnormalized = self.root / "."
        with mock.patch("filesystem.os.link", side_effect=OSError(errno.EPERM, "not supported")):
            if os.name == "nt":
                govern.replace_file(unnormalized, "AGENTS.md", None, b"# Created\nline2\n")
            else:
                with self.assertRaises(OSError):
                    govern.replace_file(unnormalized, "AGENTS.md", None, b"# Created\nline2\n")
                self.assertEqual(list(self.root.iterdir()), [])
                self.file("AGENTS.md", "# Created\nline2\n")
        self.assertEqual((self.root / "AGENTS.md").read_bytes(), b"# Created\nline2\n")
        with mock.patch("filesystem.os.link", side_effect=OSError(errno.EPERM, "not supported")):
            with self.assertRaises(FileExistsError):
                govern.replace_file(unnormalized, "AGENTS.md", None, b"# Overwrite\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
