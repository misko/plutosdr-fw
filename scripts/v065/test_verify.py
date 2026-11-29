"""Independent rejection and actual ADC-code statistics regression tests."""

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import capture as cap
import verify
from test_capture import IioFixture, metadata


class VerificationTests(unittest.TestCase):
    def fixture(self, path):
        fixture = IioFixture()
        return cap.capture_fixed(
            path,
            budget_ledger=path.parent / "budget.json",
            iio_module=fixture,
            guard_factory=fixture.guard,
            lock_factory=fixture.lock,
        )

    def test_counter_requires_sealed_flag_exact_offset_and_crc(self):
        good = metadata(1_250_000, 50_000_000)
        self.assertEqual(verify.parse_counter(good)["source_counter_offset_samples"], 2)
        with self.assertRaisesRegex(ValueError, "sealed"):
            verify.parse_counter(metadata(1_250_000, 50_000_000, sealed=False))
        with self.assertRaisesRegex(ValueError, "gap-free"):
            verify.parse_counter(metadata(1_250_000, 50_000_000, missing=2))
        for offset, value in ((64, 0), (12, verify.VALID_FLAGS | (1 << 11))):
            broken = bytearray(good)
            struct.pack_into("<I", broken, offset, value)
            struct.pack_into("<I", broken, 76, zlib.crc32(broken[:76]))
            with self.assertRaises(ValueError):
                verify.parse_counter(bytes(broken))
        broken = bytearray(good)
        broken[42] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            verify.parse_counter(bytes(broken))

    def test_adc_statistics_use_twelve_bit_rails_and_power(self):
        stats = verify.adc_statistics(struct.pack("<hhhh", -2048, 2047, 0, 1024), 12)
        self.assertEqual(stats["clipped_components"], 2)
        self.assertEqual(stats["peak_abs_component"], 2048)
        self.assertEqual(stats["peak_fraction_full_scale"], 1)
        self.assertEqual(stats["clipping_fraction"], 0.5)
        self.assertAlmostEqual(
            verify.adc_statistics(struct.pack("<hh", 1024, 1024), 12)["power_dbfs"],
            -6.020599913279624,
        )
        with self.assertRaisesRegex(ValueError, "outside"):
            verify.adc_statistics(struct.pack("<hh", 2048, 0), 12)

    def test_hash_geometry_and_rehashed_counter_gap_cannot_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "capture"
            self.fixture(path)
            iq = path / "frame-0000.ci16"
            original = iq.read_bytes()
            iq.write_bytes(original[:-4])
            with self.assertRaisesRegex(ValueError, "length or digest"):
                verify.verify_capture(path)
            iq.write_bytes(original)
            report = json.loads((path / "capture.json").read_text())
            raw = bytearray((path / "frame-0001.metadata.bin").read_bytes())
            first = struct.unpack_from("<Q", raw, 32)[0]
            struct.pack_into("<Q", raw, 32, first + 2)
            struct.pack_into("<I", raw, 76, zlib.crc32(raw[:76]))
            (path / "frame-0001.metadata.bin").write_bytes(raw)
            report["frames"][1]["metadata_sha256"] = verify.sha(raw)
            report["frames"][1]["counter"] = verify.parse_counter(raw)
            (path / "capture.json").write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "not consecutive"):
                verify.verify_capture(path)

    def test_sixty_requires_prior_verified_fifty_and_preserves_exact_geometry(self):
        with tempfile.TemporaryDirectory() as temp:
            first = Path(temp) / "fifty"
            proof = self.fixture(first)
            marker = Path(temp) / "fifty-verified.json"
            marker.write_text(json.dumps(proof))
            fixture = IioFixture()
            fixture.phy.attrs["rx_path_rates"].value = "ADC:480000000 RXSAMP:60000000"
            result = cap.capture_fixed(
                Path(temp) / "sixty",
                rate=60_000_000,
                gain_mode="slow_attack",
                bandwidth=50_000_000,
                budget_ledger=Path(temp) / "budget.json",
                prior_50_pass=marker,
                iio_module=fixture,
                guard_factory=fixture.guard,
                lock_factory=fixture.lock,
            )
            self.assertEqual(result["samples_per_rx"], 3_000_000)
            self.assertEqual(result["iq_bytes"], 12_000_000)
            self.assertEqual(result["gain_mode"], "slow_attack")
            self.assertEqual(fixture.capture_seconds, 0.05)


if __name__ == "__main__":
    unittest.main()
