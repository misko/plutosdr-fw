import gzip
import unittest

import package as pack


class PackageTests(unittest.TestCase):
    def setUp(self):
        self.pins = {"linux": "1" * 40, "libiio": "2" * 40}
        self.entries = {}
        for i, (name, data) in enumerate((
            ("opt/VERSIONS", f"device-fw {pack.v064.VERSION}\nlinux old\nlibiio old\nhdl xyz\n".encode()),
            (pack.IIOD, b"old-daemon"), (pack.LIBIIO, b"old-library"), ("bin/other", b"keep")
        ), 1):
            self.entries[name] = ([i, 0o100755, 0, 0, 1, 4, len(data), 0, 0, 0, 0, len(name)+1, 0], data)

    def test_rootfs_retains_unrelated_content_and_metadata(self):
        original = gzip.compress(pack.v064.legacy.archive(self.entries))
        replacements = {pack.IIOD: b"new-daemon", pack.LIBIIO: b"new-library"}
        compressed = pack.updated_rootfs(original, replacements, self.pins)
        self.assertEqual(compressed, pack.updated_rootfs(original, replacements, self.pins))
        files = pack.cpio.read_newc(gzip.decompress(compressed))
        self.assertEqual(list(files), list(self.entries))
        self.assertEqual(files["bin/other"], self.entries["bin/other"])
        self.assertEqual(files[pack.IIOD][1], replacements[pack.IIOD])
        self.assertIn(b"hdl xyz\n", files["opt/VERSIONS"][1])
        self.assertIn(b"device-fw " + pack.VERSION.encode() + b"\n", files["opt/VERSIONS"][1])
        with self.assertRaises(ValueError):
            pack.updated_rootfs(compressed, replacements, self.pins)

    def test_rejects_unbound_parent(self):
        with self.assertRaisesRegex(ValueError, "published"):
            pack.build(b"bad-parent", {}, b"", b"", b"")


if __name__ == "__main__":
    unittest.main()
