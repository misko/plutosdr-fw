"""Run the development-radio raw scan and paired metadata gates on a verified boot."""

import argparse
import errno
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from pluto_plus import bootstrap_firmware as ppu
from pluto_plus.position_scan_record import record_position_scan
from pluto_plus.position_scan_verify import verify_position_scan
from pluto_plus.radio_lock import acquire_radio_lock
from scripts.v065 import ram
from scripts.v067 import deploy
from scripts.v070 import package, ram_test
from scripts.v070.campaign import reserve


def raw(folder, single):
    archive = folder / "raw"
    record_position_scan(
        "ip:" + ram.HOST,
        ram.SERIAL,
        archive,
        frequencies_hz=(1_341_000_000, 1_342_000_000),
        dwell_ms=(20, 100),
        duration=1.2,
        gain_db=40,
        rx_mask=1 if single else 3,
    )
    report = verify_position_scan(archive, minimum_sweeps=2)
    ram.require(
        report["verified"]
        and report["bytes_per_sample"] == (4 if single else 8)
        and report["host_restoration"],
        "raw scan or restoration failed",
    )
    return report


def receive(mode, gain_table):
    import iio
    from pluto_plus import tandem_qualification as q

    ctx = iio.Context("ip:" + ram.HOST)
    try:
        ram.require(
            ctx.attrs["hw_serial"] == ram.SERIAL and ctx.attrs["fw_version"] == package.VERSION,
            "paired context identity changed",
        )
        adc = ctx.find_device("cf-ad9361-lpc")
        enabled = set()
        for channel in adc.channels:
            if channel.scan_element:
                channel.enabled = channel.id in {"voltage0", "voltage1", "voltage2", "voltage3"}
                if channel.enabled:
                    enabled.add(channel.id)
        ram.require(len(enabled) == 4, "expected paired ADC scan lanes")
        adc.set_kernel_buffers_count(2)
        request = q.TandemSessionRequestV1(mode=mode).pack(q.SAMPLES_PER_CHANNEL)
        buffer = iio.MetadataBuffer(adc, q.SAMPLES_PER_CHANNEL, request, 65536)
        expected = q.TandemState.ARMED_HOLD if mode is q.TandemMode.HOLD else q.TandemState.ARMED_AUTO
        frames = []
        try:
            for _ in range(12):
                for attempt in range(65):
                    try:
                        buffer.refill()
                        break
                    except OSError as exc:
                        if exc.errno != errno.EAGAIN or attempt == 64:
                            raise
                metadata = q.RadioMetadataV6.unpack(buffer.metadata).tandem
                ram.require(
                    metadata.tandem_state is expected
                    and metadata.gain_table_id is gain_table
                    and metadata.rx1_gain_index == metadata.rx2_gain_index,
                    "paired state, table or gain disagreement",
                )
                frames.append(metadata)
        finally:
            buffer.close()
        return frames
    finally:
        ctx.close()


def paired(ssh, actual):
    import adi
    from pluto_plus import tandem_qualification as q

    initial = ram_test.park(ssh, actual)
    radio = adi.ad9361(uri="ip:" + ram.HOST)
    try:
        ram.require(
            radio._ctx.attrs["hw_serial"] == ram.SERIAL and radio._ctx.find_device("tandem-agc") is not None,
            "paired hardware missing",
        )
        attrs = (
            "sample_rate",
            "rx_rf_bandwidth",
            "tx_rf_bandwidth",
            "rx_lo",
            "gain_control_mode_chan0",
            "gain_control_mode_chan1",
            "rx_hardwaregain_chan0",
            "rx_hardwaregain_chan1",
        )
        old = {name: getattr(radio, name) for name in attrs}
        try:
            q._configure(radio)
            radio.rx_lo = 1_342_000_000
            table = q._expected_gain_table(int(radio.rx_lo))
            hold = receive(q.TandemMode.HOLD, table)
            ram.require(
                len({m.ownership_epoch for m in hold}) == 1
                and all(not m.gain_events and not m.tandem_transition_count for m in hold),
                "HOLD ownership changed or recorded an actuation",
            )
            auto = receive(q.TandemMode.AUTO, table)
        finally:
            for name, value in old.items():
                if "hardwaregain" in name and getattr(radio, "gain_control_mode_chan" + name[-1]) != "manual":
                    continue
                setattr(radio, name, value)
    finally:
        radio._ctx.close()
        final = ram_test.park(ssh, actual)
    return {
        "verified": True,
        "boot_id": actual["boot_id"],
        "serial": ram.SERIAL,
        "firmware": package.VERSION,
        "hold": {
            "frames": len(hold),
            "ownership_epoch": hold[0].ownership_epoch,
            "gain_table_id": int(table),
        },
        "auto_frames": len(auto),
        "auto_indices": [(m.rx1_gain_index, m.rx2_gain_index) for m in auto],
        "transition_counts": [m.tandem_transition_count for m in auto],
        "tx_parked": initial,
        "final": final,
    }


def verify_paired_guard(ssh, actual):
    env = deploy.environment(ssh)
    program = b"""set -eu
pluto-topology status
rc=0; bit-rx info 2>&1 || rc=$?
echo bit_rx_status=$rc
test "$rc" -eq 95
rc=0; pluto-topology select unsupported 2>&1 || rc=$?
echo invalid_select_status=$rc
test "$rc" -ne 0
pluto-topology select 2r2t
"""
    output = ssh.run("/bin/sh -s", stdin=program, timeout_s=12)
    ram.require(
        "active=2r2t" in output and "next=2r2t" in output and deploy.environment(ssh) == env,
        "guard or topology environment readback failed",
    )
    return {"verified": True, "boot_id": actual["boot_id"], "output": output}


def main(args):
    actual = json.loads((args.boot / "after.json").read_bytes())
    single = actual["physical_2r2t"] == "0"
    ram.require(args.path == "raw" or not single, "paired HOLD/AUTO requires 2R2T")
    ssh = ppu.BoundSshBootstrapTransport(
        interface=None,
        host=ram.HOST,
        password=args.password.read_text().rstrip("\n"),
        known_hosts_file=args.boot / "lan.known_hosts",
    )
    if args.path == "paired":
        name = "paired-gain-receive"
    else:
        name = "v8-rx1" if single else "v8-paired"
    with reserve(args.ledger, name):
        ram.require(
            ram.snapshot(ssh, firmware=package.VERSION, single=single) == actual, "boot identity changed"
        )
        ram_test.idle(ssh)
        if args.path == "raw":  # The PPU recorder takes its own serial-specific radio lock.
            report = raw(args.boot, single)
            path = args.boot / "raw.json"
        else:
            with acquire_radio_lock(ram.SERIAL):
                report = paired(ssh, actual)
                ram.save(args.boot / "selector-guard.json", verify_paired_guard(ssh, actual))
            path = args.boot / "paired-gain.json"
        ram_test.idle(ssh)
        ram.save(path, report)
    print(path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", choices=("raw", "paired"))
    for option in ("boot", "password", "ledger"):
        parser.add_argument("--" + option, type=Path, required=True)
    main(parser.parse_args())
