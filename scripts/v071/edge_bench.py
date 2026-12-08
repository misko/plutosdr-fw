"""Replay cabled upper/lower controls, save native ADC, and grade exported upper CFO."""

import argparse
import hashlib
import json
import signal
import statistics
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from pluto_plus.radio_lock import acquire_radio_lock

from scripts.v065 import ram
from scripts.v070.campaign import reserve
from scripts.v071 import package

WEAK_SHA = "90e4aecbe26319db10fd74265a33772743d02aff7e74b5ccadfb295874887fd7"
WEAK_CFO = -125244.140625
RATE = 60_000_000


def payload(source):
    raw = source.read_bytes()
    ram.require(
        hashlib.sha256(raw).hexdigest() == WEAK_SHA and len(raw) == 14_400_000, "unknown weak upper fixture"
    )
    iq = np.frombuffer(raw, "<i2").astype(np.int32) * 3
    ram.require(iq.min() >= -2048 and iq.max() <= 2047, "digital gain clips DAC")
    result = bytearray((iq * 16).astype("<i2").tobytes())
    return result, {
        "source": str(source),
        "original_sha256": WEAK_SHA,
        "native_samples": len(result) // 4,
        "digital_gain": 3,
        "tx_sha256": hashlib.sha256(result).hexdigest(),
    }


def grade_upper(trial, archive):
    records = [json.loads(line) for line in (archive / "records.jsonl").read_text().splitlines()]
    edges = [r for r in records if r["kind"] == "edge"]
    hits = [
        r
        for r in edges
        if r["fields"]["side"] == "upper"
        and r["metrics"]["period_q16"] is None
        and r["metrics"]["lock_flags"] == 3
        and r["fields"]["confirmation"] >= 2
    ]
    cfos = [r["metrics"]["cfo_hz"] for r in hits]
    qualified = [abs(hz - WEAK_CFO) <= 1000 for hz in cfos]
    return {
        "passed": bool(cfos)
        and all(qualified)
        and len(hits) == len(edges)
        and len({r["visit"] for r in hits}) >= 2,
        "rows": len(edges),
        "folded": len(hits),
        "folded_cfo_hz": cfos,
        "expected_cfo_hz": WEAK_CFO,
        "median_abs_error_hz": statistics.median(abs(c - WEAK_CFO) for c in cfos) if cfos else None,
        "folded_only": len(edges) == len(hits) and bool(hits),
    }


def interrupted(*unused):
    raise InterruptedError("replay interrupted")


def run(args):
    # Use the same pinned physical fixture/archive code as the v0.70 hardware run.
    sys.path.insert(0, str(args.bench))
    import fixed_edge_adc as adc
    import profiles
    import run as replay

    meta = json.loads((args.boot / "after.json").read_bytes())
    ram.require(
        meta["serial"] == ram.SERIAL and meta["firmware"] == package.VERSION and meta["physical_2r2t"] == "0",
        "incorrect single-profile boot",
    )
    settings = SimpleNamespace(
        expected_firmware=package.VERSION,
        expected_boot=meta["boot_id"],
        known_hosts=args.boot / "lan.known_hosts",
        gain_db=40,
        gain_mode="manual",
        budget_ledger=args.ledger,
        output=args.output,
    )
    args.output.mkdir(exist_ok=False, mode=0o700)
    if args.case in {"weak", "native"}:
        replay.prepare = lambda unused: payload(args.weak_source)
        replay.grade = grade_upper
        trial = profiles.Trial(
            "upper-fold-only", "edge-upper", 2, profiles.ProcessedPlan((profiles.target(2, "edge-upper", 100),), 2)
        )
    else:
        trial = profiles.plans()[
            {"upper": "mixed-edge-upper", "lower": "mixed-edge-lower", "quiet": "quiet"}[args.case]
        ]
    signal.signal(signal.SIGALRM, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    with reserve(args.ledger, "v071-" + args.case):
        signal.alarm(40)
        try:
            if args.case == "native":
                report = {
                    "schema": "v071-native-upper-witness/v1",
                    "serial": ram.SERIAL,
                    "boot": meta["boot_id"],
                    "source_cfo_hz": WEAK_CFO,
                    "rate_hz": RATE,
                    "channel": trial.channel,
                    "if_hz": trial.rx_if,
                }
                fixture = replay.Fixture(trial, settings, report)
                try:
                    with acquire_radio_lock(ram.SERIAL):
                        adc.take(settings, fixture, report)
                    report["passed"] = True
                finally:
                    ram.save(args.output / "capture.json", report)
            else:
                passed = replay.execute(trial, settings, args.output)
                ram.require(passed, "read the retained physical replay and science evidence")
        finally:
            signal.alarm(0)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case", choices=("upper", "lower", "quiet", "weak", "native"))
    for key in ("boot", "bench", "ledger", "output", "weak-source"):
        p.add_argument("--" + key, type=Path, required=True)
    run(p.parse_args())
