"""Guarded, reversible RAM boot for development radio .15; no flash/environment writes.

Run with the ABI-3 PPU runtime. Without --execute, only prepare a plan. Restore
uses the original evidence directory and reboots to its unchanged v0.64 QSPI.
"""

from __future__ import annotations

import argparse
import dataclasses
import gzip
import json
import re
import shlex
import shutil
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from . import package as pack
else:
    import package as pack

HOST = "192.168.1.15"
SERIAL = pack.SERIAL
USB = Path("/sys/bus/usb/devices/5-1")
LAN_INTERFACE = "enp132s0"
MODEL = "Analog Devices PlutoSDR Rev.C (Z7010/AD9363)"
IMAGE = "plutoplus-spf-wideband-fixed-v065-1r1t-ram-pluto.dfu"
ENVIRONMENT = {
    "mode": "2r2t",
    "compatible": "ad9361",
    "attr_name": "compatible",
    "attr_val": "ad9361",
}
SHA = re.compile(r"[0-9a-f]{64}")
COMMIT = re.compile(r"[0-9a-f]{40}")
SNAPSHOT = rb"""set -eu
serial=$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)
test "$serial" = 104000b29905000e17000800065934759d
printf 'serial=%s\n' "$serial"
printf 'firmware=%s\n' "$(awk '$1 == "device-fw" {print $2}' /opt/VERSIONS)"
printf 'boot_id=%s\n' "$(cat /proc/sys/kernel/random/boot_id)"
printf 'root_model=%s\n' "$(tr -d '\000' </sys/firmware/devicetree/base/model)"
printf 'eth0_mac=%s\n' "$(cat /sys/class/net/eth0/address)"
for n in 0 1 2 3; do
    value=$(sha256sum /dev/mtdblock$n)
    printf 'mtd%s_sha256=%s\n' "$n" "${value%% *}"
done
for key in mode compatible attr_name attr_val; do
    printf '%s=%s\n' "$key" "$(fw_printenv -n "$key")"
done
phy=/sys/firmware/devicetree/base/amba/spi@e0006000/ad9361-phy@0
printf 'phy_compatible=%s\n' "$(tr -d '\000' <"$phy/compatible")"
if test -e "$phy/adi,2rx-2tx-mode-enable"; then echo physical_2r2t=1; else echo physical_2r2t=0; fi
for axis in rx tx; do
    file="$phy/adi,1rx-1tx-mode-use-$axis-num"
    if test -r "$file"; then value=$(od -An -tx1 "$file" | tr -d ' \n'); else value=unset; fi
    printf '%s_selector=%s\n' "$axis" "$value"
done
value=$(sha256sum /usr/sbin/iiod); printf 'iiod_sha256=%s\n' "${value%% *}"
value=$(sha256sum /usr/lib/libiio.so.0.25); printf 'libiio_sha256=%s\n' "${value%% *}"
"""


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    path.write_text(json.dumps(value, indent=2, default=str) + "\n")
    path.chmod(0o600)


def parse_snapshot(text):
    fields = {}
    for line in text.splitlines():
        key, separator, value = line.partition("=")
        require(separator and key not in fields, "invalid/duplicate snapshot field")
        fields[key] = value
    hashes = {f"mtd{n}_sha256" for n in range(4)} | {"iiod_sha256", "libiio_sha256"}
    require(
        set(fields)
        == hashes
        | set(ENVIRONMENT)
        | {
            "serial",
            "firmware",
            "boot_id",
            "root_model",
            "eth0_mac",
            "phy_compatible",
            "physical_2r2t",
            "rx_selector",
            "tx_selector",
        },
        "incomplete snapshot",
    )
    require(fields["serial"] == SERIAL, "foreign serial")
    require(
        fields["root_model"] == MODEL,
        "root model could trigger U-Boot environment mutation",
    )
    require(
        fields["phy_compatible"] in {"ad9361", "adi,ad9361"},
        "unexpected PHY compatibility",
    )
    require(
        all(fields[k] == v for k, v in ENVIRONMENT.items()), "unexpected U-Boot tuple"
    )
    require(
        all(SHA.fullmatch(fields[k]) for k in hashes),
        "invalid partition/userspace hash",
    )
    require(
        re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", fields["boot_id"]),
        "invalid boot ID",
    )
    mac = fields["eth0_mac"]
    require(
        re.fullmatch(r"[0-9a-f]{2}(:[0-9a-f]{2}){5}", mac)
        and int(mac[:2], 16) & 1 == 0
        and mac != "00:00:00:00:00:00",
        "invalid eth0 MAC",
    )
    require(fields["physical_2r2t"] in {"0", "1"}, "invalid physical topology")
    return fields


def snapshot(transport, *, firmware, single):
    result = parse_snapshot(transport.run("/bin/sh -s", stdin=SNAPSHOT, timeout_s=60))
    require(result["firmware"] == firmware, "unexpected device firmware")
    require(
        result["physical_2r2t"] == ("0" if single else "1"),
        "unexpected physical topology",
    )
    if single:
        require(
            (result["rx_selector"], result["tx_selector"]) == ("00000001", "00000002"),
            "RAM topology must use physical RX0/TX2",
        )
    return result


def require_preserved(before, after):
    for key in [
        *(f"mtd{n}_sha256" for n in range(4)),
        *ENVIRONMENT,
        "serial",
        "root_model",
        "phy_compatible",
    ]:
        require(before[key] == after[key], "changed persistent identity/state: " + key)
    require(before["boot_id"] != after["boot_id"], "radio did not reboot")


def validate_image_dir(directory):
    binding = json.loads((directory / "artifact.json").read_text())
    require(
        binding.get("schema") == "plutosdr-fw.wideband-fixed-artifact/v1",
        "unsupported artifact",
    )
    require(
        binding.get("firmware") == pack.VERSION
        and binding.get("variant") == "1r1t-ram"
        and binding.get("ram_only") is True
        and binding.get("hardware_qualified") is False,
        "expected unqualified v0.65 RAM-only 1R1T artifact",
    )
    require(binding.get("parent_dfu_sha256") == pack.PARENT_SHA, "wrong v0.64 parent")
    require(
        binding.get("topology", {}).get("target_serial") == SERIAL,
        "foreign artifact target",
    )
    require(
        all(
            COMMIT.fullmatch(binding.get(key, ""))
            for key in ("firmware_source", "libiio_source", "kernel_source")
        ),
        "missing source pins",
    )
    image = directory / IMAGE
    raw = image.read_bytes()
    require(
        pack.sha(raw) == binding["dfu_sha256"] and len(raw) == binding["dfu_bytes"],
        "DFU differs from artifact binding",
    )
    body = pack.cpio.fit_body(raw)
    require(
        pack.sha(body) == binding["fit_sha256"] and len(body) == binding["fit_bytes"],
        "FIT differs from artifact binding",
    )
    nodes = pack.Fit(body).nodes()
    for index, path in enumerate(pack.DTBS):
        dtb = pack.Fit(nodes[path]["data"]).nodes()
        expected_model = (
            f"Analog Devices PlutoSDR Rev.{chr(65 + index)} (Z7010/AD9363)".encode()
            + b"\0"
        )
        require(dtb["/"]["model"] == expected_model, "changed board model")
        phy = dtb[pack.PHY]
        require(
            phy["compatible"] == b"adi,ad9361\0"
            and "adi,2rx-2tx-mode-enable" not in phy,
            "unexpected physical RX mode",
        )
        require(
            phy["adi,1rx-1tx-mode-use-rx-num"] == b"\0\0\0\1"
            and phy["adi,1rx-1tx-mode-use-tx-num"] == b"\0\0\0\2"
            and dtb[pack.DDS]["compatible"] == b"adi,axi-ad9364-dds-6.00.a\0",
            "unexpected RX0/TX2 topology",
        )
    for path, component in binding["components"].items():
        require(
            pack.sha(nodes[path]["data"]) == component["after"],
            "component differs: " + path,
        )
    require(
        pack.sha(nodes["/images/linux_kernel@1"]["data"]) == binding["kernel_sha256"],
        "wrong kernel",
    )
    rootfs = pack.cpio.read_newc(gzip.decompress(nodes["/images/ramdisk@1"]["data"]))
    for key, path in (
        ("iiod_sha256", "usr/sbin/iiod"),
        ("libiio_sha256", "usr/lib/libiio.so.0.25"),
    ):
        require(pack.sha(rootfs[path][1]) == binding[key], "userspace differs: " + key)
    require(
        "device-fw " + pack.VERSION in rootfs["opt/VERSIONS"][1].decode().splitlines(),
        "wrong rootfs version",
    )
    return binding, image


def register_profile(ppu, binding, image):
    from pluto_plus.doctor import FEATURE_103_V1_RELEASE_RAM_POLICY

    base = ppu.STANDALONE_FLASH_PROFILES[FEATURE_103_V1_RELEASE_RAM_POLICY.profile_id]
    profile_id = "wideband-v065-" + binding["dfu_sha256"][:12]
    policy = base.policy.model_copy(
        update={
            "profile_id": profile_id,
            "release_tag": binding["firmware"],
            "device_firmware": binding["firmware"],
            "asset_name": image.name,
            "asset_sha256": binding["dfu_sha256"],
            "fit_body_sha256": binding["fit_sha256"],
            "fit_body_size": binding["fit_bytes"],
            "source_commit": binding["libiio_source"],
            "hardware_qualified": False,
            "release_url": "https://github.com/misko/plutosdr-fw/tree/"
            + binding["firmware_source"],
            "published_at": datetime.now(UTC),
        }
    )
    profile = dataclasses.replace(
        base,
        policy=policy,
        persistent_allowed=False,
        metadata_abi=3,
        source_iio_layout=ppu.PAIRED_RX_TX_CAPABLE_LAYOUT,
        return_iio_layout=ppu.SINGLE_RX_TX_CAPABLE_LAYOUT,
        allowed_before_firmwares=(pack.PARENT_VERSION,),
    )
    ppu.STANDALONE_FLASH_PROFILES[profile_id] = profile
    return profile_id, profile


def attest_iio(ppu, profile, facts, *, firmware, single, transport):
    require(facts.get("hw_serial") == SERIAL, "foreign IIO serial")
    require(facts.get("fw_version") == firmware, "unexpected IIO firmware")
    require(facts.get("ad9361-phy,model") == "ad9361", "unexpected IIO PHY")
    ppu.require_metadata_abi_capability(facts, 3)
    layout = (
        ppu.SINGLE_RX_TX_CAPABLE_LAYOUT if single else ppu.PAIRED_RX_TX_CAPABLE_LAYOUT
    )
    ppu._require_iio_layout(facts, profile, layout, transport=transport)


def usb_interface(ppu):
    local = ppu._one_local_target(USB)
    require(
        local.serial == SERIAL and len(local.host_network_interfaces) == 1,
        "USB target differs",
    )
    return local.host_network_interfaces[0].name


def enroll_usb(ppu, profile, password, pin, *, firmware, single):
    interface = usb_interface(ppu)
    attest_iio(
        ppu,
        profile,
        ppu.inspect_bound_iiod(interface),
        firmware=firmware,
        single=single,
        transport="USB",
    )
    receipt = ppu.enroll_bound_usb_ssh_host_key(
        serial=SERIAL, usb_sysfs_path=USB, known_hosts_file=pin, password=password
    )
    require(
        receipt["usb_interface"] == interface, "USB interface changed during enrollment"
    )
    return receipt, ppu.BoundSshBootstrapTransport(
        interface=interface, host="192.168.2.1", password=password, known_hosts_file=pin
    )


def returned_lan(
    ppu, profile, password, pin, evidence, before, after, *, firmware, single, timeout
):
    from pluto_plus.setup_helper import SetupSshHostKeyChangedError

    if before["eth0_mac"] != after["eth0_mac"]:
        # MAC comes exclusively from the serial-attested physical USB transport.
        command = [
            "sudo",
            "-n",
            "ip",
            "neigh",
            "replace",
            HOST,
            "lladdr",
            after["eth0_mac"],
            "dev",
            LAN_INTERFACE,
            "nud",
            "reachable",
        ]
        subprocess.run(command, check=True, capture_output=True, timeout=10)
        save(evidence / "neighbor-refresh.json", command)
    deadline = time.monotonic() + timeout
    while True:
        try:
            facts = ppu._inspect_iio_context(HOST)
        except (OSError, RuntimeError, ValueError):
            if time.monotonic() >= deadline:
                raise RuntimeError("LAN IIOD did not return within the bound")
            time.sleep(1)
            continue
        # A different reachable endpoint must never trigger key enrollment.
        attest_iio(
            ppu, profile, facts, firmware=firmware, single=single, transport="LAN"
        )
        break
    save(evidence / "lan-iio.json", facts)
    transport = ppu.BoundSshBootstrapTransport(
        interface=None, host=HOST, password=password, known_hosts_file=pin
    )
    try:
        observed = snapshot(transport, firmware=firmware, single=single)
    except SetupSshHostKeyChangedError:
        shutil.copyfile(pin, evidence / "lan-pre-rotation.known_hosts")
        (evidence / "lan-pre-rotation.known_hosts").chmod(0o600)
        receipt = ppu.rotate_lan_ssh_host_key_after_attested_return(
            serial=SERIAL,
            host=HOST,
            expected_firmware=firmware,
            expected_metadata_abi=3,
            password=password,
            known_hosts_file=pin,
            timeout_s=min(timeout, 60),
        )
        save(evidence / "lan-rotation.json", receipt)
        observed = snapshot(transport, firmware=firmware, single=single)
    require(observed == after, "LAN and physical USB attest different runtime state")
    save(evidence / "lan-after.json", observed)


def restore(args, ppu, profile, password):
    before = parse_snapshot(
        "\n".join(
            k + "=" + v
            for k, v in json.loads((args.evidence / "before.json").read_text()).items()
        )
    )
    require(
        before["firmware"] == pack.PARENT_VERSION and before["physical_2r2t"] == "1",
        "invalid original baseline",
    )
    pin = args.evidence / "returned-usb.known_hosts"
    require(
        pin.is_file() and not pin.is_symlink(), "missing attested candidate USB pin"
    )
    attest_iio(
        ppu,
        profile,
        ppu.inspect_bound_iiod(usb_interface(ppu)),
        firmware=pack.VERSION,
        single=True,
        transport="USB",
    )
    transport = ppu.BoundSshBootstrapTransport(
        interface=usb_interface(ppu),
        host="192.168.2.1",
        password=password,
        known_hosts_file=pin,
    )
    current = snapshot(transport, firmware=pack.VERSION, single=True)
    require_preserved(before, current)
    action = {
        "serial": SERIAL,
        "action": "mute then /sbin/reboot to unchanged QSPI",
        "persistent_write": False,
    }
    if not args.execute:
        print(json.dumps(action))
        return
    evidence = args.evidence / "restore"
    evidence.mkdir(mode=0o700, exist_ok=False)
    save(evidence / "plan.json", action)
    save(evidence / "before.json", current)
    ppu.mute_returned_radio_at_path(SERIAL, USB)
    command = (
        'test "$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)" = '
        + SERIAL
    )
    command += ' && test "$(cat /proc/sys/kernel/random/boot_id)" = ' + shlex.quote(
        current["boot_id"]
    )
    command += " && /bin/sync && /sbin/reboot"
    try:
        transport.run(command, timeout_s=15)
    except Exception as error:  # noqa: BLE001 - a dispatched reboot is reconciled, never retried
        # Reboot can close SSH before its reply. Reconcile once; never retry it.
        save(evidence / "reboot-reply.json", {"uncertain": str(error)})
    deadline = time.monotonic() + args.timeout
    while True:
        try:
            attest_iio(
                ppu,
                profile,
                ppu.inspect_bound_iiod(usb_interface(ppu)),
                firmware=pack.PARENT_VERSION,
                single=False,
                transport="USB",
            )
            break
        except (OSError, RuntimeError, ValueError):
            if time.monotonic() >= deadline:
                raise RuntimeError("persistent v0.64 paired USB runtime did not return")
            time.sleep(1)
    ppu.mute_returned_radio_at_path(SERIAL, USB)
    receipt, returned = enroll_usb(
        ppu,
        profile,
        password,
        evidence / "returned-usb.known_hosts",
        firmware=pack.PARENT_VERSION,
        single=False,
    )
    save(evidence / "usb-enrollment.json", receipt)
    after = snapshot(returned, firmware=pack.PARENT_VERSION, single=False)
    require_preserved(before, after)
    require_preserved(current, after)
    require(
        all(before[k] == after[k] for k in ("iiod_sha256", "libiio_sha256")),
        "persistent userspace differs",
    )
    save(evidence / "after.json", after)
    returned_lan(
        ppu,
        profile,
        password,
        args.evidence / "lan.known_hosts",
        evidence,
        current,
        after,
        firmware=pack.PARENT_VERSION,
        single=False,
        timeout=args.timeout,
    )
    ppu.mute_returned_radio_at_path(SERIAL, USB)
    save(
        evidence / "result.json",
        {"restored": True, "all_qspi_and_environment_unchanged": True},
    )


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--image-dir", type=Path)
    result.add_argument("--evidence", type=Path, required=True)
    result.add_argument("--known-hosts", type=Path, required=True)
    result.add_argument("--password-file", type=Path, required=True)
    result.add_argument("--host", choices=(HOST,), default=HOST)
    result.add_argument("--serial", choices=(SERIAL,), default=SERIAL)
    result.add_argument("--usb-path", type=Path, default=USB)
    result.add_argument("--timeout", type=float, default=90)
    result.add_argument("--execute", action="store_true")
    result.add_argument("--restore", action="store_true")
    return result


def main(argv=None):
    arguments = parser()
    args = arguments.parse_args(argv)
    if args.usb_path != USB or not 0 < args.timeout <= 180:
        arguments.error("only physical USB5-1 and a timeout in (0, 180] are allowed")
    if not args.restore and args.image_dir is None:
        arguments.error("--image-dir is required for RAM boot")
    if args.restore:
        binding = json.loads((args.evidence / "candidate-binding.json").read_text())
        require(
            binding["firmware"] == pack.VERSION and binding["ram_only"] is True,
            "invalid candidate receipt",
        )
        image = Path(IMAGE)
    else:
        binding, image = validate_image_dir(args.image_dir)
    from bench import automation_state, station_lock
    from pluto_plus import bootstrap_firmware as ppu
    from pluto_plus.hardware.preflight import verify_metadata_runtime
    from pluto_plus.radio_lock import acquire_radio_lock
    from pluto_plus.release_candidate_lifecycle import validate_password_file
    from pluto_plus.volatile_firmware import (
        SshRamBootTransition,
        execute_ram_boot_plan,
        prepare_ram_boot_plan,
    )

    verify_metadata_runtime(3)
    validate_password_file(args.password_file)
    password = args.password_file.read_text().rstrip("\n")
    profile_id, profile = register_profile(ppu, binding, image)
    with station_lock(), acquire_radio_lock(SERIAL):
        automation_state()
        if args.restore:
            restore(args, ppu, profile, password)
            return
        args.evidence.mkdir(parents=True, mode=0o700, exist_ok=False)
        save(args.evidence / "candidate-binding.json", binding)
        require(
            args.known_hosts.is_file()
            and not args.known_hosts.is_symlink()
            and not args.known_hosts.stat().st_mode & 0o077,
            "LAN pin must be private and regular",
        )
        for name in ("baseline-lan.known_hosts", "lan.known_hosts"):
            shutil.copyfile(args.known_hosts, args.evidence / name)
            (args.evidence / name).chmod(0o600)
        lan_pin = args.evidence / "lan.known_hosts"
        transport = ppu.BoundSshBootstrapTransport(
            interface=None, host=HOST, password=password, known_hosts_file=lan_pin
        )
        before = snapshot(transport, firmware=pack.PARENT_VERSION, single=False)
        save(args.evidence / "before.json", before)
        plan = prepare_ram_boot_plan(
            image,
            USB,
            profile_id=profile_id,
            transition_host=HOST,
            known_hosts_file=lan_pin,
        )
        require(
            plan.serial == SERIAL
            and plan.before_firmware == pack.PARENT_VERSION
            and plan.before_phy == "ad9361",
            "source USB runtime differs",
        )
        attest_iio(
            ppu,
            profile,
            ppu.inspect_bound_iiod(plan.usb_interface),
            firmware=pack.PARENT_VERSION,
            single=False,
            transport="USB",
        )
        save(args.evidence / "plan.json", dataclasses.asdict(plan))
        if not args.execute:
            print(json.dumps(dataclasses.asdict(plan), default=str))
            return
        result = execute_ram_boot_plan(
            plan,
            confirmation=plan.confirmation_phrase,
            known_hosts_file=lan_pin,
            transition=SshRamBootTransition(transport),
            receipt_directory=args.evidence / "receipts",
            timeout_s=args.timeout,
        )
        save(args.evidence / "result.json", dataclasses.asdict(result))
        require(
            result.outcome == "success", "RAM boot needs inspection; no automatic retry"
        )
        enrollment, returned = enroll_usb(
            ppu,
            profile,
            password,
            args.evidence / "returned-usb.known_hosts",
            firmware=pack.VERSION,
            single=True,
        )
        save(args.evidence / "usb-enrollment.json", enrollment)
        after = snapshot(returned, firmware=pack.VERSION, single=True)
        require_preserved(before, after)
        require(
            all(after[key] == binding[key] for key in ("iiod_sha256", "libiio_sha256")),
            "returned userspace differs",
        )
        save(args.evidence / "after.json", after)
        returned_lan(
            ppu,
            profile,
            password,
            lan_pin,
            args.evidence,
            before,
            after,
            firmware=pack.VERSION,
            single=True,
            timeout=args.timeout,
        )
        save(
            args.evidence / "attestation.json",
            {
                "ram_only": True,
                "hardware_qualified": False,
                "all_qspi_and_environment_unchanged": True,
                "physical_rx": 1,
                "physical_tx": 2,
            },
        )


if __name__ == "__main__":
    main()
