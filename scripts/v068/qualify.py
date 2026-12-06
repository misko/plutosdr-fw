"""Qualify per-IF dwell on the serial-bound cabled Pluto+ and regrade saved IQ offline."""
import argparse
import hashlib
from dataclasses import dataclass
import json
from pathlib import Path
import signal
import statistics
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v067 import campaign as previous
from scripts.v067 import qualify as bench
from scripts.v068 import package

SERIAL, URI = bench.SERIAL, bench.URI
RATE = 10_000_000
GUARD_SAMPLES = 200_000
BYTES_PER_SAMPLE = 8


@dataclass(frozen=True)
class Case:
    name: str
    ifs: tuple
    dwell: tuple
    tone_target: int | None = None

    @property
    def duration(self):
        # Two entire sweeps, including the per-recall work on the radio.
        return 0.4 + 2.6 * sum(d + 28 for d in self.dwell) / 1000


def cases():
    freqs = bench.frequencies(48)
    mixed = (20, 100, 20, 100)
    return [
        *(Case(f"tone-{i}", freqs[:4], mixed, i) for i in range(4)),
        Case("same-if-two-dwells", (freqs[0], freqs[0]), (20, 100)),
        Case("intermediate", freqs[:2], (37, 99)),
        Case("one-long", freqs[:1], (100,)),
        Case("alternating-48", freqs, (20, 100) * 24),
        Case("all-long-48", freqs, (100,) * 48),
    ]


def unique_cabled_blocks(iq):
    """Cabled analog IQ includes receiver noise; exact repeated blocks indicate stale samples."""
    per_ms = RATE // 1000
    if len(iq) % per_ms:
        raise ValueError("fractional millisecond in complete cabled IQ")
    for lane in (0, 2):
        seen = set()
        for start in range(0, len(iq), per_ms):
            block = iq[start:start + per_ms, lane:lane + 2].tobytes()
            fingerprint = hashlib.sha256(block).digest()
            if fingerprint in seen:
                raise ValueError("identical 1 ms blocks on a cabled RX lane")
            seen.add(fingerprint)
    return len(iq) // per_ms


def inspect_visits(directory, case, fixture):
    """Check lengths against the requested list and measure the RF present in each 20 ms section."""
    import numpy as np
    from pluto_plus.position_scan import PositionVisit
    from pluto_plus.tx2_loopback import analyze_tx2_splitter

    windows = {d: 0 for d in case.dwell}
    tones = []
    with (directory / "visits.bin").open("rb") as stream:
        while True:
            size, = struct.unpack("<I", stream.read(4))
            if size not in (128, 236):
                raise ValueError("unexpected wire receipt size")
            raw = stream.read(size)
            count, = struct.unpack("<Q", stream.read(8))
            if size == 128:
                if count or stream.read(1):
                    raise ValueError("terminal followed by data")
                break
            rec = PositionVisit.unpack(raw, version=8)
            want = case.dwell[rec.target]
            expected_samples = want * (RATE // 1000)
            if rec.requested_dwell_ms != want or count > expected_samples * BYTES_PER_SAMPLE:
                raise ValueError("visit does not match its target dwell")
            if rec.result.value != 1:
                stream.seek(count, 1)
                continue
            if (count != expected_samples * BYTES_PER_SAMPLE or rec.valid_end - rec.valid_start != expected_samples
                    or rec.valid_start - max(rec.transition_after, rec.selection_counter) < GUARD_SAMPLES):
                raise ValueError("complete visit does not cover its counter-timed guard and payload")
            windows[want] += 1
            if fixture is None:
                stream.seek(count, 1)
                continue
            iq = np.frombuffer(stream.read(count), dtype="<i2").reshape(expected_samples, 4)
            if np.any((iq <= -2047) | (iq >= 2047)):
                raise ValueError("clipping in the dual-RX capture")
            if rec.target != case.tone_target:
                continue
            tone_hz = fixture["dds_hz"] + fixture["readback_tx_lo_hz"] - rec.verified_frequency_hz
            distinct_blocks = unique_cabled_blocks(iq)
            segments = []
            for start in range(0, expected_samples, GUARD_SAMPLES):
                section = iq[start:start + GUARD_SAMPLES]
                pair = np.stack((section[:, 0] + 1j * section[:, 1], section[:, 2] + 1j * section[:, 3]))
                metrics = analyze_tx2_splitter(pair, sample_rate_hz=RATE, expected_tone_hz=tone_hz)
                segments.append(dict(offset_samples=start, samples=len(section), measured_hz=metrics.measured_tone_hz,
                                     snr_db=[rx.snr_db for rx in metrics.receivers]))
            tones.append(dict(visit=rec.visit, target=rec.target, verified_if_hz=rec.verified_frequency_hz,
                              valid_start=rec.valid_start, valid_end=rec.valid_end, segments=segments,
                              distinct_1ms_blocks_per_rx=distinct_blocks))
    if fixture is not None and len(tones) < 2:
        raise ValueError("fewer than two RF-confirmed visits to this target")
    return windows, tones


def grade(root, directory, case):
    from pluto_plus.position_scan_verify import verify_position_scan

    inputs = [directory / name for name in previous.SCAN_FILES]
    if case.tone_target is not None:
        inputs.append(directory / "fixture.json")

    def regrade():
        plan = previous.read(directory / "plan.json")
        capture = previous.read(directory / "capture.json")
        if (plan["schema"] != "spf.variable-dwell-plan/v1" or plan["dwell_ms"] != list(case.dwell)
                or plan["frequencies_hz"] != list(case.ifs) or capture["serial"] != SERIAL or capture["uri"] != URI):
            raise ValueError("archived IFs, dwell or serial differ from request")
        if capture["preparation"]["configured_kernel_buffers"] != 24:
            raise ValueError("expected 24 DMA blocks on the per-target dwell path")
        proof = verify_position_scan(directory, minimum_sweeps=2)
        terminal = capture["terminal"]
        if (terminal["error"] or terminal["skipped"] or terminal["invalid"]
                or not proof["verified"] or not proof["host_restoration"]):
            raise ValueError("scan lost visits or settings")
        fixture = None
        if case.tone_target is not None:
            source = previous.read(directory / "fixture.json")
            fixture = source["fixture"]
            if (not source["restoration"]["passed"] or fixture["logical_target"] != case.tone_target
                    or fixture["requested_tx_lo_hz"] != case.ifs[case.tone_target] or fixture["serial"] != SERIAL):
                raise ValueError("cabled tone settings or restoration differ")
        windows, tones = inspect_visits(directory, case, fixture)
        if sum(windows.values()) != terminal["delivered"]:
            raise ValueError("hardware terminal delivery count differs from archived windows")
        return dict(name=case.name, target_count=len(case.ifs), dwell_ms=list(case.dwell),
                    complete_sweeps=min(proof["complete_by_target"].values()), complete=proof["complete"],
                    iq_bytes=proof["iq_bytes"], windows_by_dwell=windows, timing=proof["timing"],
                    cancelled=terminal["cancelled"], restored=True, iq_counter_verified=True,
                    tone_visits=tones, tone_target=case.tone_target)
    return previous.bind_grade(root, inputs, regrade, directory / "verification.json")


def acquire(directory, case):
    from pluto_plus.position_scan_record import record_position_scan

    def capture(local):
        if case.tone_target is None:
            record_position_scan(URI, SERIAL, local, frequencies_hz=case.ifs,
                                 dwell_ms=case.dwell, duration=case.duration)
        else:
            bench.record_tone(local, case.ifs, case.tone_target, case.duration, -30, dwell_ms=case.dwell)
    bench.record_locally(directory, capture)


def check_identity():
    from pluto_plus.bootstrap_firmware import _inspect_iio_context
    facts = _inspect_iio_context(URI.removeprefix("ip:"))
    if (facts["hw_serial"], facts["fw_version"]) != (SERIAL, package.VERSION):
        raise ValueError("unexpected radio or firmware")


def bench_seconds(root):
    return sum(previous.read(p)["wall_s"] for p in root.glob("*-tests/**/capture.json")) + sum(
        previous.read(p)["wall_seconds"] for p in root.glob("*-tests/legacy-v5/*/report.json"))


def exercise(root, phase):
    from pluto_plus.position_scan_record import record_position_scan
    check_identity()
    directory = root / (phase + "-tests")
    directory.mkdir(exist_ok=True)
    for case in cases():
        path = directory / case.name
        if not path.exists():
            if bench_seconds(root) + case.duration + 60 > 1800:
                raise RuntimeError("RF time budget exhausted")
            acquire(path, case)
        result, _ = grade(root, path, case)
        print(f"{case.name}: {result['complete']} complete, {result['complete_sweeps']} sweeps", flush=True)
    v7 = directory / "legacy-v7"
    if not v7.exists():
        bench.record_locally(v7, lambda local: record_position_scan(
            URI, SERIAL, local, frequencies_hz=bench.frequencies(4), duration=1.5))
    previous.compatibility(directory)


def summarize(root, phase, artifact):
    from scripts.v068 import deploy

    directory = root / (phase + "-tests")
    paths = previous.phase_evidence(root, phase, artifact, version=package.VERSION, verify_ram_boot=lambda r, b: deploy.scanner.verify_ram_boot(r, b, deploy.RELEASE))
    results = []
    for case in cases():
        result, hashes = grade(root, directory / case.name, case)
        results.append(result)
        paths.update(hashes)
    legacy = {}
    from pluto_plus.position_scan_record import FREQUENCIES
    for name, (result, hashes) in (
            ("v5", previous.grade_v5(root, directory / "legacy-v5", version=package.VERSION)),
            ("v6", previous.grade_scan(root, directory / "legacy-v6", FREQUENCIES, legacy=True)),
            ("v7", previous.grade_scan(root, directory / "legacy-v7", bench.frequencies(4))),
            ("ordinary", previous.grade_ordinary(root, directory))):
        legacy[name] = result.get("complete", result.get("windows", result.get("bytes")))
        paths.update(hashes)
    tones = [r for r in results if r["tone_target"] is not None]
    if [r["tone_target"] for r in tones] != list(range(4)):
        raise ValueError("incomplete mixed-dwell tone coverage")
    mixed = dict(name="alternating-4", target_count=4, dwell_ms=tones[0]["dwell_ms"],
                 all_targets_verified=True, restored=True, iq_counter_verified=True,
                 complete_sweeps=min(r["complete_sweeps"] for r in tones),
                 complete=sum(r["complete"] for r in tones), iq_bytes=sum(r["iq_bytes"] for r in tones),
                 median_revisit_ms=statistics.median(r["timing"]["revisit"]["median"] for r in tones))
    controls = [{k: r[k] for k in ("name", "target_count", "dwell_ms", "restored", "iq_counter_verified",
                                    "complete_sweeps", "complete", "iq_bytes")} |
                {"median_revisit_ms": r["timing"]["revisit"]["median"]}
                for r in results if r["tone_target"] is None]
    report = dict(schema="plutosdr-fw.variable-dwell-qualification/v1", phase=phase, serial=SERIAL,
                  firmware=package.VERSION, dfu_sha256=artifact["dfu_sha256"], fit_sha256=artifact["fit_sha256"],
                  verified=True, tones_verified=True, archived_iq_regraded=True, restored=True, legacy_verified=True,
                  legacy=legacy, plans=[mixed, *controls], cases=results, evidence_sha256=paths,
                  both_phases_bench_seconds_so_far=bench_seconds(root))
    previous.save(root / (phase + "-qualification.json"), report)
    print(f"{phase} passed with {len(paths)} bound files", flush=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("phase", choices=("ram", "flash"))
    cli.add_argument("--hardware-root", type=Path, required=True)
    cli.add_argument("--artifact", type=Path, required=True)
    cli.add_argument("--summarize-only", action="store_true")
    args = cli.parse_args()
    artifact = json.loads(args.artifact.read_bytes())
    if artifact["firmware"] != package.VERSION or artifact["wire_version"] != 8:
        raise ValueError("incorrect artifact")
    def interrupted(signum, frame):
        raise InterruptedError("host interrupted the qualification")
    signal.signal(signal.SIGTERM, interrupted)
    if not args.summarize_only:
        exercise(args.hardware_root, args.phase)
    summarize(args.hardware_root, args.phase, artifact)


if __name__ == "__main__":
    main()
