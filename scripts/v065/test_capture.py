"""Capture composition tests with an existing libiio-shaped offline fixture."""

import json
import struct
import tempfile
import unittest
import zlib
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import capture as cap


def metadata(samples, rate, index=0, *, missing=0, sealed=True):
    flags = (1 << 4) | (1 << 21) | ((1 << 24) if sealed else 0)
    if missing:
        flags |= (1 << 11) | (1 << 23)
    raw = bytearray(
        struct.pack(
            "<IHHIIQQQQIIIIIIII",
            0x31435053,
            1,
            80,
            7,
            flags,
            123,
            index,
            (1 << 32) - 100 + index * samples + missing,
            missing,
            samples,
            samples * 4,
            3,
            rate,
            2,
            0,
            0,
            0,
        )
    )
    struct.pack_into("<I", raw, 76, zlib.crc32(raw[:76]))
    return bytes(raw)


class Attribute:
    def __init__(self, value):
        self.value = str(value)


class Channel:
    def __init__(self, identifier, *, output=False, scan=False, **attrs):
        self.id = identifier
        self.output = output
        self.scan_element = scan
        self.enabled = False
        self.attrs = {key: Attribute(value) for key, value in attrs.items()}
        self.data_format = SimpleNamespace(
            length=16, bits=12, shift=0, is_signed=True, is_be=False, repeat=1
        )


class Device:
    def __init__(self, channels=(), **attrs):
        self.channels = list(channels)
        self.attrs = {key: Attribute(value) for key, value in attrs.items()}
        self.kernel_buffers_count = 4
        self.sample_size = 4

    def reg_read(self, address):
        assert address == cap.ADC_GP_CONTROL_REG
        return 0

    def find_channel(self, identifier, output):
        return next(
            ch for ch in self.channels if ch.id == identifier and ch.output == output
        )

    def set_kernel_buffers_count(self, count):
        self.kernel_buffers_count = count


class IioFixture:
    def __init__(self, *, fail_read=False, gap=False, fail_close=False):
        self.rx = Channel(
            "voltage0",
            sampling_frequency=10_000_000,
            rf_bandwidth=8_000_000,
            gain_control_mode="manual",
            hardwaregain=20,
            filter_fir_en=0,
        )
        self.lo = Channel("altvoltage0", output=True, frequency=1_000_000_000)
        self.phy = Device(
            (self.rx, self.lo),
            in_voltage_filter_fir_en=0,
            rx_path_rates="ADC:400000000 RXSAMP:50000000",
        )
        self.scan = [
            Channel("voltage0", scan=True, sampling_frequency=10_000_000),
            Channel("voltage1", scan=True),
        ]
        self.adc = Device(self.scan)
        parent = self

        class Available:
            @property
            def value(self):
                rate = int(parent.rx.attrs["sampling_frequency"].value)
                return f"{rate} {rate // 8}"

        self.scan[0].attrs["sampling_frequency_available"] = Available()
        self.attrs = {
            "hw_serial": cap.SERIAL,
            "iio,buffer-counter-ddr-burst": "1",
            "iio,buffer-counter-ddr-gain-modes": "manual slow_attack",
            "iio,buffer-ddr-burst": "1",
            "iio,buffer-ddr-burst-max-iq-bytes": "200000000",
        }
        self.fail_read, self.gap, self.fail_close = fail_read, gap, fail_close
        self.closed = self.guard_active = self.buffer_closed = False
        self.lock_active = False
        self.capture_seconds = None
        self.initial = cap.snapshot(self.phy, self.adc, self.rx, self.lo, self.scan)

    def Context(self, uri):
        assert uri == cap.URI
        assert self.guard_active and self.lock_active
        return self

    def find_device(self, name):
        return {"ad9361-phy": self.phy, "cf-ad9361-lpc": self.adc}[name]

    def close(self):
        assert self.guard_active and self.lock_active
        self.closed = True

    @contextmanager
    def lock(self, serial):
        assert serial == cap.SERIAL
        self.lock_active = True
        try:
            yield
        finally:
            self.lock_active = False

    @contextmanager
    def guard(self, ledger, *, seconds):
        self.guard_active = True
        self.capture_seconds = seconds
        try:
            yield
        finally:
            self.guard_active = False

    def MetadataBuffer(
        self, device, samples, request, *, metadata_capacity, ddr_burst_bytes
    ):
        assert self.guard_active and device is self.adc
        assert struct.unpack("<IHHIIIIII", request) == (
            0x43465053,
            1,
            32,
            7,
            3,
            int(self.rx.attrs["sampling_frequency"].value),
            samples,
            0,
            0,
        )
        assert metadata_capacity == 80 and ddr_burst_bytes == samples * 8
        parent = self

        class Buffer:
            ddr_burst_requested_bytes = ddr_burst_bytes
            ddr_burst_admitted_bytes = ddr_burst_bytes
            ddr_burst_frames = 2
            index = -1

            def refill(self):
                self.index += 1
                if parent.fail_read:
                    raise OSError("injected refill failure")
                return metadata(
                    samples,
                    int(parent.rx.attrs["sampling_frequency"].value),
                    self.index,
                    missing=2 if parent.gap and self.index else 0,
                )

            def read(self):
                return b"\x01\0\x02\0" * samples

            def close(self):
                assert parent.guard_active and parent.lock_active
                parent.buffer_closed = True
                if parent.fail_close:
                    raise OSError("injected close failure")

        return Buffer()


class CaptureTests(unittest.TestCase):
    def test_radio_lock_contention_prevents_context_and_fixture_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = IioFixture()
            calls = []
            fixture.Context = lambda uri: calls.append(uri)

            @contextmanager
            def deny(serial):
                self.assertEqual(serial, cap.SERIAL)
                raise RuntimeError("radio occupied")
                yield

            with self.assertRaisesRegex(RuntimeError, "radio occupied"):
                cap.capture_fixed(
                    Path(temp) / "capture",
                    budget_ledger=Path(temp) / "budget.json",
                    iio_module=fixture,
                    guard_factory=fixture.guard,
                    lock_factory=deny,
                )
            self.assertEqual(calls, [])
            self.assertFalse(fixture.guard_active)

    def run_capture(self, path, fixture, **kwargs):
        return cap.capture_fixed(
            path,
            budget_ledger=path.parent / "budget.json",
            iio_module=fixture,
            guard_factory=fixture.guard,
            lock_factory=fixture.lock,
            **kwargs,
        )

    def test_exact_50m_single_rx_capture_rolls_counter_and_restores(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = IioFixture()
            result = self.run_capture(Path(temp) / "capture", fixture)
            self.assertEqual(result["samples_per_rx"], 2_500_000)
            self.assertEqual(result["iq_bytes"], 10_000_000)
            self.assertGreater(result["end_sample_sequence"], 1 << 32)
            self.assertTrue(result["sealed_before_download"])
            self.assertEqual(fixture.capture_seconds, 0.05)
            self.assertTrue(fixture.buffer_closed and fixture.closed)
            self.assertEqual(
                cap.snapshot(
                    fixture.phy, fixture.adc, fixture.rx, fixture.lo, fixture.scan
                ),
                fixture.initial,
            )

    def test_bad_identity_topology_and_60m_marker_fail_before_dma(self):
        with tempfile.TemporaryDirectory() as temp:
            fixture = IioFixture()
            fixture.attrs["hw_serial"] = "wrong"
            with self.assertRaisesRegex(RuntimeError, "serial"):
                self.run_capture(Path(temp) / "identity", fixture)
            self.assertFalse(fixture.buffer_closed)
            fixture = IioFixture()
            fixture.adc.channels.append(Channel("voltage2", scan=True))
            with self.assertRaisesRegex(RuntimeError, "physical 1R1T"):
                self.run_capture(Path(temp) / "topology", fixture)
            with self.assertRaisesRegex(ValueError, "50 MS/s"):
                self.run_capture(Path(temp) / "sixty", IioFixture(), rate=60_000_000)

    def test_guard_rejection_precedes_context_and_ddr_limit_precedes_dma(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "capture"
            calls = []

            @contextmanager
            def deny(*args, **kwargs):
                raise RuntimeError("ledger denied")
                yield

            fixture = IioFixture()
            fixture.Context = lambda uri: calls.append(uri)
            with self.assertRaisesRegex(RuntimeError, "ledger denied"):
                cap.capture_fixed(
                    path,
                    budget_ledger=Path(temp) / "ledger.json",
                    iio_module=fixture,
                    guard_factory=deny,
                )
            self.assertEqual(calls, [])
            self.assertFalse(path.exists())
            fixture = IioFixture()
            fixture.attrs["iio,buffer-ddr-burst-max-iq-bytes"] = "9999999"
            with self.assertRaisesRegex(RuntimeError, "DDR byte limit"):
                self.run_capture(path, fixture)
            self.assertFalse(fixture.buffer_closed)
            self.assertEqual(
                cap.snapshot(
                    fixture.phy, fixture.adc, fixture.rx, fixture.lo, fixture.scan
                ),
                fixture.initial,
            )

    def test_read_gap_and_close_failures_preserve_receipts_and_restore(self):
        for failure in ("fail_read", "gap", "fail_close"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temp:
                fixture = IioFixture(**{failure: True})
                path = Path(temp) / "capture"
                with self.assertRaises((RuntimeError, OSError, ValueError)):
                    self.run_capture(path, fixture, gain_mode="slow_attack")
                report = json.loads((path / "capture.json").read_text())
                self.assertTrue(report["error"])
                self.assertTrue(report["restoration"]["verified"])
                self.assertTrue(fixture.buffer_closed)
                self.assertEqual(
                    cap.snapshot(
                        fixture.phy, fixture.adc, fixture.rx, fixture.lo, fixture.scan
                    ),
                    fixture.initial,
                )


if __name__ == "__main__":
    unittest.main()
