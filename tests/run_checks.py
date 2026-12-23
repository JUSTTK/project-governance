"""本仓库 CI 验收入口。零用例或跳过测试均应失败。"""
import sys
import unittest
from pathlib import Path


def run(suite, stream=None):
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    if not result.testsRun or result.skipped:
        print(f"用例数 {result.testsRun}，跳过 {len(result.skipped)}。须实际执行用例且零跳过。",
              file=stream or sys.stderr)
        return 1
    return 0 if result.wasSuccessful() else 1


if __name__ == "__main__":
    tests = unittest.defaultTestLoader.discover(str(Path(__file__).resolve().parent))
    sys.exit(run(tests))
