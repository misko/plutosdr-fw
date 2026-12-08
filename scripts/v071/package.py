"""Package v0.71 from the public v0.70 FIT, routed 1R1T bitstream, and ARM build."""

import argparse
import gzip
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.v070 import package as previous
from scripts.processed_scan.build.package import update_fit

scan = previous.rx.scan
sha = previous.sha
require = previous.require

VERSION = "v0.71-plutoplus-spf-unified"
STEM = "plutoplus-spf-unified-v071-pluto"
PARENT = "5235c6a737095a859ea068a6c141e2c9c93b2b10b8cd067c90c652ee93bd1523"
BIT_SHA = "0da79d04032d66a5c0a501f82830a4f7782c141af58ceea0ba0efac0cc2a0d06"
PAIRED_SHA = "c1501a486d1289558db587cbd545c1b99eaf3cadbc9f865a8bf979f84b007956"
LIBIIO_REVISION = "3a9bcb15efecad042c4bd376443d541e23322e82"
IIOD_SHA = "d5363a7e0f472e9d308a6b73db17ed9fa28db6079f509b34dcd8747f02e7e06b"
LIBIIO_SHA = "0085e49da5dc7866ac35fe87c064ff0b50f625749d7da0a53aaa7660633d1dd8"


def release_bitstream(bit):
    # Vivado stamps the container on each write, including identical routed logic.
    header = re.sub(
        rb"(7z010clg400\x00c\x00\x0b)\d{4}/\d{2}/\d{2}(\x00d\x00\x09)\d{2}:\d{2}:\d{2}(\x00e)",
        rb"\g<1>2026/12/07\g<2>23:04:26\g<3>", bit[:128], count=1,
    )
    canonical = header + bit[128:]
    require(sha(canonical) == BIT_SHA, "1R1T bitstream differs from the verified route")
    return canonical


def new_root(compressed, arm):
    manifest = json.loads((arm / "arm.json").read_bytes())
    require(manifest["libiio"] == LIBIIO_REVISION, "incorrect libiio source")
    entries = scan.cpio.read_newc(gzip.decompress(compressed))
    versions = entries["opt/VERSIONS"][1].decode().splitlines()
    hdl = previous.rx.xyz.HDL_BASE + "+unified."
    for key, old, new in (
        ("device-fw", previous.VERSION, VERSION),
        ("libiio", previous.LIBIIO_REVISION, LIBIIO_REVISION),
        ("hdl", hdl + previous.LEAN_BIT[:12] + "." + PAIRED_SHA[:12],
         hdl + BIT_SHA[:12] + "." + PAIRED_SHA[:12]),
    ):
        require([v for v in versions if v.startswith(key + " ")] == [key + " " + old],
                f"unexpected parent {key} version")
        versions = scan.cpio.replace_version(versions, key, new)
    updated = {"opt/VERSIONS": ("\n".join(versions) + "\n").encode()}
    for path, key, expected in ((scan.IIOD, "iiod_sha256", IIOD_SHA),
                                (scan.LIBIIO, "libiio_sha256", LIBIIO_SHA)):
        payload = (arm / "stage" / path).read_bytes()
        require(sha(payload) == expected == manifest[key], "ARM binary mismatch: " + path)
        updated[path] = payload
    for path, data in updated.items():
        entries[path] = entries[path][0], data
    # archive checks metadata, content, order and inventory through a full readback.
    raw = scan.v064.legacy.archive(entries)
    return gzip.compress(raw, compresslevel=9, mtime=scan.EPOCH)


def package(parent, bit, arm):
    require(sha(parent) == PARENT, "expected the published v0.70 FIT")
    bit = release_bitstream(bit)
    tree = previous.Fit(parent).nodes()
    require(sha(tree["/images/fpga-paired"]["data"]) == PAIRED_SHA, "paired FPGA mismatch")
    ram = new_root(tree[previous.RAM]["data"], arm)
    # update_fit verifies that all other nodes/properties match the parent exactly.
    body = update_fit(parent, {previous.RAM: ram, previous.BIT: bit})
    previous.check_flash_size(len(body))
    dfu = scan.cpio.add_dfu_suffix(body)
    require(scan.cpio.fit_body(dfu) == body, "DFU readback failed")
    frm = body + hashlib.md5(body).hexdigest().encode() + b"\n"
    assets = {STEM + ".itb": body, STEM + ".dfu": dfu, STEM + ".frm": frm}
    report = dict(schema="plutosdr-fw.unified/v1", firmware=VERSION, default_topology="1r1t",
                  public_parent_sha256=PARENT, single_bit_sha256=BIT_SHA, paired_bit_sha256=PAIRED_SHA,
                  libiio_source=LIBIIO_REVISION, iiod_sha256=IIOD_SHA, libiio_sha256=LIBIIO_SHA,
                  kernel_sha256=sha(tree[scan.KERNEL]["data"]), ramdisk_sha256=sha(ram),
                  fit_bytes=len(body), fit_sha256=sha(body), frm_bytes=len(frm), frm_sha256=sha(frm),
                  dfu_bytes=len(dfu), dfu_sha256=sha(dfu), first_bank_limit=previous.FLASH_SIZE,
                  first_bank_headroom=previous.FLASH_SIZE - len(body),
                  files={n: dict(bytes=len(data), sha256=sha(data)) for n, data in assets.items()})
    return assets, report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("public-v070", "single-bit", "arm", "output"):
        parser.add_argument("--" + flag, required=True, type=Path)
    args = parser.parse_args()
    assets, report = package(args.public_v070.read_bytes(), args.single_bit.read_bytes(), args.arm)
    # write_assets atomically installs artifact.json with this exact encoding.
    encoded_report = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    checksums = {**assets, "artifact.json": encoded_report}
    assets["SHA256SUMS"] = "".join(f"{sha(data)}  {name}\n" for name, data in sorted(checksums.items())).encode()
    scan.write_assets(args.output, assets, report)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
