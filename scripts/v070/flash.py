"""Qualify both RAM configurations and install that exact image on development radio .15."""

import argparse
from dataclasses import asdict
import json
import hashlib
from pathlib import Path
import shutil
import sys
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.v070 import cabled_lower, package, ram_test
from scripts.v065 import bench, ram
from scripts.v067 import deploy
from scripts.rx1_scan_xyz import release as previous
from pluto_plus import bootstrap_firmware as ppu
from pluto_plus.radio_lock import acquire_radio_lock


def verify_folded(folder, boot):
    trial = "roof100-000-crop"
    evidence = deploy.read(folder / (trial + "-bench.json"))
    with (folder / trial / "records.jsonl").open() as source:
        records = [json.loads(line) for line in source]
    rows = {row["event_sample"]: row for row in records if row["kind"] == "edge"}
    raw = (folder / "table.hex").read_text().splitlines()
    ram.require(raw and raw[0].startswith("status 2 count "), "missing completed FPGA row table")
    table = [[int(word, 16) for word in line.split()] for line in raw[1:]]
    ram.require(
        records[0]["boot_id"] == boot.replace("-", "")
        and evidence["fixture"]["original_sha256"]
        == "5793a8bd08b2c52c949f0592a7e8ad2d1e6a6086681a0c82468501efd1f254bb"
        and evidence["archive_verification"]["passed"]
        and evidence["passed"]
        and len(table) == int(raw[0].split()[3])
        and all(len(words) == 32 for words in table),
        "wrong weak-edge fixture, boot or archive",
    )
    checked = 0
    for words in table:
        peak, runner = words[27:29]
        if peak <= 256:
            continue
        event = (words[1] << 32) | words[0]
        row = rows[event]
        ram.require(
            row["fields"]["side"] == "lower"
            and row["fields"]["confirmation"] >= 2
            and row["metrics"]["lock_flags"] == 3
            and row["metrics"]["period_q16"] is None
            and abs(row["metrics"]["cfo_hz"] + 42725) <= 1500
            and 0 <= runner <= peak <= 511
            and row["fields"]["margin_ppm"] == (peak - runner) * 1_000_000 // 512,
            "folded FPGA observation differs from its serialized record",
        )
        checked += 1
    ram.require(checked, "no above-256 folded FPGA score exercised")


def verify_mode(folder, binding, mode):
    def read(name):
        return deploy.read(folder / name)

    single = mode == "1r1t"
    before = read("before.json")
    actual = read("after.json")
    result = read("result.json")
    plan = read("plan.json")
    ram.require(
        read("binding.json") == binding
        and plan["image_sha256"] == binding["dfu_sha256"]
        and plan["fit_sha256"] == binding["fit_sha256"]
        and plan["serial"] == ram.SERIAL
        and plan["before_firmware"] == before["firmware"]
        and result["outcome"] == "success"
        and {"volatile_dfu_downloaded", "return_attested", "tx_safe_attested"} <= set(result["phases"])
        and result["returned_serial"] == ram.SERIAL,
        "unverified RAM download",
    )
    ram.require(
        actual == read("lan-after.json")
        and actual["serial"] == ram.SERIAL
        and before["boot_id"] != actual["boot_id"]
        and actual["firmware"] == package.VERSION
        and actual["physical_2r2t"] == ("0" if single else "1")
        and all(actual[k] == binding[k] for k in ("iiod_sha256", "libiio_sha256"))
        and all(before[k] == actual[k] for k in ("mtd0_sha256", "mtd2_sha256", "mtd3_sha256")),
        "unverified RAM return",
    )
    verify_capture_paths(folder, actual, mode)
    return before, actual


def verify_capture_paths(folder, actual, mode):
    def read(name):
        return deploy.read(folder / name)

    single = mode == "1r1t"
    caps = read("caps.json")
    raw = read("raw.json")
    ram.require(
        caps["serial"] == ram.SERIAL
        and caps["firmware"] == package.VERSION
        and caps["topology"] == mode
        and caps["autonomous_processed"]["available"] == single
        and caps["ordered_raw_v8"]["rx1_rx2"]["available"] != single
        and len(caps["adc_scan_lanes"]) == (2 if single else 4)
        and raw["verified"]
        and raw["rx_mask"] == (1 if single else 3)
        and raw["dwell_ms"] == [20, 100]
        and raw["host_restoration"]
        and raw["bytes_per_sample"] == (4 if single else 8)
        and min(raw["complete_by_target"].values()) >= 2,
        "capability or raw scan proof failed",
    )
    if single:
        verify_folded(folder / "roof-crop", actual["boot_id"])
        trials = ["quiet", "mixed-xyz", "mixed-id", "mixed-edge-lower", "mixed-edge-upper"]
        for name in trials:
            evidence = read(f"processed/{name}-bench.json")
            grade = evidence["science"]
            archive = read(f"processed/{name}/report.json")
            passed = (
                cabled_lower.assess(evidence, archive)["passed"]
                if name == "mixed-edge-lower"
                else evidence["passed"]
            )
            ram.require(
                passed
                and evidence["archive_verification"]["passed"]
                and grade["far_off_target_rows"] == 0
                and grade["intervals"]["inconsistent"] == 0,
                "processed scan did not qualify: " + name,
            )
            trial = folder / "processed" / name
            report = deploy.read(trial / "report.json")
            identity = deploy.read(trial / "host-before.json")["identity"]
            with (trial / "records.jsonl").open() as rows:
                header = json.loads(rows.readline())
            ram.require(
                report["serial"] == identity["hw_serial"] == ram.SERIAL
                and identity["firmware"] == package.VERSION
                and header["kind"] == "capabilities"
                and header["boot_id"] == actual["boot_id"].replace("-", ""),
                "unbound scan report: " + name,
            )
            for key, digest in report["files"].items():
                path = (trial / key).resolve()
                ram.require(
                    path.is_relative_to(trial.resolve()) and path.is_file(), "unexpected scan archive file"
                )
                with path.open("rb") as stream:
                    ram.require(
                        hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                        "archived scan file changed: " + key,
                    )
            if name == "quiet":
                ram.require(grade["rows"] == 0, "false event in quiet control")
            if name == "mixed-xyz":
                ram.require(grade["complete_correct"] and grade["opposite_bits"] == 0, "XYZ bit errors")
            if name == "mixed-id":
                ram.require(
                    grade["complete_marker_confirmed_pairs"] and grade["wrong_complete"] == 0, "ID bit errors"
                )
            if name == "mixed-edge-upper":
                ram.require(
                    grade["independently_confirmed"] and not grade["pilot_clock_matches"]["unmatched"],
                    "unmatched edge observation",
                )
    else:
        guard = read("selector-guard.json")
        ram.require(guard["verified"] and guard["boot_id"] == actual["boot_id"], "paired bit-rx guard failed")
        gain = read("paired-gain.json")
        ram.require(
            gain["verified"]
            and gain["boot_id"] == actual["boot_id"]
            and gain["hold"]["frames"] >= 2
            and gain["auto_frames"] >= 2
            and all(left == right for left, right in gain["auto_indices"]),
            "paired gain did not qualify",
        )


def install(args):
    binding, image = ram_test.image_files(args.image_dir)
    stock = deploy.read(args.stock_dir / "artifact.json")
    ram.require(
        stock["firmware"] == previous.VERSION
        and stock["fit_sha256"] == "019f51bbcf921e49880188b15bbf80095921c54d236dcc00540f7280d85474dd",
        "wrong previous image",
    )
    first, single = verify_mode(args.single, binding, "1r1t")
    second, dual = verify_mode(args.dual, binding, "2r2t")
    restored = deploy.read(args.restore / "after.json")
    ram.require(
        first["firmware"] == previous.VERSION
        and single == second
        and dual == deploy.read(args.restore / "before.json")
        and restored["firmware"] == previous.VERSION
        and restored == deploy.read(args.restore / "lan-after.json")
        and deploy.read(args.restore / "installed.json")["qspi_fit_sha256"] == stock["fit_sha256"],
        "RAM mode chain or recovery to QSPI differs",
    )
    selected = deploy.read(args.dual / "selection.json")
    reset = deploy.read(args.restore / "selection.json")
    ram.require(
        selected["choice"] == "2r2t"
        and reset["choice"] == "1r1t"
        and selected["old_fixups_sha256"] == reset["new_fixups_sha256"],
        "selector restoration failed",
    )
    args.output.mkdir(parents=True, exist_ok=False, mode=0o700)
    pin = args.output / "lan.known_hosts"
    shutil.copyfile(args.restore / "lan.known_hosts", pin)
    pin.chmod(0o600)
    password = args.password_file.read_text().rstrip("\n")
    release = SimpleNamespace(
        profile_prefix="unified-v070",
        package=package,
        baseline_single=True,
        target_single=True,
        baseline=previous.VERSION,
    )
    pid, profile = deploy.register(ppu, binding, image, True, release)
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        paused = bench.automation_state()
        lan, before = deploy.runtime_pair(ppu, profile, password, pin, args.output, previous.VERSION, True)
        ram.require(
            before == restored and deploy.qspi_hash(lan, stock["fit_bytes"]) == stock["fit_sha256"],
            "radio or previous FIT changed after RAM qualification",
        )
        env = deploy.environment(lan)
        ram_test.idle(lan)
        ram.save(args.output / "before.json", before)
        ram.save(args.output / "binding.json", binding)
        plan, frm = ppu.prepare_lan_flash_plan(
            image, serial=ram.SERIAL, host=ram.HOST, mutation_profile_id=pid, flash_transport=lan
        )
        ram.save(args.output / "plan.json", asdict(plan))
        if not args.execute:
            return

        def rotate():
            return ppu.rotate_lan_ssh_host_key_after_attested_return(
                serial=ram.SERIAL,
                host=ram.HOST,
                expected_firmware=package.VERSION,
                expected_metadata_abi=3,
                password=password,
                known_hosts_file=pin,
            )

        result = ppu.execute_lan_flash_plan(
            plan,
            frm,
            confirmation=plan.confirmation_phrase,
            receipt_directory=args.output / "receipts",
            transport=lan,
            host_key_rotator=rotate,
            return_timeout_s=180,
        )
        ram.save(args.output / "result.json", asdict(result))
        ram.require(result.outcome == "success", "inspect the PPU receipt to reconcile the dispatched write")
        after, usb = deploy.returned(ppu, profile, password, pin, args.output, before, package.VERSION, True)
        ram.require(
            before["boot_id"] != after["boot_id"]
            and before["mtd3_sha256"] != after["mtd3_sha256"]
            and all(before[k] == after[k] for k in ("mtd0_sha256", "mtd2_sha256", "serial", "root_model"))
            and deploy.environment(usb) == {**env, b"fit_size": f"{binding['fit_bytes']:X}".encode()}
            and deploy.qspi_hash(usb, binding["fit_bytes"]) == binding["fit_sha256"],
            "persistent image, partition or environment check failed",
        )
        ram.require(bench.automation_state() == paused, "automation configuration changed")
        ram_test.idle(usb)
        ram.save(args.output / "park.json", ram_test.park(usb, after))
        ram.save(
            args.output / "installed.json",
            {"qspi_fit_sha256": binding["fit_sha256"], "boot_id": after["boot_id"], "from_qspi": True},
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("single", "dual", "restore", "stock-dir", "image-dir", "password-file", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    install(parser.parse_args())
