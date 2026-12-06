"""Run or summarize exact-image variable scan qualification on the development radio."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import statistics
import subprocess
import sys
from pathlib import Path

if __package__:
    from .qualify import SERIAL, URI, VERSION, acquire, frequencies, record_locally, verify
else:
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


SCAN_FILES = ("plan.json", "setup.bin", "capture.json", "iq-hashes.jsonl", "visits.bin")


def bind_grade(root, inputs, grade, proof=None):
    """Hash the same stable archive files that the independent verifier actually read."""
    def identity(p):
        s = p.stat()
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

    before = {p: identity(p) for p in inputs}
    result = grade()
    paths = {str(p.relative_to(root)): digest(p) for p in before}
    if any(identity(p) != key for p, key in before.items()):
        raise ValueError("archive changed during independent verification")
    if proof is not None:
        save(proof, result)
        paths[str(proof.relative_to(root))] = digest(proof)
    return result, paths


def phase_evidence(root, phase, binding, *, version=VERSION, verify_ram_boot=None):
    if verify_ram_boot is None:
        if __package__:
            from .deploy import verify_ram_boot
        else:
            from deploy import verify_ram_boot

    if phase not in PHASES:
        raise ValueError("unexpected qualification phase")
    d = root / phase
    inputs = [d / name for name in ("candidate-binding.json", "plan.json", "result.json",
                                     "before.json", "after.json", "lan-after.json")]
    if phase == "flash":
        inputs.append(d / "attestation.json")

    def grade():
        plan, result = read(d / "plan.json"), read(d / "result.json")
        if (read(d / "candidate-binding.json") != binding or plan["fit_sha256"] != binding["fit_sha256"]
                or plan["image_sha256"] != binding["dfu_sha256"] or plan["expected_firmware"] != version
                or result["outcome"] != "success" or result["returned_serial"] != SERIAL
                or result["returned_firmware"] != version):
            raise ValueError("phase image or boot result mismatch")
        if phase == "ram":
            verify_ram_boot(root, binding)
        else:
            att = read(d / "attestation.json")
            before, after = read(d / "before.json"), read(d / "after.json")
            if (plan["target_serial"] != SERIAL or att["serial"] != SERIAL or att["firmware"] != version
                    or att["fit_sha256"] != binding["fit_sha256"]
                    or not all(att.get(key) is True for key in ("persistent_qspi_fit_verified",
                               "physical_2r2t", "protected_regions_verified", "usb_lan_verified"))
                    or before["boot_id"] == after["boot_id"] or after["serial"] != SERIAL
                    or after["firmware"] != version or after["physical_2r2t"] != "1"
                    or any(after[k] != binding[k] for k in ("iiod_sha256", "libiio_sha256"))
                    or read(d / "lan-after.json") != after):
                raise ValueError("persistent QSPI attestation mismatch")
    return bind_grade(root, inputs, grade)[1]


def grade_scan(root, case, expected, target=None, legacy=False):
    from pluto_plus.position_scan_verify import verify_position_scan

    inputs = [case / name for name in SCAN_FILES]
    if target is not None:
        inputs.append(case / "fixture.json")

    def grade():
        plan, capture = read(case / "plan.json"), read(case / "capture.json")
        schema = "spf.position-plan/v1" if legacy else "spf.variable-scan-plan/v1"
        if (plan["schema"] != schema or plan["frequencies_hz"] != list(expected)
                or capture["serial"] != SERIAL or capture["uri"] != URI):
            raise ValueError("archived scan plan or radio identity mismatch")
        if target is None:
            return verify_position_scan(case, minimum_sweeps=2)
        return verify(case, len(expected), target)
    return bind_grade(root, inputs, grade, case / "verification.json")


def grade_v5(root, directory, *, version=VERSION):
    rates = {2_500_000, 10_000_000}
    reports = sorted(directory.glob("*/report.json"))
    if {p.parent.name for p in reports} != {str(rate) for rate in rates}:
        raise ValueError("expected both legacy v5 rates")
    inputs = [directory / "summary.json", *reports]
    for p in reports:
        inputs.extend(sorted(p.parent.glob("*.ci16")))

    def grade():
        for p in reports:
            report = read(p)
            files = sorted(p.parent.glob("*.ci16"))
            count = len(report["records"])
            if (report["identity"]["hw_serial"] != SERIAL or report["identity"]["fw_version"] != version
                    or report["rx_mask"] != 3 or report["rate_hz"] != int(p.parent.name)
                    or count < 18 or [f.name for f in files] != [f"{i:05d}.ci16" for i in range(count)]
                    or sum(f.stat().st_size for f in files) != report["bytes"]):
                raise ValueError("incomplete legacy v5 IQ or identity")
        proof = directory / "verification.json"
        command("-E", HERE.parent / "v063/verify_iq.py", directory, "--output", proof)
        return read(proof)
    return bind_grade(root, inputs, grade, directory / "verification.json")


def grade_ordinary(root, directory):
    receipt, iq = directory / "ordinary.json", directory / "ordinary.ci16"
    def grade():
        r = read(receipt)
        if (r["passed"] is not True or r["serial"] != SERIAL or r["bytes"] != 32_768
                or iq.stat().st_size != r["bytes"] or digest(iq) != r["sha256"]):
            raise ValueError("ordinary dual-RX IQ or receipt mismatch")
        return r
    return bind_grade(root, [iq, receipt], grade)


def summarize(root, directory, phase, binding):
    if directory != root / (phase + "-tests"):
        raise ValueError("phase directory mismatch")
    paths = phase_evidence(root, phase, binding)

    def include(graded):
        result, bound = graded
        paths.update(bound)
        return result

    plans = []
    for n in (21, 48):
        expected = frequencies(n)
        def regrade(t):
            return grade_scan(root, directory / f"n{n}" / f"target-{t:02d}", expected, t)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = [include(row) for row in pool.map(regrade, range(n))]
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
    extra = [include(grade_scan(root, directory / f"geometry-{n}", frequencies(n)))
             for n in (1, 7, 8, 9, 32, 33, 47)]
    a, b = frequencies(2)
    repeated = include(grade_scan(root, directory / "repeated-if", (a, a, b, a)))
    legacy6 = include(grade_scan(root, directory / "legacy-v6", frequencies(24), legacy=True))
    legacy5 = include(grade_v5(root, directory / "legacy-v5"))
    ordinary = include(grade_ordinary(root, directory))
    if not (all(s["verified"] for s in extra) and repeated["verified"] and legacy6["verified"] and legacy5["passed"] and ordinary["passed"]):
        raise ValueError("geometry or compatibility verification incomplete")
    summary = dict(schema="plutosdr-fw.variable-scan-qualification/v1", phase=phase,
                   archived_iq_regraded=True,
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
