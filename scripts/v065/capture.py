"""Capture two exact 25 ms physical-RX0 frames into sealed device DDR."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import struct
import time
from contextlib import nullcontext
from pathlib import Path

from verify import (
    IF_HZ,
    SERIAL,
    URI,
    _verify_reference_capture,
    parse_counter,
    verify_capture,
)

MIN_FRAME_US = 12_000  # Existing SPF DDR admission, not a host timing promise.
ADC_GP_CONTROL_REG = 0x800000BC


def configuration(rate=50_000_000, bandwidth=None, gain_mode="manual", gain_db=40.0):
    if type(rate) is not int or rate not in (50_000_000, 60_000_000):
        raise ValueError("fixed-rate qualification admits only 50 or 60 MS/s")
    bandwidth = (
        bandwidth
        if bandwidth is not None
        else (56_000_000 if rate == 60_000_000 else 50_000_000)
    )
    if (
        bandwidth not in (48_000_000, 50_000_000, 56_000_000)
        or (bandwidth == 56_000_000 and rate != 60_000_000)
        or gain_mode
        not in (
            "manual",
            "slow_attack",
        )
    ):
        raise ValueError(
            "RF bandwidth must be 48/50 MHz (or 56 MHz at 60 MS/s), gain manual/slow_attack"
        )
    if not math.isfinite(gain_db):
        raise ValueError("manual gain must be finite")
    samples = rate // 40
    if samples & 1 or samples * 1_000_000 < rate * MIN_FRAME_US:
        raise ValueError(
            "25 ms refill violates even-sample or minimum DDR frame geometry"
        )
    return {
        "uri": URI,
        "serial": SERIAL,
        "requested_if_hz": IF_HZ,
        "sample_rate_hz": rate,
        "rf_bandwidth_hz": bandwidth,
        "gain_mode": gain_mode,
        "manual_gain_db": gain_db,
        "samples_per_frame": samples,
        "frames": 2,
        "bytes_per_complex": 4,
    }


def attr(device, key):
    return str(device.attrs[key].value).strip()


def number(value):
    return float(str(value).split()[0])


def formats(channels):
    return [
        {
            key: getattr(ch.data_format, key)
            for key in ("length", "bits", "shift", "is_signed", "is_be", "repeat")
        }
        for ch in channels
    ]


def snapshot(phy, adc, rx, lo, scan):
    return {
        "rfic_rate": attr(rx, "sampling_frequency"),
        "fpga_rate": attr(scan[0], "sampling_frequency"),
        "frequency": attr(lo, "frequency"),
        "bandwidth": attr(rx, "rf_bandwidth"),
        "gain_mode": attr(rx, "gain_control_mode"),
        "gain": number(attr(rx, "hardwaregain")),
        "fir": attr(rx, "filter_fir_en"),
        "kernel_buffers": int(adc.kernel_buffers_count),
        "scan_enabled": [bool(ch.enabled) for ch in scan],
    }


def restore(saved, phy, adc, rx, lo, scan):
    # Restore the clock before selecting the former FPGA decimation ratio.
    rx.attrs["filter_fir_en"].value = "0"
    rx.attrs["sampling_frequency"].value = saved["rfic_rate"]
    scan[0].attrs["sampling_frequency"].value = saved["fpga_rate"]
    rx.attrs["rf_bandwidth"].value = saved["bandwidth"]
    lo.attrs["frequency"].value = saved["frequency"]
    rx.attrs["gain_control_mode"].value = saved["gain_mode"]
    if saved["gain_mode"] == "manual":
        rx.attrs["hardwaregain"].value = str(saved["gain"])
    rx.attrs["filter_fir_en"].value = saved["fir"]
    adc.set_kernel_buffers_count(saved["kernel_buffers"])
    for channel, enabled in zip(scan, saved["scan_enabled"], strict=True):
        channel.enabled = enabled
    observed = snapshot(phy, adc, rx, lo, scan)
    expected = dict(saved)
    if saved["gain_mode"] != "manual":
        observed.pop("gain")
        expected.pop("gain")
    if observed != expected:
        raise RuntimeError("RX restoration did not read back exactly")
    return {"verified": True, "expected": expected, "observed": observed}


def attest(config, phy, adc, rx, lo, scan):
    rate = int(attr(rx, "sampling_frequency"))
    fpga_rate = int(attr(scan[0], "sampling_frequency"))
    available = [
        int(value)
        for value in attr(scan[0], "sampling_frequency_available")
        .replace("[", "")
        .replace("]", "")
        .split()
    ]
    gp_control = int(adc.reg_read(ADC_GP_CONTROL_REG)) & 0xFFFFFFFF
    actual_if = int(attr(lo, "frequency"))
    bandwidth = int(attr(rx, "rf_bandwidth"))
    mode = attr(rx, "gain_control_mode")
    fir = int(attr(rx, "filter_fir_en"))
    layout = formats(scan)
    path_rates = attr(phy, "rx_path_rates")
    path_sample = re.search(r"(?:^|\s)RXSAMP:(\d+)(?:\s|$)", path_rates)
    if (
        rate != config["sample_rate_hz"]
        or fpga_rate != rate
        or fir
        or gp_control & 1
        or available != [rate, rate // 8]
    ):
        raise RuntimeError(
            "RFIC/FPGA rates must match exactly with RX FIR/FPGA decimation bypassed"
        )
    if not path_sample or int(path_sample.group(1)) != rate:
        raise RuntimeError(
            "RFIC RX path clock does not attest the requested source rate"
        )
    if (
        abs(actual_if - config["requested_if_hz"]) > 4
        or bandwidth != config["rf_bandwidth_hz"]
        or mode != config["gain_mode"]
    ):
        raise RuntimeError("RX IF, RF bandwidth or gain mode did not read back exactly")
    if int(adc.sample_size) != 4 or any(
        tuple(f.values()) != (16, 12, 0, True, False, 1) for f in layout
    ):
        raise RuntimeError(
            "physical RX0 must deliver signed-12 ADC codes in four-byte CI16"
        )
    if (
        mode == "manual"
        and number(attr(rx, "hardwaregain")) != config["manual_gain_db"]
    ):
        raise RuntimeError("manual gain did not read back exactly")
    return {
        "rfic_rate_hz": rate,
        "fpga_rate_hz": fpga_rate,
        "fpga_decimation": rate // fpga_rate,
        "adc_gp_control": gp_control,
        "capture_rates_available_hz": available,
        "rx_fir_enabled": bool(fir),
        "actual_if_hz": actual_if,
        "rf_bandwidth_hz": bandwidth,
        "gain_mode": mode,
        "hardware_gain_db": number(attr(rx, "hardwaregain")),
        "rx_path_rates": path_rates,
        "physical_scan_channels": [ch.id for ch in scan],
        "sample_size": int(adc.sample_size),
        "formats": layout,
    }


def require_prior_50(config, marker):
    if config["sample_rate_hz"] != 60_000_000:
        return
    if marker is None:
        raise ValueError("60 MS/s requires a saved passing 50 MS/s verification marker")
    proof = json.loads(Path(marker).read_text())
    if (
        proof.get("schema"),
        proof.get("verified"),
        proof.get("serial"),
        proof.get("requested_if_hz"),
        proof.get("sample_rate_hz"),
        proof.get("sealed_before_download"),
        proof.get("consecutive_hardware_counters"),
        proof.get("no_observed_overrun"),
    ) != (
        "spf.fixed-highrate-verification/v1",
        True,
        SERIAL,
        IF_HZ,
        50_000_000,
        True,
        True,
        True,
    ):
        raise ValueError("50 MS/s marker does not qualify this radio and fixed IF")


def _capture_fixed(
    output: Path,
    *,
    rate=50_000_000,
    bandwidth=None,
    gain_mode="manual",
    gain_db=40.0,
    budget_ledger: Path,
    prior_50_pass=None,
    iio_module=None,
    guard_factory=None,
    _reference_if_hz=None,
    before_capture=None,
    before_restore_hook=None,
    after_close_hook=None,
):
    config = configuration(rate, bandwidth, gain_mode, gain_db)
    if _reference_if_hz is not None:
        if (
            type(_reference_if_hz) is not int
            or abs(_reference_if_hz - IF_HZ) > 30_000_000
        ):
            raise ValueError("reference LO must be within 30 MHz of the fixed IF")
        config["requested_if_hz"] = _reference_if_hz
    require_prior_50(config, prior_50_pass)
    seconds = config["frames"] * config["samples_per_frame"] / rate
    if not 0 < seconds <= 1:
        raise ValueError("each attempt must collect at most one second of IQ")
    if guard_factory is None:
        from bench import capture_guard

        guard_factory = capture_guard
    if iio_module is None:
        import iio as iio_module
    output.mkdir(parents=True, exist_ok=False)
    report = {
        "schema": "spf.centered-reference-capture/v1"
        if _reference_if_hz is not None
        else "spf.fixed-highrate-capture/v1",
        "configuration": config,
        "frames": [],
        "error": None,
        "restoration": None,
        "budget_ledger": str(budget_ledger),
        "nominal_capture_seconds": seconds,
    }
    ctx = buffer = saved = None
    started = time.monotonic()
    try:
        ctx = iio_module.Context(URI)
        if ctx.attrs.get("hw_serial") != SERIAL:
            raise RuntimeError("radio .15 serial does not match the development Pluto")
        if (
            ctx.attrs.get("iio,buffer-counter-ddr-burst") != "1"
            or ctx.attrs.get("iio,buffer-counter-ddr-gain-modes")
            != "manual slow_attack"
            or ctx.attrs.get("iio,buffer-ddr-burst") != "1"
        ):
            raise RuntimeError(
                "device does not advertise physical counter sealed-DDR capture"
            )
        requested = config["samples_per_frame"] * config["frames"] * 4
        maximum = int(ctx.attrs.get("iio,buffer-ddr-burst-max-iq-bytes", "0"))
        if requested > maximum:
            raise RuntimeError(
                "exact two-frame request exceeds advertised DDR byte limit"
            )
        phy, adc = ctx.find_device("ad9361-phy"), ctx.find_device("cf-ad9361-lpc")
        if phy is None or adc is None:
            raise RuntimeError("radio PHY or physical ADC is missing")
        scan = sorted(
            (ch for ch in adc.channels if ch.scan_element and not ch.output),
            key=lambda ch: ch.id,
        )
        if [ch.id for ch in scan] != ["voltage0", "voltage1"]:
            raise RuntimeError(
                "requires physical 1R1T RX0, not a masked physical 2R2T radio"
            )
        rx, lo = (
            phy.find_channel("voltage0", False),
            phy.find_channel("altvoltage0", True),
        )
        saved = snapshot(phy, adc, rx, lo, scan)
        with guard_factory(Path(budget_ledger), seconds=seconds):
            primary = None
            try:
                rx.attrs["filter_fir_en"].value = "0"
                rx.attrs["sampling_frequency"].value = str(rate)
                scan[0].attrs["sampling_frequency"].value = str(rate)
                rx.attrs["rf_bandwidth"].value = str(config["rf_bandwidth_hz"])
                lo.attrs["frequency"].value = str(config["requested_if_hz"])
                rx.attrs["gain_control_mode"].value = gain_mode
                if gain_mode == "manual":
                    rx.attrs["hardwaregain"].value = str(gain_db)
                for ch in scan:
                    ch.enabled = True
                adc.set_kernel_buffers_count(4)
                if int(adc.kernel_buffers_count) != 4:
                    raise RuntimeError(
                        "kernel DMA-buffer count did not read back exactly"
                    )
                report["attestation"] = attest(config, phy, adc, rx, lo, scan)
                if before_capture is not None:
                    report["fixture"] = before_capture(
                        ctx, config, report["attestation"]
                    )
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
                    ddr_burst_bytes=requested,
                )
                report["ddr_admission"] = {
                    "requested_bytes": buffer.ddr_burst_requested_bytes,
                    "admitted_bytes": buffer.ddr_burst_admitted_bytes,
                    "frames": buffer.ddr_burst_frames,
                    "advertised_maximum_bytes": maximum,
                    "minimum_frame_duration_us": MIN_FRAME_US,
                }
                if (
                    buffer.ddr_burst_requested_bytes,
                    buffer.ddr_burst_admitted_bytes,
                    buffer.ddr_burst_frames,
                ) != (requested, requested, 2):
                    raise RuntimeError(
                        "DDR admission rounded or changed the requested two-frame geometry"
                    )
                previous_end = stream = None
                for index in range(2):
                    metadata = bytes(buffer.refill())
                    counter = parse_counter(metadata)
                    if (
                        counter["buffer_sequence"],
                        counter["samples"],
                        counter["sample_rate_hz"],
                    ) != (index, config["samples_per_frame"], rate):
                        raise RuntimeError(
                            "counter metadata does not match exact frame geometry"
                        )
                    if previous_end is not None and (
                        counter["first_sample_sequence"] != previous_end
                        or counter["stream_id"] != stream
                    ):
                        raise RuntimeError(
                            "DDR frames are not consecutive in the same hardware stream"
                        )
                    iq = bytes(buffer.read())
                    if len(iq) != config["samples_per_frame"] * 4:
                        raise RuntimeError(
                            "DDR IQ frame is partial or silently rounded"
                        )
                    (output / f"frame-{index:04d}.metadata.bin").write_bytes(metadata)
                    (output / f"frame-{index:04d}.ci16").write_bytes(iq)
                    report["frames"].append(
                        {
                            "counter": counter,
                            "metadata_sha256": hashlib.sha256(metadata).hexdigest(),
                            "iq_sha256": hashlib.sha256(iq).hexdigest(),
                        }
                    )
                    previous_end, stream = (
                        counter["end_sample_sequence"],
                        counter["stream_id"],
                    )
                report["post_capture_attestation"] = attest(
                    config, phy, adc, rx, lo, scan
                )
            except BaseException as error:
                primary = error
                raise
            finally:
                cleanup_errors = []
                try:
                    if buffer is not None:
                        buffer.close()
                except BaseException as error:  # noqa: BLE001 - continue RX cleanup after interruption
                    cleanup_errors.append(f"buffer close: {error!r}")
                finally:
                    buffer = None
                if before_restore_hook is not None:
                    try:
                        before_restore_hook(ctx)
                    except BaseException as error:  # noqa: BLE001 - still restore RX and report failure
                        cleanup_errors.append(f"fixture mute: {error!r}")
                try:
                    report["restoration"] = restore(saved, phy, adc, rx, lo, scan)
                except BaseException as error:  # noqa: BLE001 - preserve both cleanup failures
                    cleanup_errors.append(f"RX restore: {error!r}")
                if after_close_hook is not None:
                    try:
                        cleanup_error = primary or (
                            RuntimeError("; ".join(cleanup_errors))
                            if cleanup_errors
                            else None
                        )
                        report["fixture_cleanup"] = after_close_hook(
                            ctx, error=cleanup_error
                        )
                    except BaseException as error:  # noqa: BLE001 - fail while preserving RX evidence
                        cleanup_errors.append(f"fixture cleanup: {error!r}")
                if cleanup_errors:
                    report["cleanup_errors"] = cleanup_errors
                    if primary is not None:
                        for message in cleanup_errors:
                            primary.add_note(message)
                    else:
                        raise RuntimeError("; ".join(cleanup_errors))
    except BaseException as error:
        report["error"] = repr(error)
        raise
    finally:
        if buffer is not None:
            buffer.close()
        report["wall_seconds"] = time.monotonic() - started
        (output / "capture.json").write_text(json.dumps(report, indent=2) + "\n")
        close = getattr(ctx, "close", None)
        if callable(close):
            close()
    return (
        _verify_reference_capture(output, _reference_if_hz)
        if _reference_if_hz is not None
        else verify_capture(output)
    )


def capture_fixed(output: Path, *, budget_ledger: Path, guard_factory=None, **kwargs):
    if "_reference_if_hz" in kwargs:
        raise ValueError("fixed-IF capture cannot change the qualification center")
    return _guarded_capture(
        output, budget_ledger=budget_ledger, guard_factory=guard_factory, **kwargs
    )


def _capture_reference(
    output: Path,
    *,
    reference_lo_hz: int,
    budget_ledger: Path,
    guard_factory=None,
    **kwargs,
):
    if type(reference_lo_hz) is not int or abs(reference_lo_hz - IF_HZ) > 30_000_000:
        raise ValueError("reference LO must be within 30 MHz of the fixed IF")
    return _guarded_capture(
        output,
        budget_ledger=budget_ledger,
        guard_factory=guard_factory,
        _reference_if_hz=reference_lo_hz,
        **kwargs,
    )


def _guarded_capture(
    output: Path,
    *,
    budget_ledger: Path,
    guard_factory=None,
    lock_factory=None,
    **kwargs,
):
    """Obtain the bench guard before even opening the radio context."""
    config = configuration(
        kwargs.get("rate", 50_000_000),
        kwargs.get("bandwidth"),
        kwargs.get("gain_mode", "manual"),
        kwargs.get("gain_db", 40.0),
    )
    require_prior_50(config, kwargs.get("prior_50_pass"))
    if guard_factory is None:
        from bench import capture_guard

        guard_factory = capture_guard
    seconds = config["frames"] * config["samples_per_frame"] / config["sample_rate_hz"]
    with guard_factory(Path(budget_ledger), seconds=seconds):
        if lock_factory is None:
            from pluto_plus.radio_lock import acquire_radio_lock

            lock_factory = acquire_radio_lock
        with lock_factory(SERIAL):
            return _capture_fixed(
                output,
                budget_ledger=budget_ledger,
                guard_factory=lambda *args, **kw: nullcontext(),
                **kwargs,
            )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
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
    parser.add_argument("--budget-ledger", type=Path, required=True)
    parser.add_argument("--prior-50-pass", type=Path)
    args = parser.parse_args()
    report = capture_fixed(
        args.output,
        rate=args.rate,
        bandwidth=args.bandwidth,
        gain_mode=args.gain_mode,
        gain_db=args.gain_db,
        budget_ledger=args.budget_ledger,
        prior_50_pass=args.prior_50_pass,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
