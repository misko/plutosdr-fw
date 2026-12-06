"""v0.66 protects the qualified inputs and appends helpers without breaking hard links."""

import gzip
import unittest
from unittest.mock import patch

import package as pack


def parent_entries():
    versions = (
        f"device-fw {pack.v065.VERSION}\n"
        "hdl ddr-burst-v1-rc4-source/hdl-v1\n"
        f"libiio {pack.LIBIIO}\n"
    ).encode()
    entries = {}
    for name, inode, mode, links, payload in [
        ("opt/VERSIONS", 15, 0o100644, 1, versions),
        ("usr/sbin", 18, 0o40755, 2, b""),
        ("bin/busybox", 42, 0o100755, 2, b""),
        ("bin/cat", 42, 0o100755, 2, b"old-busybox"),
    ]:
        entries[name] = (
            [inode, mode, 1, 2, links, 3, len(payload), 8, 64, 0, 0, len(name) + 1, 0],
            payload,
        )
    return entries


def compress(entries):
    return gzip.compress(pack.v065.base.legacy.archive(entries))


class PackageTests(unittest.TestCase):
    def test_rootfs_preserves_metadata_links_and_inherited_versions(self):
        entries = parent_entries()
        parent = compress(entries)
        output = pack.repack_rootfs(parent, b"reader", b"configure")
        self.assertEqual(output, pack.repack_rootfs(parent, b"reader", b"configure"))
        files = pack.v065.cpio.read_newc(gzip.decompress(output))
        self.assertEqual(list(files), [*entries, pack.READER, pack.CONFIGURE])
        for name in ("usr/sbin", "bin/busybox", "bin/cat"):
            self.assertEqual(files[name], entries[name])
        meta, versions = files["opt/VERSIONS"]
        original = entries["opt/VERSIONS"][0]
        self.assertEqual(meta[:6] + meta[7:], original[:6] + original[7:])
        self.assertEqual(versions.decode().splitlines(), [
            "device-fw " + pack.VERSION,
            "hdl " + pack.HDL_BASE + "+xyz." + pack.BIT_SHA[:12],
            "libiio " + pack.LIBIIO,
        ])
        for index, name, payload in [
            (43, pack.READER, b"reader"),
            (44, pack.CONFIGURE, b"configure"),
        ]:
            meta, content = files[name]
            self.assertEqual(meta[:5], [index, 0o100755, 0, 0, 1])
            self.assertEqual(meta[7:9], [8, 64])
            self.assertEqual(content, payload)

    def test_rejects_unexpected_version_and_preexisting_helper(self):
        entries = parent_entries()
        meta, versions = entries["opt/VERSIONS"]
        entries["opt/VERSIONS"] = meta, versions + b"hdl duplicate\n"
        with self.assertRaisesRegex(ValueError, "unexpected parent version"):
            pack.repack_rootfs(compress(entries), b"reader", b"configure")
        entries = parent_entries()
        entries[pack.READER] = entries.pop("bin/cat")
        entries[pack.READER][0][11] = len(pack.READER) + 1
        with self.assertRaisesRegex(ValueError, "already exists"):
            pack.repack_rootfs(compress(entries), b"reader", b"configure")

    def test_pins_each_hardware_qualified_input(self):
        with patch.multiple(pack, PARENT_FIT=pack.sha(b"parent"),
                            BIT_SHA=pack.sha(b"bit"), HELPER_SHA=pack.sha(b"reader")):
            for values, message in [
                ((b"wrong", b"bit", b"reader"), "published v0.65"),
                ((b"parent", b"wrong", b"reader"), "bitstream differs"),
                ((b"parent", b"bit", b"wrong"), "reader differs"),
            ]:
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    pack.build(*values, b"configure")


if __name__ == "__main__":
    unittest.main()
