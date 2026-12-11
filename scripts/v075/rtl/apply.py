"""Materialize v0.75 from the verified v0.74 source tree and receiver delta."""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2]))
from scripts.v074.rtl.apply import check_files, digest

PARENT = HERE.parents[1] / "v074/rtl/pins.json"
PINS = json.loads((HERE / "pins.json").read_bytes())


def materialize(source, output):
    parent = {k: v["v074"] for k, v in json.loads(PARENT.read_bytes())["receiver"].items()}
    check_files(source, parent)
    patch = HERE / "receiver.patch"
    if digest(patch) != PINS["patch_sha256"]:
        raise ValueError("Receiver patch digest mismatch")
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        tree = Path(tmp) / "receiver"
        for name in parent:
            target = tree / name
            target.parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(source / name, target)
        subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", patch], cwd=tree, check=True)
        check_files(tree, PINS["receiver"])
        tree.rename(output)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    materialize(args.source, args.output)
