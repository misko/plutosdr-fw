"""Run raw signed-IQ and bit-level RTL regressions with Icarus Verilog."""

import hashlib
import json
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from sync_mode import materialize

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[1] / "v066/hdl/core"
VECTORS = HERE / "vectors"


def run(args):
    return subprocess.run(args, check=True, text=True, stdout=subprocess.PIPE).stdout


def build(directory, name, sources):
    path = directory / name
    run(["iverilog", "-g2012", "-I", HERE, "-s", name, "-o", path, *sources])
    return path


def replay(tb, directory, samples, cfo, ok=1):
    path = directory / "input.hex"
    path.write_text("".join(f"{i & 65535:04x}{q & 65535:04x}\n" for i, q in samples))
    assert len(samples) == 792
    out = run(["vvp", tb, f"+iq={path}", f"+cfo={cfo}", f"+ok={ok}"])
    match = re.search(r"^ID (.*)$", out, re.MULTILINE)
    if not match:
        raise AssertionError(out)
    words = match.group(1).split()
    return [int(v, 16) for v in words[:4]], [int(v) for v in words[4:9]], int(words[9])


def tests(directory):
    bits = build(
        directory, "tb_id_bits", [HERE / "id_d24_decode.v", HERE / "tb_id_bits.v"]
    )
    print(run(["vvp", bits]).splitlines()[0])
    materialize(directory)
    frontend = directory / "xyz_fft_frontend.v"
    tb = build(
        directory,
        "tb_id_raw",
        [
            CORE / "xyz_extract_native.v",
            frontend,
            HERE / "id_d24_decode.v",
            HERE / "tb_id_raw.v",
        ],
    )
    meta = json.loads((VECTORS / "public-10-id.json").read_bytes())
    raw = (VECTORS / "public-10-id.ci16").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == meta["projected_sha256"]
    points = list(struct.iter_unpack("<hh", raw))
    assert len(meta["rows"]) == 10 and len(points) == 1056 * len(meta["rows"])
    counters = {
        "target_code5": 0,
        "target_d24": 0,
        "following_code5": 0,
        "following_d24": 0,
    }
    for idx, row in enumerate(meta["rows"]):
        frame = points[1056 * idx : 1056 * (idx + 1)]
        for label, window in (("target", frame[:792]), ("following", frame[264:])):
            words, flags, cycles = replay(tb, directory, window, row["cfo_hz"])
            cv, cm, fv, fm = words
            marker, ca, fa, cc, fc = flags
            assert [ca, fa, cc, fc] == [
                int(cm == 0),
                int(fm == 0),
                int(cm != 0),
                int(fm != 0),
            ]
            counters[label + "_code5"] += int(cm == 0x7FFF)
            counters[label + "_d24"] += int(fm == 0xFFFF)
            if label == "target":
                assert marker and cm == 0x7FFF and fm == 0xFFFF, (idx, words, flags)
                assert cv == row["code5_marker_low15"] and fv == row["fullsamp_d24"], (
                    idx,
                    words,
                )
                assert fv == row["reference_id"]
                print(
                    f"frame {idx + 1:2d}  Code5 {cv:04x}/{cm:04x}  D24 {fv:04x}/{fm:04x}  "
                    f"cycles since final ADC sample {cycles}"
                )
            else:
                # Wrong placement retains SSS/data symbol order but now uses the
                # first data symbol as reference and the following symbol as target.
                assert not marker and cm == 0 and fm != 0xFFFF, (idx, words)
    for clip, ok in ((points[:792], 0), ([(0, 0)] * 792, 1)):
        words, flags, _ = replay(tb, directory, clip, meta["rows"][0]["cfo_hz"], ok)
        assert words == [0] * 4 and flags == [0, 1, 1, 0, 0]
    print("complete conditional words:", counters)


if __name__ == "__main__":
    if not shutil.which("iverilog") or not shutil.which("vvp"):
        raise SystemExit("Icarus Verilog (iverilog and vvp) is required")
    with tempfile.TemporaryDirectory() as directory:
        tests(Path(directory))
