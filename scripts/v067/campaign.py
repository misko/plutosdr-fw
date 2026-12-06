"""Run or summarize exact-image variable scan qualification on the development radio."""

import argparse
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path

from qualify import SERIAL, URI, VERSION, acquire, frequencies, record_locally, verify

HERE = Path(__file__).resolve().parent
PHASES = ("ram", "flash")


def read(path):
    return json.loads(path.read_bytes())


def save(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def consumed(root):
    powered = sum(read(p)["rf_seconds"] for p in root.glob("*-tests/**/fixture.json"))
    # Include wall time (preparation/restore included) of other RX-only exercises.
    extras = sum(read(p)["wall_s"] for p in root.glob("*-tests/**/capture.json")
                 if not (p.parent / "fixture.json").exists())
    extras += sum(read(p)["wall_seconds"] for p in root.glob("*-tests/legacy-v5/*/report.json"))
    return powered + extras


def command(*args):
    subprocess.run([sys.executable, *map(str, args)], check=True)


def compatibility(directory):
    from pluto_plus.position_scan_record import record_position_scan
    from pluto_plus.position_scan_verify import verify_position_scan
    legacy = directory / "legacy-v6"
    if not (legacy / "verification.json").exists():
        if not legacy.exists():
            record_locally(legacy, lambda local: record_position_scan(URI, SERIAL, local, duration=3))
        save(legacy / "verification.json", verify_position_scan(legacy))
    v5 = directory / "legacy-v5"
    if not (v5 / "verification.json").exists():
        if not v5.exists():
            command(HERE.parent / "v063/qualify.py", "--host", URI[3:], "--serial", SERIAL,
                    "--output", v5, "--rates", "2500000,10000000", "--windows", "18",
                    "--block-samples", "200000")
        command(HERE.parent / "v063/verify_iq.py", v5, "--output", v5 / "verification.json")
    if not (directory / "ordinary.json").exists():
        command(HERE.parent / "v064/ordinary_rx.py", "--output", directory / "ordinary.json")


def exercise(root, directory):
    from pluto_plus import bootstrap_firmware
    from pluto_plus.position_scan_record import record_position_scan
    from pluto_plus.position_scan_verify import verify_position_scan
    facts = bootstrap_firmware._inspect_iio_context(URI[3:])
    if (facts["hw_serial"], facts["fw_version"]) != (SERIAL, VERSION):
        raise ValueError("unexpected radio or firmware")
    directory.mkdir(exist_ok=True)
    for n in (1, 7, 8, 9, 32, 33, 47):
        case = directory / f"geometry-{n}"
        if not (case / "verification.json").exists():
            if not case.exists():
                record_locally(case, lambda local: record_position_scan(
                    URI, SERIAL, local, frequencies_hz=frequencies(n), duration=max(0.6, 0.103*n+0.4)))
            save(case / "verification.json", verify_position_scan(case))
            print(f"verified geometry N={n}", flush=True)
    repeated = directory / "repeated-if"
    if not (repeated / "verification.json").exists():
        if not repeated.exists():
            a, b = frequencies(2)
            record_locally(repeated, lambda local: record_position_scan(
                URI, SERIAL, local, frequencies_hz=(a, a, b, a), duration=1))
        save(repeated / "verification.json", verify_position_scan(repeated))
    compatibility(directory)
    for n in (21, 48):
        for target in range(n):
            case = directory / f"n{n}" / f"target-{target:02d}"
            if (case / "verification.json").exists():
                continue
            if not case.exists():
                if consumed(root) + 35 > 1800:
                    raise RuntimeError("remaining bench RF time is insufficient for another acquisition")
                acquire(case, n, target, 0.102*n+0.4, -30)
            row = verify(case, n, target)
            print(f"verified N={n} target={target} complete={row['saved_iq']['complete']}"
                  f" tone_matches={len(row['tone_observations'])}", flush=True)


def summarize(root, directory, phase, binding):
    paths = {}
    def attest(path):
        paths[str(path.relative_to(root))] = digest(path)
        return read(path)
    plans = []
    for n in (21, 48):
        results = []
        for t in range(n):
            case = directory / f"n{n}" / f"target-{t:02d}"
            r = attest(case / "verification.json")
            if r["target"] != t or r["requested_if_hz"] != frequencies(n)[t] or not r["verified"]:
                raise ValueError("unexpected target during aggregation")
            for name in ("fixture.json", "plan.json", "setup.bin", "capture.json", "iq-hashes.jsonl", "visits.bin"):
                path = case / name
                paths[str(path.relative_to(root))] = digest(path)
            results.append(r)
        summaries = [r["saved_iq"] for r in results]
        if not all(s["verified"] and s["host_restoration"] and s["target_count"] == n for s in summaries):
            raise ValueError("incomplete v7 proof")
        def median_metric(name):
            return statistics.median(s["timing"][name]["median"] for s in summaries)
        tones = [row["tone"] for r in results for row in r["tone_observations"]]
        plans.append(dict(target_count=n, all_targets_verified=True, restored=True, iq_counter_verified=True,
                          complete_sweeps=min(min(s["complete_by_target"].values()) for s in summaries),
                          complete_visits=sum(s["complete"] for s in summaries),
                          iq_bytes=sum(s["iq_bytes"] for s in summaries),
                          matched_tones=len(tones),
                          minimum_rx_snr_db=min(rx["snr_db"] for tone in tones for rx in tone["receivers"]),
                          maximum_absolute_tone_error_hz=max(abs(tone["frequency_error_hz"]) for tone in tones),
                          minimum_session_median_guard_ms=min(s["timing"]["guard"]["median"] for s in summaries),
                          maximum_session_p95_spacing_ms=max(s["timing"]["window_start_spacing"]["p95"] for s in summaries),
                          median_session_median_spacing_ms=median_metric("window_start_spacing"),
                          median_session_median_revisit_ms=median_metric("revisit")))
    extra = [attest(directory / f"geometry-{n}/verification.json") for n in (1, 7, 8, 9, 32, 33, 47)]
    repeated = attest(directory / "repeated-if/verification.json")
    legacy6 = attest(directory / "legacy-v6/verification.json")
    legacy5 = attest(directory / "legacy-v5/verification.json")
    ordinary = attest(directory / "ordinary.json")
    if not (all(s["verified"] for s in extra) and repeated["verified"] and legacy6["verified"] and legacy5["passed"] and ordinary["passed"]):
        raise ValueError("geometry or compatibility verification incomplete")
    summary = dict(schema="plutosdr-fw.variable-scan-qualification/v1", phase=phase,
                   firmware=VERSION, serial=SERIAL, dfu_sha256=binding["dfu_sha256"],
                   fit_sha256=binding["fit_sha256"], verified=True, legacy_verified=True,
                   restored=True, tones_verified=True, plans=plans, evidence_sha256=paths,
                   rx_only_lengths=[s["target_count"] for s in extra],
                   repeated_if_complete=repeated["complete"], legacy_v6_complete=legacy6["complete"], legacy_v5_complete=legacy5["windows"],
                   ordinary_bytes=ordinary["bytes"], both_phases_bench_seconds_so_far=consumed(root))
    save(root / f"{phase}-qualification.json", summary)
    print(json.dumps({k:v for k,v in summary.items() if k != "evidence_sha256"}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=PHASES)
    parser.add_argument("--hardware-root", type=Path, required=True)
    parser.add_argument("--artifact", type=Path, required=True)
    parser.add_argument("--summarize-only", action="store_true")
    args = parser.parse_args()
    root = args.hardware_root
    directory = root / (args.phase + "-tests")
    binding = read(args.artifact)
    if binding["firmware"] != VERSION:
        raise ValueError("wrong firmware identity")
    if not args.summarize_only:
        exercise(root, directory)
    summarize(root, directory, args.phase, binding)


if __name__ == "__main__":
    main()
