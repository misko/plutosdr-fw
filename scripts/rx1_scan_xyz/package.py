"""Build a RAM-only physical RX1/TX2 scanner with the v0.66 FPGA decoder."""

import argparse
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.v066 import package as xyz
from scripts.v067 import package as scan

VERSION = "rx1-scan-xyz-ram"
STEM = "plutoplus-rx1-scan-xyz-ram"
XYZ_FIT = "3c453b87897c95a298873af065a4511616e2558face2baf1257cff2ce3533128"
SCAN_FIT = "ed716c3240bdddcb0e6336aa621db0f0fc067ea10200996711f36c19ae73dd99"
sha, require = scan.sha, scan.require


def build(xyz_image, scan_image, daemon, library, pins):
    require(sha(xyz_image) == XYZ_FIT, "expected the v0.66 1R1T release ITB")
    require(sha(scan_image) == SCAN_FIT, "expected the v0.68 2R2T release ITB")
    require(sha(daemon) == pins["iiod_sha256"] and sha(library) == pins["libiio_sha256"],
            "ARM component differs from pinned build")
    scanner = json.loads((ROOT / "scripts/v068/sources.json").read_bytes())
    kernel = scan.v064.Fit(scan_image).nodes()[scan.KERNEL]["data"]
    require(sha(kernel) == scanner["sha256"]["kernel"], "incorrect scanner kernel")
    nodes = scan.v064.Fit(xyz_image).nodes()
    sources = {"linux": scanner["linux"], "libiio": pins["libiio"]}
    replacements = {scan.IIOD: daemon, scan.LIBIIO: library}
    ramdisk = scan.updated_rootfs(nodes[scan.RAMDISK]["data"], replacements, sources,
                                  parent_version=xyz.VERSION, version=VERSION)
    fit, protected = scan.v064.replace_components(xyz_image, {scan.KERNEL: kernel, scan.RAMDISK: ramdisk})
    dfu = scan.cpio.add_dfu_suffix(fit)
    require(scan.cpio.fit_body(dfu) == fit and protected[xyz.BIT] == xyz.BIT_SHA,
            "invalid RAM image or FPGA")
    packed = scan.v064.Fit(fit).nodes()
    before = scan.cpio.read_newc(gzip.decompress(nodes[scan.RAMDISK]["data"]))
    after = scan.cpio.read_newc(gzip.decompress(packed[scan.RAMDISK]["data"]))
    require(list(before) == list(after), "rootfs inventory changed")
    for name, (metadata, data) in after.items():
        old_meta, old_data = before[name]
        require(metadata[:6] + metadata[7:] == old_meta[:6] + old_meta[7:], "changed metadata: " + name)
        if name != "opt/VERSIONS":
            require(data == replacements.get(name, old_data), "incorrect rootfs file: " + name)
    require(sha(after[xyz.READER][1]) == xyz.HELPER_SHA, "incorrect FPGA result reader")
    manifest = {
        "firmware": VERSION, "ram_only": True, "variant": "1r1t", "serial": xyz.v065.SERIAL,
        "hardware_qualified": False, "wire_version": 8, "libiio_source": sources["libiio"],
        "kernel_source": sources["linux"], "kernel_sha256": sha(kernel), "iiod_sha256": sha(daemon),
        "libiio_sha256": sha(library), "xyz_parent_fit_sha256": XYZ_FIT, "scan_parent_fit_sha256": SCAN_FIT,
        "protected_fit_components": protected, "xyz_reader_sha256": sha(after[xyz.READER][1]),
        "xyz_configure_sha256": sha(after[xyz.CONFIGURE][1]),
        "fit_sha256": sha(fit), "fit_bytes": len(fit), "dfu_sha256": sha(dfu), "dfu_bytes": len(dfu),
    }
    return {STEM + ".itb": fit, STEM + ".dfu": dfu}, manifest


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("xyz-itb", "scan-itb", "stage", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    args = cli.parse_args()
    pins = json.loads(Path(__file__).with_name("arm.json").read_bytes())
    daemon, library = args.stage / scan.IIOD, args.stage / scan.LIBIIO
    scan.v064.legacy.check_elf(daemon)
    scan.v064.legacy.check_elf(library, library=True)
    assets, manifest = build(args.xyz_itb.read_bytes(), args.scan_itb.read_bytes(),
                             daemon.read_bytes(), library.read_bytes(), pins)
    scan.write_assets(args.output, assets, manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
