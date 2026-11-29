"""Paired same-RF centered references for a conditional fixed-LO RX response."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import time
from itertools import pairwise
from pathlib import Path

import capture
import numpy as np
from verify import IF_HZ, SERIAL

NOISE_BW_HZ = 10_000
DDS_WORD = 1025
DDS_DRIVER_DIVISOR = 65535


def dds_frequency(rate):
    """Select an odd tuning word accepted unchanged by cf_axi_dds's driver."""
    if rate not in (50_000_000, 60_000_000):
        raise ValueError("DDS source requires 50 or 60 MS/s")
    return (rate * DDS_WORD + DDS_DRIVER_DIVISOR - 1) // DDS_DRIVER_DIVISOR


def digest(value):
    return hashlib.sha256(
        json.dumps(
            value, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode()
    ).hexdigest()


def offsets(rate):
    if rate == 50_000_000:
        values = set(range(-24_750_000, 24_750_001, 1_000_000)) | {24_750_000}
    elif rate == 60_000_000:
        values = set(range(-28_000_000, 28_000_001, 1_000_000)) - {0}
        values.update((-500_000, 500_000))
    else:
        raise ValueError("tone grid requires 50 or 60 MS/s")
    values.update((-24_000_000, 24_000_000, -22_968_750, 22_968_750))
    result = sorted(values)
    if any(b - a > 1_000_000 for a, b in pairwise(result)):
        raise ValueError("tone grid has an unmeasured gap larger than 1 MHz")
    return result


class TxFixture:
    """One DDS complex channel, mapped by the reviewed 1R1T DTB to TX2."""

    def __init__(self, ctx, rf_hz, gain_db, dds_hz):
        if (
            ctx.attrs.get("hw_serial") != SERIAL
            or not math.isfinite(gain_db)
            or not -80 <= gain_db <= -30
        ):
            raise ValueError(
                "TX fixture identity/gain is outside the authorized attenuated setup"
            )
        self.rf_hz = rf_hz
        self.gain_db = gain_db
        self.dds_hz = dds_hz
        self.phy = ctx.find_device("ad9361-phy")
        self.dac = ctx.find_device("cf-ad9361-dds-core-lpc")
        if self.phy is None or self.dac is None:
            raise ValueError("physical TX2 fixture DAC is unavailable")
        scans = sorted(
            ch.id for ch in self.dac.channels if ch.scan_element and ch.output
        )
        self.dds = [ch for ch in self.dac.channels if ch.output and not ch.scan_element]
        if scans != ["voltage0", "voltage1"] or {ch.name for ch in self.dds} != {
            "TX1_I_F1",
            "TX1_I_F2",
            "TX1_Q_F1",
            "TX1_Q_F2",
        }:
            raise ValueError(
                "fixture requires the single logical DDS0 mapped to physical TX2"
            )
        self.tx = self.phy.find_channel("voltage0", True)
        self.lo = self.phy.find_channel("altvoltage1", True)
        self.original = {
            "frequency": capture.attr(self.lo, "frequency"),
            "bandwidth": capture.attr(self.tx, "rf_bandwidth"),
            "powerdown": capture.attr(self.lo, "powerdown"),
            "gain_db": capture.number(capture.attr(self.tx, "hardwaregain")),
        }

    def mute(self):
        errors = []
        try:
            self.tx.attrs["hardwaregain"].value = "-80"
        except Exception as error:  # noqa: BLE001 - mute remaining DDS controls on partial failure
            errors.append(repr(error))
        for channel in self.dds:
            for name in ("scale", "raw"):
                try:
                    channel.attrs[name].value = "0"
                except Exception as error:  # noqa: BLE001 - attempt every independent mute control
                    errors.append(repr(error))
        if errors:
            raise RuntimeError("TX mute failed: " + "; ".join(errors))

    def configure(self):
        self.mute()
        self.lo.attrs["frequency"].value = str(self.rf_hz - self.dds_hz)
        self.tx.attrs["rf_bandwidth"].value = "50000000"
        self.lo.attrs["powerdown"].value = "0"
        for name, phase in (("TX1_I_F1", 90000), ("TX1_Q_F1", 0)):
            ch = self.dac.find_channel(name, True)
            ch.attrs["frequency"].value = str(self.dds_hz)
            ch.attrs["phase"].value = str(phase)
            ch.attrs["scale"].value = "0.25"
            ch.attrs["raw"].value = "1"
        self.tx.attrs["hardwaregain"].value = str(self.gain_db)
        time.sleep(0.05)
        return self.attest()

    def attest(self):
        lo = int(capture.attr(self.lo, "frequency"))
        bw = int(capture.attr(self.tx, "rf_bandwidth"))
        gain = capture.number(capture.attr(self.tx, "hardwaregain"))
        dds = {
            ch.name: {
                key: capture.number(capture.attr(ch, key))
                for key in ("frequency", "phase", "scale", "raw")
            }
            for ch in self.dds
        }
        for name, phase in (("TX1_I_F1", 90000), ("TX1_Q_F1", 0)):
            row = dds[name]
            if (
                abs(row["frequency"] - self.dds_hz) > 1
                or row["phase"] != phase
                or row["scale"] != 0.25
                or row["raw"] != 1
            ):
                raise RuntimeError(
                    f"DDS {name} readback mismatch: requested frequency={self.dds_hz} "
                    f"(tolerance 1 Hz), phase={phase}, scale=0.25, raw=1; observed={row}"
                )
        actual_rf = lo + dds["TX1_I_F1"]["frequency"]
        if (
            abs(lo - (self.rf_hz - self.dds_hz)) > 4
            or abs(actual_rf - self.rf_hz) > 4
            or dds["TX1_I_F1"]["frequency"] != dds["TX1_Q_F1"]["frequency"]
            or bw != 50_000_000
            or gain != self.gain_db
            or capture.attr(self.lo, "powerdown") != "0"
            or any(
                # raw is the shared DDS enable; an unused oscillator is
                # muted by its zero scale even while the common engine runs.
                dds[name]["scale"]
                for name in ("TX1_I_F2", "TX1_Q_F2")
            )
        ):
            raise RuntimeError(
                f"TX fixture settings changed: requested RF={self.rf_hz}, "
                f"TX LO={self.rf_hz - self.dds_hz}, bandwidth=50000000, "
                f"gain={self.gain_db}; observed LO={lo}, RF={actual_rf}, "
                f"bandwidth={bw}, gain={gain}, "
                f"powerdown={capture.attr(self.lo, 'powerdown')}, DDS={dds}"
            )
        return {
            "serial": SERIAL,
            "logical_dds_channel": 0,
            "physical_port": "TX2",
            "physical_mapping": "v065-1r1t-rx0-tx2-dtb",
            "requested_rf_hz": self.rf_hz,
            "requested_tx_lo_hz": self.rf_hz - self.dds_hz,
            "requested_dds_hz": self.dds_hz,
            "dds_driver_divisor": DDS_DRIVER_DIVISOR,
            "dds_driver_tuning_word": DDS_WORD,
            "actual_tx_lo_hz": lo,
            "actual_rf_hz": actual_rf,
            "rf_bandwidth_hz": bw,
            "gain_db": gain,
            "external_attenuation_db": 30,
            "dds": dds,
        }

    def close(self, *, error=None):
        cleanup = []
        try:
            self.mute()
        except Exception as failure:  # noqa: BLE001 - restore LO and powerdown even if mute fails
            cleanup.append(repr(failure))
        for obj, name, value in (
            (self.lo, "frequency", self.original["frequency"]),
            (self.tx, "rf_bandwidth", self.original["bandwidth"]),
            (self.lo, "powerdown", self.original["powerdown"]),
            (
                self.tx,
                "hardwaregain",
                -80 if error is not None or cleanup else self.original["gain_db"],
            ),
        ):
            try:
                obj.attrs[name].value = str(value)
            except Exception as failure:  # noqa: BLE001 - preserve all TX restoration failures
                cleanup.append(repr(failure))
        expected = self.original | {
            "gain_db": -80 if error is not None else self.original["gain_db"]
        }
        observed = None
        if not cleanup:
            try:
                observed = {
                    "frequency": capture.attr(self.lo, "frequency"),
                    "bandwidth": capture.attr(self.tx, "rf_bandwidth"),
                    "powerdown": capture.attr(self.lo, "powerdown"),
                    "gain_db": capture.number(capture.attr(self.tx, "hardwaregain")),
                }
                if observed != expected:
                    cleanup.append(f"TX restoration readback mismatch: {observed}")
            except Exception as failure:  # noqa: BLE001 - apply fail-safe controls after readback failure
                cleanup.append(repr(failure))
        if cleanup:
            try:
                self.mute()
            except Exception as failure:  # noqa: BLE001 - powerdown is independent of DDS mute
                cleanup.append(repr(failure))
            try:
                self.lo.attrs["powerdown"].value = "1"
            except Exception as failure:  # noqa: BLE001 - retain every failed safety action
                cleanup.append(repr(failure))
            raise RuntimeError("TX restoration failed: " + "; ".join(cleanup))
        return {
            "verified": True,
            "dds_muted": True,
            "error_safe_gain": error is not None,
            "expected": expected,
            "observed": observed,
        }


def tone_metrics(directory, rate, expected_hz):
    """Tone power from Hann PSD; SNR noise is integrated over exactly 10 kHz."""
    powers = []
    noises = []
    frequencies = []
    clipped = 0
    combined = hashlib.sha256()
    for path in sorted(Path(directory).glob("frame-*.ci16")):
        raw = path.read_bytes()
        combined.update(raw)
        words = np.frombuffer(raw, dtype="<i2").reshape(-1, 2)
        clipped += int(
            np.count_nonzero(np.any((words <= -2048) | (words >= 2047), axis=1))
        )
        signal = words[:, 0].astype(np.float64) + 1j * words[:, 1].astype(np.float64)
        n = len(signal)
        window = np.hanning(n)
        bin_hz = rate / n
        spectrum = np.fft.fft(signal * window)
        freq = np.fft.fftfreq(n, 1 / rate)
        psd = np.abs(spectrum) ** 2 / (rate * np.sum(window**2))
        search = np.flatnonzero(np.abs(freq - expected_hz) <= 5_000)
        if not len(search):
            raise ValueError("no FFT support near expected tone")
        peak = int(search[np.argmax(psd[search])])
        measured = float(freq[peak])
        tone = np.abs(freq - measured) <= max(200, 4 * bin_hz)
        noise = (freq >= measured + 20_000) & (freq < measured + 30_000)
        if not np.any(noise):
            raise ValueError("noise reference lies outside sampled spectrum")
        density = float(np.median(psd[noise]) / math.log(2))
        power = max(
            float(np.sum(psd[tone]) * bin_hz)
            - density * np.count_nonzero(tone) * bin_hz,
            1e-300,
        )
        powers.append(power)
        noises.append(max(density * NOISE_BW_HZ, 1e-300))
        frequencies.append(measured)
    if not powers:
        raise ValueError("no saved IQ frames to analyze")
    power = float(np.mean(powers))
    noise = float(np.mean(noises))
    return {
        "rx_power_dbfs": 10 * math.log10(power / (2048**2)),
        "snr_db": 10 * math.log10(power / noise),
        "noise_bandwidth_hz": NOISE_BW_HZ,
        "measured_tone_hz": float(np.mean(frequencies)),
        "expected_tone_hz": expected_hz,
        "clipped_samples": clipped,
        "iq_sha256": combined.hexdigest(),
        "normalization": "complex tone power / 2048^2; Hann PSD, noise median / ln(2)",
    }


def run_sweep(
    output,
    *,
    rate=50_000_000,
    bandwidth=None,
    budget_ledger,
    prior_50_pass=None,
    tx_gain_db=-60,
    offset_values=None,
    iio_module=None,
    guard_factory=None,
    lock_factory=None,
    capture_function=None,
    reference_function=None,
    metrics_function=tone_metrics,
):
    config = capture.configuration(rate, bandwidth, "manual", 40)
    dds_hz = dds_frequency(rate)
    capture.require_prior_50(config, prior_50_pass)
    grid = offsets(rate) if offset_values is None else list(offset_values)
    if not grid or any(abs(x) >= rate / 2 or abs(x) > 28_000_000 for x in grid):
        raise ValueError("tone grid exceeds bounded complex spectrum")
    output = Path(output)
    output.mkdir(parents=True, exist_ok=False)
    document = {
        "schema": "spf.passband-tone-metrics/v1",
        "rx_lo_hz": IF_HZ,
        "sample_rate_hz": rate,
        "rf_bandwidth_hz": config["rf_bandwidth_hz"],
        "gain_mode": "manual",
        "manual_gain_db": 40,
        "noise_bandwidth_hz": NOISE_BW_HZ,
        "calibration_mode": "centered-reference",
        "centered_reference_assumption": True,
        "reference_offset_hz": dds_hz,
        "requested_dds_hz": dds_hz,
        "dds_readback_tolerance_hz": 1,
        "absolute_input_power_characterized": False,
        "interpretation": "Conditional relative RX response; assumes stable central response across reference LOs",
        "points": [],
        "error": None,
    }
    capture_function = capture_function or capture.capture_fixed
    reference_function = reference_function or capture._capture_reference
    started = time.monotonic()
    try:
        for index, offset in enumerate(grid):
            if time.monotonic() - started + 60 >= 1800:
                raise RuntimeError("30-minute sweep campaign deadline is closed")
            rf = IF_HZ + int(offset)
            pair = {}
            for phase in ("reference", "fixed"):
                holder = {}

                def before(ctx, cfg, attested, _rf=rf, _holder=holder):
                    fixture = TxFixture(ctx, _rf, tx_gain_db, dds_hz)
                    _holder["fixture"] = fixture
                    return fixture.configure()

                def mute(ctx, _holder=holder):
                    if "fixture" in _holder:
                        _holder["fixture"].mute()

                def after(ctx, *, error=None, _holder=holder):
                    return (
                        _holder["fixture"].close(error=error)
                        if "fixture" in _holder
                        else {"verified": True, "tx_unchanged": True}
                    )

                folder = output / f"point-{index:04d}" / phase
                kwargs = {
                    "rate": rate,
                    "bandwidth": config["rf_bandwidth_hz"],
                    "gain_mode": "manual",
                    "gain_db": 40,
                    "budget_ledger": budget_ledger,
                    "prior_50_pass": prior_50_pass,
                    "iio_module": iio_module,
                    "guard_factory": guard_factory,
                    "lock_factory": lock_factory,
                    "before_capture": before,
                    "before_restore_hook": mute,
                    "after_close_hook": after,
                }
                runner = (
                    reference_function if phase == "reference" else capture_function
                )
                if phase == "reference":
                    kwargs["reference_lo_hz"] = rf - dds_hz
                result = runner(folder, **kwargs)
                manifest = json.loads((folder / "capture.json").read_text())
                source = manifest["fixture"]
                actual_rf = source["actual_rf_hz"]
                metric = metrics_function(
                    folder, rate, actual_rf - result["actual_if_hz"]
                )
                pair[phase] = {
                    "metric": metric,
                    "source": source,
                    "verification": result,
                    "settings_sha256": digest(source),
                    "capture_path": str(folder),
                }
            fixed, reference = pair["fixed"], pair["reference"]
            if fixed["settings_sha256"] != reference["settings_sha256"]:
                raise RuntimeError("paired reference/fixed TX source settings differ")
            document["reference_offset_hz"] = fixed["source"]["dds"]["TX1_I_F1"][
                "frequency"
            ]
            row = {
                "frequency_hz": rf,
                **fixed["metric"],
                "reference_frequency_hz": rf,
                "reference_rx_lo_hz": reference["verification"]["actual_if_hz"],
                "reference_sample_rate_hz": rate,
                "reference_gain_mode": "manual",
                "reference_manual_gain_db": 40,
                "reference_tone_power_dbfs": reference["metric"]["rx_power_dbfs"],
                "reference_snr_db": reference["metric"]["snr_db"],
                "reference_clipped_samples": reference["metric"]["clipped_samples"],
                "reference_iq_sha256": reference["metric"]["iq_sha256"],
                "tx_settings_sha256": fixed["settings_sha256"],
                "reference_tx_settings_sha256": reference["settings_sha256"],
                "source_settings": fixed["source"],
                "fixed_capture": fixed["capture_path"],
                "reference_capture": reference["capture_path"],
            }
            document["points"].append(row)
            (output / "measurements.json").write_text(
                json.dumps(document, indent=2) + "\n"
            )
    except BaseException as error:
        document["error"] = repr(error)
        raise
    finally:
        (output / "measurements.json").write_text(json.dumps(document, indent=2) + "\n")
    return document


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget-ledger", type=Path, required=True)
    parser.add_argument(
        "--rate", type=int, choices=(50_000_000, 60_000_000), default=50_000_000
    )
    parser.add_argument("--bandwidth", type=int, choices=(50_000_000, 56_000_000))
    parser.add_argument("--prior-50-pass", type=Path)
    parser.add_argument("--tx-gain-db", type=float, default=-60)
    parser.add_argument("--offsets", nargs="+", type=int)
    args = parser.parse_args()
    result = run_sweep(
        args.output,
        rate=args.rate,
        bandwidth=args.bandwidth,
        budget_ledger=args.budget_ledger,
        prior_50_pass=args.prior_50_pass,
        tx_gain_db=args.tx_gain_db,
        offset_values=args.offsets,
    )
    print(
        json.dumps(
            {
                "points": len(result["points"]),
                "measurements": str(args.output / "measurements.json"),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
