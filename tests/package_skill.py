"""Build and verify a release from the trusted checkout only. No uploads."""
import argparse
import hashlib
import io
import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

if __package__:
    from .skill_modules import SCRIPTS, filesystem, inventory, release
else:
    from skill_modules import SCRIPTS, filesystem, inventory, release

ROOT = SCRIPTS.parent
PREFIX = "project-governance/"
NAME = f"project-governance-{release.VERSION}.zip"


def build():
    buffer = io.BytesIO()
    with ZipFile(buffer, "w") as archive:
        for rel in sorted(release.FILES):
            body = release.contents(ROOT, rel)
            if not body or not body.strip():
                raise ValueError(f"Missing release file: {rel}")
            entry = ZipInfo(PREFIX + rel, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, body.encode("utf-8"), compress_type=ZIP_DEFLATED)
    return buffer.getvalue()


def verify(payload):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        target = folder / "project-governance"
        with ZipFile(io.BytesIO(payload)) as archive:
            if sorted(archive.namelist()) != sorted(PREFIX + rel for rel in release.FILES):
                raise ValueError("Invalid release manifest")
            for rel in release.FILES:
                path = target / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(archive.read(PREFIX + rel))
        # Only run our own sources after verifying every member against the trusted checkout.
        status = release.doctor(target)
        if status["same_location"] or status["check_exit_code"] or status["target_version"] != release.VERSION:
            raise ValueError("Release copy differs from checkout")
        sample = folder / "sample"
        sample.mkdir()
        # -s still runs site-packages hooks such as coverage's .pth file. Test the
        # stdlib-only installation without letting those hooks write into sample.
        cli = [sys.executable, "-E", "-S", "-X", "utf8", "-B", str(target / "scripts/govern.py")]

        def invoke(*args):
            output = subprocess.run([*cli, *args], cwd=sample, capture_output=True,
                                    check=True, encoding="utf-8", timeout=30).stdout
            if any(sample.iterdir()):
                raise ValueError(f"Installed CLI {args[0]} modified the sample directory")
            return output

        if invoke("--version").strip() != "project-governance " + release.VERSION:
            raise ValueError("Installed CLI version mismatch")
        result = json.loads(invoke("audit", ".", "--json"))
        spec = json.loads((target / "references/audit.schema.json").read_text(encoding="utf-8"))
        if not isinstance(result, dict) or set(spec["required"]) - result.keys():
            raise ValueError("Installed CLI audit report missing required fields")
        if result.get("tool_version") != release.VERSION:
            raise ValueError("Installed CLI audit tool version mismatch")
        if result.get("schema_version") != spec["properties"]["schema_version"]["const"]:
            raise ValueError("Installed CLI audit schema version mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true", help="Save verified ZIP and SHA-256 under dist/")
    parser.add_argument("--tag", help="Require exactly v<tool version>")
    args = parser.parse_args()
    if args.tag is not None and args.tag != "v" + release.VERSION:
        parser.error("Tag and tool version differ")
    if not args.write:
        print("Preview:", NAME, len(release.FILES), "files")
        return
    payload = build()
    verify(payload)
    checksum = hashlib.sha256(payload).hexdigest() + "  " + NAME + "\n"
    dist = ROOT / "dist"
    if dist.is_symlink() or (dist.exists() and inventory.linked(dist)):
        raise ValueError("Invalid distribution directory")
    outputs = [(dist / NAME, payload), (dist / (NAME + ".sha256"), checksum.encode("ascii"))]
    for path, data in outputs:
        if path.is_symlink() or (path.exists() and (inventory.linked(path) or path.read_bytes() != data)):
            raise ValueError("Conflicting release output. Preserve the old artifact and use a new version.")
    changes = [(path.relative_to(ROOT).as_posix(), None, data) for path, data in outputs if not path.exists()]
    list(filesystem.publish(ROOT, changes))
    print("Verified", checksum.strip())


if __name__ == "__main__":
    main()
