"""Replay the original UT channel-6 capture and deterministic controls through the RTL."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
from statistics import linear_regression

import numpy as np
from scipy import signal

from leo.analysis.starlink.templates import qin_edge_pilot_frame

SOURCE = Path(__file__).resolve().parent
PUBLIC_SHA256 = "c69e82022d45173cdcaf1a5fdc8a2b864e2d61e85ae819af54b16002044adae3"
RATE = 60_000_000
SPAN = 1_200_000
SIDES = ("lower", "upper")


def pack_iq(path, samples):
    channels = np.stack((samples.real, samples.imag), axis=1)
    np.rint(channels).clip(-2047, 2047).astype("<i2").tofile(path)


def prepare_public(path, out):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != PUBLIC_SHA256:
            raise ValueError("The original UT exemplar250-257 IQ hash did not match")
    raw = np.memmap(path, "<i2", mode="r").reshape(-1, 2)
    capture_center = float(json.loads(path.with_suffix(".json").read_text())["freq"])
    lowpass = signal.firwin(1001, 28e6, fs=1.5e9).astype("float32")
    for side, sign in zip(SIDES, (-1, 1), strict=True):
        offset = 12_075_000_000 + sign * 115_312_500 - capture_center
        samples = raw[:, 0].astype("float32") + 1j * raw[:, 1].astype("float32")
        for start in range(0, len(samples), 125_000):
            idx = np.arange(start, min(start + 125_000, len(samples)))
            samples[idx] *= np.exp(-2j * np.pi * idx * offset / 250e6)
        native = signal.resample_poly(samples, 6, 25, window=lowpass)
        peak = max(abs(native.real).max(), abs(native.imag).max())
        pack_iq(out / f"{side}-60m.iq", native * (1800 / peak))


def prepare_controls(out):
    rng = np.random.default_rng(789023)
    truth = {}
    for name, side, freq, period in (("inject-low", "lower", -685_000, 80_003),
                                      ("inject-high", "upper", 634_250, 79_998)):
        iq = (rng.normal(0, 125, SPAN) + 1j * rng.normal(0, 125, SPAN)).astype("complex64")
        pilot = qin_edge_pilot_frame(RATE, side)
        stamps = [2391 + j * period for j in (0, 1, 2, 4, 5, 8, 10, 12)]
        for start in stamps:
            n = min(len(pilot), period - 1, SPAN - start)
            phase = rng.uniform(-np.pi, np.pi) + 2 * np.pi * freq / RATE * np.arange(n)
            iq[start:start + n] += 390 * pilot[:n] * np.exp(1j * phase)
        pack_iq(out / f"{name}.iq", iq)
        truth[name] = dict(side=side, cfo=freq, starts=stamps, period=period)
    pack_iq(out / "noise.iq", rng.normal(0, 150, SPAN) + 1j * rng.normal(0, 150, SPAN))
    raw = np.fromfile(out / "lower-60m.iq", "<i2", count=2 * SPAN).reshape(-1, 2)
    magnitude = abs(np.fft.fft(raw[:, 0] + 1j * raw[:, 1]))
    shuffled = np.fft.ifft(magnitude * np.exp(1j * rng.uniform(-np.pi, np.pi, SPAN)))
    pack_iq(out / "physical-phase-null.iq", shuffled)
    return truth


def check_weak_lower(out):
    """A repeatable 40 ms narrowband signal and its identical noise realization."""
    rng = np.random.default_rng(61728)
    rate = 10_000_000
    count = rate // 25
    cfo = -234_500
    noise = (rng.normal(0, 100, count) + 1j * rng.normal(0, 100, count)).astype("complex64")
    data = noise.copy()
    template = qin_edge_pilot_frame(rate, "lower")
    starts = []
    while True:
        start = 1754 + round(len(starts) * rate / 750)
        if start + 8000 >= count:
            break
        length = min(len(template), count - start)
        phase = rng.uniform(-np.pi, np.pi) + 2 * np.pi * cfo * np.arange(length) / rate
        data[start:start + length] += 24 * template[:length] * np.exp(1j * phase)
        starts.append(start * 6)

    for name, samples in (("weak-lower", data), ("weak-lower-null", noise)):
        pack_iq(out / f"{name}.iq", signal.resample_poly(samples, 6, 1))
    assert not replay(out, "weak-lower-null", "lower"), "unmodulated noise passed"
    rows = replay(out, "weak-lower", "lower")
    assert len(rows) >= 2, "failed to acquire repeated weak lower-edge pilot"
    matched = []
    for stamp, measured_cfo, period, missed, slip, new_lock, exact, control, phase in rows:
        nearest = min(starts, key=lambda truth: abs(truth - stamp))
        assert abs(stamp - nearest) <= 36 and abs(measured_cfo - cfo) <= 1000
        assert stamp + 42_240 <= 6 * count and phase == (stamp % 80_000) * 65_536
        assert (period, missed, slip, new_lock) == (0, 0, 0, 1)
        assert exact > control
        matched.append(nearest)
    assert len(set(matched)) == len(matched)
    return {"events": len(rows), "frequency_hz": cfo, "matched_native_epochs": matched, "noise_events": 0}


def host_reference(reports):
    full = json.loads((reports / "2026_12_01_frame_bit_recovery/public-receiver.json").read_text())
    if full["raw_iq_sha256"] != PUBLIC_SHA256:
        raise ValueError("Host frame ledger does not describe the IQ under test")
    stamps = [word["time_s"] * RATE for word in full["fullband_words"]]
    reference = reports / "2026_11_19_receiver_screening/arrival-and-timing/austin-waveform/conditioned-frames.csv"
    with reference.open() as stream:
        rows = [r for r in csv.DictReader(stream) if r["template"] == "exact"]
    return {
        f"{side}-60m": dict(side=side, starts=stamps, cfo=float(np.median(
            [float(row["mixer_relative_hz"]) for row in rows if row["edge"] == side])))
        for side in SIDES
    }


def replay(out, name, side, limit=None):
    command = [out / "verilator/Vedge_receiver", side, out / f"{name}.iq"]
    if limit is not None:
        command.append(str(limit))
    result = subprocess.run(command,
                            check=True, capture_output=True, text=True)
    label = name if limit is None else f"{name}-cut-{limit}"
    (out / f"{label}-rows.txt").write_text(result.stdout)
    return [list(map(int, row.split())) for row in result.stdout.splitlines()]


def qualify(rows, reference, min_events, cfo_limit):
    starts = np.asarray(reference["starts"])
    indices, timing_errors, frequency_errors = [], [], []
    for stamp, cfo, period, missed, slip, new_lock, exact, control, phase in rows:
        nearest = int(np.argmin(abs(starts - stamp)))
        indices.append(nearest)
        timing_errors.append(abs(float(starts[nearest]) - stamp))
        frequency_errors.append(abs(reference["cfo"] - cfo))
        assert abs(period / 65536 - 80_000) <= 36 and 0 <= missed <= 14
        assert abs(slip) <= 36 and new_lock in (0, 1)
        assert phase == (stamp % 80_000) * 65536
        assert exact >= 42 and exact - control >= 36
    assert len(indices) >= min_events and indices == sorted(set(indices))
    assert max(timing_errors) <= 24 and max(frequency_errors) <= cfo_limit
    result = dict(events=len(rows), reference_events=len(starts), matched_indices=indices,
                  max_timing_error_samples=max(timing_errors), max_cfo_error_hz=max(frequency_errors),
                  reference_cfo_hz=reference["cfo"])
    if "period" in reference:
        # Planted timestamps distinguish actual holes from a receiver merely
        # reporting a plausible nominal period or wrapping a sample counter.
        planted = reference["period"]
        slots = [0]
        missed_slots = []
        for idx in range(1, len(rows)):
            elapsed = rows[idx][0] - rows[idx - 1][0]
            slot_count = round((starts[indices[idx]] - starts[indices[idx - 1]]) / planted)
            _, _, period_q16, missing, slip, new_lock, *_ = rows[idx]
            assert new_lock == 0 and missing + 1 == slot_count
            assert elapsed - 80_000 * slot_count == slip
            assert abs(period_q16 / 65536 - elapsed / slot_count) < .001
            slots.append(slots[-1] + slot_count)
            missed_slots.append(missing)
        measured = linear_regression(slots, [r[0] for r in rows]).slope
        assert any(missed_slots) and abs(measured - planted) < 1
        result.update(planted_period_samples=planted, fitted_period_samples=measured,
                      fitted_stretch_ppm=1e6 * (measured / 80_000 - 1),
                      missed_slots_between_results=missed_slots)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iq", required=True, type=Path, help="UT exemplar250-257.bin and adjacent JSON")
    parser.add_argument("--reports", required=True, type=Path, help="leo-tracker-reduxredux/reports")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    prepare_public(args.iq, out)
    references = host_reference(args.reports) | prepare_controls(out)
    sources = sorted(SOURCE.glob("edge*.v"))
    subprocess.run(["verilator", "-Wno-fatal", "--cc", "--exe", "--build", "-j", "2",
                    "--top-module", "edge_receiver", "--Mdir", out / "verilator",
                    f"-I{SOURCE}", *sources, SOURCE / "edge_receiver_test.cpp"], check=True)
    summary = {}
    for name, reference in references.items():
        rows = replay(out, name, reference["side"])
        injected = name.startswith("inject")
        min_events = 7 if injected or reference["side"] == "lower" else 8
        summary[name] = qualify(rows, reference, min_events, 300 if injected else 1000)
    for name in ("noise", "physical-phase-null"):
        rows = replay(out, name, "lower")
        assert not rows, f"{name} produced {len(rows)} spurious observations"
        summary[name] = dict(events=0)
    # End on both sides of the fine CFO support boundary and while an
    # already complete frame is waiting for its coarse bucket to close.
    continuous = replay(out, "inject-low", "lower")
    cut_counts = {}
    for limit in (110_000, 130_000, 180_000, 240_000, 282_000):
        cut = replay(out, "inject-low", "lower", limit)
        assert cut == [row for row in continuous if row[0] + 42_240 <= limit]
        cut_counts[limit] = len(cut)
    summary["finite-cuts"] = cut_counts
    summary["weak-lower"] = check_weak_lower(out)
    (out / "verification.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
