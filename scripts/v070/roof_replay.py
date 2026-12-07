"""Replay a bounded native-rate crop that isolated the legacy folded-score transport failure."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sys
import numpy as np

bench_path = Path(os.environ.get("SPF_PROC60_BENCH", "/srv/bulk/leo/research/20261207-processed-60m/bench"))
sys.path.insert(0, str(bench_path))
sys.path.insert(1, str(Path(__file__).resolve().parents[2]))

from profiles import ProcessedPlan, Trial, target
import run as bench
from scripts.v070.campaign import reserve

SOURCE = Path(
    "/srv/bulk/leo/research/20261207-roof20-processed-scan/comparison/fix-validation/inputs/roof100-000.ci16"
)
DIGEST = "5793a8bd08b2c52c949f0592a7e8ad2d1e6a6086681a0c82468501efd1f254bb"
N = 3_000_000


def prepared(_reader):
    original = SOURCE.read_bytes()
    if hashlib.sha256(original).hexdigest() != DIGEST:
        raise ValueError("roof100-000 source hash differs")
    iq = np.frombuffer(original, "<i2", count=2 * N).astype(np.int32) * 2
    if iq.min() < -2048 or iq.max() > 2047:
        raise ValueError("scaled fixture clips the DAC input")
    pack = (iq * 16).astype("<i2").tobytes()
    return bytearray(pack), dict(
        source=str(SOURCE),
        original_sha256=DIGEST,
        native_samples=N,
        crop_start=0,
        digital_gain=2,
        tx_sha256=hashlib.sha256(pack).hexdigest(),
    )


def grade(trial, archive):
    rows = [json.loads(x) for x in (archive / "records.jsonl").read_text().splitlines()]
    edges = [x for x in rows if x["kind"] == "edge"]
    folded = [
        x
        for x in edges
        if x["metrics"]["period_q16"] is None
        and x["metrics"]["lock_flags"] == 3
        and x["fields"]["confirmation"] >= 2
    ]
    freqs = [x["metrics"]["cfo_hz"] for x in folded]
    hit = [x for x in folded if abs(x["metrics"]["cfo_hz"] + 42725) <= 1500]
    return dict(
        passed=bool(hit),
        rows=len(edges),
        folded=len(folded),
        cfo_hz=freqs,
        cpu_cfo_match=len(hit),
        visits=[x for x in rows if x["kind"] == "visit"],
    )


def interrupted(*unused):
    raise InterruptedError("bounded fixture interrupted")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    for option in ("known-hosts", "budget-ledger", "output"):
        p.add_argument("--" + option, type=Path, required=True)
    p.add_argument("--expected-boot", required=True)
    a = p.parse_args()
    a.expected_firmware = "v0.70-plutoplus-spf-unified"
    a.gain_db = 40
    a.gain_mode = "manual"
    a.output.mkdir(exist_ok=False)
    bench.prepare = prepared
    bench.grade = grade
    t = Trial("roof100-000-crop", "edge-lower", 3, ProcessedPlan((target(3, "edge-lower", 100),), 2))
    signal.signal(signal.SIGALRM, interrupted)
    signal.signal(signal.SIGTERM, interrupted)
    with reserve(a.budget_ledger, t.name):
        signal.alarm(40)
        try:
            result = bench.execute(t, a, a.output)
        finally:
            signal.alarm(0)
    print(json.loads((a.output / (t.name + "-bench.json")).read_text())["science"])
    raise SystemExit(0 if result else 1)
