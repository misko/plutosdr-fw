"""Install the exact dual-profile RAM-qualified release on the development radio via LAN."""

import argparse
import shutil
from dataclasses import asdict
from pathlib import Path

from pluto_plus import bootstrap_firmware as ppu
from pluto_plus.radio_lock import acquire_radio_lock

from scripts.v065 import bench, ram
from scripts.v067 import deploy
from scripts.v070 import ram_test
from scripts.v071 import package
from scripts.v071 import ram as qualification

PROFILE = "unified-v071-from-v070-1r1t"


def verify_ram(h, spec):
    def read(name):
        return deploy.read(h / name)

    for name, paired in (("single", False), ("dual", True)):
        d = h / name
        before, after = deploy.read(d / "before.json"), deploy.read(d / "after.json")
        plan, receipt = deploy.read(d / "plan.json"), deploy.read(d / "result.json")
        ram.require(
            deploy.read(d / "binding.json") == spec
            and plan["serial"] == ram.SERIAL
            and plan["fit_sha256"] == spec["fit_sha256"]
            and plan["image_sha256"] == spec["dfu_sha256"]
            and plan["before_firmware"] == before["firmware"]
            and receipt["outcome"] == "success"
            and receipt["returned_serial"] == ram.SERIAL
            and receipt["returned_firmware"] == package.VERSION
            and "volatile_dfu_downloaded" in receipt["phases"]
            and "return_attested" in receipt["phases"]
            and after["firmware"] == package.VERSION
            and after["physical_2r2t"] == str(int(paired))
            and after == deploy.read(d / "lan-after.json")
            and before["boot_id"] != after["boot_id"],
            "RAM plan, boot or serial mismatch",
        )
    baseline, restored = read("baseline/snapshot.json"), read("restore/after.json")
    ram.require(
        read("single/before.json") == baseline
        and read("dual/before.json") == read("single/after.json")
        and read("dual/after.json") == read("restore/before.json")
        and read("restore/lan-after.json") == restored
        and baseline["boot_id"] != restored["boot_id"]
        and all(v == restored[k] for k, v in baseline.items() if k not in {"boot_id", "eth0_mac"})
        and read("restore/installed.json")["qspi_fit_sha256"] == package.PARENT
        and read("single/settings-before.json") == read("restore/settings-after.json"),
        "baseline identity, QSPI partitions or RF settings were not restored",
    )
    weak = read("weak/upper-fold-only-bench.json")
    native = read("native-cfo.json")
    ram.require(
        weak["archive_verification"]["passed"]
        and weak["science"]["folded_only"]
        and weak["passed"]
        and native["passed"]
        and native["fpga_rows"] == weak["science"]["folded"]
        and native["max_abs_error_hz"] <= 1000
        and read("native/capture.json")["passed_transport"]
        and read("quiet/quiet-bench.json")["science"]["rows"] == 0
        and all(read(f"{side}/mixed-edge-{side}-bench.json")["passed"] for side in ("upper", "lower"))
        and read("dual/raw.json")["verified"]
        and read("dual/paired-gain.json")["verified"]
        and read("dual/selector-guard.json")["verified"],
        "RAM science or paired qualification failed",
    )
    return restored


def run(args):
    spec, image = qualification.binding(args.image_dir)
    restored = verify_ram(args.hardware, spec)
    profile = ppu.STANDALONE_FLASH_PROFILES[PROFILE]
    ram.require(
        profile.persistent_allowed
        and profile.policy.asset_sha256 == spec["dfu_sha256"]
        and profile.policy.fit_body_sha256 == spec["fit_sha256"]
        and profile.allowed_before_firmwares == (qualification.PARENT,),
        "wrong persistent profile",
    )
    password = args.password.read_text().rstrip("\n")
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        paused = bench.automation_state()
        d = args.output
        d.mkdir(exist_ok=False, mode=0o700)
        pin = d / "lan.known_hosts"
        shutil.copyfile(args.hardware / "restore/lan.known_hosts", pin)
        pin.chmod(0o600)
        lan, before = deploy.runtime_pair(ppu, profile, password, pin, d, qualification.PARENT, True)
        ram.require(
            before == restored
            and qualification.topology(lan) == {"active": "1r1t", "next": "1r1t"}
            and deploy.qspi_hash(lan, qualification.PARENT_BYTES) == package.PARENT,
            "restored source or queued topology changed",
        )
        env = deploy.environment(lan)
        ram_test.idle(lan)
        ram.save(d / "before.json", before)
        ram.save(d / "binding.json", spec)
        plan, frm = ppu.prepare_lan_flash_plan(
            image, serial=ram.SERIAL, host=ram.HOST, mutation_profile_id=PROFILE, flash_transport=lan
        )
        ram.require(
            plan.fit_sha256 == spec["fit_sha256"]
            and plan.frm_sha256 == spec["frm_sha256"]
            and plan.target_serial == ram.SERIAL
            and plan.flash_safety is not None,
            "flash plan mismatch",
        )
        ram.save(d / "plan.json", asdict(plan))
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
            receipt_directory=d / "receipts",
            transport=lan,
            host_key_rotator=rotate,
            return_timeout_s=180,
        )
        ram.save(d / "result.json", asdict(result))
        ram.require(result.outcome == "success", "inspect the receipt and reconcile any dispatched write")
        after, usb = deploy.returned(ppu, profile, password, pin, d, before, package.VERSION, True)
        ram.require(
            before["boot_id"] != after["boot_id"]
            and before["mtd3_sha256"] != after["mtd3_sha256"]
            and all(before[k] == after[k] for k in ("serial", "root_model", "mtd0_sha256", "mtd2_sha256"))
            and deploy.environment(usb) == {**env, b"fit_size": f"{spec['fit_bytes']:X}".encode()}
            and all(after[key] == spec[key] for key in ("iiod_sha256", "libiio_sha256"))
            and deploy.qspi_hash(usb, spec["fit_bytes"]) == spec["fit_sha256"]
            and qualification.topology(usb) == {"active": "1r1t", "next": "1r1t"},
            "persistent image, boot settings, or protected region mismatch",
        )
        ram_test.idle(usb)
        ram.save(d / "park.json", ram_test.park(usb, after))
        ram.save(d / "settings-after.json", qualification.settings(usb))
        ram.save(
            d / "installed.json",
            {
                "from_qspi": True,
                "qspi_fit_sha256": spec["fit_sha256"],
                "protected_regions_verified": True,
                "boot_id": after["boot_id"],
            },
        )
        ram.require(bench.automation_state() == paused, "automation changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("image-dir", "hardware", "output", "password"):
        parser.add_argument("--" + arg, type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    run(parser.parse_args())
