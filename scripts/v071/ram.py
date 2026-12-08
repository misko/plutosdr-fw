"""Qualify the exact v0.71 release in RAM and return .15 to its installed v0.70."""

import argparse
import gzip
import hashlib
import json
import shutil
from dataclasses import asdict, replace
from pathlib import Path

from pluto_plus import bootstrap_firmware as ppu
from pluto_plus import volatile_firmware as vol
from pluto_plus.hardware.preflight import verify_metadata_runtime
from pluto_plus.radio_lock import acquire_radio_lock

from scripts.v065 import bench, ram
from scripts.v067 import deploy
from scripts.v070 import ram_test
from scripts.v071 import package

PARENT = package.previous.VERSION
PARENT_BYTES = 13_996_405
RELEASE_FIT = "295d4fd3126107c057b448b4579101d778fcf8e7eafc3d39b042854c2f069007"
STEPS = {
    "single": (PARENT, True, package.VERSION, True),
    "dual": (package.VERSION, True, package.VERSION, False),
    "restore": (package.VERSION, False, PARENT, True),
    "restore-single": (package.VERSION, True, PARENT, True),
}

SETTINGS = b"""set -eu
for d in /sys/bus/iio/devices/iio:device*; do
 name=$(cat "$d/name")
 case "$name" in
 ad9361-phy)
 for f in "$d"/in_voltage*_gain_control_mode "$d"/in_voltage[0-9]_hardwaregain "$d"/out_voltage[0-9]_hardwaregain "$d"/*_sampling_frequency "$d"/*_rf_bandwidth "$d"/*_rf_port_select "$d"/*_LO_frequency "$d"/*_LO_powerdown; do
 test -f "$f" || continue
 printf '%s/%s=%s\\n' "$name" "${f##*/}" "$(cat "$f")"
 done;;
 cf-ad9361-lpc|cf-ad9361-dds-core-lpc)
 for f in "$d"/buffer/enable "$d"/scan_elements/*_en "$d"/*_sampling_frequency; do
 test -f "$f" || continue
 printf '%s/%s=%s\\n' "$name" "${f#"$d"/}" "$(cat "$f")"
 done;;
 esac
done
"""


def binding(directory):
    spec = deploy.read(directory / "artifact.json")
    image = directory / (package.STEM + ".dfu")
    body = package.scan.cpio.fit_body(image.read_bytes())
    nodes = package.previous.Fit(body).nodes()
    entries = package.scan.cpio.read_newc(gzip.decompress(nodes[package.previous.RAM]["data"]))
    require = ram.require
    require(
        spec["firmware"] == package.VERSION
        and package.sha(body) == RELEASE_FIT == spec["fit_sha256"]
        and package.sha(image.read_bytes()) == spec["dfu_sha256"]
        and len(body) == spec["fit_bytes"],
        "unexpected release image",
    )
    require(
        body == image.with_suffix(".itb").read_bytes()
        and image.with_suffix(".frm").read_bytes() == body + hashlib.md5(body).hexdigest().encode() + b"\n",
        "containers do not agree",
    )
    require(
        spec["public_parent_sha256"] == package.PARENT
        and package.sha(nodes[package.previous.BIT]["data"]) == package.BIT_SHA
        and package.sha(nodes["/images/fpga-paired"]["data"]) == package.PAIRED_SHA
        and package.sha(entries[package.scan.IIOD][1]) == spec["iiod_sha256"] == package.IIOD_SHA
        and package.sha(entries[package.scan.LIBIIO][1]) == spec["libiio_sha256"] == package.LIBIIO_SHA,
        "gateware, userspace or parent mismatch",
    )
    return spec, image


def topology(transport):
    result = transport.run("/bin/sh -s", stdin=b"exec pluto-topology status\n", timeout_s=8)
    return dict(line.split("=", 1) for line in result.splitlines())


def settings(transport):
    rows = transport.run("/bin/sh -s", stdin=SETTINGS, timeout_s=12).splitlines()
    return dict(row.split("=", 1) for row in rows)


def mode(single):
    return "1r1t" if single else "2r2t"


def run(args):
    verify_metadata_runtime(3)
    spec, image = binding(args.image_dir)
    source, single, target, next_single = STEPS[args.step]
    restoring = target == PARENT
    profile_id, profile = ram.register_profile(
        ppu, dict(spec, firmware_source="28c5e4765523d9db0e2e9eec251eb8a9c5033e8c"), image
    )
    profile = replace(
        profile,
        source_iio_layout=ram_test.mode_layout(single),
        return_iio_layout=ram_test.mode_layout(next_single),
        allowed_before_firmwares=(source,),
    )
    ppu.STANDALONE_FLASH_PROFILES[profile_id] = profile
    password = args.password.read_text().rstrip("\n")
    dest = args.output
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        paused = bench.automation_state()
        dest.mkdir(exist_ok=False, mode=0o700)
        pin = dest / "lan.known_hosts"
        shutil.copyfile(args.known_hosts, pin)
        pin.chmod(0o600)
        lan, before = deploy.runtime_pair(ppu, profile, password, pin, dest, source, single)
        ram.save(dest / "before.json", before)
        ram.save(dest / "binding.json", spec)
        ram.save(dest / "automation.json", paused)
        ram.save(dest / "settings-before.json", settings(lan))
        ram_test.idle(lan)
        ram.require(deploy.qspi_hash(lan, PARENT_BYTES) == package.PARENT, "unrecognized persistent image")
        status = topology(lan)
        ram.require(status == {"active": mode(single), "next": mode(single)}, "pending topology selection")
        env = deploy.environment(lan)
        if single != next_single:
            command = ("exec pluto-topology select " + mode(next_single) + "\n").encode()
            lan.run("/bin/sh -s", stdin=command, timeout_s=25)
            ram.require(topology(lan) == {"active": mode(single), "next": mode(next_single)}, "selector failed")
        queued = deploy.environment(lan)
        delta = sorted(k.decode() for k in set(env) | set(queued) if env.get(k) != queued.get(k))
        ram.require(delta == (["adi_loadvals"] if single != next_single else []), "unexpected environment delta")
        ram.save(dest / "selection.json", {"previous": status, "target": mode(next_single), "changed_keys": delta})
        if restoring:
            ppu.mute_returned_radio_at_path(ram.SERIAL, ram.USB)
            command = (
                'test "$(cat /proc/sys/kernel/random/boot_id)" = '
                + before["boot_id"]
                + " && /bin/sync && /sbin/reboot"
            )
            try:
                lan.run(command, timeout_s=15)
            except (OSError, RuntimeError) as exc:
                ram.save(dest / "reboot-reply.json", {"reply": str(exc)})
        else:
            plan = vol.prepare_ram_boot_plan(
                image, ram.USB, profile_id=profile_id, transition_host=ram.HOST, known_hosts_file=pin
            )
            ram.require(
                plan.serial == ram.SERIAL
                and plan.before_firmware == source
                and plan.raw_usb_write_access
                and not profile.persistent_allowed,
                "invalid RAM-only plan",
            )
            ram.save(dest / "plan.json", asdict(plan))
            receipt = vol.execute_ram_boot_plan(
                plan,
                confirmation=plan.confirmation_phrase,
                known_hosts_file=pin,
                transition=vol.SshRamBootTransition(lan),
                receipt_directory=dest / "receipts",
                timeout_s=150,
            )
            ram.save(dest / "result.json", asdict(receipt))
            ram.require(receipt.outcome == "success", "inspect RAM transfer receipt before retrying")
        after, usb = deploy.returned(ppu, profile, password, pin, dest, before, target, next_single)
        ram.require(
            after["boot_id"] != before["boot_id"]
            and all(
                after[k] == before[k]
                for k in ("serial", "root_model", "mtd0_sha256", "mtd2_sha256", "mtd3_sha256")
            ),
            "QSPI or serial changed",
        )
        ram.require(
            deploy.environment(usb) == queued and deploy.qspi_hash(usb, PARENT_BYTES) == package.PARENT,
            "persistent firmware or boot controls differ",
        )
        ram.require(
            topology(usb) == {"active": mode(next_single), "next": mode(next_single)}, "incorrect topology"
        )
        if not restoring:
            ram.require(
                all(after[key] == spec[key] for key in ("iiod_sha256", "libiio_sha256")), "wrong ARM image"
            )
        ram.save(dest / "park.json", ram_test.park(usb, after))
        ram_test.idle(usb)
        ram.save(dest / "settings-after.json", settings(usb))
        ram.save(
            dest / "installed.json",
            {"qspi_fit_sha256": package.PARENT, "from_qspi": restoring, "boot_id": after["boot_id"]},
        )
        ram.require(bench.automation_state() == paused, "automation changed")
        print(json.dumps({"firmware": target, "topology": mode(next_single), "boot_id": after["boot_id"]}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("step", choices=STEPS)
    for name in ("image-dir", "output", "known-hosts", "password"):
        parser.add_argument("--" + name, type=Path, required=True)
    run(parser.parse_args())
