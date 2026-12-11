"""Build the unified v0.75 install images using the qualified incremental implementation."""
import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
from scripts.v074 import package as base

VERSION = "v0.75-plutoplus-spf-unified"
STEM = "plutoplus-spf-unified-v075-pluto"
PINS = json.loads((HERE / "rtl/pins.json").read_bytes())


def package(parent, bit, source_commit):
    if base.sha(bit) != PINS["bit_sha256"]:
        raise ValueError("Expected the exact Rev.C bitstream qualified in RAM")
    route = {"compressed": {"sha256": PINS["bit_sha256"]}}
    files, report = base.package(parent, bit, route, source_commit,
                                 parent_sha=PINS["parent_fit_sha256"], parent_version=base.VERSION,
                                 version=VERSION, stem=STEM)
    report.update(routed_dcp_sha256=PINS["routed_dcp_sha256"],
                  receiver_sources_sha256=PINS["source_inputs_sha256"],
                  engineering_replay_sha256=PINS["replay_sha256"])
    return files, report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("parent", "bit", "output"):
        p.add_argument("--" + flag, type=Path, required=True)
    args = p.parse_args()
    source = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=HERE, text=True).strip()
    files, report = package(args.parent.read_bytes(), args.bit.read_bytes(), source)
    manifest = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    checks = {**files, "artifact.json": manifest}
    files["SHA256SUMS"] = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n"
                                  for name, data in sorted(checks.items())).encode()
    base.scan.write_assets(args.output, files, report)


if __name__ == "__main__":
    main()
