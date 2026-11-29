"""Install the exact RAM-qualified 1R1T payload on development radio .15.

Uses PPU's physical-flash guard, recovery backup and LAN updater. Does not
acquire RF or retry an updater. Without --execute, only prepare a plan.
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import package as pack
import ram
from bench import automation_state, station_lock
from verify import verify_capture
from witness import LATCH_SOURCE, verify_witness

IMAGE = "plutoplus-spf-wideband-fixed-v065-1r1t-pluto.dfu"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def require_qualification(qualification, binding, ram_binding):
    require(
        qualification.get("schema") == "plutosdr-fw.v065-bench-qualification/v1"
        and qualification.get("passed") is True,
        "missing successful RAM qualification",
    )
    require(
        qualification.get("radio", {}).get("serial") == ram.SERIAL
        and qualification.get("radio", {}).get("uri") == "ip:" + ram.HOST,
        "RAM qualification belongs to another target",
    )
    require(
        binding.get("schema") == "plutosdr-fw.wideband-fixed-artifact/v1"
        and binding.get("firmware") == pack.VERSION
        and binding.get("variant") == "1r1t"
        and binding.get("ram_only") is False
        and binding.get("hardware_qualified") is False
        and binding.get("topology", {}).get("target_serial") == ram.SERIAL,
        "expected an explicit development-radio persistent 1R1T artifact",
    )
    for key in (
        "firmware",
        "parent_dfu_sha256",
        "kernel_source",
        "libiio_source",
        "fit_sha256",
        "fit_bytes",
        "dfu_sha256",
        "dfu_bytes",
        "iiod_sha256",
        "libiio_sha256",
    ):
        require(binding[key] == ram_binding[key], "persistent/RAM mismatch: " + key)
    for key in (
        "dfu_sha256",
        "fit_sha256",
        "kernel_source",
        "libiio_source",
        "iiod_sha256",
        "libiio_sha256",
    ):
        require(
            qualification["artifact"][key] == binding[key],
            "qualification mismatch: " + key,
        )
    require(
        binding["libiio_source"] == LATCH_SOURCE, "unreviewed overflow-guard source"
    )
    rates = [
        r for r in qualification.get("rates", []) if r["sample_rate_hz"] == 60_000_000
    ]
    require(
        len(rates) == 1 and rates[0]["rf_bandwidth_hz"] == 56_000_000,
        "missing 60 MS/s RAM result",
    )
    modes = rates[0]["gain_modes"]
    require(
        len(modes) == 2
        and {r["gain_mode"] for r in modes} == {"manual", "slow_attack"},
        "missing RAM gain-mode cases",
    )
    for row in modes:
        require(
            all(
                row.get(key) is True
                for key in (
                    "fixed_burst_verified",
                    "witness_verified",
                    "payload_counter_interval_bracketed",
                )
            )
            and row.get("fixed_payload_bytes") == 12_000_000
            and row.get("payload_samples") == 3_000_000
            and row.get("payload_clipped_samples") == 0
            and row.get("witness_clipped_samples") == 0,
            "incomplete 60 MS/s RAM capture qualification",
        )


def qualified_artifact(directory, qualification_root):
    root = qualification_root.resolve()
    ram_record = root / "firmware/1r1t-ram/artifact.json"
    ram_binding, ram_image = ram.validate_image_dir(ram_record.parent)
    binding = json.loads((directory / "artifact.json").read_text())
    qualification_path = root / "reports/qualification.json"
    qualification = json.loads(qualification_path.read_text())
    require_qualification(qualification, binding, ram_binding)
    require(
        qualification["artifact_record"]["sha256"] == pack.sha(ram_record.read_bytes()),
        "RAM artifact record changed",
    )
    image = directory / IMAGE
    require(
        image.read_bytes() == ram_image.read_bytes(),
        "persistent DFU differs from tested RAM DFU",
    )
    fit = pack.cpio.fit_body(image.read_bytes())
    expected_frm = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    require(
        image.with_suffix(".frm").read_bytes() == expected_frm,
        "FRM differs from tested FIT",
    )
    evidence = {
        str(ram_record): pack.sha(ram_record.read_bytes()),
        str(qualification_path): pack.sha(qualification_path.read_bytes()),
    }
    for row in qualification["evidence_files"].values():
        path = Path(row["path"]).resolve()
        require(
            path.is_relative_to(root / "evidence"), "evidence outside retained campaign"
        )
        require(
            pack.sha(path.read_bytes()) == row["sha256"],
            "RAM evidence changed: " + str(path),
        )
        evidence[str(path)] = row["sha256"]
    ram_dir = root / "evidence/ram-r2b"
    plan = json.loads((ram_dir / "plan.json").read_text())
    result = json.loads((ram_dir / "result.json").read_text())
    require(
        plan["serial"] == ram.SERIAL
        and plan["image_sha256"] == binding["dfu_sha256"]
        and result["outcome"] == "success"
        and result["returned_serial"] == ram.SERIAL
        and result["returned_firmware"] == pack.VERSION
        and {"volatile_dfu_downloaded", "return_attested", "tx_safe_attested"}
        <= set(result["phases"]),
        "exact-image RAM boot receipt missing",
    )
    for path in (ram_dir / "plan.json", ram_dir / "result.json"):
        evidence[str(path)] = pack.sha(path.read_bytes())
    # Reopen native IQ and counters; stored JSON assertions alone do not admit flash.
    for case, mode in (("60m-manual", "manual"), ("60m-slow-agc", "slow_attack")):
        fixed_dir = root / "evidence/captures-r2" / case
        witness_dir = root / "evidence/witness-r2" / case
        fixed = verify_capture(fixed_dir)
        witness = verify_witness(witness_dir)
        require(
            fixed == json.loads((fixed_dir / "verified.json").read_text())
            and witness == json.loads((witness_dir / "verification.json").read_text()),
            "reopened RAM IQ differs from hash-checked qualification record",
        )
        require_capture_records(fixed, witness, mode)
    return (
        binding,
        image,
        {
            "scope": "exact-payload 60 MS/s finite RX0 DDR RAM qualification",
            "evidence_sha256": evidence,
        },
    )


def require_capture_records(fixed, witness, mode):
    for record in (fixed, witness):
        require(
            record.get("verified") is True
            and record.get("serial") == ram.SERIAL
            and record.get("sample_rate_hz") == 60_000_000
            and record.get("rf_bandwidth_hz") == 56_000_000
            and record.get("gain_mode") == mode,
            "reopened RAM rate/gain case changed",
        )
    require(
        fixed.get("iq_bytes") == 12_000_000
        and fixed.get("samples_per_rx") == 3_000_000
        and fixed.get("clipped_samples") == 0
        and witness.get("payload_iq_bytes") == 12_000_000
        and witness.get("payload_counter_interval_bracketed") is True
        and witness.get("payload_clipped_samples") == 0
        and witness.get("witness_clipped_samples") == 0,
        "reopened RAM payload, counter proof or clipping failed",
    )


def environment(transport):
    from pluto_plus.flash_safety import decode_environment

    # fw_printenv can render embedded newlines and the reviewed factory
    # duplicate preboot entry. Decode the CRC-checked physical environment
    # with the same explicit legacy exception as PPU's flash guard.
    output = transport.run(
        "/bin/sh -s", stdin=b"set -eu\nod -An -v -tx1 /dev/mtdblock1\n", timeout_s=30
    )
    raw = bytes.fromhex(output)
    fields = {
        key.decode("latin1"): value.decode("latin1")
        for key, value in decode_environment(
            raw, opaque_padding=True, allow_legacy_duplicate_preboot=True
        ).items()
    }
    require("fit_size" in fields, "missing U-Boot fit_size")
    return fields


def require_persistent_return(before, after, binding, env_before, env_after):
    for key in (
        "mtd0_sha256",
        "mtd2_sha256",
        *ram.ENVIRONMENT,
        "serial",
        "root_model",
        "phy_compatible",
    ):
        require(before[key] == after[key], "changed protected state: " + key)
    expected = dict(env_before, fit_size=f"{binding['fit_bytes']:X}")
    require(
        env_after == expected, "unexpected U-Boot environment change beyond fit_size"
    )
    require(before["boot_id"] != after["boot_id"], "radio did not reboot")
    require(before["mtd3_sha256"] != after["mtd3_sha256"], "QSPI image did not change")
    require(
        after["firmware"] == pack.VERSION
        and after["physical_2r2t"] == "0"
        and (after["rx_selector"], after["tx_selector"]) == ("00000001", "00000002"),
        "persistent return is not physical RX0/TX2 1R1T",
    )
    for key in ("iiod_sha256", "libiio_sha256"):
        require(after[key] == binding[key], "returned binary differs: " + key)


def register_profile(ppu, binding, image):
    from pluto_plus.doctor import FEATURE_103_V1_RELEASE_RAM_POLICY

    base = ppu.STANDALONE_FLASH_PROFILES[FEATURE_103_V1_RELEASE_RAM_POLICY.profile_id]
    profile_id = "wideband-v065-ram-qualified-" + binding["dfu_sha256"][:12]
    policy = base.policy.model_copy(
        update={
            "profile_id": profile_id,
            "release_tag": pack.VERSION,
            "device_firmware": pack.VERSION,
            "asset_name": image.name,
            "asset_sha256": binding["dfu_sha256"],
            "fit_body_sha256": binding["fit_sha256"],
            "fit_body_size": binding["fit_bytes"],
            "source_commit": binding["libiio_source"],
            "hardware_qualified": True,
            "release_url": "https://github.com/misko/plutosdr-fw/tree/"
            + binding["firmware_source"],
            "published_at": datetime.now(UTC),
        }
    )
    profile = dataclasses.replace(
        base,
        policy=policy,
        persistent_allowed=True,
        metadata_abi=3,
        source_iio_layout=ppu.PAIRED_RX_TX_CAPABLE_LAYOUT,
        return_iio_layout=ppu.SINGLE_RX_TX_CAPABLE_LAYOUT,
        allowed_before_firmwares=(pack.PARENT_VERSION,),
        required_iio_capabilities=base.required_iio_capabilities
        + (
            ("iio,buffer-counter-ddr-burst", "1"),
            ("iio,buffer-counter-ddr-gain-modes", "manual slow_attack"),
        ),
    )
    ppu.STANDALONE_FLASH_PROFILES[profile_id] = profile
    return profile_id, profile


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--host", choices=(ram.HOST,), default=ram.HOST)
    result.add_argument("--serial", choices=(ram.SERIAL,), default=ram.SERIAL)
    for key in (
        "image-dir",
        "qualification-root",
        "evidence",
        "known-hosts",
        "password-file",
    ):
        result.add_argument("--" + key, type=Path, required=True)
    result.add_argument("--execute", action="store_true")
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    binding, image, qualification = qualified_artifact(
        args.image_dir, args.qualification_root
    )
    from pluto_plus.hardware.preflight import verify_metadata_runtime

    verify_metadata_runtime(3)
    from pluto_plus import bootstrap_firmware as ppu
    from pluto_plus.radio_lock import acquire_radio_lock
    from pluto_plus.release_candidate_lifecycle import validate_password_file

    validate_password_file(args.password_file)
    password = args.password_file.read_text().rstrip("\n")
    profile_id, profile = register_profile(ppu, binding, image)
    with station_lock(), acquire_radio_lock(ram.SERIAL):
        automation_state()
        args.evidence.mkdir(parents=True, mode=0o700, exist_ok=False)
        pin = args.evidence / "lan.known_hosts"
        require(
            args.known_hosts.is_file()
            and not args.known_hosts.is_symlink()
            and not args.known_hosts.stat().st_mode & 0o077,
            "LAN pin must be private and regular",
        )
        pin.write_bytes(args.known_hosts.read_bytes())
        pin.chmod(0o600)
        transport = ppu.BoundSshBootstrapTransport(
            interface=None, host=ram.HOST, password=password, known_hosts_file=pin
        )
        before = ram.snapshot(transport, firmware=pack.PARENT_VERSION, single=False)
        env_before = environment(transport)
        ram.save(args.evidence / "before.json", before)
        ram.save(args.evidence / "environment-before.json", env_before)
        enrollment, source_usb = ram.enroll_usb(
            ppu,
            profile,
            password,
            args.evidence / "source-usb.known_hosts",
            firmware=pack.PARENT_VERSION,
            single=False,
        )
        ram.save(args.evidence / "source-usb-enrollment.json", enrollment)
        usb_before = ram.snapshot(
            source_usb, firmware=pack.PARENT_VERSION, single=False
        )
        require(usb_before == before, "source USB/LAN runtime state differs")
        ram.save(args.evidence / "usb-before.json", usb_before)
        ram.save(args.evidence / "qualification-binding.json", qualification)
        ram.save(args.evidence / "candidate-binding.json", binding)
        plan, frm = ppu.prepare_lan_flash_plan(
            image,
            serial=ram.SERIAL,
            host=ram.HOST,
            mutation_profile_id=profile_id,
            flash_transport=transport,
        )
        ram.save(args.evidence / "plan.json", dataclasses.asdict(plan))
        if not args.execute:
            print(json.dumps(dataclasses.asdict(plan), default=str))
            return

        def rotate():
            return ppu.rotate_lan_ssh_host_key_after_attested_return(
                serial=ram.SERIAL,
                host=ram.HOST,
                expected_firmware=pack.VERSION,
                expected_metadata_abi=3,
                password=password,
                known_hosts_file=pin,
            )

        result = ppu.execute_lan_flash_plan(
            plan,
            frm,
            confirmation=plan.confirmation_phrase,
            receipt_directory=args.evidence / "receipts",
            transport=transport,
            host_key_rotator=rotate,
            return_timeout_s=180,
        )
        ram.save(args.evidence / "result.json", dataclasses.asdict(result))
        require(
            result.outcome == "success",
            "inspect flash receipt; never automatically retry a dispatched updater",
        )
        after = ram.snapshot(transport, firmware=pack.VERSION, single=True)
        env_after = environment(transport)
        ram.save(args.evidence / "after.json", after)
        ram.save(args.evidence / "environment-after.json", env_after)
        require_persistent_return(before, after, binding, env_before, env_after)
        fit_hash = transport.run(
            "/bin/sh -s",
            stdin=(
                f"set -eu\nhead -c {binding['fit_bytes']} /dev/mtdblock3 | sha256sum\n"
            ).encode(),
            timeout_s=60,
        ).split()[0]
        require(fit_hash == binding["fit_sha256"], "post-reboot QSPI FIT mismatch")
        enrollment, usb = ram.enroll_usb(
            ppu,
            profile,
            password,
            args.evidence / "returned-usb.known_hosts",
            firmware=pack.VERSION,
            single=True,
        )
        ram.save(args.evidence / "usb-enrollment.json", enrollment)
        usb_after = ram.snapshot(usb, firmware=pack.VERSION, single=True)
        require(usb_after == after, "USB/LAN runtime state differs")
        ram.save(args.evidence / "usb-after.json", usb_after)
        ram.save(
            args.evidence / "attestation.json",
            {
                "serial": ram.SERIAL,
                "firmware": pack.VERSION,
                "persistent_qspi_fit_verified": True,
                "fit_sha256": fit_hash,
                "boot_and_nvm_partitions_unchanged": True,
                "only_environment_fit_size_changed": True,
                "physical_1r1t": True,
                "physical_rx": 1,
                "physical_tx": 2,
                "usb_and_lan_attest_same_runtime": True,
                "automation": automation_state(),
            },
        )
        print(json.dumps(dataclasses.asdict(result), default=str))


if __name__ == "__main__":
    main()
