"""Apply the Rev.C period-tracking HDL delta to the pinned unified v0.72 sources."""

import argparse
import hashlib
import json
import shutil
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def apply(source, output):
    files = json.loads((HERE / "hdl-pins.json").read_text())
    for name, expected in files.items():
        if digest(source / name) != expected["parent"]:
            raise ValueError(f"{name} does not match the v0.72 source")
    output.mkdir(parents=True, exist_ok=False)
    for name in files:
        destination = output / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / name, destination)
    subprocess.run(
        ["patch", "--batch", "--fuzz=0", "-p1", "-i", str(HERE / "receiver.patch")],
        cwd=output,
        check=True,
    )
    for name, expected in files.items():
        if digest(output / name) != expected["candidate"]:
            raise ValueError(f"incorrect patched digest for {name}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the changed files")
    args = parser.parse_args()
    apply(args.source, args.output)
