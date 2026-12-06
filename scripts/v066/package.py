"""Package the verified XYZ gateware into the published v0.65 1R1T Pluto+ FIT."""

import argparse
import gzip
import hashlib
import importlib.util
import io
import json
import struct
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("v065", HERE.parent / "v065/package.py")
v065 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(v065)
Fit, sha, require = v065.Fit, v065.sha, v065.require

VERSION = "v0.66-plutoplus-spf-fpga-xyz"
STEM = "plutoplus-spf-fpga-xyz-v066-1r1t-pluto"
PARENT_FIT = "9e76e90de7ef50c07663677f438334dea8dd554088e31d435c2b8eeed991c13b"
BIT_SHA = "efc54cf63e5ee0b3daba47f16bbca189df032086ef2a0d03c0a9fbe10d032b38"
HELPER_SHA = "dd1d3dad750acdc6d7299819a66220e973afe09289211d6deeff2abadbefb3cc"
HDL_BASE = "145bd47e55d5c5537e0ba49d53cb25a5393f66ba"
FULL_PATCH = "1cdd4a00b2ee900a728cd2062766ac0230a8fdec58ba0b8c33e6607721334949"
LIBIIO = "927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca"
EPOCH = 1796515200
BIT = "/images/fpga@1"
RAM = "/images/ramdisk@1"
READER = "usr/sbin/bit-rx"
CONFIGURE = "usr/sbin/xyz-configure"


def repack_rootfs(compressed, reader, configure):
    entries = v065.cpio.read_newc(gzip.decompress(compressed))
    metadata, old = entries["opt/VERSIONS"]
    lines = old.decode().splitlines()
    for key, old_value, new_value in (
        ("device-fw", v065.VERSION, VERSION),
        ("hdl", "ddr-burst-v1-rc4-source/hdl-v1", HDL_BASE + "+xyz." + BIT_SHA[:12]),
    ):
        require([line for line in lines if line.startswith(key + " ")] ==
                [key + " " + old_value], "unexpected parent version " + key)
        lines = v065.cpio.replace_version(lines, key, new_value)
    entries["opt/VERSIONS"] = metadata, ("\n".join(lines) + "\n").encode()
    inode = max(m[0] for m, _ in entries.values()) + 1
    # Linux newc inode numbers must not collide with the inherited hard links.
    for name, content in ((READER, reader), (CONFIGURE, configure)):
        require(name not in entries, "new executable already exists in parent: " + name)
        device = entries["usr/sbin"][0][7:9]
        meta = [inode, 0o100755, 0, 0, 1, EPOCH, len(content), *device, 0, 0, len(name) + 1, 0]
        entries[name] = meta, content
        inode += 1
    archive = v065.base.legacy.archive(entries)  # validates the complete newc round trip
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", compresslevel=9, mtime=EPOCH) as zipped:
        zipped.write(archive)
    return stream.getvalue()


def build(parent, bit, reader, configure):
    require(sha(parent) == PARENT_FIT, "expected the published v0.65 1R1T ITB")
    require(sha(bit) == BIT_SHA, "bitstream differs from hardware-qualified image")
    require(sha(reader) == HELPER_SHA, "ARM reader differs from hardware-qualified binary")
    fit = Fit(parent, len(parent) + len(bit) + len(reader) + len(configure) + 65536)
    before = fit.nodes()
    for path in v065.DTBS:
        phy = Fit(before[path]["data"]).nodes()[v065.PHY]
        require("adi,2rx-2tx-mode-enable" not in phy and
                phy["adi,1rx-1tx-mode-use-rx-num"] == struct.pack(">I", 1) and
                phy["adi,1rx-1tx-mode-use-tx-num"] == struct.pack(">I", 2),
                "parent device tree must select physical RX1 and TX2")
    changes = {BIT: bit, RAM: repack_rootfs(before[RAM]["data"], reader, configure)}
    expected = {path: dict(props) for path, props in before.items()}
    for path, data in changes.items():
        hash_path = path + "/hash@1"
        algo = before[hash_path]["algo"].rstrip(b"\0").decode()
        require(hashlib.new(algo, before[path]["data"]).digest() == before[hash_path]["value"],
                "invalid parent FIT hash: " + path)
        new_hash = hashlib.new(algo, data).digest()
        fit.replace(hash_path, "value", new_hash)
        fit.replace(path, "data", data)
        expected[hash_path]["value"] = new_hash
        expected[path]["data"] = data
    result = fit.packed()
    require(Fit(result).nodes() == expected, "unexpected FIT property change")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", required=True, type=Path, help="published v0.65 1R1T ITB")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--bitstream", type=Path, help="qualified system_top.bit")
    source.add_argument("--from-release", type=Path, help="extract the pinned FPGA and reader from v0.66 ITB")
    parser.add_argument("--reader", type=Path, help="qualified ARM binary, required with --bitstream")
    parser.add_argument("--output", type=Path, required=True, help="new asset directory")
    args = parser.parse_args()
    if bool(args.reader) != bool(args.bitstream):
        parser.error("--bitstream and --reader must be supplied together")
    if args.bitstream:
        bit = args.bitstream.read_bytes()
        reader = args.reader.read_bytes()
    else:
        image = Fit(args.from_release.read_bytes()).nodes()
        bit = image[BIT]["data"]
        reader = v065.cpio.read_newc(gzip.decompress(image[RAM]["data"]))[READER][1]
    configure = (HERE / "configure-rx.sh").read_bytes()
    fit = build(args.parent.read_bytes(), bit, reader, configure)
    _, payloads = v065.artifact_payloads(fit, "1r1t")
    files = {STEM + "." + ext: {"sha256": sha(data), "bytes": len(data)}
             for ext, data in payloads.items()}
    binding = {
        "schema": "plutosdr-fw.fpga-xyz-artifact/v1", "firmware": VERSION,
        "firmware_source": VERSION, "variant": "1r1t", "ram_only": False,
        "serial": v065.SERIAL, "abi": 3, "libiio_source": LIBIIO, "adi_hdl_base": HDL_BASE,
        "verified_full_hdl_patch_sha256": FULL_PATCH, "parent_fit_sha256": PARENT_FIT,
        "bitstream_sha256": BIT_SHA, "arm_reader_sha256": sha(reader),
        "xyz_configure_sha256": sha(configure), "fit_sha256": sha(fit), "fit_bytes": len(fit),
        "dfu_sha256": sha(payloads["dfu"]), "dfu_bytes": len(payloads["dfu"]),
        "frm_sha256": sha(payloads["frm"]), "files": files,
        "topology": {"physical_rx": 1, "physical_tx": 2, "linux_rx": 0,
                     "complex_sample_rate": 60_000_000, "qualified_if_hz": 1_341_810_376,
                     "rf_bandwidth_hz": 56_000_000, "channel": 2},
    }
    args.output.mkdir(parents=True, exist_ok=False)
    for ext, data in payloads.items():
        (args.output / (STEM + "." + ext)).write_bytes(data)
    (args.output / "artifact.json").write_text(json.dumps(binding, indent=2, sort_keys=True) + "\n")
    print(f"{VERSION} FIT {binding['fit_sha256']} DFU {binding['dfu_sha256']}")


if __name__ == "__main__":
    main()
