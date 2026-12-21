import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

SKILL = Path(__file__).resolve().parents[1]
ENTRY = SKILL / "scripts" / "govern.py"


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
                           capture_output=True, encoding="utf-8", timeout=12)
        self.assertEqual(p.returncode, rc, p.stderr+p.stdout)
        return p.stdout+p.stderr

    def test_polyglot(self):
        self.file("pnpm-lock.yaml")
        stacks = {
            "admin": ("package.json", '{"dependencies":{"vue":"^3"}}', "tests/admin.test.ts", "Vue"),
            "app": ("package.json", '{"dependencies":{"react":"18"},"scripts":{"test":"test"}}', "App.test.tsx", "React"),
            "server": ("go.mod","module acme", "x_test.go","Go"),
            "business": ("pom.xml","<project/>","src/test/java/PriceTest.java","Java"),
            "firmware": ("Makefile","all:","driver_test.c","C"),
            "native": ("CMakeLists.txt","project(native LANGUAGES CXX)","tests/codec.cpp","C++"),
            "jobs": ("pyproject.toml","[project]","tests/test_worker.py","Python")
        }
        for key, (manifest, body, test, label) in stacks.items():
            self.file(key+"/"+manifest,body)
            self.file(key+"/"+test)
        self.file("node_modules/ignored/package.json","{}")
        self.file(".env","NEVER-OUTPUT")
        self.file(".github/workflows/main.yml")
        self.file("native/build/copy/CMakeLists.txt")
        inv = json.loads(self.cli("scan"))
        self.assertEqual(set(inv["modules"]),set(stacks))
        self.assertEqual(inv["ci"],[".github/workflows/main.yml"])
        for name, (*_, label) in stacks.items():
            self.assertIn(label, inv["modules"][name]["stacks"])
            self.assertEqual(inv["modules"][name]["test_count"],1)
        self.assertEqual(inv["modules"]["app"]["manager"],"pnpm")
        self.cli("generate","--write")
        self.cli("generate","--check")
        self.cli("update","--check")
        for f in ("AGENTS.md","CONSTRAINTS.md"):
            body=(self.root/f).read_text(encoding="utf8")
            for *_, label in stacks.values():
                self.assertIn(label,body)
            self.assertNotIn("NEVER-OUTPUT",body)

    def test_c_only(self):
        self.file("include/codec.h")
        self.file("main.c")
        self.file("test_codec.c")
        self.file("codec_test.c")
        self.file(".github/skills/project-governance/scripts/inventory.py")
        self.file(".devin/skills/project-governance/scripts/inventory.py")
        mod=json.loads(self.cli("scan"))["modules"]["."]
        self.assertEqual(mod["stacks"],["C"])
        self.assertEqual(mod["test_count"],2)
        self.assertIn("指针所有权",self.cli("audit"))
        self.cli("generate","--write")
        qa=(self.root/"CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("指针所有权",qa)
        self.assertNotIn("C++",qa)
        self.cli("update","--check")

    def test_c_mixed(self):
        self.file("CMakeLists.txt","project(X LANGUAGES C CXX)")
        self.file("src/parse.c")
        self.file("src/bridge.cpp")
        mod=json.loads(self.cli("scan"))["modules"]["."]
        self.assertEqual(mod["stacks"],["C","C++","CMake"])
        self.assertIn("跨边界", self.cli("audit"))
        self.assertIn("链接约定", self.cli("generate"))

    def test_uppercase_extension(self):
        self.file("legacy.C")
        self.assertEqual(json.loads(self.cli("scan"))["modules"]["."]["stacks"],["C++"])

    def test_header_only(self):
        self.file("CMakeLists.txt")
        self.file("shared.h")
        self.assertEqual(json.loads(self.cli("scan"))["modules"]["."]["stacks"],["CMake"])

    def test_make_subproject(self):
        self.file("package.json",'{"dependencies":{"vue":"3"}}')
        self.file("nvr/Makefile")
        self.file("nvr/src/core.c")
        self.file("nvr/extra.ts")
        inv=json.loads(self.cli("scan"))
        self.assertEqual(inv["modules"]["nvr"]["stacks"],["C"])
        self.assertIn("TS",inv["modules"]["."]["sources"])
        self.assertNotIn("C",inv["modules"]["."]["stacks"])

    def test_unmanaged(self):
        a = self.file("AGENTS.md","\ufeff# 已有\r\n手写内容\r\n")
        self.file("go.mod")
        old=a.read_bytes()
        self.cli("generate")
        self.assertEqual(len(list(self.root.iterdir())),2)
        self.cli("generate","--write")
        self.assertEqual(a.read_bytes(),old)
        self.cli("update","--adopt","--write")
        self.assertTrue(a.read_bytes().startswith(old))
        a.write_bytes(a.read_bytes()+b"outside\r\n")
        self.file("ARCHITECTURE.md")
        self.cli("update","--check",rc=1)
        self.cli("update","--write")
        self.assertTrue(a.read_bytes().endswith(b"outside\r\n"))
        self.assertNotIn(b"\n",a.read_bytes().replace(b"\r\n",b""))
        self.cli("update","--check")

    def test_tampering(self):
        self.cli("generate","--write")
        a=self.root/"AGENTS.md"
        q=self.root/"CONSTRAINTS.md"
        keep=a.read_bytes()
        self.file("src/AGENTS.md")
        before=q.read_bytes().replace(b"## ",b"## changed ")
        q.write_bytes(before)
        self.cli("update","--write",rc=2)
        self.assertEqual(q.read_bytes(),before)
        self.assertEqual(a.read_bytes(),keep)
        q.write_bytes(before.replace(b"project-governance:end",b"broken"))
        self.cli("generate","--write",rc=2)

    def test_same_name_script(self):
        self.file("package.json",'{"scripts":{"test":"vitest run"}}')
        self.file("package-lock.json")
        self.cli("generate","--write")
        self.file("package.json",'{"scripts":{"test":"jest"}}')
        preview=self.cli("update","--check",rc=1)
        self.assertIn("CONSTRAINTS.md",preview)
        self.assertNotIn("jest",preview)
        self.assertNotIn("vitest run",preview)
        self.cli("update","--write")
        self.cli("update","--check")
        self.file("package.json",'{"scripts":{"dev":"start","test":"jest"}}')
        self.cli("update","--check")

    def test_drift(self):
        self.file("package-lock.json")
        self.file("package.json",'{"scripts":{"lint":"NEVER-OUTPUT"}}')
        self.cli("generate","--write")
        self.file("package.json",'{"scripts":{"check:type":"NEVER-OUTPUT"}}')
        self.cli("update","--check",rc=1)
        self.assertIn("CONSTRAINTS.md",self.cli("audit"))
        self.cli("update","--write")
        body=(self.root/"CONSTRAINTS.md").read_text(encoding="utf8")
        self.assertIn("npm run check:type",body)
        self.assertNotIn("npm run lint",body)
        self.assertNotIn("NEVER-OUTPUT",body)
        self.cli("update","--check")

    def test_adapt(self):
        self.cli("adapt","--targets","claude",rc=2)
        self.file("AGENTS.md","manual")
        c=self.file("CLAUDE.md","existing")
        args = ("adapt","--targets","claude,codex,cursor,windsurf,copilot,gemini,opencode")
        self.cli(*args)
        self.assertEqual(len(list(self.root.iterdir())),2)
        self.cli(*args,"--write")
        self.assertEqual(c.read_bytes(),b"existing")
        self.assertEqual((self.root/"GEMINI.md").read_bytes(),b"@./AGENTS.md\n")
        self.assertIn("../AGENTS.md",(self.root/".github/copilot-instructions.md").read_text(encoding="utf8"))
        self.cli(*args,"--check")
        self.cli("adapt","--targets","../malicious","--write",rc=2)

    def test_refs(self):
        self.file("AGENTS.md","[old](not-here.md)\n")
        self.file("package.json","{")
        logs=self.cli("audit")
        self.assertIn("AGENTS.md:1",logs)
        self.assertIn("package.json", logs)
        self.cli("audit","--write",rc=2)
        self.cli("update","--write")
        self.assertFalse((self.root/"CONSTRAINTS.md").exists())

    def test_nested(self):
        self.file("web/AGENTS.md","keep")
        self.file("web/package.json",'{"scripts":{"test":"echo stub"}}')
        self.file("web/src/App.vue")
        self.file("web/yarn.lock")
        self.file("pnpm-lock.yaml")
        inv=json.loads(self.cli("scan"))
        self.assertEqual(inv["modules"]["web"]["manager"], "yarn")
        self.assertTrue(any("test" in line for line in inv["notes"]))
        self.cli("generate","--write")
        self.assertIn("web/AGENTS.md",(self.root/"AGENTS.md").read_text(encoding="utf8"))
        self.assertEqual((self.root/"web/AGENTS.md").read_bytes(),b"keep")

    def test_nondestructive_adapter(self):
        self.file("AGENTS.md","root")
        self.cli("adapt","--targets","claude,copilot","--write")
        self.assertEqual((self.root/"CLAUDE.md").read_bytes(), b"@AGENTS.md\n")
        self.cli("adapt","--targets","claude,copilot","--check")

    def test_safety(self):
        self.file("agents.md","existing")
        self.cli("generate","--write",rc=2)
        self.assertFalse((self.root/"CONSTRAINTS.md").exists())

    def test_hardlink(self):
        f=self.file("manual","existing")
        os.link(f,self.root/"AGENTS.md")
        self.cli("generate","--adopt","--write",rc=2)
        self.assertEqual(f.read_bytes(),b'existing')


    def compare(self, *opts, rc=0):
        return json.loads(self.cli("conflicts","--json",*opts,rc=rc))

    def test_block_pipeline(self):
        a=self.file("AGENTS.md","禁止使用 vue-router。")
        self.file("CONSTRAINTS.md","Use vue-router.")
        self.assertIn("vue-router",self.cli("audit"))
        for op in ("generate","update","adapt"):
            params = ("--targets","gemini") if op=="adapt" else ("--adopt",)
            self.cli(op,*params,"--write",rc=3)
        self.assertFalse((self.root/"GEMINI.md").exists())
        self.assertEqual(a.read_text(encoding="utf8"),"禁止使用 vue-router。")
        self.cli("generate","--check",rc=3)

    def test_candidate(self):
        self.file("AGENTS.md","不使用 vue-router。\n使用 pnpm\n测试文件放在源文件同级的 `__tests__/` 目录。\n同级 `CLAUDE.md` 只包含 `@AGENTS.md`。\n单文件允许 800 逻辑行")
        draft = self.file("new.md","必须使用vue-router。\n采用npm\n测试统一放在 tests 目录\nCLAUDE.md 保存完整规范\n单文件不得超过 300 行\n未知的领域约定")
        data=self.compare("--candidate",str(draft),"--check",rc=3)
        self.assertEqual(data["counts"],{"conflict":4,"review":1,"duplicate":0})
        self.assertEqual(data["unmatched_candidate_lines"],[6])
        self.assertEqual({x["right"]["line"] for x in data["findings"]},set(range(1,6)))
        self.assertNotIn("未知的领域约定",json.dumps(data,ensure_ascii=False))
        self.assertEqual(self.compare()["counts"]["conflict"],0)
        self.cli("conflicts","--write",rc=2)
        self.cli("conflicts","--target","../AGENTS.md","--candidate",str(draft),rc=2)

    def test_scopes(self):
        self.file("server/AGENTS.md","禁止引入vue-router")
        self.file("client/AGENTS.md","use vue-router")
        self.assertFalse(self.compare()["findings"])
        f=self.file("draft.md","必须使用 vue-router")
        self.assertEqual(self.compare("--candidate",str(f),"--target","server/CONSTRAINTS.md")["counts"]["conflict"],1)
        self.assertEqual(self.compare("--candidate",str(f),"--target","client/AGENTS.md")["counts"]["duplicate"],1)
        self.assertEqual(self.compare("--candidate",str(f),"--check")["counts"]["review"],1)
        self.compare("--candidate",str(f),"--check","--strict",rc=3)
        self.file("AGENTS.md","不使用 vue-router")
        self.cli("generate","--write","--strict",rc=3)
        self.assertFalse((self.root/"CONSTRAINTS.md").exists())

    def test_soft_rule(self):
        self.file("AGENTS.md","禁止引入 vue-router\n```md\nuse vue-router\n```\n> use vue-router\n<!--\nuse vue-router\n-->")
        self.file("CONSTRAINTS.md","建议使用 vue-router\n仅在旧版模块中使用 vue-router")
        self.assertEqual(self.compare("--check")["counts"],{"conflict":0,"review":2,"duplicate":0})
        self.compare("--strict","--check",rc=3)

    def test_custom(self):
        self.file("AGENTS.md","<!-- pg-rule: native.c-standard = c17 -->\n<!-- pg-rule: build.tool != cmake -->")
        self.file("CONSTRAINTS.md","<!-- pg-rule: native.c-standard = c11 -->\n<!-- pg-rule: build.tool != ninja -->")
        self.assertEqual(self.compare("--check",rc=3)["counts"]["conflict"],1)
        self.file("CONSTRAINTS.md","<!-- pg-rule: build.tool = cmake -->")
        self.assertEqual(self.compare()["counts"]["conflict"],1)
        self.file("CONSTRAINTS.md","<!-- pg-rule: build.tool = meson -->")
        self.assertFalse(self.compare()["findings"])
        self.file("CONSTRAINTS.md","<!-- pg-rule: wrong -->")
        self.cli("generate","--write",rc=2)

    def test_config(self):
        self.file("AGENTS.md","禁止使用 npm")
        self.file("package.json",'{"packageManager":"npm@10","scripts":{"lint":"test"}}')
        self.assertEqual(self.compare()["counts"]["conflict"],1)
        self.cli("generate","--write",rc=3)
        self.assertFalse((self.root/"CONSTRAINTS.md").exists())
        self.file("package.json","{}")
        self.file("package-lock.json")
        data=self.compare("--check")
        self.assertEqual(data["counts"]["review"],1)
        self.assertTrue(any(r["source"]=="package-lock.json" for r in data["rules"]))

    def test_unmatched(self):
        f=self.file("draft.md","新增的业务规则")
        self.compare("--candidate",str(f),"--check","--strict",rc=3)
        self.assertEqual(self.compare("--candidate",str(f),"--check")["unmatched_candidate_lines"],[1])

    def test_proposed_adapter(self):
        self.file("AGENTS.md","CLAUDE.md 需要保存完整规范")
        self.assertFalse(self.compare()["findings"])
        self.cli("adapt","--targets","gemini,claude","--write",rc=3)
        self.assertFalse((self.root/"GEMINI.md").exists())
        self.assertFalse((self.root/"CLAUDE.md").exists())

    def test_live_sample(self):
        self.file("AGENTS.md","- 包管理器：pnpm\n- 禁止使用 vue-router")
        self.file(".github/copilot-instructions.md","Do not use pnpm.\nuse vue-router")
        self.assertEqual(self.compare("--check",rc=3)["counts"]["conflict"],2)

    def test_rule_vs_implementation(self):
        self.file("AGENTS.md","- Vue 3.5、TypeScript 6、Vite 8、pnpm\n同级 CLAUDE.md 只包含 @AGENTS.md，不保存规则副本。")
        self.file("CLAUDE.md","@AGENTS.md")
        self.file("package.json",'{"packageManager":"pnpm@10"}')
        self.assertFalse(self.compare()["findings"])
        self.file("CLAUDE.md","@AGENTS.md\nExtra instructions")
        self.assertEqual(self.compare()["counts"]["review"],1)
        self.file("draft.md","使用 npm")
        self.compare("--candidate",str(self.root/"draft.md"),"--check",rc=3)

    def test_negative(self):
        self.file("AGENTS.md","不允许使用 vue-router\n不允许使用 npm")
        self.file("CONSTRAINTS.md","使用 vue-router\n采用 npm")
        self.assertEqual(self.compare()["counts"]["conflict"],2)

    def test_block_proposed_command(self):
        self.file("package-lock.json")
        self.file("package.json",'{"scripts":{"test":"verify"}}')
        self.file("AGENTS.md","禁止使用 npm")
        self.assertEqual(self.compare()["counts"]["review"],1)
        self.cli("generate","--write",rc=3)
        self.assertFalse((self.root/"CONSTRAINTS.md").exists())

    def test_supported_sources(self):
        self.file("AGENTS.md","同级 CLAUDE.md 只包含 @AGENTS.md")
        self.file("CLAUDE.md","@AGENTS.md")
        self.file("src/CLAUDE.md","@AGENTS.md")
        draft=self.file("draft.md","CLAUDE.md 保存完整规范")
        result=self.compare("--candidate",str(draft))
        self.assertEqual(result["counts"],{"conflict":1,"review":0,"duplicate":0})

    def audit(self, *opts, rc=0):
        return json.loads(self.cli("audit","--json",*opts,rc=rc))

    def test_context_scope(self):
        self.file("AGENTS.md","根规则")
        self.file("web/AGENTS.md","使用 npm")
        self.file("web/AGENTS.override.md","使用 pnpm")
        self.file("web/nested/AGENTS.override.md","   ")
        self.file("web/nested/AGENTS.md","子目录")
        self.file("server/AGENTS.md","服务器")
        data=self.audit("--scope","web/nested","--budget","10","--check")
        ctx=data["context"]
        names=[r["path"] for r in ctx["selected"]]
        self.assertEqual(names,["AGENTS.md","web/AGENTS.override.md","web/nested/AGENTS.md"])
        self.assertEqual(ctx["shadowed"],["web/AGENTS.md"])
        self.assertEqual(ctx["bytes"],sum((self.root/n).stat().st_size for n in names))
        self.assertTrue(ctx["selected"][1]["over_budget"])
        self.assertEqual(data["policy"]["counts"]["review"],1)
        self.assertTrue(data["static_only"])
        self.assertIn("context.budget",{i["id"] for i in data["issues"]})
        self.audit("--check","--strict",rc=3)
        self.cli("audit","--scope","..",rc=2)
        self.cli("audit","--budget","0",rc=2)
        self.cli("generate","--scope","web",rc=2)

    def test_native_inventory(self):
        names=[".claude/CLAUDE.md",".claude/rules/ui/input.md",".github/instructions/web.instructions.md",
               ".cursor/rules/ui.mdc",".windsurf/rules/docs.md"]
        for name in names:
            self.file(name,"MUST_NOT_APPEAR")
        self.file(".claude/skills/tool/SKILL.md")
        self.file(".claude/settings.json")
        data=self.audit()
        self.assertEqual(set(data["native_rules"]),set(names))
        self.assertNotIn("MUST_NOT_APPEAR",json.dumps(data))

    def test_import_check(self):
        self.file("CLAUDE.md","@./AGENTS.md")
        self.file("AGENTS.md","@./docs/first.md\n[other](CLAUDE.md)\n```md\n@absent.md\n[a](no.md)\n```")
        self.file("docs/first.md","@../CLAUDE.md")
        data=self.audit("--check",rc=1)
        errors=[i for i in data["issues"] if i["level"]=="error"]
        self.assertEqual([x["id"] for x in errors],["ref.cycle"])
        self.assertEqual(errors[0]["cycle"][0],errors[0]["cycle"][-1])
        self.assertEqual(len(data["imports"]),3)
        self.file("docs/first.md","[entry](../CLAUDE.md)")
        self.audit("--check")
        self.file("docs/first.md","@missing.md")
        self.assertTrue(any(i["id"]=="ref.missing" and i["source"]=="docs/first.md" and i["line"]==1
                            for i in self.audit("--check",rc=1)["issues"]))

    def test_adapter_preflight_cycle(self):
        self.file("AGENTS.md","@docs/shared.md")
        self.file("docs/shared.md","@../CLAUDE.md")
        self.cli("adapt","--targets","gemini,claude","--write",rc=3)
        self.assertFalse((self.root/"GEMINI.md").exists())
        self.assertFalse((self.root/"CLAUDE.md").exists())

    def test_audit_drift_and_integrity(self):
        self.file("a.c")
        self.cli("generate","--write")
        self.file("other/go.mod")
        self.assertIn("doc.drift",{i["id"] for i in self.audit("--check",rc=1)["issues"]})
        self.cli("update","--write")
        self.audit("--check")
        path=self.root/"AGENTS.md"
        path.write_bytes(path.read_bytes().replace(b"## ",b"## edit "))
        self.assertIn("doc.integrity",{i["id"] for i in self.audit("--check",rc=1)["issues"]})

    def test_private_refs(self):
        self.file("GEMINI.md","@../../outside.md\n@.git/private.md\n@https://example.com/README.md")
        data=self.audit("--check")
        self.assertEqual(data["imports"],[])
        self.assertTrue(all("outside" not in str(item) for item in data["issues"]))
        self.audit("--check","--strict",rc=1)
        self.assertEqual(self.audit()["check_exit_code"],0)

    def test_large_workspace(self):
        for n in range(25):
            self.file(f"pkg{n:02d}/go.mod")
        self.cli("generate","--write")
        self.assertNotIn("pkg24",(self.root/"AGENTS.md").read_text(encoding="utf8"))
        self.assertIn("pkg24",(self.root/"CONSTRAINTS.md").read_text(encoding="utf8"))
        self.assertEqual(len(self.audit("--check")["modules"]),25)

    def test_review_is_not_execution(self):
        self.file("AGENTS.md","root")
        self.file("package.json",'{"scripts":{"test":"echo MUST_NOT_DISCLOSE"}}')
        self.file("pnpm-lock.yaml")
        self.file(".github/workflows/test.yml")
        self.file("sample.test.ts")
        data=self.audit("--check")
        self.assertEqual(data["modules"]["."]["commands"],["pnpm run test"])
        self.assertNotIn("MUST_NOT_DISCLOSE",str(data))
        self.audit("--check","--strict",rc=1)

if __name__=="__main__":
    unittest.main(verbosity=2)
