"""Three-refill RX0 burst: two payload frames plus one retained counter witness.

This records 75 ms in total, not 50 ms: payload is the first two 25 ms frames;
the third frame's start counter closes the payload's exclusive end boundary.
The witness itself has no successor and is not given the same final-boundary
proof. Its native IQ and metadata are retained separately. No TX is enabled.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import time
from pathlib import Path

import capture as cap
from bench import save
from verify import IF_HZ, SERIAL, URI, adc_statistics, parse_counter

LATCH_SOURCE = "927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca"
SCHEMA = "spf.fixed-highrate-witness-capture/v1"
VERIFIED_SCHEMA = "spf.fixed-highrate-witness-verification/v1"


def digest(payload):
    return hashlib.sha256(payload).hexdigest()


def validate_binding(binding):
    """Bind a caller's current hardware hash check to the guarded daemon."""
    if (
        binding.get("serial"),
        binding.get("uri"),
        binding.get("libiio_source"),
        binding.get("hardware_runtime_verified"),
    ) != (SERIAL, URI, LATCH_SOURCE, True):
        raise ValueError(
            "source binding must attest the current .15 overflow-guard runtime"
        )
    expected = binding.get("iiod_sha256", "")
    if (
        not isinstance(expected, str)
        or not re.fullmatch("[0-9a-f]{64}", expected)
        or binding.get("observed_iiod_sha256") != expected
    ):
        raise ValueError(
            "source binding must match expected and hardware-observed iiOD hashes"
        )
    return dict(binding)


def require_prior(config, marker):
    if config["sample_rate_hz"] != 60_000_000:
        return
    if marker is None:
        raise ValueError("60 MS/s requires a prior passing 50 MS/s marker")
    proof = json.loads(Path(marker).read_text())
    if proof.get("schema") != VERIFIED_SCHEMA:
        cap.require_prior_50(config, marker)
        return
    if (
        proof.get("verified"),
        proof.get("serial"),
        proof.get("requested_if_hz"),
        proof.get("sample_rate_hz"),
        proof.get("payload_counter_interval_bracketed"),
    ) != (True, SERIAL, IF_HZ, 50_000_000, True):
        raise ValueError(
            "prior witness marker does not qualify 50 MS/s at this radio/IF"
        )


def verify_witness(directory: Path):
    raw = (directory / "capture.json").read_bytes()
    report = json.loads(raw)
    if report.get("schema") != SCHEMA or report.get("error"):
        raise ValueError("witness capture failed or schema changed")
    config = report["configuration"]
    expected = cap.configuration(
        config["sample_rate_hz"],
        config["rf_bandwidth_hz"],
        config["gain_mode"],
        config["manual_gain_db"],
    )
    if config != expected:
        raise ValueError("fixed radio, IF or two-frame payload configuration changed")
    binding = validate_binding(report["source_binding"])
    frame_bytes = config["samples_per_frame"] * 4
    if (
        report.get("payload_frames"),
        report.get("acquired_frames"),
        report.get("payload_iq_bytes"),
        report.get("witness_iq_bytes"),
        report.get("whole_capture_iq_bytes"),
        report.get("nominal_capture_seconds"),
    ) != (2, 3, frame_bytes * 2, frame_bytes, frame_bytes * 3, 0.075):
        raise ValueError("must disclose two payload frames plus one 25 ms witness")
    admitted = report["ddr_admission"]
    if (
        admitted["requested_bytes"],
        admitted["admitted_bytes"],
        admitted["frames"],
    ) != (frame_bytes * 3, frame_bytes * 3, 3):
        raise ValueError("three-refill DDR admission changed")
    attrs = report["context_attributes"]
    if (
        attrs.get("hw_serial"),
        attrs.get("iio,buffer-counter-ddr-burst"),
        attrs.get("iio,buffer-counter-ddr-gain-modes"),
    ) != (SERIAL, "1", "manual slow_attack"):
        raise ValueError("physical counter DDR capability or serial changed")
    attested = report["attestation"]
    rate = config["sample_rate_hz"]
    if (
        attested["rfic_rate_hz"],
        attested["fpga_rate_hz"],
        attested["fpga_decimation"],
        attested["rx_fir_enabled"],
        attested["physical_scan_channels"],
        attested["sample_size"],
        attested["rf_bandwidth_hz"],
        attested["gain_mode"],
    ) != (
        rate,
        rate,
        1,
        False,
        ["voltage0", "voltage1"],
        4,
        config["rf_bandwidth_hz"],
        config["gain_mode"],
    ):
        raise ValueError("physical RX0 rate, layout, bandwidth or gain mode changed")
    if (
        abs(attested["actual_if_hz"] - IF_HZ) > 4
        or attested["adc_gp_control"] & 1
        or attested["capture_rates_available_hz"] != [rate, rate // 8]
        or re.search(r"(?:^|\s)RXSAMP:(\d+)(?:\s|$)", attested["rx_path_rates"]) is None
        or int(re.search(r"(?:^|\s)RXSAMP:(\d+)(?:\s|$)", attested["rx_path_rates"])[1])
        != rate
    ):
        raise ValueError("fixed IF or RFIC/FPGA bypass readback changed")
    formats = attested["formats"]
    if len(formats) != 2 or any(
        tuple(
            f[key]
            for key in ("length", "bits", "shift", "is_signed", "is_be", "repeat")
        )
        != (16, 12, 0, True, False, 1)
        for f in formats
    ):
        raise ValueError("ADC format changed")
    if (
        config["gain_mode"] == "manual"
        and attested["hardware_gain_db"] != config["manual_gain_db"]
    ):
        raise ValueError("manual gain readback changed")
    post = report["post_capture_attestation"]
    if any(
        post.get(key) != value
        for key, value in attested.items()
        if key != "hardware_gain_db"
    ):
        raise ValueError("post-capture attestation changed")
    if (
        config["gain_mode"] == "manual"
        and post["hardware_gain_db"] != config["manual_gain_db"]
    ):
        raise ValueError("post-capture manual gain changed")
    restoration = report.get("restoration") or {}
    if (
        not restoration.get("verified")
        or not restoration.get("expected")
        or restoration.get("expected") != restoration.get("observed")
    ):
        raise ValueError("RX restoration is not verified")
    rows = report["frames"]
    if len(rows) != 3:
        raise ValueError("all three native frames must be retained")
    counters, statistics, hashes = [], [], []
    for index, row in enumerate(rows):
        iq_name = f"frame-{index:04d}.ci16" if index < 2 else "witness.ci16"
        metadata = (directory / f"frame-{index:04d}.metadata.bin").read_bytes()
        iq = (directory / iq_name).read_bytes()
        counter = parse_counter(metadata)
        if (
            row.get("role"),
            row.get("iq_file"),
            counter["buffer_sequence"],
            counter["samples"],
            counter["sample_rate_hz"],
        ) != (
            "payload" if index < 2 else "witness",
            iq_name,
            index,
            config["samples_per_frame"],
            rate,
        ):
            raise ValueError("frame role, sequence or geometry changed")
        if (
            len(iq) != frame_bytes
            or digest(iq) != row["iq_sha256"]
            or digest(metadata) != row["metadata_sha256"]
            or counter != row["counter"]
        ):
            raise ValueError("native IQ/metadata length, digest or receipt mismatch")
        if counters and (
            counter["stream_id"] != counters[0]["stream_id"]
            or counter["first_sample_sequence"] != counters[-1]["end_sample_sequence"]
        ):
            raise ValueError("payload/witness hardware counters are not consecutive")
        counters.append(counter)
        hashes.append(digest(iq))
        statistics.append(adc_statistics(iq, 12))
    return {
        "schema": VERIFIED_SCHEMA,
        "verified": True,
        "serial": SERIAL,
        "uri": URI,
        "requested_if_hz": IF_HZ,
        "sample_rate_hz": rate,
        "gain_mode": config["gain_mode"],
        "rf_bandwidth_hz": config["rf_bandwidth_hz"],
        "payload_frames": 2,
        "acquired_frames": 3,
        "payload_iq_bytes": frame_bytes * 2,
        "witness_iq_bytes": frame_bytes,
        "whole_capture_iq_bytes": frame_bytes * 3,
        "nominal_capture_seconds": 0.075,
        "payload_counter_interval_bracketed": True,
        "payload_first_counter": counters[0]["first_sample_sequence"],
        "payload_exclusive_end_counter": counters[1]["end_sample_sequence"],
        "witness_start_counter": counters[2]["first_sample_sequence"],
        "witness_final_boundary_bracketed": False,
        "sealed_before_download": True,
        "rx_restored": True,
        "source_capture_sha256": digest(raw),
        "source_binding": binding,
        "payload_clipped_samples": sum(
            s["clipped_complex_samples"] for s in statistics[:2]
        ),
        "witness_clipped_samples": statistics[2]["clipped_complex_samples"],
        "payload_unclipped": all(
            not s["clipped_complex_samples"] for s in statistics[:2]
        ),
        "witness_unclipped": not statistics[2]["clipped_complex_samples"],
        "per_frame_statistics": statistics,
        "iq_sha256": hashes,
        "proof_scope": "Third-frame start brackets the two-frame payload end; per-frame DMA-latch observations alone are not a cumulative overflow history, and the witness has no successor bracket.",
    }


def capture_witness(
    output: Path,
    *,
    budget_ledger: Path,
    source_binding: dict,
    rate=50_000_000,
    bandwidth=None,
    gain_mode="manual",
    gain_db=40.0,
    prior_50_pass=None,
    iio_module=None,
    guard_factory=None,
    lock_factory=None,
):
    config = cap.configuration(rate, bandwidth, gain_mode, gain_db)
    require_prior(config, prior_50_pass)
    binding = validate_binding(source_binding)
    if guard_factory is None:
        from bench import capture_guard

        guard_factory = capture_guard
    output.mkdir(parents=True, exist_ok=False)
    frame_bytes = config["samples_per_frame"] * 4
    report = {
        "schema": SCHEMA,
        "configuration": config,
        "source_binding": binding,
        "frames": [],
        "payload_frames": 2,
        "acquired_frames": 3,
        "payload_iq_bytes": frame_bytes * 2,
        "witness_iq_bytes": frame_bytes,
        "whole_capture_iq_bytes": frame_bytes * 3,
        "nominal_capture_seconds": 0.075,
        "budget_ledger": str(budget_ledger),
        "restoration": None,
        "error": None,
    }
    ctx = buffer = saved = None
    started = time.monotonic()
    try:
        with guard_factory(Path(budget_ledger), seconds=0.075):
            if lock_factory is None:
                from pluto_plus.radio_lock import acquire_radio_lock

                lock_factory = acquire_radio_lock
            with lock_factory(SERIAL):
                if iio_module is None:
                    from pluto_plus.hardware.preflight import verify_metadata_runtime

                    verify_metadata_runtime(3)
                    import iio as iio_module
                primary = None
                try:
                    ctx = iio_module.Context(URI)
                    report["context_attributes"] = dict(ctx.attrs)
                    if (
                        ctx.attrs.get("hw_serial"),
                        ctx.attrs.get("iio,buffer-counter-ddr-burst"),
                        ctx.attrs.get("iio,buffer-counter-ddr-gain-modes"),
                        ctx.attrs.get("iio,buffer-ddr-burst"),
                    ) != (SERIAL, "1", "manual slow_attack", "1"):
                        raise RuntimeError(
                            "current .15 counter DDR identity/capabilities changed"
                        )
                    if frame_bytes * 3 > int(
                        ctx.attrs.get("iio,buffer-ddr-burst-max-iq-bytes", "0")
                    ):
                        raise RuntimeError("three-frame capture exceeds DDR capacity")
                    phy, adc = (
                        ctx.find_device("ad9361-phy"),
                        ctx.find_device("cf-ad9361-lpc"),
                    )
                    scan = sorted(
                        (
                            ch
                            for ch in adc.channels
                            if ch.scan_element and not ch.output
                        ),
                        key=lambda ch: ch.id,
                    )
                    if [ch.id for ch in scan] != ["voltage0", "voltage1"]:
                        raise RuntimeError("requires physical 1R1T RX0")
                    rx, lo = (
                        phy.find_channel("voltage0", False),
                        phy.find_channel("altvoltage0", True),
                    )
                    saved = cap.snapshot(phy, adc, rx, lo, scan)
                    rx.attrs["filter_fir_en"].value = "0"
                    rx.attrs["sampling_frequency"].value = str(rate)
                    scan[0].attrs["sampling_frequency"].value = str(rate)
                    rx.attrs["rf_bandwidth"].value = str(config["rf_bandwidth_hz"])
                    lo.attrs["frequency"].value = str(IF_HZ)
                    rx.attrs["gain_control_mode"].value = gain_mode
                    if gain_mode == "manual":
                        rx.attrs["hardwaregain"].value = str(gain_db)
                    for ch in scan:
                        ch.enabled = True
                    adc.set_kernel_buffers_count(4)
                    if int(adc.kernel_buffers_count) != 4:
                        raise RuntimeError("kernel buffer count readback changed")
                    report["attestation"] = cap.attest(config, phy, adc, rx, lo, scan)
                    request = struct.pack(
                        "<IHHIIIIII",
                        0x43465053,
                        1,
                        32,
                        7,
                        3,
                        rate,
                        config["samples_per_frame"],
                        0,
                        0,
                    )
                    buffer = iio_module.MetadataBuffer(
                        adc,
                        config["samples_per_frame"],
                        request,
                        metadata_capacity=80,
                        ddr_burst_bytes=frame_bytes * 3,
                    )
                    admission = (
                        buffer.ddr_burst_requested_bytes,
                        buffer.ddr_burst_admitted_bytes,
                        buffer.ddr_burst_frames,
                    )
                    if admission != (frame_bytes * 3, frame_bytes * 3, 3):
                        raise RuntimeError("three-frame DDR admission changed")
                    report["ddr_admission"] = dict(
                        zip(("requested_bytes", "admitted_bytes", "frames"), admission)
                    )
                    for index in range(3):
                        metadata = bytes(buffer.refill())
                        counter = parse_counter(metadata)
                        if (
                            counter["buffer_sequence"],
                            counter["samples"],
                            counter["sample_rate_hz"],
                        ) != (index, config["samples_per_frame"], rate):
                            raise RuntimeError("native witness frame geometry changed")
                        if report["frames"] and (
                            counter["stream_id"]
                            != report["frames"][0]["counter"]["stream_id"]
                            or counter["first_sample_sequence"]
                            != report["frames"][-1]["counter"]["end_sample_sequence"]
                        ):
                            raise RuntimeError(
                                "payload/witness counters are not consecutive"
                            )
                        iq = bytes(buffer.read())
                        if len(iq) != frame_bytes:
                            raise RuntimeError("partial native IQ frame")
                        iq_name = (
                            f"frame-{index:04d}.ci16" if index < 2 else "witness.ci16"
                        )
                        (output / iq_name).write_bytes(iq)
                        (output / f"frame-{index:04d}.metadata.bin").write_bytes(
                            metadata
                        )
                        report["frames"].append(
                            {
                                "role": "payload" if index < 2 else "witness",
                                "iq_file": iq_name,
                                "counter": counter,
                                "iq_sha256": digest(iq),
                                "metadata_sha256": digest(metadata),
                            }
                        )
                    report["post_capture_attestation"] = cap.attest(
                        config, phy, adc, rx, lo, scan
                    )
                except BaseException as error:
                    primary = error
                    raise
                finally:
                    errors = []
                    if buffer is not None:
                        try:
                            buffer.close()
                        except BaseException as error:  # noqa: BLE001 - finish cleanup even on SIGINT
                            errors.append(f"buffer close: {error!r}")
                    if saved is not None:
                        try:
                            report["restoration"] = cap.restore(
                                saved, phy, adc, rx, lo, scan
                            )
                        except BaseException as error:  # noqa: BLE001 - finish cleanup even on SIGINT
                            errors.append(f"RX restore: {error!r}")
                    close = getattr(ctx, "close", None)
                    if callable(close):
                        try:
                            close()
                        except BaseException as error:  # noqa: BLE001 - finish cleanup even on SIGINT
                            errors.append(f"context close: {error!r}")
                    if errors:
                        report["cleanup_errors"] = errors
                        if primary is None:
                            raise RuntimeError("; ".join(errors))
                        primary.add_note("; ".join(errors))
    except BaseException as error:
        report["error"] = repr(error)
        raise
    finally:
        report["wall_seconds"] = time.monotonic() - started
        save(output / "capture.json", report)
    verified = verify_witness(output)
    save(output / "verification.json", verified)
    return verified


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("capture", "verify"))
    parser.add_argument("directory", type=Path)
    parser.add_argument("--source-binding", type=Path)
    parser.add_argument("--budget-ledger", type=Path)
    parser.add_argument("--prior-50-pass", type=Path)
    parser.add_argument(
        "--rate", type=int, choices=(50_000_000, 60_000_000), default=50_000_000
    )
    parser.add_argument(
        "--bandwidth", type=int, choices=(48_000_000, 50_000_000, 56_000_000)
    )
    parser.add_argument(
        "--gain-mode", choices=("manual", "slow_attack"), default="manual"
    )
    parser.add_argument("--gain-db", type=float, default=40)
    args = parser.parse_args()
    if args.action == "verify":
        result = verify_witness(args.directory)
    else:
        if args.source_binding is None or args.budget_ledger is None:
            parser.error("capture requires --source-binding and --budget-ledger")
        result = capture_witness(
            args.directory,
            budget_ledger=args.budget_ledger,
            source_binding=json.loads(args.source_binding.read_text()),
            rate=args.rate,
            bandwidth=args.bandwidth,
            gain_mode=args.gain_mode,
            gain_db=args.gain_db,
            prior_50_pass=args.prior_50_pass,
        )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
