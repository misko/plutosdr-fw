"""Check the v0.69 version-only promotion and the serial-bound flash gate."""

import gzip
import unittest

from scripts.rx1_scan_xyz import deploy, release


class ReleaseTests(unittest.TestCase):
    def rootfs(self, versions):
        entries = {}
        for index, (name, data) in enumerate((("usr/sbin/bit-rx", b"arm"),
                                               ("opt/VERSIONS", versions)), 1):
            fields = [index, 0o100755, 0, 0, 1, 123, len(data), 0, 0, 0, 0, len(name) + 1, 0]
            entries[name] = fields, data
        return gzip.compress(release.scan.v064.legacy.archive(entries))

    def test_only_device_version_changes(self):
        rest = b"linux test\nhdl test\n"
        stamp = b"device-fw rx1-scan-xyz-ram\n"
        before = self.rootfs(stamp + rest)
        after = release.retag_ramdisk(before)
        self.assertEqual(after, release.retag_ramdisk(before))
        old, new = (release.scan.cpio.read_newc(gzip.decompress(r)) for r in (before, after))
        self.assertEqual(list(old), list(new))
        self.assertEqual(old["usr/sbin/bit-rx"], new["usr/sbin/bit-rx"])
        self.assertEqual(new["opt/VERSIONS"][1], f"device-fw {release.VERSION}\n".encode() + rest)

    def test_wrong_or_duplicate_stamp_fails(self):
        stamp = b"device-fw rx1-scan-xyz-ram\n"
        for wrong in (b"", b"device-fw another\n", stamp * 2):
            with self.subTest(wrong=wrong), self.assertRaisesRegex(ValueError, "stamp"):
                release.retag_ramdisk(self.rootfs(wrong))

    def test_refuses_foreign_candidate_before_repacking(self):
        with self.assertRaisesRegex(ValueError, "exact RX1"):
            release.build(b"another firmware", b"{}")


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.scan = dict(sample_rate_hz=10_000_000, receiver_count=1, complete_sweeps=2,
                         if_hz=[1_340_000_000, 1_344_000_000, 1_340_000_000],
                         dwell_ms=[20, 100, 37], iq_bytes=12_560_000, restored=True,
                         iq_counter_verified=True, tones_verified=True)
        self.xyz = dict(input_iq_sha256="09826037d901e2936a5312c5aec479017738099a244ff82a7704c9a4d307d602",
                        sample_rate_hz=60_000_000, rx_iq_bytes=0, raw_frame_count=38,
                        complete_xyz_matches=1, qualified_bits=200, qualified_bit_errors=0,
                        known_replay_verified=True)
        self.boot = {"boot_id": "ram-boot"}

    def check(self, **changed):
        report = dict(boot_id="ram-boot", scan=self.scan, xyz=self.xyz)
        deploy.check_qualification({**report, **changed}, self.boot)

    def test_requires_exact_physical_profiles_and_valid_mixed_run(self):
        self.assertTrue(deploy.RELEASE.target_single)
        self.assertFalse(deploy.RELEASE.baseline_single)
        self.check()

    def test_rejects_wrong_phase_boot_scan_or_xyz(self):
        with self.assertRaises(ValueError):
            self.check(boot_id="persistent")
        for update in (dict(if_hz=[1, 2, 3]), dict(dwell_ms=[20, 20, 20]),
                       dict(iq_bytes=12_559_996), dict(receiver_count=2), dict(iq_counter_verified=False)):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.check(scan={**self.scan, **update})
        for update in (dict(complete_xyz_matches=0), dict(known_replay_verified=False), dict(rx_iq_bytes=4),
                       dict(qualified_bit_errors=1), dict(input_iq_sha256="0" * 64), dict(qualified_bits=191)):
            with self.subTest(update=update), self.assertRaises(ValueError):
                self.check(xyz={**self.xyz, **update})
