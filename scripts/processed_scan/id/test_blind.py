"""Blind continuous ID RTL replay with clock reset, wrong-mode and noise controls."""

import argparse
import csv
import hashlib
import io
import json
import statistics
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from sync_mode import CORE, HERE, materialize

VECTORS = HERE / "vectors"


def build(work):
    materialize(work)
    files = [HERE / name for name in ("id_blind_receiver.v", "id_d24_decode.v")]
    files += [
        work / name
        for name in (
            "native_frame_sync.v",
            "sync_pss.v",
            "sync_refine_cfo.v",
            "xyz_fft_frontend.v",
        )
    ]
    files += [CORE / name for name in ("xyz_extract_native.v", "sync_angle.v")]
    with (work / "build.log").open("w") as log:
        subprocess.run(
            [
                "verilator",
                "--cc",
                "--exe",
                "--build",
                "-j",
                "4",
                "--Mdir",
                work / "obj",
                "-Wno-fatal",
                "--top-module",
                "id_blind_receiver",
                f"-I{HERE}",
                *files,
                HERE / "blind_stream.cpp",
            ],
            check=True,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
    return work / "obj/Vid_blind_receiver"


def scan(binary, raw, resets_at, id_mode, truth, output):
    stream = subprocess.check_output(
        [binary, raw, str(resets_at), str(int(id_mode))], text=True
    )
    output.write_text(stream)
    events, records = {}, []
    for row in csv.reader(io.StringIO(stream)):
        if row[0] == "E":
            at, start, cfo, locked = map(int, row[1:])
            events[start] = {"published_at": at, "cfo": cfo, "locked": locked}
        elif row[0] == "I":
            at, start = map(int, row[1:3])
            cv, cm, fv, fm, marker = [int(v, 16) for v in row[3:]]
            assert start in events and events[start]["locked"] and at >= start
            nearest = (
                min(truth, key=lambda t: abs(t["start"] - start)) if truth else None
            )
            match = nearest if nearest and abs(nearest["start"] - start) <= 12 else None
            if match:
                assert cv & cm == match["code5_marker_low15"] & cm
                assert fv & fm == match["fullsamp_d24"] & fm
            records.append(
                {
                    "start": start,
                    "timing_error": start - match["start"] if match else None,
                    "cfo_error": events[start]["cfo"] - match["cfo_hz"]
                    if match
                    else None,
                    "code5_bits": cm.bit_count(),
                    "fullsamp_bits": fm.bit_count(),
                    "complete_code5": cm == 32767,
                    "complete_d24": fm == 65535,
                    "marker": marker,
                }
            )
        else:
            raise ValueError(f"unknown simulation line: {row}")
    matched = [r for r in records if r["timing_error"] is not None]
    unmatched = [r for r in records if r["timing_error"] is None]
    assert all(not r["complete_code5"] and not r["complete_d24"] for r in unmatched)
    cfo_errors = [abs(r["cfo_error"]) for r in matched]
    return {
        "events": len(events),
        "cold": sum(not x["locked"] for x in events.values()),
        "locked_records": len(records),
        "target_matched": len(matched),
        "target_complete": sum(
            r["complete_code5"] and r["complete_d24"] for r in matched
        ),
        "other_partial": len(unmatched),
        "maximum_abs_start_error": max(
            (abs(r["timing_error"]) for r in matched), default=None
        ),
        "median_abs_cfo_hz": statistics.median(cfo_errors) if cfo_errors else None,
        "maximum_abs_cfo_hz": max(cfo_errors, default=None),
        "records": records,
    }


def run(work, public):
    work.mkdir(parents=True, exist_ok=True)
    binary = build(work)
    meta = json.loads((VECTORS / "public-10-id.json").read_bytes())
    raw = (VECTORS / "public-10-id.ci16").read_bytes()
    if hashlib.sha256(raw).hexdigest() != meta["projected_sha256"]:
        raise ValueError("unexpected recorded apertures")
    cuts = np.frombuffer(raw, "<i2").reshape(10, 1056, 2)
    rng = np.random.default_rng(71)
    fixture = np.rint(rng.normal(0, 6, (820000, 2))).astype("<i2")
    truth = []
    for index, (cut, row) in enumerate(zip(cuts, meta["rows"], strict=True)):
        start = 3900 + 80000 * index
        fixture[start : start + len(cut)] = cut
        truth.append(dict(row, start=start))
    fixture_path = work / "periodic.ci16"
    fixture.tofile(fixture_path)
    results = {}
    for restart in (0, 330721):
        key = f"periodic_reset_{restart}"
        r = scan(binary, fixture_path, restart, True, truth, work / f"{key}.csv")
        assert (
            r["target_complete"] == (7 if restart else 9) and r["other_partial"] == 0
        ), r
        assert r["maximum_abs_start_error"] <= 4 and r["maximum_abs_cfo_hz"] < 12_000
        results[key] = r
    noise = work / "noise.ci16"
    sigma = np.sqrt(np.mean(cuts.astype("float64") ** 2))
    np.rint(rng.normal(0, sigma, (800000, 2))).clip(-2048, 2047).astype("<i2").tofile(
        noise
    )
    r = scan(binary, noise, 380021, True, [], work / "noise.csv")
    assert r["events"] == r["locked_records"] == 0
    results["noise"] = r
    r = scan(binary, fixture_path, 330721, False, [], work / "xyz-mode.csv")
    assert r["locked_records"] == 0
    results["xyz_mode"] = r
    if public:
        if (
            hashlib.sha256(public.read_bytes()).hexdigest()
            != meta["continuous_projection_sha256"]
        ):
            raise ValueError("expected full 50 ms public projection")
        for restart in (0, 603219, 1012398, 1500123, 1850203, 2200123):
            key = f"public_reset_{restart}"
            r = scan(binary, public, restart, True, meta["rows"], work / f"{key}.csv")
            if not restart:
                assert r["target_complete"] >= 9, r
            results[key] = r
    (work / "blind-results.json").write_text(json.dumps(results, indent=2) + "\n")
    for name, r in results.items():
        print(
            f"{name:22s} {r['cold']:2d} cold {r['locked_records']:2d} locked "
            f"{r['target_complete']:2d} complete truth {r['other_partial']:2d} other partial"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="retain simulation build, raw control, CSVs and receipt",
    )
    parser.add_argument(
        "--public-stream",
        type=Path,
        help="full CI16 projection made by regenerate_public.py --stream",
    )
    args = parser.parse_args()
    if args.output:
        run(args.output.resolve(), args.public_stream)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            run(Path(tmp), args.public_stream)
