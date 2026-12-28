"""一次性加载当前仓库的 CLI 模块，不永久改动单测进程的模块搜索路径。"""
import sys
from importlib import import_module
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
try:
    architecture = import_module("architecture")
    baseline = import_module("baseline")
    context_audit = import_module("context_audit")
    filesystem = import_module("filesystem")
    govern = import_module("govern")
    gates = import_module("gates")
    history = import_module("history")
    inventory = import_module("inventory")
    messages = import_module("messages")
    release = import_module("release")
    rules = import_module("rules")
finally:
    sys.path.pop(0)
