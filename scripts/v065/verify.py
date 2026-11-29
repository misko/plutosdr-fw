"""Independently verify fixed-rate physical RX0 sealed-DDR captures."""

from __future__ import annotations

import argparse
import array
import hashlib
import json
import math
import re
import struct
import sys
import zlib
from pathlib import Path

URI = "ip:192.168.1.15"
SERIAL = "104000b29905000e17000800065934759d"
IF_HZ = 1_342_343_750
SEALED_FLAG = 1 << 24
VALID_FLAGS = (1 << 4) | (1 << 21) | SEALED_FLAG
FRAME = struct.Struct("<IHHIIQQQQIIIIIIII")


def sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def parse_counter(payload: bytes) -> dict:
    if len(payload) != FRAME.size:
        raise ValueError("counter metadata must be exactly 80 bytes")
    (
        magic,
        version,
        size,
        features,
        flags,
        stream,
        sequence,
        first,
        missing,
        samples,
        iq_bytes,
        mask,
        rate,
        offset,
        r1,
        r2,
        crc,
    ) = FRAME.unpack(payload)
    if (magic, version, size, features) != (0x31435053, 1, 80, 7):
        raise ValueError("counter metadata identity changed")
    if crc != zlib.crc32(payload[:76]) or (offset, r1, r2) != (2, 0, 0):
        raise ValueError("counter metadata CRC or packing-counter offset changed")
    if flags != VALID_FLAGS or missing or not stream or mask != 3:
        raise ValueError(
            "capture is not sealed DDR with gap-free physical RX0 counters"
        )
    if (
        samples <= 0
        or samples & 1
        or iq_bytes != samples * 4
        or first + samples > 2**64 - 1
    ):
        raise ValueError("counter metadata IQ geometry changed")
    return {
        "stream_id": stream,
        "buffer_sequence": sequence,
        "first_sample_sequence": first,
        "end_sample_sequence": first + samples,
        "samples": samples,
        "iq_bytes": iq_bytes,
        "sample_rate_hz": rate,
        "flags": flags,
        "missing_samples_before": missing,
        "source_counter_offset_samples": offset,
    }


def adc_statistics(payload: bytes, bits: int) -> dict:
    if bits != 12 or not payload or len(payload) % 4:
        raise ValueError("expected AD9361 signed-12 ADC codes in LE interleaved CI16")
    values = array.array("h")
    values.frombytes(payload)
    if sys.byteorder != "little":
        values.byteswap()
    lo, hi = -(1 << (bits - 1)), (1 << (bits - 1)) - 1
    minimum, maximum = min(values), max(values)
    if minimum < lo or maximum > hi:
        raise ValueError("IQ contains codes outside the attested ADC bit width")
    clipped = sum(value == lo or value == hi for value in values)
    clipped_samples = sum(
        values[index] in (lo, hi) or values[index + 1] in (lo, hi)
        for index in range(0, len(values), 2)
    )
    energy = sum(value * value for value in values)
    mean = energy / len(values)
    peak = max(abs(minimum), abs(maximum))
    return {
        "adc_bits": bits,
        "adc_minimum": lo,
        "adc_maximum": hi,
        "complex_samples": len(values) // 2,
        "components": len(values),
        "minimum_component": minimum,
        "maximum_component": maximum,
        "peak_abs_component": peak,
        "peak_fraction_full_scale": peak / (1 << (bits - 1)),
        "clipped_components": clipped,
        "clipped_complex_samples": clipped_samples,
        "clipping_fraction": clipped / len(values),
        "energy_sum": energy,
        "mean_component_power": mean,
        "power_dbfs": 10 * math.log10(mean / (1 << (bits - 1)) ** 2) if mean else None,
    }


def _verify_capture(
    directory: Path, expected_if_hz: int, reference: bool = False
) -> dict:
    manifest_raw = (directory / "capture.json").read_bytes()
    manifest = json.loads(manifest_raw)
    schema = (
        "spf.centered-reference-capture/v1"
        if reference
        else "spf.fixed-highrate-capture/v1"
    )
    if manifest.get("schema") != schema or manifest.get("error"):
        raise ValueError("capture failed or manifest schema changed")
    config = manifest["configuration"]
    rate = config["sample_rate_hz"]
    if (config["uri"], config["serial"], config["requested_if_hz"]) != (
        URI,
        SERIAL,
        expected_if_hz,
    ):
        raise ValueError("capture radio or IF identity changed")
    if rate not in (50_000_000, 60_000_000) or config["rf_bandwidth_hz"] not in (
        48_000_000,
        50_000_000,
        56_000_000,
    ):
        raise ValueError("unqualified source rate or RF bandwidth")
    if config["rf_bandwidth_hz"] == 56_000_000 and rate != 60_000_000:
        raise ValueError("56 MHz RF characterization requires 60 MS/s")
    samples = rate // 40
    if (config["samples_per_frame"], config["frames"], config["bytes_per_complex"]) != (
        samples,
        2,
        4,
    ):
        raise ValueError("capture must retain exactly two 25 ms RX0 frames")
    if config["gain_mode"] not in ("manual", "slow_attack"):
        raise ValueError("unqualified RX gain mode")
    attested = manifest["attestation"]
    if (
        attested["rfic_rate_hz"],
        attested["fpga_rate_hz"],
        attested["fpga_decimation"],
        attested["rx_fir_enabled"],
    ) != (rate, rate, 1, False):
        raise ValueError("RFIC/FPGA rate, decimation or FIR bypass is not attested")
    if attested["adc_gp_control"] & 1 or attested["capture_rates_available_hz"] != [
        rate,
        rate // 8,
    ]:
        raise ValueError("FPGA GP_CONTROL decimation bypass is not attested")
    path_sample = re.search(r"(?:^|\s)RXSAMP:(\d+)(?:\s|$)", attested["rx_path_rates"])
    if not path_sample or int(path_sample.group(1)) != rate:
        raise ValueError("RFIC RX path rates do not attest the source sample rate")
    if (
        attested["physical_scan_channels"] != ["voltage0", "voltage1"]
        or attested["sample_size"] != 4
    ):
        raise ValueError("capture must use physical 1R1T I/Q rather than masked 2R2T")
    if (
        abs(attested["actual_if_hz"] - expected_if_hz) > 4
        or attested["rf_bandwidth_hz"] != config["rf_bandwidth_hz"]
        or attested["gain_mode"] != config["gain_mode"]
    ):
        raise ValueError("RFIC readback disagrees with capture configuration")
    formats = attested["formats"]
    if len(formats) != 2 or any(
        (f["length"], f["bits"], f["shift"], f["is_signed"], f["is_be"], f["repeat"])
        != (16, 12, 0, True, False, 1)
        for f in formats
    ):
        raise ValueError("ADC scan format is not signed-12 in LE CI16")
    admitted = manifest["ddr_admission"]
    if (
        admitted["requested_bytes"],
        admitted["admitted_bytes"],
        admitted["frames"],
    ) != (samples * 8, samples * 8, 2):
        raise ValueError("DDR request was rounded, truncated or not sealed")
    restoration = manifest.get("restoration", {})
    if (
        not restoration.get("verified")
        or restoration.get("expected") != restoration.get("observed")
        or not restoration.get("expected")
    ):
        raise ValueError("RX restoration not verified")
    post = manifest.get("post_capture_attestation", {})
    if any(
        post.get(key) != attested[key]
        for key in (
            "rfic_rate_hz",
            "fpga_rate_hz",
            "fpga_decimation",
            "rx_fir_enabled",
            "actual_if_hz",
            "rf_bandwidth_hz",
            "gain_mode",
            "physical_scan_channels",
            "sample_size",
            "formats",
            "rx_path_rates",
            "adc_gp_control",
            "capture_rates_available_hz",
        )
    ):
        raise ValueError("post-capture RFIC/FPGA attestation changed")
    rows = manifest["frames"]
    if len(rows) != 2:
        raise ValueError("capture is incomplete")
    previous_end = stream = None
    hashes = []
    stats = []
    counters = []
    for index, row in enumerate(rows):
        metadata = (directory / f"frame-{index:04d}.metadata.bin").read_bytes()
        iq = (directory / f"frame-{index:04d}.ci16").read_bytes()
        decoded = parse_counter(metadata)
        if (
            decoded["buffer_sequence"] != index
            or decoded["samples"] != samples
            or decoded["sample_rate_hz"] != rate
        ):
            raise ValueError("frame sequence/rate/sample count changed")
        if (
            len(iq) != samples * 4
            or sha(iq) != row["iq_sha256"]
            or sha(metadata) != row["metadata_sha256"]
        ):
            raise ValueError("saved IQ/metadata length or digest mismatch")
        if decoded != row["counter"]:
            raise ValueError("saved counter receipt disagrees with native metadata")
        if previous_end is not None and (
            decoded["first_sample_sequence"] != previous_end
            or decoded["stream_id"] != stream
        ):
            raise ValueError("hardware counters are not consecutive")
        previous_end = decoded["end_sample_sequence"]
        stream = decoded["stream_id"]
        counters.append(decoded)
        hashes.append(sha(iq))
        stats.append(adc_statistics(iq, formats[0]["bits"]))
    clipped = sum(s["clipped_components"] for s in stats)
    return {
        "schema": "spf.centered-reference-verification/v1"
        if reference
        else "spf.fixed-highrate-verification/v1",
        "verified": True,
        "uri": URI,
        "serial": SERIAL,
        "requested_if_hz": expected_if_hz,
        "fixed_if_qualification": not reference,
        "actual_if_hz": attested["actual_if_hz"],
        "sample_rate_hz": rate,
        "rf_bandwidth_hz": config["rf_bandwidth_hz"],
        "gain_mode": config["gain_mode"],
        "frames": 2,
        "samples_per_rx": samples * 2,
        "iq_bytes": samples * 8,
        "sealed_before_download": True,
        "consecutive_hardware_counters": True,
        "no_observed_overrun": True,
        "rx_restored": True,
        "source_capture_sha256": sha(manifest_raw),
        "iq_sha256": hashes,
        "first_sample_sequence": counters[0]["first_sample_sequence"],
        "end_sample_sequence": counters[-1]["end_sample_sequence"],
        "adc_bits": 12,
        "clipped_components": clipped,
        "clipped_samples": sum(s["clipped_complex_samples"] for s in stats),
        "unclipped": clipped == 0,
        "per_frame_statistics": stats,
    }


def verify_capture(directory: Path) -> dict:
    return _verify_capture(directory, IF_HZ)


def _verify_reference_capture(directory: Path, expected_reference_lo_hz: int) -> dict:
    if (
        type(expected_reference_lo_hz) is not int
        or abs(expected_reference_lo_hz - IF_HZ) > 30_000_000
    ):
        raise ValueError(
            "centered reference LO must be bound within 30 MHz of the fixed IF"
        )
    return _verify_capture(directory, expected_reference_lo_hz, reference=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = verify_capture(args.directory)
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text)
    print(text, end="")


if __name__ == "__main__":
    main()
