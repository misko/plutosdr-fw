"""Qualify the release image in RAM and install it on the serial-bound .15 Pluto+."""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
import errno
import gzip
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
from types import ModuleType
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v065 import bench, ram
from scripts.v067 import package as pack

require = pack.require
STOCK = ram.pack.VERSION
STOCK_FIT_BYTES = 12817335
STOCK_FIT_SHA = "9e76e90de7ef50c07663677f438334dea8dd554088e31d435c2b8eeed991c13b"


def verify_fixed_scan_plans(plans):
    for count in (21, 48):
        rows = [row for row in plans if row["target_count"] == count]
        require(len(rows) == 1 and rows[0]["complete_sweeps"] >= 2 and
                all(rows[0][key] is True for key in ("all_targets_verified", "iq_counter_verified", "restored")),
                f"missing qualification of {count} targets")


@dataclass(frozen=True)
class Release:
    package: ModuleType
    artifact_schema: str
    wire_version: int
    qualification_schema: str
    profile_prefix: str
    baseline: str
    baseline_fit_bytes: int
    baseline_fit_sha256: str
    baseline_single: bool
    verify_plans: Callable | None
    extra_artifact_fields: tuple = ()
    target_single: bool = False
    artifact_reader: Callable | None = None
    qualification_proof: Callable | None = None


V067 = Release(pack, "plutosdr-fw.variable-scan-artifact/v1", 7,
               "plutosdr-fw.variable-scan-qualification/v1", "variable-v067",
               STOCK, STOCK_FIT_BYTES, STOCK_FIT_SHA, True, verify_fixed_scan_plans)


def read(path):
    return json.loads(path.read_bytes())


def artifact(directory, release=V067):
    if release.artifact_reader:
        return release.artifact_reader(directory)
    package = release.package
    record = read(directory / "artifact.json")
    image = directory / (package.STEM + ".dfu")
    raw = image.read_bytes()
    fit = package.cpio.fit_body(raw)
    require(record["schema"] == release.artifact_schema
            and record["firmware"] == package.VERSION and record["variant"] == "2r2t"
            and record["wire_version"] == release.wire_version and record["maximum_targets"] == 48
            and all(record.get(k) == v for k, v in release.extra_artifact_fields)
            and record["parent_dfu_sha256"] == package.PARENT_SHA, "unexpected release profile")
    expected = {".dfu": raw, ".itb": fit, ".frm": fit + hashlib.md5(fit).hexdigest().encode() + b"\n"}
    for suffix, data in expected.items():
        path = image.with_suffix(suffix)
        require(path.read_bytes() == data and record["files"][path.name] == {
            "bytes": len(data), "sha256": package.sha(data)}, "artifact mismatch: " + path.name)
    require(record["fit_sha256"] == package.sha(fit) and record["fit_bytes"] == len(fit)
            and record["dfu_sha256"] == package.sha(raw), "mismatched FIT or DFU")
    nodes = package.v064.Fit(fit).nodes()
    for i, path in enumerate(ram.pack.DTBS):
        tree = package.v064.Fit(nodes[path]["data"]).nodes()
        require(tree["/"]["model"] == f"Analog Devices PlutoSDR Rev.{chr(65+i)} (Z7010/AD9363)\0".encode(),
                "unexpected board model")
        require(("adi,2rx-2tx-mode-enable" in tree[ram.pack.PHY]) == (i == 2),
                "unexpected source DT topology for board revision")
    root = package.cpio.read_newc(gzip.decompress(nodes[package.RAMDISK]["data"]))
    require(package.sha(nodes[package.KERNEL]["data"]) == record["kernel_sha256"]
            and package.sha(root[package.IIOD][1]) == record["iiod_sha256"]
            and package.sha(root[package.LIBIIO][1]) == record["libiio_sha256"], "component hash mismatch")
    versions = root["opt/VERSIONS"][1].decode().splitlines()
    for key, value in (("device-fw", package.VERSION), ("linux", record["kernel_source"]),
                       ("libiio", record["libiio_source"])):
        require([v for v in versions if v.startswith(key + " ")] == [key + " " + value],
                "incorrect firmware identity: " + key)
    return record, image


def verify_ram_boot(root, binding, release=V067):
    evidence = root / "ram"
    plan, result = read(evidence / "plan.json"), read(evidence / "result.json")
    require(read(evidence / "candidate-binding.json") == binding and plan["serial"] == ram.SERIAL
            and plan["image_sha256"] == binding["dfu_sha256"] and plan["fit_sha256"] == binding["fit_sha256"]
            and plan["expected_firmware"] == release.package.VERSION and plan["before_firmware"] == release.baseline,
            "RAM plan mismatch")
    require(result["outcome"] == "success" and result["returned_serial"] == ram.SERIAL
            and result["returned_firmware"] == release.package.VERSION and
            {"volatile_dfu_downloaded", "return_attested", "tx_safe_attested"} <= set(result["phases"]),
            "incomplete RAM return")
    before, after = read(evidence / "before.json"), read(evidence / "after.json")
    ram.require_preserved(before, after)
    if release.target_single:
        require(before["firmware"] == release.baseline and before["physical_2r2t"] == "1"
                and after["rx_selector"] == "00000001" and after["tx_selector"] == "00000002",
                "unexpected source or returned physical radio configuration")
    require(after["serial"] == ram.SERIAL and after["firmware"] == release.package.VERSION
            and after["physical_2r2t"] == ("0" if release.target_single else "1")
            and all(after[key] == binding[key] for key in ("iiod_sha256", "libiio_sha256"))
            and read(evidence / "lan-after.json") == after, "unverified RAM USB/LAN return")
    return before, after


def verify_qualification(root, binding, release=V067):
    boot = verify_ram_boot(root, binding, release)
    q = read(root / "ram-qualification.json")
    require(q["schema"] == release.qualification_schema and q["phase"] == "ram"
            and q["serial"] == ram.SERIAL and q["firmware"] == release.package.VERSION
            and all(q[key] == binding[key] for key in ("dfu_sha256", "fit_sha256"))
            and q.get("verified") is True and q.get("restored") is True,
            "incomplete or mismatched RAM qualification")
    if release.qualification_proof:
        release.qualification_proof(q, boot[1])
    else:
        require(all(q.get(key) is True for key in ("legacy_verified", "tones_verified", "archived_iq_regraded")),
                "incomplete RAM qualification")
        release.verify_plans(q["plans"])
    require(q["evidence_sha256"], "missing evidence hashes")
    for relative, digest in q["evidence_sha256"].items():
        path = (root / relative).resolve()
        require(not Path(relative).is_absolute() and path.is_relative_to(root.resolve())
                and path.is_file() and ram.SHA.fullmatch(digest), "invalid evidence binding")
        with path.open("rb") as stream:
            require(hashlib.file_digest(stream, "sha256").hexdigest() == digest,
                    "qualification evidence differs: " + relative)
    return q


def register(ppu, binding, image, flash, release=V067):
    from pluto_plus.doctor import FEATURE_103_V1_RELEASE_RAM_POLICY
    base = ppu.STANDALONE_FLASH_PROFILES[FEATURE_103_V1_RELEASE_RAM_POLICY.profile_id]
    profile_id = f"{release.profile_prefix}-{'flash' if flash else 'ram'}-" + binding["dfu_sha256"][:12]
    policy = base.policy.model_copy(update={
        "profile_id": profile_id, "device_firmware": release.package.VERSION, "release_tag": release.package.VERSION,
        "asset_name": image.name, "asset_sha256": binding["dfu_sha256"], "fit_body_sha256": binding["fit_sha256"],
        "fit_body_size": binding["fit_bytes"], "source_commit": binding["libiio_source"],
        "hardware_qualified": flash, "release_url": "https://github.com/misko/plutosdr-fw/releases/tag/" + release.package.VERSION,
        "published_at": datetime.now(UTC),
    })
    profile = replace(base, policy=policy, persistent_allowed=flash, metadata_abi=3,
                      source_iio_layout=(ppu.SINGLE_RX_TX_CAPABLE_LAYOUT if flash and release.baseline_single
                                         else ppu.PAIRED_RX_TX_CAPABLE_LAYOUT),
                      return_iio_layout=(ppu.SINGLE_RX_TX_CAPABLE_LAYOUT if release.target_single
                                         else ppu.PAIRED_RX_TX_CAPABLE_LAYOUT),
                      allowed_before_firmwares=(release.baseline,))
    ppu.STANDALONE_FLASH_PROFILES[profile_id] = profile
    return profile_id, profile


def runtime_pair(ppu, profile, password, pin, evidence, firmware, single):
    lan = ppu.BoundSshBootstrapTransport(interface=None, host=ram.HOST, password=password, known_hosts_file=pin)
    source = ram.snapshot(lan, firmware=firmware, single=single)
    enrollment, usb = ram.enroll_usb(ppu, profile, password, evidence / "source-usb.known_hosts",
                                    firmware=firmware, single=single)
    require(ram.snapshot(usb, firmware=firmware, single=single) == source, "source USB and LAN differ")
    ram.save(evidence / "source-enrollment.json", enrollment)
    return lan, source


def returned(ppu, profile, password, pin, evidence, before, firmware, single):
    until = time.monotonic() + 100
    while True:
        try:
            ram.attest_iio(ppu, profile, ppu.inspect_bound_iiod(ram.usb_interface(ppu)),
                           firmware=firmware, single=single, transport="USB")
            break
        except (OSError, ValueError, RuntimeError):
            if time.monotonic() >= until:
                raise
            time.sleep(1)
    ppu.mute_returned_radio_at_path(ram.SERIAL, ram.USB)
    enrollment, usb = ram.enroll_usb(ppu, profile, password, evidence / "returned-usb.known_hosts",
                                     firmware=firmware, single=single)
    after = ram.snapshot(usb, firmware=firmware, single=single)
    ram.save(evidence / "usb-enrollment.json", enrollment)
    ram.returned_lan(ppu, profile, password, pin, evidence, before, after,
                     firmware=firmware, single=single, timeout=100)
    ram.save(evidence / "after.json", after)
    return after, usb


def ram_boot(args, ppu, pid, profile, binding, image, password, pin, evidence, release=V067):
    from pluto_plus import volatile_firmware as vol
    if args.operation == "resume-ram":
        result = read(evidence / "interrupted.json")
        receipt_file = evidence / "receipts" / (result["receipt_id"] + ".json")
        previous = read(receipt_file)
        require(result["outcome"] == "unknown" and previous["plan"] == read(evidence / "plan.json")
                and previous["plan"]["serial"] == ram.SERIAL and previous["plan"]["image_sha256"] == binding["dfu_sha256"]
                and Path(previous["plan"]["usb_sysfs_path"]) == ram.USB and not (evidence / "after.json").exists(),
                "RAM resume receipt does not match this image and device")
        before = read(evidence / "before.json")
        require(args.execute, "resume requires --execute")
        result = vol.resume_ram_boot_receipt(receipt_file, confirmation="RESUME RAM BOOT " + result["receipt_id"],
                                             receipt_directory=evidence / "receipts", timeout_s=150)
    else:
        lan, before = runtime_pair(ppu, profile, password, pin, evidence, release.baseline, False)
        require(qspi_hash(lan, release.baseline_fit_bytes) == release.baseline_fit_sha256,
                "source QSPI FIT does not match its exact baseline")
        ram.save(evidence / "before.json", before)
        ram.save(evidence / "automation-before.json", bench.automation_state())
        plan = vol.prepare_ram_boot_plan(image, ram.USB, profile_id=pid, transition_host=ram.HOST, known_hosts_file=pin)
        require(plan.serial == ram.SERIAL and plan.before_firmware == release.baseline and plan.raw_usb_write_access,
                "unexpected source on USB RAM path")
        ram.save(evidence / "plan.json", asdict(plan))
        if not args.execute:
            return
        result = vol.execute_ram_boot_plan(plan, confirmation=plan.confirmation_phrase, known_hosts_file=pin,
                                           transition=vol.SshRamBootTransition(lan),
                                           receipt_directory=evidence / "receipts", timeout_s=150)
    ram.save(evidence / ("result.json" if result.outcome == "success" else "interrupted.json"), asdict(result))
    require(result.outcome == "success", "RAM transfer interrupted; inspect PPU receipt before resuming")
    after, _ = returned(ppu, profile, password, pin, evidence, before, release.package.VERSION, release.target_single)
    ram.require_preserved(before, after)
    verify_ram_boot(args.hardware_root, binding, release)


def qspi_hash(transport, size):
    return transport.run("/bin/sh -s", stdin=f"set -eu\nhead -c {int(size)} /dev/mtdblock3 | sha256sum\n".encode(),
                         timeout_s=60).split()[0]


def return_to_stock(args, ppu, profile, binding, password, pin, evidence, release=V067):
    before, candidate = verify_ram_boot(args.hardware_root, binding, release)
    lan, now = runtime_pair(ppu, profile, password, pin, evidence, release.package.VERSION, release.target_single)
    require(now == candidate and qspi_hash(lan, release.baseline_fit_bytes) == release.baseline_fit_sha256,
            "RAM source or persistent baseline FIT differs")
    if not args.execute:
        return
    ppu.mute_returned_radio_at_path(ram.SERIAL, ram.USB)
    cmd = ('test "$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)" = '
           + ram.SERIAL + ' && test "$(cat /proc/sys/kernel/random/boot_id)" = ' + now["boot_id"]
           + " && /bin/sync && /sbin/reboot")
    try:
        lan.run(cmd, timeout_s=15)
    except Exception as error:  # Reboot may close the connection. Reconcile on USB.
        ram.save(evidence / "reboot-reply.json", {"error": str(error)})
    stock, usb = returned(ppu, profile, password, pin, evidence, now, release.baseline, release.baseline_single)
    ram.require_preserved(before, stock)
    ram.require_preserved(now, stock)
    require(qspi_hash(usb, release.baseline_fit_bytes) == release.baseline_fit_sha256, "persistent baseline changed")


def environment(transport):
    from pluto_plus.flash_safety import decode_environment
    raw = transport.run("/bin/sh -s", stdin=b"set -eu\nod -An -v -tx1 /dev/mtdblock1\n", timeout_s=30)
    return decode_environment(bytes.fromhex(raw), opaque_padding=True, allow_legacy_duplicate_preboot=True)


def flash(args, ppu, pid, profile, binding, image, password, pin, evidence, release=V067):
    verify_qualification(args.hardware_root, binding, release)
    lan, before = runtime_pair(ppu, profile, password, pin, evidence, release.baseline, release.baseline_single)
    _, ram_after = verify_ram_boot(args.hardware_root, binding, release)
    ram.require_preserved(ram_after, before)
    require(qspi_hash(lan, release.baseline_fit_bytes) == release.baseline_fit_sha256, "persistent source FIT differs")
    env_before = environment(lan)
    ram.save(evidence / "before.json", before)
    plan, frm = ppu.prepare_lan_flash_plan(image, serial=ram.SERIAL, host=ram.HOST,
                                           mutation_profile_id=pid, flash_transport=lan)
    ram.save(evidence / "plan.json", asdict(plan))
    if not args.execute:
        return
    def rotate():
        return ppu.rotate_lan_ssh_host_key_after_attested_return(serial=ram.SERIAL, host=ram.HOST,
                expected_firmware=release.package.VERSION, expected_metadata_abi=3, password=password, known_hosts_file=pin)
    result = ppu.execute_lan_flash_plan(plan, frm, confirmation=plan.confirmation_phrase,
                                       receipt_directory=evidence / "receipts", transport=lan,
                                       host_key_rotator=rotate, return_timeout_s=180)
    ram.save(evidence / "result.json", asdict(result))
    require(result.outcome == "success", "inspect PPU flash receipt and reconcile any dispatched update")
    after, usb = returned(ppu, profile, password, pin, evidence, before, release.package.VERSION, release.target_single)
    require(all(after[k] == before[k] for k in ("mtd0_sha256", "mtd2_sha256", "root_model", "serial", *ram.ENVIRONMENT))
            and before["boot_id"] != after["boot_id"] and before["mtd3_sha256"] != after["mtd3_sha256"]
            and all(after[k] == binding[k] for k in ("iiod_sha256", "libiio_sha256"))
            and qspi_hash(usb, binding["fit_bytes"]) == binding["fit_sha256"], "persistent return mismatch")
    require(environment(usb) == {**env_before, b"fit_size": f"{binding['fit_bytes']:X}".encode()},
            "U-Boot environment differs beyond fit_size")
    ram.save(evidence / "attestation.json", {"firmware": release.package.VERSION, "serial": ram.SERIAL,
             "fit_sha256": binding["fit_sha256"], "persistent_qspi_fit_verified": True,
             "physical_2r2t": not release.target_single, "protected_regions_verified": True, "usb_lan_verified": True})


def require_postflight_fields(fields, boot_id, fit_sha, release=V067):
    require(fields["serial"] == ram.SERIAL and fields["boot_id"] == boot_id
            and fields["firmware"] == release.package.VERSION and fields["fit_sha256"] == fit_sha,
            "postflight identity or FIT differs")
    require([float(value) for value in fields["tx_hardwaregain_db"].split(",")] == [-80] * (1 if release.target_single else 2)
            and fields["tx_lo_powerdown"] == "1", "postflight TX settings differ")


def postflight(args, ppu, profile, binding, password, pin, evidence, release=V067):
    """Read the persisted FIT and the idle RF state independently over USB and LAN."""
    from pluto_plus.continuous_scan import ContinuousControlError
    from pluto_plus.position_scan import PositionClient, PositionControl

    expected = read(args.hardware_root / "flash/after.json")
    snapshot = args.hardware_root / "ram/automation-before.json"
    baseline = read(snapshot) if snapshot.is_file() else read(args.hardware_root / "preflight/before.json")["paused_automation"]
    require(bench.automation_state() == baseline, "automation differs from preflight")
    require(expected["serial"] == ram.SERIAL and expected["firmware"] == release.package.VERSION
            and expected["physical_2r2t"] == ("0" if release.target_single else "1"), "unexpected persistent identity")
    enrollment, usb = ram.enroll_usb(ppu, profile, password, evidence / "usb.known_hosts",
                                     firmware=release.package.VERSION, single=release.target_single)
    ram.save(evidence / "usb-enrollment.json", enrollment)
    lan = ppu.BoundSshBootstrapTransport(interface=None, host=ram.HOST, password=password, known_hosts_file=pin)
    reports = {}
    for name, endpoint in (("USB", usb), ("LAN", lan)):
        output = endpoint.run(f"sh -s -- {ram.SERIAL} {binding['fit_bytes']}",
                              stdin=ppu._REMOTE_RECONCILE_SCRIPT, timeout_s=120)
        fields = ppu._parse_reconciliation_report(output)
        ppu._require_remote_tx_safe(fields, profile.return_iio_layout)
        require_postflight_fields(fields, expected["boot_id"], binding["fit_sha256"], release)
        reports[name] = fields
    require(reports["USB"] == reports["LAN"], "USB and LAN postflight reports differ")
    # Every scan version shares this owner. ENODATA is returned only when
    # that owner is absent, before identities are compared on an active scan.
    try:
        PositionClient(ram.HOST).control("cf-ad9361-lpc", PositionControl(1, 1, 1))
    except ContinuousControlError as exc:
        require(exc.errno == errno.ENODATA, "scan owner remains active or unavailable")
    else:
        raise ValueError("scan owner remains active")
    require(bench.automation_state() == baseline, "automation changed during postflight")
    ram.save(evidence / "attestation.json", {"endpoints": reports, "scan_status_errno": errno.ENODATA,
             "paused_automation": baseline, "dfu_sha256": binding["dfu_sha256"]})


def main(release=V067):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("ram", "resume-ram", "qspi", "flash", "postflight"))
    for key in ("image-dir", "hardware-root", "known-hosts", "password-file"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    binding, image = artifact(args.image_dir, release)
    from pluto_plus import bootstrap_firmware as ppu
    from pluto_plus.hardware.preflight import verify_metadata_runtime
    from pluto_plus.radio_lock import acquire_radio_lock
    from pluto_plus.release_candidate_lifecycle import validate_password_file
    verify_metadata_runtime(3)
    validate_password_file(args.password_file)
    password = args.password_file.read_text().rstrip("\n")
    require(args.known_hosts.is_file() and not args.known_hosts.is_symlink()
            and not args.known_hosts.stat().st_mode & 0o077, "expected private LAN host pin")
    is_flash = args.operation == "flash"
    pid, profile = register(ppu, binding, image, is_flash, release)
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        bench.automation_state()
        phase = "ram" if args.operation == "resume-ram" else args.operation
        evidence = args.hardware_root / (phase if args.execute else phase + "-plan")
        if args.operation != "resume-ram":
            evidence.mkdir(parents=True, exist_ok=False, mode=0o700)
            pin = evidence / "lan.known_hosts"
            shutil.copyfile(args.known_hosts, pin)
            pin.chmod(0o600)
            ram.save(evidence / "candidate-binding.json", binding)
        else:
            pin = evidence / "lan.known_hosts"
            require(read(evidence / "candidate-binding.json") == binding, "RAM candidate changed")
        if args.operation == "qspi":
            return_to_stock(args, ppu, profile, binding, password, pin, evidence, release)
        elif args.operation == "postflight":
            postflight(args, ppu, profile, binding, password, pin, evidence, release)
        elif is_flash:
            flash(args, ppu, pid, profile, binding, image, password, pin, evidence, release)
        else:
            ram_boot(args, ppu, pid, profile, binding, image, password, pin, evidence, release)
        bench.automation_state()
        print(f"{args.operation} {'verified' if args.execute else 'plan prepared'}")


if __name__ == "__main__":
    main()
