"""静态架构线索、模块级依赖图、环路检测与基线棘轮回归测试。"""
import json
import os
import subprocess
import sys
import unittest
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if __package__:
    from .skill_modules import SCRIPTS, architecture, inventory
else:
    from skill_modules import SCRIPTS, architecture, inventory

ENTRY = SCRIPTS / "govern.py"


class ArchitectureTests(unittest.TestCase):
    def setUp(self):
        td = TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name).resolve()

    def put(self, rel, body=""):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
        return path

    def run_cli(self, mode, *args, rc=0):
        res = subprocess.run([sys.executable, "-X", "utf8", "-B", str(ENTRY), mode, str(self.root), *args],
                             capture_output=True, encoding="utf-8", timeout=20)
        self.assertEqual(res.returncode, rc, res.stderr + res.stdout)
        self.assertNotIn("PRIVATE_SECRET", res.stdout + res.stderr)
        return res.stdout

    def test_python_layered_graph_boundaries_and_test_exclusion(self):
        self.put("pyproject.toml", "[project]\nname = 'shop'\n")
        self.put("src/shop/domain/__init__.py", "__all__ = ['Order']\n# PRIVATE_SECRET\n")
        self.put("src/shop/domain/order.py", "class Order:\n    secret = 'PRIVATE_SECRET'\n")
        self.put("src/shop/infra/repo.py", "from ..domain.order import Order\n")
        self.put("src/shop/api/routes.py", "from shop.domain.order import Order\nfrom shop.infra.repo import Order as R\n")
        self.put("src/shop/broken.py", "def broken(:\n    pass\n")
        self.put("tests/conftest.py", "from shop.api import routes\nfrom shop.infra import repo\n")
        self.put("tests/test_order.py", "from shop.domain.order import Order\n")
        self.put("api/openapi.yaml", "openapi: 3.1.0\n")
        self.put("db/migrations/001_init.sql", "CREATE TABLE orders (id INT);\n")
        self.put("alembic/versions/0001.py", "pass\n")

        data = json.loads(self.run_cli("scan"))
        arch = data["architecture"]
        self.assertEqual(arch["contracts"], ["api/openapi.yaml"])
        self.assertEqual(arch["migrations"], ["alembic/versions", "db/migrations"])
        self.assertIn("src/shop/domain/__init__.py#__all__", arch["boundaries"])
        self.assertLessEqual({"api", "domain", "infra"}, set(arch["layer_clues"]))
        graph = arch["graph"]
        self.assertEqual(graph["languages"], ["Python"])
        self.assertEqual(graph["files_skipped"], 1)
        self.assertEqual(graph["cycles"], [])
        self.assertEqual(graph["roots"], ["src/shop/api"])
        self.assertEqual(graph["leaves"], ["src/shop/domain"])
        self.assertNotIn("tests", graph["nodes"])
        self.assertIn(["src/shop/api", "src/shop/domain"], graph["edges"])
        self.assertIn(["src/shop/api", "src/shop/infra"], graph["edges"])
        self.assertIn(["src/shop/infra", "src/shop/domain"], graph["edges"])
        self.assertEqual(graph["fan_in_top"][0], ["src/shop/domain", 2])

    def test_js_ts_vue_workspace_graph_and_comments(self):
        self.put("package.json", {"name": "root", "workspaces": ["packages/*", "../bad"], "private": True})
        self.put("pnpm-workspace.yaml", "packages:\n  - 'apps/*'\n  - 'packages/*'\n")
        self.put("packages/core/package.json", {"name": "@acme/core", "exports": {".": "./index.ts"}})
        self.put("packages/core/index.ts", "export const core = 'PRIVATE_SECRET';\n")
        self.put("packages/ui/package.json", {"name": "@acme/ui"})
        self.put("packages/ui/App.vue",
                 "<template><div/></template>\n<script setup lang='ts'>\n"
                 "// import { fake } from '@acme/web'\n"
                 "/* import '@acme/ignored' */\n"
                 "import { core } from '@acme/core'\n"
                 "</script>\n")
        self.put("packages/web/package.json", {"name": "@acme/web"})
        self.put("packages/web/main.ts", "import App from '@acme/ui'\nexport * as core from '@acme/core'\n")
        self.put("proto/service.proto", "syntax = 'proto3';\n")
        self.put("schema/api.graphql", "type Query { ok: Boolean }\n")

        data = json.loads(self.run_cli("scan"))
        arch = data["architecture"]
        self.assertEqual(arch["workspaces"], ["packages/*", "apps/*"])
        self.assertEqual(arch["contracts"], ["proto/service.proto", "schema/api.graphql"])
        self.assertEqual(arch["boundaries"], ["packages/core/package.json#exports"])
        graph = arch["graph"]
        self.assertEqual(graph["cycles"], [])
        self.assertIn(["packages/ui", "packages/core"], graph["edges"])
        self.assertIn(["packages/web", "packages/ui"], graph["edges"])
        self.assertIn(["packages/web", "packages/core"], graph["edges"])
        self.assertEqual(graph["roots"], ["packages/web"])
        self.assertEqual(graph["leaves"], ["packages/core"])

    def test_go_internal_graph_and_cycle_ratchet(self):
        self.put("AGENTS.md", "Go service\n")
        self.put(".github/workflows/ci.yml", "name: ci\n")
        self.put("go.work", "go 1.22\nuse (\n\t.\n)\n")
        self.put("go.mod", "module github.com/acme/orders\n")
        self.put("cmd/api/main.go", 'package main\nimport "github.com/acme/orders/internal/order"\n')
        self.put("internal/order/service.go",
                 'package order\nimport (\n\t"fmt"\n\t"github.com/acme/orders/internal/billing"\n)\n')
        self.put("internal/billing/pay.go",
                 'package billing\n// import "PRIVATE_SECRET"\nimport "github.com/acme/orders/internal/order"\n')
        self.put("internal/order/service_test.go",
                 'package order\nimport "github.com/acme/orders/cmd/api"\n')
        self.put("Cargo.toml", '[workspace]\nmembers = ["crates/*"]\n')

        first = json.loads(self.run_cli("audit", "--json", "--check"))
        arch = first["architecture"]
        self.assertIn("internal/", arch["boundaries"])
        self.assertIn("crates/*", arch["workspaces"])
        self.assertEqual(arch["graph"]["cycles"], [["internal/billing", "internal/order", "internal/billing"]])
        self.assertNotIn(["internal/order", "cmd/api"], arch["graph"]["edges"])
        cycle_issues = [i for i in first["issues"] if i["id"] == "arch.cycle"]
        self.assertEqual(len(cycle_issues), 1)
        self.assertEqual(cycle_issues[0]["level"], "review")

        # 严格模式拦截循环依赖，但可经基线棘轮放行存量并拦截新增环路
        self.run_cli("audit", "--check", "--strict", rc=1)
        prior = self.put("prior.json", first)
        self.run_cli("audit", "--baseline", str(prior), "--new-only", "--strict", "--check")

        # 双语 Markdown 报告均展示架构线索
        zh_md = self.run_cli("audit")
        self.assertIn("## 架构线索", zh_md)
        self.assertIn("`internal/billing` → `internal/order` → `internal/billing`", zh_md)
        en_md = self.run_cli("audit", "--lang", "en")
        self.assertIn("## Architecture Clues", en_md)
        self.assertIn("Static module-level dependency cycle detected", en_md)

    def test_flat_python_module_granularity(self):
        self.put("pkg/a.py", "import b\n")
        self.put("pkg/b.py", "import c\n")
        self.put("pkg/c.py", "import a\n")
        files = inventory.paths(self.root, [])
        inv = inventory.scan(self.root, files=files, notes=[])
        arch = architecture.analyze(self.root, inv, files=files)
        self.assertEqual(arch["graph"]["cycles"], [["pkg/a", "pkg/b", "pkg/c", "pkg/a"]])

    def python_project(self):
        self.put("pyproject.toml", "[project]\nname = 'demo'\n")
        self.put("AGENTS.md", "Demo\n")
        self.put(".github/workflows/check.yml", "name: ci\n")
        self.put("tests/test_demo.py", "def test_demo():\n    assert True\n")

    def test_new_edge_inside_existing_component_is_blocking(self):
        self.python_project()
        self.put("a.py", "import b, c\n")
        self.put("b.py", "import a\n")
        self.put("c.py", "import a\n")
        prior = self.put("prior.json", self.run_cli("audit", "--json"))
        args = ("--baseline", str(prior), "--new-only", "--strict", "--check", "--json")
        self.run_cli("audit", *args)
        self.put("b.py", "import a, c\n")
        report = json.loads(self.run_cli("audit", *args, rc=1))
        issue, = [i for i in report["issues"] if i["id"] == "arch.cycle"]
        self.assertTrue(issue["blocking"])
        self.assertEqual(issue["state"], "new")
        self.assertEqual(issue["new_edges"], [["b.py", "c.py"]])

    def test_new_component_beyond_cycle_samples_is_blocking(self):
        self.python_project()
        for i in range(20):
            self.put(f"a{i}.py", f"import b{i}\n")
            self.put(f"b{i}.py", f"import a{i}\n")
        prior = self.put("prior.json", self.run_cli("audit", "--json"))
        self.put("y.py", "import z\n")
        self.put("z.py", "import y\n")
        report = json.loads(self.run_cli("audit", "--baseline", str(prior), "--new-only", "--strict",
                                         "--check", "--json", rc=1))
        graph = report["architecture"]["graph"]
        self.assertTrue(graph["truncated"])
        self.assertFalse(graph["incomplete"])
        self.assertNotIn("cycle_groups", graph)
        self.assertEqual(len(graph["cycles"]), 20)
        self.assertEqual(report["comparison"]["new"], 1)

    def test_same_file_cycle_survives_unrelated_import(self):
        self.python_project()
        self.put("pkg/__init__.py")
        self.put("pkg/a.py", "from pkg import b\n")
        self.put("pkg/b.py", "from pkg import a\n")
        def fingerprints():
            report = json.loads(self.run_cli("audit", "--strict", "--check", "--json", rc=1))
            return {i["fingerprint"] for i in report["issues"] if i["id"] == "arch.cycle"}
        before = fingerprints()
        self.assertTrue(before)
        self.put("pkg/extra.py", "from util import helper\n")
        self.put("util/helper.py")
        self.assertEqual(fingerprints(), before)

    def test_python_import_resolution_deduplicates_before_budget(self):
        self.python_project()
        self.put("pkg/entry.py", "import pkg.entry\nfrom util import *\nfrom .util import helper\n"
                                  "from .missing import other\n")
        self.put("pkg/util.py", "def helper(): pass\n")
        with patch.object(architecture, "MAX_SOURCE_EDGES", 1):
            graph = architecture.analyze(self.root, {}, {"pkg/entry.py", "pkg/util.py"})["graph"]
        self.assertEqual(graph["edges"], [["pkg/entry", "pkg/util"]])
        self.assertFalse(graph["edge_budget_exceeded"])
        self.assertEqual(graph["resolution"], {"confirmed": 1, "inferred": 0, "unresolved_relative": 1})

    def test_nested_package_directory_cycle_without_file_cycle(self):
        self.python_project()
        self.put("pkg/pyproject.toml", "[project]\nname = 'sub'\n")
        self.put("pkg/domain/model.py", "from storage.db import DB\n")
        self.put("pkg/domain/types.py")
        self.put("pkg/storage/db.py")
        self.put("pkg/storage/queries.py", "from domain.types import Query\n")
        self.put("pkg/tests/test_demo.py", "def test_demo():\n    assert True\n")
        report = json.loads(self.run_cli("audit", "--strict", "--check", "--json", rc=1))
        issue, = [i for i in report["issues"] if i["id"] == "arch.cycle"]
        self.assertEqual(issue["view"], "module")
        self.assertEqual(issue["cycle"], ["pkg/domain", "pkg/storage", "pkg/domain"])

    def test_js_strings_are_not_imports(self):
        self.put("package.json", {"name": "demo"})
        self.put("a.ts", "const doc = `example import './b' `;\n"
                         "const code = \"example require('./b')\";\n"
                         "const label = 'example import \"./b\"';\n"
                         "const nested = `outer ${`inner import './b' ${import('./d')}`}`;\n"
                         "const run = () => import('./c');\n")
        self.put("b.ts", "import './a'\n")
        self.put("c.ts", "export const foo = 1\n")
        self.put("d.ts")
        graph = json.loads(self.run_cli("scan"))["architecture"]["graph"]
        self.assertEqual(graph["cycles"], [])
        self.assertEqual(graph["edges"], [["a", "c"], ["a", "d"], ["b", "a"]])

    def test_js_template_escaping_and_unresolved_imports(self):
        self.put("a.ts", r"const doc = `escaped \${import('./fake')} \` import './fake'`;" + "\n"
                         "const item = `result: ${({key: require('./real')}).key}` ;\n"
                         "import './missing';\n"
                         "const unfinished = \"PRIVATE_SECRET import './fake'")
        self.put("fake.ts", "import './a';\n")
        self.put("real.ts")
        graph = json.loads(self.run_cli("scan"))["architecture"]["graph"]
        self.assertEqual(graph["edges"], [["a", "real"], ["fake", "a"]])
        self.assertEqual(graph["cycles"], [])
        self.assertEqual(graph["resolution"]["unresolved_relative"], 1)

    def test_js_static_template_import_paths(self):
        self.put("a.ts", "const doc = `import './example'; require(\"./example\")`;\n"
                         "const lazy = import(`./${name}`);\n"
                         "const fixed = import(`./b`);\n"
                         "const nested = `module ${require(`./$helper`)}`;\n")
        self.put("b.ts", "import './a';\n")
        self.put("$helper.ts")
        self.put("example.ts")
        graph = json.loads(self.run_cli("scan"))["architecture"]["graph"]
        self.assertEqual(graph["cycles"], [["a", "b", "a"]])
        self.assertEqual(graph["edges"], [["a", "$helper"], ["a", "b"], ["b", "a"]])
        self.assertEqual(graph["resolution"]["unresolved_relative"], 0)

    def test_go_without_module_reports_incomplete(self):
        self.put("main.go", "package main\n")
        self.put("internal/worker.go", "package internal\n")
        report = json.loads(self.run_cli("audit", "--strict", "--check", "--json", rc=1))
        graph = report["architecture"]["graph"]
        self.assertEqual((graph["files_analyzed"], graph["files_skipped"]), (0, 2))
        self.assertTrue(graph["incomplete"])
        self.assertTrue(any(item["blocking"] and item["id"] == "arch.incomplete" for item in report["issues"]))

    def test_skips_are_different_from_display_truncation(self):
        self.python_project()
        self.put("bad.py", "def broken(:\n")
        self.put("ok.py", "pass\n")
        report = json.loads(self.run_cli("audit", "--strict", "--check", "--json", rc=1))
        graph = report["architecture"]["graph"]
        self.assertEqual((graph["files_analyzed"], graph["files_skipped"], graph["files_failed"]), (1, 1, 1))
        self.assertTrue(graph["incomplete"])
        self.assertIn("arch.incomplete", [i["id"] for i in report["issues"] if i["blocking"]])
        with patch.object(architecture, "MAX_SOURCE_FILES", 1):
            graph = architecture.analyze(self.root, {}, {"ok.py", "z.py"})["graph"]
        self.assertTrue(graph["incomplete"])
        self.assertEqual((graph["files_budget_skipped"], graph["files_failed"]), (1, 0))
        with patch.object(architecture, "MAX_SOURCE_EDGES", 1):
            self.put("a.py", "import b, c\n")
            self.put("b.py")
            self.put("c.py")
            graph = architecture.analyze(self.root, {}, {"a.py", "b.py", "c.py"})["graph"]
        self.assertTrue(graph["incomplete"])
        self.assertTrue(graph["edge_budget_exceeded"])
        self.assertEqual(len(graph["edges"]), 1)

    def test_deep_graph_and_full_component_edges(self):
        edges = {(f"n{i:04d}", f"n{i+1:04d}") for i in range(1500)}
        graph = architecture._summarize_graph(edges, ["Python"], 1501, 0, 0)
        self.assertFalse(graph["incomplete"])
        self.assertTrue(graph["truncated"])
        self.assertEqual(graph["cycles"], [])
        edges.add(("n1500", "n0000"))
        graph = architecture._summarize_graph(edges, ["Python"], 1501, 0, 0)
        self.assertEqual(len(graph["cycle_groups"][0]["edges"]), 1501)
        for order in permutations([("a", "b"), ("b", "a"), ("b", "c"), ("c", "a")]):
            graph = architecture._summarize_graph(set(order), ["Python"], 3, 0, 0)
            self.assertEqual(graph["cycles"], [["a", "b", "a"]])
            self.assertEqual([tuple(e) for e in graph["cycle_groups"][0]["edges"]], sorted(order))

    def test_tsconfig_path_aliases_and_escaped_template_literals(self):
        self.put("package.json", {"name": "app", "dependencies": {"vue": "^3"}})
        self.put("tsconfig.base.json", '{\n  // base paths\n  "compilerOptions": {\n    "baseUrl": ".",\n    "paths": {"@/*": ["src/*"],},\n  }\n}\n')
        self.put("tsconfig.json", '{\n  "extends": "./tsconfig.base.json",\n  "compilerOptions": {\n    "paths": {"@/*": ["src/*"], "~/*": ["src/shared/*"]}\n  }\n}\n')
        self.put("src/components/Btn.ts", "export const x = `escaped \\` // not comment`;\n")
        self.put("src/shared/fmt.ts", "export const fmt = (s: string) => s;\n")
        self.put("src/views/Home.ts", "import { x } from '@/components/Btn';\nimport { fmt } from '~/fmt';\nexport const h = fmt(x);\n")
        self.put("tests/fixtures/bad.proto", "syntax = 'proto3';\n")
        self.put("tests/migrations/001.sql", "SELECT 1;\n")

        data = json.loads(self.run_cli("scan"))
        arch = data["architecture"]
        self.assertEqual(arch["contracts"], [])
        self.assertEqual(arch["migrations"], [])
        self.assertIn(["src/views", "src/components"], arch["graph"]["edges"])
        self.assertIn(["src/views", "src/shared"], arch["graph"]["edges"])

    def test_budget_fairness_and_post_cycle_truncation(self):
        buckets = {
            "Python": [f"p{i}.py" for i in range(2000)],
            "JS/TS": [f"j{i}.ts" for i in range(50)],
            "Go": [f"g{i}.go" for i in range(200)],
        }
        chosen, capped = architecture._allocate_budget(buckets, 2000)
        self.assertEqual(len(chosen["Go"]), 200)
        self.assertEqual(len(chosen["JS/TS"]), 50)
        self.assertEqual(len(chosen["Python"]), 1750)
        self.assertEqual(capped, 250)

        # 超过 MAX_EDGES 时，字母靠后的环路仍须在截断前被检出并标记 truncated
        edges = {(f"a_{i:03d}", f"b_{i:03d}") for i in range(320)}
        edges.update({("z_one", "z_two"), ("z_two", "z_one")})
        graph = architecture._summarize_graph(edges, ["Python"], 400, 0, 0)
        self.assertTrue(graph["truncated"])
        self.assertEqual(graph["cycles"], [["z_one", "z_two", "z_one"]])
        self.assertIn("z_one", graph["nodes"])
        self.assertIn("z_two", graph["nodes"])

    def test_changed_only_preserves_touched_arch_cycle(self):
        self.put("AGENTS.md", "Go service\n")
        self.put(".github/workflows/ci.yml", "name: ci\n")
        self.put("go.mod", "module github.com/acme/orders\n")
        self.put("internal/order/service.go", 'package order\nimport "github.com/acme/orders/internal/billing"\n')
        self.put("internal/billing/pay.go", 'package billing\nimport "github.com/acme/orders/internal/order"\n')
        self.put("internal/other/util.go", "package other\n")
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        def git(*args):
            subprocess.run(
                ["git", "-c", "user.name=Test", "-c", "user.email=t@e.invalid", "-c", "core.autocrlf=false", *args],
                cwd=self.root, env=env, check=True, capture_output=True, timeout=15,
            )
        git("init", "--quiet")
        git("add", ".")
        git("commit", "-qm", "feat: init")

        # 修改环路内的文件时，--changed-only 应保留对应 arch.cycle
        self.put("internal/billing/pay.go", 'package billing\nimport "github.com/acme/orders/internal/order"\n// edit\n')
        touched = json.loads(self.run_cli("audit", "--changed-only", "--json"))
        self.assertIn("arch.cycle", [i["id"] for i in touched["issues"]])

        # 恢复环路文件并只改无关包时，非阻断的 arch.cycle 应按改动面过滤
        self.put("internal/billing/pay.go", 'package billing\nimport "github.com/acme/orders/internal/order"\n')
        self.put("internal/other/util.go", "package other\n// unrelated edit\n")
        unrelated = json.loads(self.run_cli("audit", "--changed-only", "--json"))
        self.assertNotIn("arch.cycle", [i["id"] for i in unrelated["issues"]])


if __name__ == "__main__":
    unittest.main(verbosity=2)
