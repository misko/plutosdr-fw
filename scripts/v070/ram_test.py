"""Boot the selected .15 RAM/QSPI profile and attest firmware, topology and RF state."""

import argparse
from dataclasses import asdict, replace
import errno
import gzip
import hashlib
from pathlib import Path
import shutil
import time
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.v065 import bench, ram
from scripts.v067 import deploy
from scripts.rx1_scan_xyz import release as published
from scripts.v070 import package
from pluto_plus import bootstrap_firmware as ppu, volatile_firmware as vol
from pluto_plus.continuous_scan import ContinuousControlError
from pluto_plus.hardware.preflight import verify_metadata_runtime
from pluto_plus.position_scan import PositionClient, PositionControl
from pluto_plus.radio_lock import acquire_radio_lock


def idle(lan):
    script = b'for f in /sys/bus/iio/devices/iio:device*/buffer/enable; do cat "$f"; done\n'
    ram.require(lan.run("/bin/sh -s", stdin=script, timeout_s=5).split() == ["0", "0"], "active DMA")
    try:
        PositionClient(ram.HOST).control("cf-ad9361-lpc", PositionControl(1, 1, 1))
    except ContinuousControlError as exc:
        ram.require(exc.errno == errno.ENODATA, "cannot confirm idle scan owner")
    else:
        raise ValueError("scan already owned")


def park(endpoint, actual):
    """Read back muted TX gain(s), powered-down TX LO and idle DMA."""
    template = b"""set -eu
test "$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)" = SERIAL
test "$(cat /proc/sys/kernel/random/boot_id)" = BOOT
for d in /sys/bus/iio/devices/iio:device*; do case "$(cat "$d/name")" in
cf-ad9361-dds-core-lpc|cf-ad9361-lpc) test "$(cat "$d/buffer/enable")" = 0;;
ad9361-phy) phy=$d;; esac; done
echo 1 > "$phy/out_altvoltage1_TX_LO_powerdown"
cat "$phy/out_altvoltage1_TX_LO_powerdown"
for f in "$phy"/out_voltage[0-9]_hardwaregain; do echo -80 > "$f"; cat "$f"; done
"""
    program = template.replace(b"SERIAL", ram.SERIAL.encode()).replace(b"BOOT", actual["boot_id"].encode())
    values = endpoint.run("/bin/sh -s", stdin=program, timeout_s=8).splitlines()
    gains = [float(value.split()[0]) for value in values[1:]]
    expected = 2 if actual["physical_2r2t"] == "1" else 1
    ram.require(values[0] == "1" and gains == [-80] * expected, "TX return failed readback")
    return {"boot_id": actual["boot_id"], "gain_db": gains, "tx_lo_powerdown": 1, "dma_disabled": True}


def image_files(directory):
    info = deploy.read(directory / "artifact.json")
    image = directory / (package.STEM + ".dfu")
    raw = image.read_bytes()
    fit = package.rx.scan.cpio.fit_body(raw)
    ram.require(
        info["schema"] == "plutosdr-fw.unified/v1"
        and info["firmware"] == package.VERSION
        and info["single_reference_sha256"] == package.SINGLE
        and info["paired_reference_sha256"] == package.rx.SCAN_FIT
        and info["fit_sha256"] == package.sha(fit)
        and info["dfu_sha256"] == package.sha(raw)
        and info["fit_bytes"] == len(fit)
        and image.with_suffix(".itb").read_bytes() == fit,
        "release container or source mismatch",
    )
    nodes = package.Fit(fit).nodes()
    ram.require(
        package.sha(nodes[package.BIT]["data"]) == package.LEAN_BIT
        and package.sha(nodes["/images/fpga-paired"]["data"]) == info["paired_bit_sha256"],
        "release gateware mismatch",
    )
    entries = package.rx.scan.cpio.read_newc(gzip.decompress(nodes[package.RAM]["data"]))
    ram.require(
        package.sha(entries[package.rx.scan.IIOD][1]) == info["iiod_sha256"] == package.IIOD_SHA
        and package.sha(entries[package.rx.scan.LIBIIO][1]) == info["libiio_sha256"] == package.LIBIIO_SHA,
        "ARM root does not match the pinned release",
    )
    frm = image.with_suffix(".frm").read_bytes()
    ram.require(
        frm == fit + hashlib.md5(fit).hexdigest().encode() + b"\n" and package.sha(frm) == info["frm_sha256"],
        "FRM differs from qualified FIT",
    )
    return info, image


def mode_layout(single):
    return ppu.SINGLE_RX_TX_CAPABLE_LAYOUT if single else ppu.PAIRED_RX_TX_CAPABLE_LAYOUT


def run(a):
    verify_metadata_runtime(3)
    info, image = image_files(a.image_dir)
    source_unified = a.source != "stock"
    source = package.VERSION if source_unified else published.VERSION
    source_single = a.source != "2r2t"
    returning = a.target == "stock"
    if a.manual_power_cycle and not a.installed:
        raise ValueError("a physical power cycle requires the qualified installed FIT")
    if a.installed:
        ram.require(source_unified and not returning, "installed test requires two unified profiles")
    target = published.VERSION if returning else package.VERSION
    target_single = a.target != "2r2t"
    stock = deploy.read(a.stock_dir / "artifact.json")
    ram.require(
        stock["firmware"] == published.VERSION
        and stock["fit_sha256"] == "019f51bbcf921e49880188b15bbf80095921c54d236dcc00540f7280d85474dd",
        "incorrect recovery FIT",
    )
    pword = a.password_file.read_text().rstrip("\n")
    fields = dict(info, firmware_source=info["base_firmware_source"])
    pid, profile = ram.register_profile(ppu, fields, image)
    profile = replace(
        profile,
        source_iio_layout=mode_layout(source_single),
        return_iio_layout=mode_layout(target_single),
        allowed_before_firmwares=(source,),
    )
    ppu.STANDALONE_FLASH_PROFILES[pid] = profile
    with bench.station_lock(), acquire_radio_lock(ram.SERIAL):
        paused = bench.automation_state()
        dest = a.output
        dest.mkdir(parents=True, exist_ok=False, mode=0o700)
        pin = dest / "lan.known_hosts"
        shutil.copyfile(a.known_hosts, pin)
        pin.chmod(0o600)
        lan, before = deploy.runtime_pair(ppu, profile, pword, pin, dest, source, source_single)
        ram.save(dest / "before.json", before)
        ram.save(dest / "binding.json", info)
        ram.save(dest / "automation.json", paused)
        idle(lan)
        installed = info if a.installed else stock
        ram.require(
            deploy.qspi_hash(lan, installed["fit_bytes"]) == installed["fit_sha256"],
            "unexpected installed FIT",
        )
        env = deploy.environment(lan)
        if source_unified:
            selection = a.target if not returning else "1r1t"
            result = lan.run(
                "/bin/sh -s", stdin=("exec pluto-topology select " + selection + "\n").encode(), timeout_s=25
            )
            ram.require(
                result.splitlines() == ["active=" + a.source, "next=" + selection], "invalid mode receipt"
            )
            changed_env = deploy.environment(lan)
            ram.require(
                {k for k in set(env) | set(changed_env) if env.get(k) != changed_env.get(k)}
                <= {b"adi_loadvals"},
                "unexpected boot variable mutation",
            )
            ram.save(
                dest / "selection.json",
                {
                    "choice": selection,
                    "readback": result,
                    "environment_delta": env != changed_env,
                    "old_fixups_sha256": hashlib.sha256(env[b"adi_loadvals"]).hexdigest(),
                    "new_fixups_sha256": hashlib.sha256(changed_env[b"adi_loadvals"]).hexdigest(),
                },
            )
        else:
            ram.require(target_single and not returning, "stock boot defaults to single RX")
            changed_env = env
        if a.manual_power_cycle:
            state = park(lan, before)
            idle(lan)
            ram.save(
                dest / "ready-for-power-cycle.json",
                {
                    "serial": ram.SERIAL,
                    "active": a.source,
                    "queued": a.target,
                    "fit_sha256": info["fit_sha256"],
                    **state,
                },
            )
            # The operator touches this marker after confirming actual supply removal.
            # Link resets and unconstrained delays are not evidence of external power loss.
            while not (dest / "operator-power-cycled").is_file():
                time.sleep(1)
        elif returning or a.installed:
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
                image, ram.USB, profile_id=pid, transition_host=ram.HOST, known_hosts_file=pin
            )
            ram.require(
                plan.serial == ram.SERIAL
                and plan.before_firmware == source
                and plan.raw_usb_write_access
                and not profile.persistent_allowed,
                "unexpected RAM plan",
            )
            ram.save(dest / "plan.json", asdict(plan))
            result = vol.execute_ram_boot_plan(
                plan,
                confirmation=plan.confirmation_phrase,
                known_hosts_file=pin,
                transition=vol.SshRamBootTransition(lan),
                receipt_directory=dest / "receipts",
                timeout_s=150,
            )
            ram.save(dest / "result.json", asdict(result))
            ram.require(result.outcome == "success", "RAM transfer incomplete, consult receipt before retry")
        after, usb = deploy.returned(ppu, profile, pword, pin, dest, before, target, target_single)
        ram.require(
            before["boot_id"] != after["boot_id"]
            and all(
                after[k] == before[k]
                for k in ("serial", "root_model", "mtd0_sha256", "mtd2_sha256", "mtd3_sha256")
            )
            and deploy.environment(usb) == changed_env,
            "nonvolatile state or boot attestation mismatch",
        )
        if env == changed_env:
            ram.require(after["mtd1_sha256"] == before["mtd1_sha256"], "boot environment changed")
        if not returning:
            ram.require(
                all(after[key] == info[key] for key in ("iiod_sha256", "libiio_sha256")),
                "booted ARM userspace differs from the package",
            )
            ram.require(
                usb.run("/bin/sh -s", stdin=b"exec pluto-topology status\n", timeout_s=6).splitlines()
                == ["active=" + a.target, "next=" + a.target],
                "selected and returned modes differ",
            )
        ram.require(
            deploy.qspi_hash(usb, installed["fit_bytes"]) == installed["fit_sha256"],
            "returned persistent FIT differs",
        )
        ram.save(
            dest / "installed.json",
            {
                "qspi_fit_sha256": installed["fit_sha256"],
                "from_qspi": returning or a.installed,
                "boot_id": after["boot_id"],
            },
        )
        ram.save(dest / "park.json", park(usb, after))
        idle(usb)
        ram.require(bench.automation_state() == paused, "automation changed")
        print(target, after["boot_id"], a.target)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for flag in ("image-dir", "stock-dir", "password-file", "known-hosts", "output"):
        cli.add_argument("--" + flag, type=Path, required=True)
    cli.add_argument("--installed", action="store_true", help="reboot the qualified installed FIT from QSPI")
    cli.add_argument(
        "--manual-power-cycle",
        action="store_true",
        help="wait for operator-confirmed supply removal instead of issuing a software reboot",
    )
    for flag in ("source", "target"):
        cli.add_argument("--" + flag, choices=("stock", "1r1t", "2r2t"), required=True)
    run(cli.parse_args())
