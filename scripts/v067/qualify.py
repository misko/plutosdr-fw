"""Exercise a v7 list on the cabled development Pluto+ and grade its saved IQ."""

import argparse
import dataclasses
import importlib.util
import json
import shutil
import tempfile
import struct
import time
from pathlib import Path

here = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("fixture_v064", here.parent / "v064/qualify_tones.py")
fixture_v064 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture_v064)
SERIAL, URI = fixture_v064.SERIAL, fixture_v064.URI
VERSION = "v0.67-plutoplus-spf-variable-scan"


def frequencies(n):
    from pluto_plus.position_scan_record import FREQUENCIES
    if not 1 <= n <= 48:
        raise ValueError("expected 1–48 IFs")
    return (FREQUENCIES + tuple(hz + 7_500_000 for hz in FREQUENCIES))[:n]


def inspect_iq(directory, target, fixture):
    """Read actual archived samples, including both RX lanes, after the recorder closes."""
    import numpy as np
    from pluto_plus.position_scan import PositionVisit
    from pluto_plus.tx2_loopback import analyze_tx2_splitter

    rows = []
    clipped = 0
    with (directory / "visits.bin").open("rb") as stream:
        while prefix := stream.read(4):
            size, = struct.unpack("<I", prefix)
            if size not in (232, 128):
                raise ValueError("unexpected v7 receipt length")
            raw = stream.read(size)
            count, = struct.unpack("<Q", stream.read(8))
            if size == 128:
                if count or stream.read(1):
                    raise ValueError("malformed terminal record")
                break
            record = PositionVisit.unpack(raw, version=7)
            if count > 1_600_000:
                raise ValueError("unbounded archive window")
            payload = stream.read(count)
            if len(payload) != count:
                raise ValueError("truncated payload")
            if record.result.value != 1:
                continue
            iq = np.frombuffer(payload, dtype="<i2").reshape(200_000, 4)
            clipped += int(np.count_nonzero((iq <= -2047) | (iq >= 2047)))
            if record.target != target:
                continue
            expected = fixture["dds_hz"] + fixture["readback_tx_lo_hz"] - record.verified_frequency_hz
            pair = np.stack((iq[:, 0] + 1j * iq[:, 1], iq[:, 2] + 1j * iq[:, 3]))
            result = analyze_tx2_splitter(pair, sample_rate_hz=10_000_000, expected_tone_hz=expected)
            rows.append({"visit": record.visit, "slot_generation": record.slot_generation,
                         "verified_if_hz": record.verified_frequency_hz, "tone": dataclasses.asdict(result)})
    if clipped or len(rows) < 2:
        raise ValueError(f"clip count {clipped}, {len(rows)} tone observations")
    return rows


def record_locally(directory, capture):
    """Let the recorder flush and mute the fixture before copying IQ to the archive."""
    if directory.exists():
        raise FileExistsError(directory)
    directory.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="v067-capture-") as scratch:
        local = Path(scratch) / "capture"
        try:
            capture(local)
        finally:
            if local.is_dir():
                # Expose a case only after every file (including fault receipts) is copied.
                with tempfile.TemporaryDirectory(prefix=".v067-copy-", dir=directory.parent) as dest:
                    copied = Path(dest) / "capture"
                    shutil.copytree(local, copied)
                    copied.rename(directory)


def acquire(directory, n, target, duration, gain):
    record_locally(directory, lambda local: record_tone(local, frequencies(n), target, duration, gain))


def record_tone(directory, plan, target, duration, gain, **recorder_options):
    import adi
    from pluto_plus.hardware.iio import _mute_transmit
    from pluto_plus.hardware.preflight import verify_metadata_runtime
    from pluto_plus.position_scan_record import record_position_scan

    verify_metadata_runtime(3)
    fixture = fixture_v064.ToneFixture(target, plan[target], gain, radio_factory=adi.ad9361,
                                       mute_transmit=_mute_transmit, target_count=len(plan))
    start = None

    def enable(prepared):
        nonlocal start
        start = time.monotonic()
        fixture.enable(prepared)

    def close():
        try:
            fixture.close()
        finally:
            if start is not None:
                data = {"fixture": fixture.receipt, "restoration": fixture.cleanup,
                        "rf_seconds": time.monotonic() - start}
                (directory / "fixture.json").write_text(json.dumps(data, indent=2) + "\n")

    record_position_scan(URI, SERIAL, directory, frequencies_hz=plan, duration=duration,
                         gain_db=40, before_start_hook=enable, after_close_hook=close, **recorder_options)


def verify(directory, n, target):
    from pluto_plus.position_scan_verify import verify_position_scan

    capture = json.loads((directory / "capture.json").read_bytes())
    if capture["serial"] != SERIAL or capture["uri"] != URI:
        raise ValueError("foreign scan capture")
    data = json.loads((directory / "fixture.json").read_bytes())
    fixture = data["fixture"]
    if (not data["restoration"]["passed"] or fixture["serial"] != SERIAL or
            fixture["requested_tx_lo_hz"] != frequencies(n)[target] or fixture["logical_target"] != target):
        raise ValueError("fixture target identity or TX restoration mismatch")
    result = verify_position_scan(directory, minimum_sweeps=2)
    if result["target_count"] != n or capture["terminal"]["skipped"] or capture["terminal"]["invalid"]:
        raise ValueError("visit accounting failed")
    rows = inspect_iq(directory, target, fixture)
    report = {"verified": True, "target": target, "requested_if_hz": fixture["requested_tx_lo_hz"],
              "rf_seconds": data["rf_seconds"], "saved_iq": result, "tone_observations": rows}
    (directory / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("record", "verify"))
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--count", type=int, required=True, choices=range(1, 49), metavar="1..48")
    parser.add_argument("--targets", help="Comma-separated zero-based TX target indices. Defaults to every IF.")
    parser.add_argument("--duration", type=float, help="Seconds per acquisition")
    parser.add_argument("--tx-gain-db", type=float, default=-30.0)
    args = parser.parse_args()
    targets = list(range(args.count)) if args.targets is None else [int(s) for s in args.targets.split(",")]
    duration = args.duration if args.duration is not None else max(0.6, 0.102 * args.count + 0.3)
    if len(set(targets)) != len(targets) or not all(0 <= t < args.count for t in targets):
        raise ValueError("invalid target group")
    if not 0 < duration <= 30 or not -80 <= args.tx_gain_db <= -30:
        raise ValueError("fixture duration or TX gain outside bounds")
    if args.action == "record":
        from pluto_plus import bootstrap_firmware
        facts = bootstrap_firmware._inspect_iio_context(URI.removeprefix("ip:"))
        if (facts["hw_serial"], facts["fw_version"]) != (SERIAL, VERSION):
            raise ValueError("unexpected radio or firmware")
    for target in targets:
        directory = args.output / f"target-{target:02d}"
        if args.action == "record":
            acquire(directory, args.count, target, duration, args.tx_gain_db)
        result = verify(directory, args.count, target)
        print(f"N={args.count} target={target} visits={result['saved_iq']['complete']}"
              f" tone_matches={len(result['tone_observations'])}", flush=True)


if __name__ == "__main__":
    main()
