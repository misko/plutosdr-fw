"""One development radio, paused automation, and a bounded bench collection ledger."""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import subprocess
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

HOST = "192.168.1.15"
SERIAL = "104000b29905000e17000800065934759d"
LIMIT_SECONDS = 1800
RF_UNITS = (
    "leo-v052-adaptive",
    "leo-satellite-id-capture",
    "leo-xyz-fast-capture",
    "leo-qualification",
    "leo-release-qualification",
)
SCHEMA = "plutosdr-fw.v065-bench-budget/v1"


def utc():
    return datetime.now(timezone.utc).isoformat()


def automation_state():
    states = {}
    for unit in RF_UNITS:
        for kind in ("timer", "service"):
            name = unit + "." + kind
            result = subprocess.run(
                [
                    "systemctl",
                    "show",
                    name,
                    "-p",
                    "ActiveState",
                    "-p",
                    "MainPID",
                    "-p",
                    "LoadState",
                ],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            fields = dict(
                line.split("=", 1) for line in result.stdout.splitlines() if "=" in line
            )
            if result.returncode or fields.get("LoadState") == "not-found":
                raise RuntimeError("cannot attest RF automation: " + name)
            if (
                fields.get("ActiveState") not in ("inactive", "failed")
                or fields.get("MainPID", "0") != "0"
            ):
                raise RuntimeError("automated RF capture must remain paused: " + name)
            states[name] = fields
    return states


@contextmanager
def station_lock():
    guard = subprocess.Popen(
        [
            "sudo",
            "-n",
            "-u",
            "leo",
            "flock",
            "-n",
            "/run/leo-adaptive-pipeline.lock",
            "sh",
            "-c",
            "echo locked && exec cat >/dev/null",
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        if guard.stdout.readline() != b"locked\n":
            raise RuntimeError("station RF lock is occupied")
        yield
    finally:
        guard.stdin.close()
        guard.wait(timeout=5)


@contextmanager
def ledger_lock(path):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("budget ledger must not be a symlink")
    fd = os.open(str(path) + ".lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def save(path, value):
    temporary = Path(str(path) + ".tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w") as stream:
        json.dump(value, stream, indent=2, allow_nan=False)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def initialize(path, *, check_automation=True):
    path = Path(path)
    with ledger_lock(path):
        if path.exists():
            raise ValueError(
                "bench ledger already exists; keep the original collection budget"
            )
        state = automation_state() if check_automation else {}
        document = {
            "schema": SCHEMA,
            "host": HOST,
            "serial": SERIAL,
            "maximum_seconds": LIMIT_SECONDS,
            "initialized_utc": utc(),
            "host_boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
            "first_capture_monotonic_ns": None,
            "reserved_rf_seconds": 0.0,
            "attempts": [],
            "automation": state,
        }
        save(path, document)
    return document


def reserve(document, seconds, now_ns, boot_id):
    if document.get("closed_utc"):
        raise RuntimeError("bench collection is closed")
    if not math.isfinite(seconds) or not 0 < seconds <= 1:
        raise ValueError("each burst must be bounded to at most one second")
    if (
        document.get("schema"),
        document.get("host"),
        document.get("serial"),
        document.get("maximum_seconds"),
        document.get("host_boot_id"),
    ) != (SCHEMA, HOST, SERIAL, LIMIT_SECONDS, boot_id):
        raise ValueError(
            "bench ledger identity, host boot, or fixed 30-minute limit changed"
        )
    first = document["first_capture_monotonic_ns"]
    if first is None:
        first = document["first_capture_monotonic_ns"] = now_ns
    # Keep one minute of wall-time headroom. Downloading the sealed cache does
    # not extend the explicitly requested finite RF capture interval.
    if now_ns < first or (now_ns - first) / 1e9 + 60 > LIMIT_SECONDS:
        raise RuntimeError("30-minute bench collection window is closed")
    reserved = document["reserved_rf_seconds"] + seconds
    if reserved > LIMIT_SECONDS:
        raise RuntimeError("bench RF collection budget exhausted")
    document["reserved_rf_seconds"] = reserved
    attempt = {
        "started_utc": utc(),
        "started_monotonic_ns": now_ns,
        "nominal_seconds": seconds,
        "outcome": "reserved",
    }
    document["attempts"].append(attempt)
    return attempt


@contextmanager
def capture_guard(path, *, seconds):
    path = Path(path)
    with ledger_lock(path), station_lock():
        state = automation_state()
        document = json.loads(path.read_text())
        attempt = reserve(
            document,
            seconds,
            time.monotonic_ns(),
            Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
        )
        document["automation"] = state
        save(path, document)
        try:
            yield attempt
        except BaseException as error:
            attempt["outcome"] = "failed"
            attempt["error"] = repr(error)
            raise
        else:
            attempt["outcome"] = "complete"
        finally:
            attempt["ended_utc"] = utc()
            attempt["ended_monotonic_ns"] = time.monotonic_ns()
            save(path, document)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "status", "close"))
    parser.add_argument("--ledger", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "close":
        with ledger_lock(args.ledger):
            document = json.loads(args.ledger.read_text())
            document["closed_utc"] = utc()
            save(args.ledger, document)
    else:
        document = (
            initialize(args.ledger)
            if args.action == "init"
            else json.loads(args.ledger.read_text())
        )
    print(json.dumps(document, indent=2))
