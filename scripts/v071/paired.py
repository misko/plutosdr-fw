"""Run the development-radio paired capture, gain metadata, and selector tests in v0.71 RAM."""

import argparse
from pathlib import Path

from pluto_plus import bootstrap_firmware as ppu
from pluto_plus.radio_lock import acquire_radio_lock
from pluto_plus.scan_capabilities import scan_capabilities

from scripts.v065 import ram
from scripts.v067 import deploy
from scripts.v070 import qualify_paths, ram_test
from scripts.v070.campaign import reserve
from scripts.v071 import package


def run(args):
    actual = deploy.read(args.boot / "after.json")
    lan = ppu.BoundSshBootstrapTransport(
        interface=None,
        host=ram.HOST,
        password=args.password.read_text().rstrip("\n"),
        known_hosts_file=args.boot / "lan.known_hosts",
    )
    with reserve(args.ledger, "paired-raw-v8"):
        ram.require(ram.snapshot(lan, firmware=package.VERSION, single=False) == actual, "wrong boot")
        ram_test.idle(lan)
        caps = scan_capabilities("ip:" + ram.HOST, ram.SERIAL)
        ram.save(args.boot / "caps.json", caps)
        ram.require(
            caps["ordered_raw_v8"]["rx1_rx2"]["available"] and not caps["autonomous_processed"]["available"],
            "incorrect paired capabilities",
        )
        ram.save(args.boot / "raw.json", qualify_paths.raw(args.boot, False))
        ram_test.idle(lan)
    with reserve(args.ledger, "paired-hold-auto"), acquire_radio_lock(ram.SERIAL):
        ram.require(ram.snapshot(lan, firmware=package.VERSION, single=False) == actual, "boot changed")
        ram_test.idle(lan)
        # The previous harness checks its module's package.VERSION on every new IIO
        # context. Select the release under test for this invocation and restore it.
        previous = qualify_paths.package
        try:
            qualify_paths.package = package
            ram.save(args.boot / "paired-gain.json", qualify_paths.paired(lan, actual))
        finally:
            qualify_paths.package = previous
        ram.save(args.boot / "selector-guard.json", qualify_paths.verify_paired_guard(lan, actual))
        ram_test.idle(lan)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    for argument in ("boot", "ledger", "password"):
        p.add_argument("--" + argument, type=Path, required=True)
    run(p.parse_args())
