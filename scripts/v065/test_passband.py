"""Meaningful offline qualification checks for the passband analyzer."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    "v065_passband", Path(__file__).with_name("passband.py")
)
passband = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(passband)


def measurements(offsets, responses, source_powers=None, **updates):
    source_powers = source_powers or [0] * len(offsets)
    document = {
        "rx_lo_hz": 1_342_343_750,
        "sample_rate_hz": 50_000_000,
        "gain_mode": "manual",
        "manual_gain_db": 40,
        "noise_bandwidth_hz": 100_000,
        "points": [
            {
                "frequency_hz": 1_342_343_750 + offset,
                "rx_power_dbfs": response + source,
                "snr_db": 35,
                "clipped_samples": 0,
            }
            for offset, response, source in zip(offsets, responses, source_powers)
        ],
    }
    document.update(updates)
    return document


def calibration(document, powers=None):
    powers = powers or [0] * len(document["points"])
    return {
        "characterized": True,
        "reference_plane": "rx_connector",
        "points": [
            {
                "frequency_hz": row["frequency_hz"],
                "input_power_dbm": power,
                "uncertainty_db": 0,
            }
            for row, power in zip(document["points"], powers)
        ],
    }


class PassbandTests(unittest.TestCase):
    def relative_document(self):
        powers = [-76, -72, -70, -71, -75]
        document = measurements(
            [-24e6, -12e6, 0, 12e6, 24e6],
            [-1, -0.2, 0, -0.2, -1],
            powers,
            calibration_mode="centered-reference",
            centered_reference_assumption=True,
            reference_offset_hz=1_000_000,
        )
        for row, power in zip(document["points"], powers):
            row.update(
                reference_tone_power_dbfs=power,
                reference_frequency_hz=row["frequency_hz"],
                reference_rx_lo_hz=row["frequency_hz"] - 1_000_000,
                reference_sample_rate_hz=50_000_000,
                reference_gain_mode="manual",
                reference_manual_gain_db=40,
                reference_snr_db=35,
                reference_clipped_samples=0,
                iq_sha256="a" * 64,
                reference_iq_sha256="b" * 64,
                tx_settings_sha256="c" * 64,
                reference_tx_settings_sha256="c" * 64,
            )
        return document

    def test_centered_reference_is_explicitly_conditional(self):
        result = passband.analyze(
            self.relative_document(), reference_offset_hz=0, max_gap_hz=12e6
        )
        self.assertAlmostEqual(result["points"][0]["response_db"], -1)
        self.assertFalse(result["calibrated_rx_response"])
        self.assertFalse(result["source_characterized"])
        self.assertTrue(result["matched_tone_relative_rx_response"])
        self.assertEqual(result["goal"]["status"], "conditional_pass")
        self.assertTrue(result["assumptions"])
        self.assertEqual(len(result["points"][0]["paired_reference_provenance"]), 1)

    def test_centered_reference_rejects_mismatched_source_and_rf(self):
        document = self.relative_document()
        document["points"][0]["reference_tx_settings_sha256"] = "d" * 64
        with self.assertRaisesRegex(ValueError, "TX settings differ"):
            passband.analyze(document, reference_offset_hz=0, max_gap_hz=12e6)
        document = self.relative_document()
        document["points"][0]["reference_frequency_hz"] += 10
        with self.assertRaisesRegex(ValueError, "match RF frequency"):
            passband.analyze(document, reference_offset_hz=0, max_gap_hz=12e6)

    def test_centered_reference_requires_hashes_and_manual_gain(self):
        document = self.relative_document()
        del document["points"][0]["reference_iq_sha256"]
        with self.assertRaisesRegex(ValueError, "reference_iq_sha256"):
            passband.analyze(document, reference_offset_hz=0, max_gap_hz=12e6)
        document = self.relative_document()
        document["points"][0]["reference_manual_gain_db"] = 41
        with self.assertRaisesRegex(ValueError, "fixed manual gain"):
            passband.analyze(document, reference_offset_hz=0, max_gap_hz=12e6)

    def test_crossings_are_interpolated_and_bounded(self):
        document = measurements([-24e6, -20e6, 0, 20e6, 24e6], [-4, -2, 0, -2, -4])
        result = passband.analyze(
            document, calibration(document), reference_offset_hz=0, max_gap_hz=20e6
        )
        self.assertEqual(result["minus_3db_width_hz"], 44e6)
        self.assertEqual(result["width_sampling_bracket_hz"], [40e6, 48e6])
        self.assertEqual(result["minus_3db_edges"]["left"]["bracket_width_hz"], 4e6)
        self.assertEqual(
            result["minus_3db_edges"]["left"]["interpolation_uncertainty_hz"], 2e6
        )
        self.assertEqual(result["goal"]["status"], "fail")

    def test_frequency_dependent_source_correction(self):
        offsets = [-24e6, -12e6, 0, 12e6, 24e6]
        powers = [-76, -72, -70, -71, -75]
        document = measurements(offsets, [-1, -0.2, 0, -0.2, -1], powers)
        raw = passband.analyze(document, reference_offset_hz=0, max_gap_hz=12e6)
        corrected = passband.analyze(
            document,
            calibration(document, powers),
            reference_offset_hz=0,
            max_gap_hz=12e6,
        )
        self.assertFalse(raw["calibrated_rx_response"])
        self.assertEqual(raw["response_kind"], "loopback")
        self.assertEqual(raw["goal"]["status"], "unqualified")
        self.assertTrue(corrected["calibrated_rx_response"])
        self.assertAlmostEqual(corrected["points"][0]["response_db"], -1)
        self.assertEqual(corrected["goal"]["status"], "pass")
        self.assertIsNone(corrected["minus_3db_width_hz"])

    def test_sparse_measurements_cannot_qualify_coverage(self):
        document = measurements([-24e6, 0, 24e6], [-1, 0, -1])
        result = passband.analyze(document, reference_offset_hz=0)
        self.assertEqual(result["goal"]["status"], "unqualified")
        self.assertIn("insufficient_measured_band_coverage", result["goal"]["reasons"])
        self.assertEqual(result["minus_3db_edges"]["left"]["status"], "coverage_gap")

    def test_source_interpolation_never_extrapolates(self):
        document = measurements([-24e6, 0, 24e6], [-1, 0, -1])
        source = calibration(document)
        source["points"] = source["points"][1:]
        with self.assertRaisesRegex(ValueError, "extrapolation forbidden"):
            passband.analyze(document, source, reference_offset_hz=0, max_gap_hz=24e6)

    def test_calibration_requires_actual_rx_reference_plane(self):
        document = measurements([-24e6, 0, 24e6], [-1, 0, -1])
        source = calibration(document)
        source["reference_plane"] = "tx_connector"
        with self.assertRaisesRegex(ValueError, "RX connector"):
            passband.analyze(document, source)
        source["reference_plane"] = "rx_connector"
        source["characterized"] = False
        with self.assertRaisesRegex(ValueError, "RX connector"):
            passband.analyze(document, source)

    def test_agc_is_not_a_receiver_width_measurement(self):
        document = measurements([-24e6, 0, 24e6], [0, 0, 0], gain_mode="slow_attack")
        result = passband.analyze(
            document, calibration(document), reference_offset_hz=0, max_gap_hz=24e6
        )
        self.assertFalse(result["calibrated_rx_response"])
        self.assertEqual(result["response_kind"], "agc_output")
        self.assertEqual(result["goal"]["status"], "unqualified")

    def test_source_uncertainty_prevents_marginal_pass(self):
        document = measurements([-24e6, 0, 24e6], [-2.8, 0, -2.8])
        source = calibration(document)
        for row in source["points"]:
            row["uncertainty_db"] = 0.2
        result = passband.analyze(
            document, source, reference_offset_hz=0, max_gap_hz=24e6
        )
        self.assertEqual(result["goal"]["status"], "unqualified")
        self.assertIn(
            "response_uncertainty_crosses_threshold", result["goal"]["reasons"]
        )
        self.assertAlmostEqual(
            result["goal"]["edge_attenuation"]["left"]["uncertainty_db"], 0.4
        )

    def test_csv_source_characterization(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "source.csv"
            path.write_text(
                "frequency_hz,input_power_dbm,uncertainty_db,characterized,reference_plane\n"
                "1300000000,-70,0.2,true,rx_connector\n"
                "1400000000,-72,0.2,true,rx_connector\n"
            )
            self.assertEqual(len(passband.source_points(passband.load_source(path))), 2)


if __name__ == "__main__":
    unittest.main()
