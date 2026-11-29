"""Offline native-artifact verification and guarded witness composition."""

import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

import witness as w
from test_capture import IioFixture, metadata


def binding():
    return {
        "serial": w.SERIAL,
        "uri": w.URI,
        "libiio_source": w.LATCH_SOURCE,
        "hardware_runtime_verified": True,
        "iiod_sha256": "a" * 64,
        "observed_iiod_sha256": "a" * 64,
    }


class WitnessFixture(IioFixture):
    def MetadataBuffer(
        self, device, samples, request, *, metadata_capacity, ddr_burst_bytes
    ):
        assert self.guard_active and ddr_burst_bytes == samples * 12
        assert struct.unpack_from("<I", request, 16)[0] == int(
            self.rx.attrs["sampling_frequency"].value
        )
        parent = self

        class Buffer:
            ddr_burst_requested_bytes = ddr_burst_bytes
            ddr_burst_admitted_bytes = ddr_burst_bytes
            ddr_burst_frames = 3
            index = -1

            def refill(self):
                self.index += 1
                return metadata(
                    samples,
                    int(parent.rx.attrs["sampling_frequency"].value),
                    self.index,
                )

            def read(self):
                return b"\x01\0\x02\0" * samples

            def close(self):
                parent.buffer_closed = True

        return Buffer()


class WitnessTests(unittest.TestCase):
    def capture(self, path, **kwargs):
        fixture = WitnessFixture()
        if kwargs.get("rate") == 60_000_000:
            fixture.phy.attrs["rx_path_rates"].value = "ADC:480000000 RXSAMP:60000000"
        result = w.capture_witness(
            path,
            budget_ledger=path.parent / "budget.json",
            source_binding=binding(),
            iio_module=fixture,
            guard_factory=fixture.guard,
            lock_factory=fixture.lock,
            **kwargs,
        )
        self.assertEqual(fixture.capture_seconds, 0.075)
        self.assertTrue(fixture.closed and fixture.buffer_closed)
        return result

    def test_three_native_frames_bracket_two_frame_payload(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.capture(Path(temp) / "run")
            self.assertEqual(result["payload_iq_bytes"], 10_000_000)
            self.assertEqual(result["witness_iq_bytes"], 5_000_000)
            self.assertEqual(result["whole_capture_iq_bytes"], 15_000_000)
            self.assertEqual(
                result["payload_exclusive_end_counter"], result["witness_start_counter"]
            )
            self.assertTrue(result["payload_counter_interval_bracketed"])
            self.assertFalse(result["witness_final_boundary_bracketed"])
            self.assertEqual(result["payload_clipped_samples"], 0)
            self.assertEqual(result["witness_clipped_samples"], 0)

    def test_gap_sequence_tamper_truncation_and_hash_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "run"
            self.capture(path)
            manifest_path = path / "capture.json"
            original = manifest_path.read_bytes()
            witness_path = path / "frame-0002.metadata.bin"
            original_metadata = witness_path.read_bytes()
            for bad in (
                metadata(1_250_000, 50_000_000, 2, missing=2),
                metadata(1_250_000, 50_000_000, 3),
            ):
                witness_path.write_bytes(bad)
                with self.assertRaises(ValueError):
                    w.verify_witness(path)
            gap = bytearray(original_metadata)
            struct.pack_into("<Q", gap, 32, struct.unpack_from("<Q", gap, 32)[0] + 2)
            struct.pack_into("<I", gap, 76, zlib.crc32(gap[:76]))
            report = json.loads(original)
            report["frames"][2]["metadata_sha256"] = w.digest(gap)
            report["frames"][2]["counter"] = w.parse_counter(gap)
            witness_path.write_bytes(gap)
            manifest_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "not consecutive"):
                w.verify_witness(path)
            # Even valid CRC plus rewritten hashes/receipt cannot conceal a
            # discontinuity at the final payload -> witness boundary.
            bad = metadata(1_250_000, 50_000_000, 3)
            report = json.loads(original)
            report["frames"][2]["metadata_sha256"] = w.digest(bad)
            report["frames"][2]["counter"] = w.parse_counter(bad)
            witness_path.write_bytes(bad)
            manifest_path.write_text(json.dumps(report))
            with self.assertRaisesRegex(ValueError, "sequence or geometry"):
                w.verify_witness(path)
            witness_path.write_bytes(original_metadata)
            manifest_path.write_bytes(original)
            iq_path = path / "witness.ci16"
            iq = iq_path.read_bytes()
            for bad_iq in (iq[:-4], b"\0" + iq[1:]):
                iq_path.write_bytes(bad_iq)
                with self.assertRaisesRegex(ValueError, "length, digest"):
                    w.verify_witness(path)

    def test_wrong_source_pin_and_unproven_sixty_fail_before_capture(self):
        wrong = binding()
        wrong["observed_iiod_sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "hardware-observed"):
            w.validate_binding(wrong)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(ValueError, "prior passing 50"):
                self.capture(Path(temp) / "sixty", rate=60_000_000)
            fifty = self.capture(Path(temp) / "fifty")
            marker = Path(temp) / "fifty.json"
            marker.write_text(json.dumps(fifty))
            sixty = self.capture(
                Path(temp) / "sixty",
                rate=60_000_000,
                gain_mode="slow_attack",
                prior_50_pass=marker,
            )
            self.assertEqual(sixty["payload_iq_bytes"], 12_000_000)
            self.assertEqual(sixty["whole_capture_iq_bytes"], 18_000_000)


if __name__ == "__main__":
    unittest.main()
