"""Share the scanner bench's durable RF budget across development-radio tests."""

import argparse
from contextlib import contextmanager
import fcntl
import json
import math
import os
from pathlib import Path
import time
import uuid

from scripts.v065 import bench, ram


def audit(ledger, preledger_seconds=0):
    """Include measured wall-time beyond an advance reservation, also on failure."""
    attempts = ledger["attempts"]
    charged = [row["reserved_seconds"] for row in attempts]
    elapsed = [math.ceil(row.get("elapsed_monotonic_seconds", 0)) for row in attempts]
    overage = sum(max(0, duration - charge) for duration, charge in zip(elapsed, charged, strict=True))
    return {
        "attempts": len(attempts),
        "formal_seconds": sum(charged),
        "conservative_timeout_extra_seconds": overage,
        "full_reader_preledger_raw_reservation_seconds": preledger_seconds,
        "conservative_seconds": sum(charged) + overage + preledger_seconds,
        "user_limit_seconds": 1800,
    }


def save(path, ledger):
    pending = path.with_name(path.name + ".new-" + uuid.uuid4().hex)
    with pending.open("x") as output:
        json.dump(ledger, output, indent=2)
        output.write("\n")
        output.flush()
        os.fsync(output.fileno())
    os.replace(pending, path)
    parent = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


@contextmanager
def reserve(path, name):
    """Retain the full advance debit on interruption or unverified cleanup."""
    path = Path(path)
    with path.with_suffix(".lock").open("a+b") as lock, bench.station_lock():
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        bench.automation_state()
        ledger = json.loads(path.read_bytes())
        ram.require(
            ledger["schema"] == "proc60-rf-budget/v1"
            and ledger["serial"] == ram.SERIAL
            and 0 < ledger["limit_seconds"] <= 1500,
            "incorrect cumulative RF ledger",
        )
        charges = [row["reserved_seconds"] for row in ledger["attempts"]]
        ram.require(
            all(type(n) is int and 1 <= n <= 40 for n in charges)
            and audit(ledger)["conservative_seconds"] + 40 <= ledger["limit_seconds"],
            "invalid or exhausted RF ledger",
        )
        start = time.monotonic()
        attempt = dict(
            name=name,
            reserved_seconds=40,
            initial_reservation_seconds=40,
            start=time.time(),
            outcome="reserved",
        )
        ledger["attempts"].append(attempt)
        save(path, ledger)
        try:
            yield
        except BaseException as exc:
            attempt.update(outcome="failed", error=repr(exc))
            raise
        else:
            bench.automation_state()
            elapsed = time.monotonic() - start
            attempt.update(
                outcome="completed",
                cleanup_verified=True,
                reserved_seconds=max(1, min(40, math.ceil(elapsed))),
            )
        finally:
            attempt.update(end=time.time(), elapsed_monotonic_seconds=time.monotonic() - start)
            save(path, ledger)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--preledger-seconds", type=int, default=0)
    args = parser.parse_args()
    if args.preledger_seconds < 0:
        parser.error("preledger seconds must be nonnegative")
    print(json.dumps(audit(json.loads(args.ledger.read_bytes()), args.preledger_seconds), indent=2))
