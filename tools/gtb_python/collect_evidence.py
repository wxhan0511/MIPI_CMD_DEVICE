"""Save repeatable target hashes and REA managed identity reports, without execution."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", type=Path)
    parser.add_argument("--output", type=Path, default=Path(__file__).parent / "evidence")
    args = parser.parse_args()
    install = Path(os.environ["LOCALAPPDATA"]) / "Programs/REA/node_modules"
    command = [str(install / "node-win-x64/bin/node.exe"), str(install / "rea-agents/scripts/rea.mjs")]
    args.output.mkdir(parents=True, exist_ok=True)
    files = [args.target / name for name in ("GTB_Tool.exe", "BinGen_Tool.exe", "dll/kernel.dll")]
    files += [args.target / f"dll/device_{index}.dll" for index in range(14)]
    manifest = []
    for path in files:
        raw = path.read_bytes()
        report = args.output / f"{path.stem}.rea.json"
        with report.open("wb") as stream:
            subprocess.run(command + ["inspect-managed-artifact", str(path), "--json"],
                           stdout=stream, check=True)
        manifest.append({"path": str(path.resolve()), "bytes": len(raw),
                         "sha256": hashlib.sha256(raw).hexdigest(), "rea_report": report.name})
    (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved {len(manifest)} assembly reports to {args.output}")


if __name__ == "__main__":
    main()
