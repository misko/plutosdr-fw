"""Verify both operator-cycled QSPI boots and their functional archives offline."""

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.v065 import ram
from scripts.v067 import deploy
from scripts.v070 import flash, package, ram_test


def audit(image_dir, dual, single):
    release, _ = ram_test.image_files(image_dir)
    preceding_return = None
    for folder, source, target in ((dual, "1r1t", "2r2t"), (single, "2r2t", "1r1t")):
        before = deploy.read(folder / "before.json")
        after = deploy.read(folder / "after.json")
        ready = deploy.read(folder / "ready-for-power-cycle.json")
        installed = deploy.read(folder / "installed.json")
        park = deploy.read(folder / "park.json")
        ram.require(
            (folder / "operator-power-cycled").is_file()
            and release == deploy.read(folder / "binding.json")
            and after == deploy.read(folder / "lan-after.json")
            and ready["active"] == source
            and ready["queued"] == target
            and ready["dma_disabled"]
            and ready["boot_id"] == before["boot_id"]
            and ready["tx_lo_powerdown"] == 1
            and ready["fit_sha256"] == installed["qspi_fit_sha256"] == release["fit_sha256"]
            and installed["from_qspi"]
            and before["boot_id"] != after["boot_id"] == installed["boot_id"]
            and (preceding_return is None or preceding_return == before)
            and before["serial"] == after["serial"] == ram.SERIAL
            and before["firmware"] == after["firmware"] == package.VERSION
            and after["physical_2r2t"] == str(int(target == "2r2t"))
            and all(before[k] == after[k] for k in ("mtd0_sha256", "mtd2_sha256", "mtd3_sha256"))
            and all(release[k] == after[k] for k in ("iiod_sha256", "libiio_sha256"))
            and park["boot_id"] == after["boot_id"]
            and park["tx_lo_powerdown"] == 1
            and park["dma_disabled"]
            and park["gain_db"] == [-80.0] * (2 if target == "2r2t" else 1),
            "cold boot, installed digest, parked state or reciprocal topology chain failed",
        )
        flash.verify_capture_paths(folder, after, target)
        if target == "2r2t":
            gain = deploy.read(folder / "paired-stepped.json")
            frames = gain["frames"]
            events = [event for frame in frames for event in frame["events"]]
            directions = {event["direction"] for event in events}
            ram.require(
                gain["passed"]
                and gain["boot_id"] == after["boot_id"]
                and directions == {"INCREASE", "DECREASE"}
                and all(
                    0 < (right["sequence"] - left["sequence"]) % 2**32 < 2**31
                    for left, right in zip(events, events[1:])
                )
                and all(
                    frame["state"] == "ARMED_AUTO"
                    and frame["faults"] == 0
                    and frame["indices"][0] == frame["indices"][1]
                    for frame in frames
                ),
                "installed bidirectional paired gain proof failed",
            )
        preceding_return = after
    return release["fit_sha256"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("image-dir", "dual", "single"):
        parser.add_argument("--" + option, type=Path, required=True)
    args = parser.parse_args()
    print(audit(args.image_dir, args.dual, args.single))
