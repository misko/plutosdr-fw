"""Score the weak lower-edge FFT against muted native IQ and signed near-DC translations."""

import argparse
import hashlib
import json
import math
from pathlib import Path
import subprocess
import tempfile

import numpy as np

RATE, PERIOD, TILE = 60_000_000, 80_000, 1_200_000
ROOF_SHA = "5793a8bd08b2c52c949f0592a7e8ad2d1e6a6086681a0c82468501efd1f254bb"


def scan(model, path):
    result = subprocess.run([model, "lower", path], text=True, capture_output=True, check=True, timeout=180)
    return [tuple(map(int, line.split())) for line in result.stdout.splitlines()]


def matched(event, factors, delta):
    stamp, freq = event[:2]
    for f in factors:
        if f["tile"] != stamp // TILE:
            continue
        err = math.remainder(stamp % TILE - f["phase_ticks"], PERIOD)
        if abs(err) <= 36 and abs(freq - f["cfo_hz"] - delta) <= 1000:
            return True
    return False


def sweep(model, native, source, manifest):
    window = next(r for r in manifest if r["key"] == "roof100-000")
    if hashlib.sha256(source).hexdigest() != window["sha256"] or window["sha256"] != ROOF_SHA:
        raise ValueError("source IQ identity differs")
    factors = [f for f in window["factors"] if abs(f["cfo_hz"] + 42725) < 1000]
    center = float(np.median([f["cfo_hz"] for f in factors]))
    ref = np.frombuffer(source, dtype="<i2").reshape(-1, 2)
    result = {
        "native_quiet": len(scan(model, native)),
        "native_hash": hashlib.sha256(native.read_bytes()).hexdigest(),
        "source": ROOF_SHA,
        "translations": [],
        "noise": [],
    }
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "control.ci16"
        for want in (0.0, -2441.40625, 2441.40625):
            delta = want - center
            with path.open("wb") as out:
                for i in range(0, len(ref), 250000):
                    part = ref[i : i + 250000]
                    phase = np.arange(i, i + len(part)) * 2 * np.pi * delta / RATE
                    z = (part[:, 0] + 1j * part[:, 1]) * np.exp(1j * phase)
                    values = np.rint(np.column_stack((z.real, z.imag)))
                    if values.min() < -2048 or values.max() > 2047:
                        raise ValueError("translated ADC out of range")
                    out.write(values.astype("<i2").tobytes())
            events = scan(model, path)
            joint = sum(matched(e, factors, delta) for e in events)
            weak_joint = sum(matched(e, factors, delta) and e[2] == 0 for e in events)
            result["translations"].append(
                dict(
                    target_hz=want,
                    translation_hz=delta,
                    events=len(events),
                    jointly_matched=joint,
                    weak_joint=weak_joint,
                )
            )
        for seed in (42, 805):
            rng = np.random.default_rng(seed)
            for sd in (0.25, 0.6, 1.2, 2.5, 5, 12, 50, 110):
                codes = np.rint(rng.normal(0, sd, (TILE, 2))).astype("<i2")
                codes.tofile(path)
                result["noise"].append(dict(seed=seed, sigma=sd, events=len(scan(model, path))))
    result["passed"] = (
        not result["native_quiet"]
        and all(r["events"] == 0 for r in result["noise"])
        and all(r["weak_joint"] >= 2 and r["jointly_matched"] == r["events"] for r in result["translations"])
    )
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("model", "native-quiet", "roof-iq", "manifest", "output"):
        p.add_argument("--" + k, type=Path, required=True)
    args = p.parse_args()
    report = sweep(
        args.model.resolve(),
        args.native_quiet,
        args.roof_iq.read_bytes(),
        json.loads(args.manifest.read_bytes()),
    )
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    raise SystemExit(0 if report["passed"] else 1)
