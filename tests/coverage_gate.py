"""Enforce line coverage independently of the reported branch coverage."""
import argparse
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MIN_LINES = 90
MIN_CHANGED = 95


def changed_lines(base):
    if not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base):
        raise ValueError("Expected a full base commit")
    changed = {}
    for path in (ROOT / "scripts").glob("*.py"):
        rel = path.relative_to(ROOT).as_posix()
        # Request the committed diff only. Never invoke custom diff drivers.
        patch = subprocess.run(["git", "diff", "--no-ext-diff", "--no-textconv", "--unified=0",
                                base, "HEAD", "--", rel], cwd=ROOT, check=True, capture_output=True, timeout=30)
        changed[rel] = hunk_lines(patch.stdout)
    return changed


def hunk_lines(patch):
    lines = set()
    for start, count in re.findall(rb"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", patch, re.M):
        lines.update(range(int(start), int(start) + int(count or b"1")))
    return lines


def check(data, changed=None):
    files = {rel.replace("\\", "/"): info for rel, info in data["files"].items()}
    if not files or (changed is not None and set(changed) - set(files)):
        raise ValueError("Missing source coverage")
    total = hit = diff_total = diff_hit = 0
    for path, record in files.items():
        covered = set(record["executed_lines"])
        missing = set(record["missing_lines"])
        executable = covered | missing
        total += len(executable)
        hit += len(covered)
        if changed is not None:
            selected = executable & changed.get(path, set())
            diff_total += len(selected)
            diff_hit += len(selected & covered)
            if selected - covered:
                print(path, "uncovered changed lines", sorted(selected - covered))
    print("Covered lines", hit, "/", total, "minimum", MIN_LINES, "%")
    if changed is not None:
        print("Covered changed lines", diff_hit, "/", diff_total, "minimum", MIN_CHANGED, "%")
    return bool(total and hit * 100 >= MIN_LINES * total and diff_hit * 100 >= MIN_CHANGED * diff_total)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--base")
    args = parser.parse_args()
    data = json.loads(args.report.read_text(encoding="utf-8"))
    raise SystemExit(int(not check(data, changed_lines(args.base) if args.base else None)))
