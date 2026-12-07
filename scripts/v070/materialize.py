"""Materialize the release's lean all-reader design from committed v0.69-derived sources."""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
BUILD = HERE.parent / "processed_scan/build"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path, help="authenticated v0.66 parent project")
    parser.add_argument("project", type=Path, help="new Vivado project directory")
    parser.add_argument("--route", action="store_true")
    args = parser.parse_args()
    project = args.project.resolve()
    subprocess.run([sys.executable, "-B", BUILD / "stage.py", args.base, project], check=True)
    subprocess.run(
        [
            sys.executable,
            "-B",
            BUILD / "materialize.py",
            project,
            "--adi-single",
            "--native-fdd",
            "--compact-rom",
            "--fixed-gain",
        ],
        check=True,
    )
    subprocess.run(["git", "apply", str(HERE / "lean.patch")], cwd=project, check=True)
    path = project / "processed-hdl.json"
    proof = json.loads(path.read_bytes())
    hashes = {key: hashlib.sha256((project / key).read_bytes()).hexdigest() for key in proof["sha256"]}
    if hashes != json.loads((HERE / "lean-inputs.json").read_bytes()):
        raise ValueError("generated HDL differs from the release routing inputs")
    proof["sha256"] = hashes
    path.write_text(json.dumps(proof, indent=2) + "\n")
    if args.route:
        subprocess.run(["bash", BUILD / "route.sh", project], check=True)


if __name__ == "__main__":
    main()
