"""Offline source cleanup, centered-reference identity and spectral tests."""

import json
import math
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path
from unittest.mock import patch

import capture
import numpy as np
import tone_sweep as sweep
import verify
from test_capture import Channel, Device, IioFixture


class DdsDevice(Device):
    def find_channel(self, identifier, output):
        return next(
            ch
            for ch in self.channels
            if (ch.id == identifier or ch.name == identifier) and ch.output == output
        )


class ToneFixture(IioFixture):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.tx = Channel(
            "voltage0", output=True, hardwaregain=-55, rf_bandwidth=18_000_000
        )
        self.txlo = Channel(
            "altvoltage1", output=True, frequency=2_400_000_000, powerdown=1
        )
        self.phy.channels.extend((self.tx, self.txlo))
        dds = []
        for index, name in enumerate(("TX1_I_F1", "TX1_I_F2", "TX1_Q_F1", "TX1_Q_F2")):
            channel = Channel(
                f"altvoltage{index}",
                output=True,
                frequency=1_000_000,
                phase=0,
                scale=0,
                raw=0,
            )
            channel.name = name
            dds.append(channel)
        self.dds = dds
        self.dac = DdsDevice(
            dds
            + [
                Channel("voltage0", output=True, scan=True),
                Channel("voltage1", output=True, scan=True),
            ]
        )

    def find_device(self, name):
        return {
            "ad9361-phy": self.phy,
            "cf-ad9361-lpc": self.adc,
            "cf-ad9361-dds-core-lpc": self.dac,
        }[name]


class ToneTests(unittest.TestCase):
    def test_dds_frequency_preserves_the_drivers_required_odd_word(self):
        for rate, expected in ((50_000_000, 782025), (60_000_000, 938430)):
            requested = sweep.dds_frequency(rate)
            self.assertEqual(requested, expected)
            word = (requested * 65535 // rate) | 1
            self.assertEqual(word, 1025)
            self.assertLessEqual(abs(word * rate // 65535 - requested), 1)

    def test_bounded_grids_cover_required_coordinates_without_dc(self):
        for rate, edge in ((50_000_000, 24_750_000), (60_000_000, 28_000_000)):
            grid = sweep.offsets(rate)
            self.assertEqual((grid[0], grid[-1]), (-edge, edge))
            self.assertNotIn(0, grid)
            self.assertTrue(all(b - a <= 1_000_000 for a, b in pairwise(grid)))
            self.assertTrue(
                {-24_000_000, 24_000_000, -22_968_750, 22_968_750} <= set(grid)
            )

    def test_fft_power_and_fixed_10khz_noise_bandwidth(self):
        rng = np.random.default_rng(41)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            rate = 50_000_000
            n = 125_000
            t = np.arange(n) / rate
            signal = (
                512 * np.exp(2j * np.pi * 1_000_000 * t)
                + rng.normal(0, 2, n)
                + 1j * rng.normal(0, 2, n)
            )
            words = np.column_stack((signal.real, signal.imag)).round().astype("<i2")
            (path / "frame-0000.ci16").write_bytes(words.tobytes())
            metric = sweep.tone_metrics(path, rate, 1_000_000)
            self.assertAlmostEqual(
                metric["rx_power_dbfs"], 20 * math.log10(512 / 2048), delta=0.02
            )
            self.assertGreater(metric["snr_db"], 40)
            self.assertEqual(metric["noise_bandwidth_hz"], 10_000)
            self.assertEqual(metric["clipped_samples"], 0)

    def test_reference_is_explicitly_not_fixed_if_qualification(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "reference"
            fixture = IioFixture()
            result = capture._capture_reference(
                path,
                reference_lo_hz=verify.IF_HZ - 5_000_000,
                budget_ledger=Path(temp) / "ledger.json",
                iio_module=fixture,
                guard_factory=fixture.guard,
                lock_factory=fixture.lock,
            )
            self.assertFalse(result["fixed_if_qualification"])
            with self.assertRaisesRegex(ValueError, "schema"):
                verify.verify_capture(path)
            with self.assertRaisesRegex(ValueError, "within 30"):
                capture._capture_reference(
                    Path(temp) / "bad",
                    reference_lo_hz=verify.IF_HZ - 31_000_000,
                    budget_ledger=Path(temp) / "ledger.json",
                    iio_module=fixture,
                    guard_factory=fixture.guard,
                    lock_factory=fixture.lock,
                )

    def test_fixture_restores_normal_but_error_keeps_gain_minus80_and_dds_muted(self):
        for failed in (False, True):
            with self.subTest(failed=failed):
                ctx = ToneFixture()
                source = sweep.TxFixture(
                    ctx, verify.IF_HZ + 500_000, -60, sweep.dds_frequency(50_000_000)
                )
                proof = source.configure()
                self.assertEqual(proof["logical_dds_channel"], 0)
                self.assertEqual(proof["actual_rf_hz"], verify.IF_HZ + 500_000)
                result = source.close(error=RuntimeError("fault") if failed else None)
                self.assertTrue(result["verified"])
                self.assertEqual(
                    float(ctx.tx.attrs["hardwaregain"].value), -80 if failed else -55
                )
                self.assertTrue(
                    all(
                        float(ch.attrs["scale"].value) == 0
                        and ch.attrs["raw"].value == "0"
                        for ch in ctx.dds
                    )
                )
                self.assertEqual(ctx.txlo.attrs["frequency"].value, "2400000000")

    def test_unused_dds_oscillators_have_shared_enable_but_zero_amplitude(self):
        ctx = ToneFixture()
        source = sweep.TxFixture(
            ctx, verify.IF_HZ + 500_000, -60, sweep.dds_frequency(60_000_000)
        )
        source.configure()
        unused = [ch for ch in ctx.dds if ch.name.endswith("F2")]
        for channel in unused:
            channel.attrs["raw"].value = "1"
        source.attest()
        unused[0].attrs["scale"].value = "0.25"
        with self.assertRaisesRegex(RuntimeError, "TX fixture settings changed"):
            source.attest()
        source.close()

    def test_dds_readback_quantization_is_bounded_and_diagnostics_include_row(self):
        ctx = ToneFixture()
        requested = sweep.dds_frequency(60_000_000)
        source = sweep.TxFixture(ctx, verify.IF_HZ + 500_000, -60, requested)
        source.configure()
        for name in ("TX1_I_F1", "TX1_Q_F1"):
            ctx.dac.find_channel(name, True).attrs["frequency"].value = str(
                requested - 1
            )
        self.assertEqual(source.attest()["actual_rf_hz"], verify.IF_HZ + 499_999)
        ctx.dac.find_channel("TX1_I_F1", True).attrs["frequency"].value = str(
            requested + 915
        )
        with self.assertRaisesRegex(
            RuntimeError, "TX1_I_F1.*938430.*observed=.*939345"
        ):
            source.attest()
        source.close(error=RuntimeError("frequency mismatch"))

    def test_initial_mute_failure_still_restores_lo_bandwidth_and_powers_down(self):
        ctx = ToneFixture()
        source = sweep.TxFixture(
            ctx, verify.IF_HZ, -60, sweep.dds_frequency(50_000_000)
        )
        source.configure()
        actual_mute = source.mute
        calls = 0

        def fail_once():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise OSError("injected first mute failure")
            actual_mute()

        with (
            patch.object(source, "mute", side_effect=fail_once),
            self.assertRaisesRegex(RuntimeError, "injected first mute failure"),
        ):
            source.close()
        self.assertEqual(ctx.txlo.attrs["frequency"].value, "2400000000")
        self.assertEqual(ctx.tx.attrs["rf_bandwidth"].value, "18000000")
        self.assertEqual(ctx.txlo.attrs["powerdown"].value, "1")
        self.assertEqual(float(ctx.tx.attrs["hardwaregain"].value), -80)
        self.assertTrue(all(ch.attrs["raw"].value == "0" for ch in ctx.dds))

    def test_real_capture_composition_pairs_same_tx_and_preserves_cleanup_on_refill_error(
        self,
    ):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            fixture = ToneFixture()

            def metric(path, rate, expected):
                return {
                    "rx_power_dbfs": -30,
                    "snr_db": 45,
                    "noise_bandwidth_hz": 10000,
                    "clipped_samples": 0,
                    "iq_sha256": "a" * 64,
                }

            result = sweep.run_sweep(
                root / "sweep",
                budget_ledger=root / "ledger.json",
                offset_values=[500_000],
                iio_module=fixture,
                guard_factory=fixture.guard,
                lock_factory=fixture.lock,
                metrics_function=metric,
            )
            row = result["points"][0]
            self.assertEqual(
                row["tx_settings_sha256"], row["reference_tx_settings_sha256"]
            )
            self.assertEqual(
                row["reference_rx_lo_hz"],
                verify.IF_HZ + 500_000 - sweep.dds_frequency(50_000_000),
            )
            self.assertEqual(
                result["reference_offset_hz"], sweep.dds_frequency(50_000_000)
            )
            self.assertTrue(
                (root / "sweep/point-0000/reference/frame-0000.ci16").exists()
            )
            self.assertTrue((root / "sweep/point-0000/fixed/frame-0001.ci16").exists())
            failed = ToneFixture(fail_read=True)
            with self.assertRaises(OSError):
                sweep.run_sweep(
                    root / "failed",
                    budget_ledger=root / "ledger.json",
                    offset_values=[500_000],
                    iio_module=failed,
                    guard_factory=failed.guard,
                    lock_factory=failed.lock,
                    metrics_function=metric,
                )
            self.assertEqual(float(failed.tx.attrs["hardwaregain"].value), -80)
            self.assertTrue(all(ch.attrs["raw"].value == "0" for ch in failed.dds))
            self.assertTrue(
                json.loads((root / "failed/measurements.json").read_text())["error"]
            )


if __name__ == "__main__":
    unittest.main()
