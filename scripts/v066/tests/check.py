#!/usr/bin/env python3
"""Build the FFT and decision hardware, check known messages, complements and erasures."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent

def test(core, build):
    subprocess.run([
        "verilator", "--cc", "--exe", "--build", "-j", "3", "-Wno-fatal",
        "--top-module", "bit_pipeline", "--Mdir", str(build), "-y", str(core),
        "-I" + str(core), str(HERE / "bit_pipeline.v"), str(HERE / "bit_pipeline.cpp"),
    ], check=True)
    cases = json.loads((HERE / "vectors/manifest.json").read_text())
    jobs = bytearray()
    for case in cases:
        words = (HERE / "vectors" / case["file"]).read_bytes()
        if len(words) != 3072 or sha256(words).hexdigest() != case["sha256"]:
            raise ValueError(case["file"])
        jobs.extend(struct.pack("<i", 0) + words)
    output = subprocess.run([build / "Vbit_pipeline"], input=jobs, stdout=subprocess.PIPE, check=True)
    for row, case in zip(output.stdout.decode().splitlines(), cases, strict=True):
        cycles, *received = row.split()
        expected = [case["xyz"][axis][key] for axis in "XYZ" for key in ("value", "qualified")]
        if received != expected or int(cycles) >= 80000:
            raise ValueError((case["case"], cycles, received, expected))
        print(f"{case['case']} passed in {cycles} native clock cycles")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("core", type=Path, help="core/ from the prepared firmware build tree")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as work:
        test(args.core.resolve(), Path(work))
