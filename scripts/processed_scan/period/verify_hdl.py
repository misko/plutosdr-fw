"""Compare period metadata against v0.72 and test the XYZ prefix on known RF offsets."""
import argparse
import subprocess
import tempfile
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def module(path, name):
    src = path.read_text()
    start = src.index("module " + name + "(")
    return src[start : src.index("endmodule", start) + len("endmodule")]


def signs(path, hz, kind):
    rng = np.random.default_rng(942)
    carriers = rng.choice([-1.0, 1.0], (300, 256)) + 1j * rng.choice([-1.0, 1.0], (300, 256))
    symbols = np.fft.ifft(carriers, axis=1) * 16
    iq = np.concatenate((symbols[:, -8:], symbols), axis=1).ravel()
    oscillator = np.exp(2j * np.pi * (hz - 52563) * np.arange(iq.size) / 60e6)
    noise = rng.normal(size=iq.size) + 1j * rng.normal(size=iq.size)
    if kind == "prefix":
        iq = iq * oscillator + 0.1 * noise
    elif kind == "noise":
        iq = noise
    elif kind == "tone":
        iq = oscillator
    else:
        iq.fill(0)
    iq = np.pad(iq, (0, 80000 - len(iq)))
    i = np.rint(500 * iq.real) >= 0
    q = np.rint(500 * iq.imag) >= 0
    np.savetxt(path, 2 * q.astype(int) + i, fmt="%x")


def check(source, overlay, tmp):
    wrapper = Path("wrapper/sync_recorder_axi.v")
    old_interval = module(source / wrapper, "native_interval").replace("module native_interval(", "module reference(")
    current = overlay / wrapper
    (tmp / "models.v").write_text("\n".join([
        old_interval, module(current, "native_interval"), module(current, "xyz_past_cp")
    ]))
    for test in ("interval_check", "prefix_check"):
        subprocess.run([
            "iverilog", "-g2012", "-s", test, "-o", tmp / test, tmp / "models.v",
            HERE / "rtl_controls.sv", source / "core/sync_angle.v"
        ], check=True)
    subprocess.run(["vvp", tmp / "interval_check"], check=True)
    offsets = (-205000, -128000, -62000, 0, 21000, 88000, 173000, 222000)
    controls = [(f, "prefix") for f in offsets] + [(21000, k) for k in ("tone", "noise", "empty")]
    for hz, kind in controls:
        data = tmp / "signs.mem"
        signs(data, hz, kind)
        expect = int(kind == "prefix")
        subprocess.run(["vvp", tmp / "prefix_check", f"+iq={data}", f"+truth={hz}", f"+mark={expect}"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Pinned v0.72 Rev.C project")
    parser.add_argument("--overlay", type=Path, required=True, help="Output of apply_hdl.py")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        check(args.source, args.overlay, Path(directory))
