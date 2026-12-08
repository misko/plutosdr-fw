"""Grade the native weak-pilot ADC witness independently of the FPGA observations."""

import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
from leo.analysis.starlink.templates import qin_edge_pilot_frame
from scipy import fft

RATE = 60_000_000
PERIOD = 80_000
PHASE = 7423
SHA = "90e4aecbe26319db10fd74265a33772743d02aff7e74b5ccadfb295874887fd7"


def iq(data):
    values = np.frombuffer(data, dtype="<i2").reshape(-1, 2)
    return values[:, 0].astype("complex64") + 1j * values[:, 1]


def measure(native, source, edge_report):
    stimulus = source.read_bytes()
    if hashlib.sha256(stimulus).hexdigest() != SHA:
        raise ValueError("incorrect cyclic stimulus")
    capture = json.loads((native / "capture.json").read_bytes())
    blocks = []
    for idx, row in enumerate(capture["frames"]):
        raw = (native / f"frame-{idx:04d}.ci16").read_bytes()
        if hashlib.sha256(raw).hexdigest() != row["iq_sha256"] or row["clipped_complex"]:
            raise ValueError("incorrect or clipped ADC witness")
        blocks.append(iq(raw))
    samples = np.concatenate(blocks)
    reference = iq(stimulus)
    # The cyclic stimulus includes independent, known wideband noise. It gives an
    # absolute replay alignment without consulting an FPGA timestamp or frequency.
    snip = samples[:32768]
    corr = abs(fft.ifft(fft.fft(reference) * fft.fft(snip, n=len(reference)).conj()))
    offset = int(np.argmax(corr))
    prominence = float(corr[offset] / np.median(corr))
    if prominence < 20:
        raise ValueError("unable to recover the known cabled replay alignment")
    start = (PHASE - offset) % PERIOD
    pilot = qin_edge_pilot_frame(RATE, "upper").conj()
    bins = 131072
    spec = np.zeros(bins)
    count = 0
    for i in range(start, len(samples) - PERIOD + 1, PERIOD):
        if (i + offset) % len(reference) + PERIOD > len(reference):
            continue
        # Remove the known pilot modulation, then add per-slot periodograms.
        # The search covers the receiver's entire ±800 kHz CFO range.
        wiped = (samples[i : i + PERIOD] * pilot).reshape(-1, 8).mean(axis=1)
        spec += abs(fft.fft(wiped, bins)) ** 2
        count += 1
    hz = fft.fftfreq(bins, d=8 / RATE)
    region = np.flatnonzero(abs(hz) <= 800000)
    k = int(region[np.argmax(spec[region])])
    y1, y2, y3 = np.log(spec[[(k - 1) % bins, k, (k + 1) % bins]])
    offset_bins = 0.5 * (y1 - y3) / (y1 - 2 * y2 + y3)
    cpu = float(hz[k] + offset_bins * RATE / (8 * bins))
    fpga = json.loads(edge_report.read_bytes())["science"]["folded_cfo_hz"]
    errors = abs(np.asarray(fpga) - cpu)
    return {
        "passed": bool(len(errors) and np.max(errors) <= 1000),
        "rate_hz": RATE,
        "adc_samples": len(samples),
        "first_source_sample": offset,
        "alignment_peak_to_median": prominence,
        "full_pilot_slots": count,
        "cpu_search_hz": [-800000, 800000],
        "cpu_native_cfo_hz": cpu,
        "planted_hz": -125244.140625,
        "fpga_rows": len(fpga),
        "fpga_median_hz": float(np.median(fpga)),
        "median_abs_error_hz": float(np.median(errors)),
        "max_abs_error_hz": float(np.max(errors)),
        "measured_peak_to_median_db": float(10 * np.log10(spec[k] / np.median(spec[region]))),
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("native", "source", "edge-report", "output"):
        cli.add_argument("--" + flag, type=Path, required=True)
    args = cli.parse_args()
    result = measure(args.native, args.source, args.edge_report)
    args.output.write_text(json.dumps(result, indent=2) + "\n")
    if not result["passed"]:
        raise SystemExit("exported CFO differs from native pilot estimate")
