"""Recreate all eleven receiver sources from the sealed v0.73 inputs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

HERE = Path(__file__).resolve().parent


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def check_files(source, expected):
    for name, wanted in expected.items():
        if digest(source / name) != wanted:
            raise ValueError(f"unexpected digest for {name}")


def materialize(source, output):
    pins = json.loads((HERE / "pins.json").read_bytes())
    patch = HERE / "receiver.patch"
    if digest(patch) != pins["receiver_patch_sha256"]:
        raise ValueError("receiver patch digest mismatch")
    expected = pins["receiver"]
    check_files(source, {name: item["v073"] for name, item in expected.items()})
    output.mkdir(parents=True, exist_ok=False)
    for name in expected:
        target = output / name
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source / name, target)
    subprocess.run(["patch", "--batch", "--fuzz=0", "-p1", "-i", patch], cwd=output, check=True)
    check_files(output, {name: item["v074"] for name, item in expected.items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="v0.73 core/ and wrapper/ parent")
    parser.add_argument("output", type=Path, help="new receiver source directory")
    args = parser.parse_args()
    materialize(args.source, args.output)
