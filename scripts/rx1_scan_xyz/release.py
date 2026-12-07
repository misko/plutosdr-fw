"""Promote the exact RX1 scan/XYZ RAM build to a versioned Pluto+ release."""

import argparse
import gzip
import hashlib
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from scripts.rx1_scan_xyz import package as ram

scan, sha, require = ram.scan, ram.sha, ram.require
VERSION = "v0.69-plutoplus-spf-rx1-scan-xyz"
STEM = "plutoplus-spf-rx1-scan-xyz-v069-1r1t-pluto"
CANDIDATE_FIT = "8c81b3fd47950bd5956b044d44f41f428c0cd9e86788d5a812ca6d878a5f70d3"
CANDIDATE_MANIFEST = "96dff00ab8a2d237063416c5018402d360d33469224bb0eae46d3798731fc7bb"


def retag_ramdisk(compressed):
    entries = scan.cpio.read_newc(gzip.decompress(compressed))
    meta, original = entries["opt/VERSIONS"]
    lines = original.splitlines(keepends=True)
    stamps = [index for index, line in enumerate(lines) if line.startswith(b"device-fw ")]
    require(len(stamps) == 1 and lines[stamps[0]] == f"device-fw {ram.VERSION}\n".encode(),
            "incorrect RAM candidate version stamp")
    lines[stamps[0]] = f"device-fw {VERSION}\n".encode()
    entries["opt/VERSIONS"] = meta, b"".join(lines)
    # archive() round-trips all entries, including inode metadata, hard links and order.
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", compresslevel=9, mtime=scan.EPOCH) as stream:
        stream.write(scan.v064.legacy.archive(entries))
    return output.getvalue()


def build(candidate_fit, manifest_bytes):
    require(sha(candidate_fit) == CANDIDATE_FIT, "expected exact RX1 scan/XYZ RAM candidate FIT")
    require(sha(manifest_bytes) == CANDIDATE_MANIFEST, "incorrect RAM candidate provenance")
    manifest = json.loads(manifest_bytes)
    nodes = scan.v064.Fit(candidate_fit).nodes()
    new_ramdisk = retag_ramdisk(nodes[scan.RAMDISK]["data"])
    # Validates the original embedded hashes and the complete final tree against
    # the expected one-component change, including every boot configuration.
    fit = ram.xyz.v065.replace_components(candidate_fit, {scan.RAMDISK: new_ramdisk})
    dfu = scan.cpio.add_dfu_suffix(fit)
    require(scan.cpio.fit_body(dfu) == fit, "DFU did not preserve release FIT")
    frm = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    files = {STEM + ".itb": fit, STEM + ".dfu": dfu, STEM + ".frm": frm}
    # Keep qualification in independent receipts that can only be created after
    # these immutable artifacts are built and run on the development radio.
    del manifest["hardware_qualified"]
    manifest.update(
        schema="plutosdr-fw.rx1-scan-xyz-artifact/v1", firmware=VERSION, ram_only=False, abi=3,
        candidate_fit_sha256=CANDIDATE_FIT, candidate_manifest_sha256=CANDIDATE_MANIFEST,
        candidate_rootfs_files_changed=["opt/VERSIONS"], maximum_targets=48, minimum_dwell_ms=20,
        maximum_dwell_ms=100, guard_ms=20, scan_rate_hz=10_000_000, xyz_rate_hz=60_000_000,
        fit_bytes=len(fit), fit_sha256=sha(fit), dfu_bytes=len(dfu), dfu_sha256=sha(dfu),
        frm_bytes=len(frm), frm_sha256=sha(frm),
        files={name: {"bytes": len(blob), "sha256": sha(blob)} for name, blob in files.items()},
    )
    return files, manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--candidate", required=True, type=Path, help="directory produced by package.py")
    cli.add_argument("--output", required=True, type=Path, help="new release directory")
    args = cli.parse_args()
    files, manifest = build((args.candidate / (ram.STEM + ".itb")).read_bytes(),
                            (args.candidate / "artifact.json").read_bytes())
    scan.write_assets(args.output, files, manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
