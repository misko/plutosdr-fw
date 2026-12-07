"""Build one v0.70 Pluto+ FIT with revision-aware single- and dual-RX configurations."""
import argparse
import ctypes
import gzip
import hashlib
import io
import json
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from scripts.rx1_scan_xyz import package as rx
from scripts.processed_scan.build import package as scn1
from scripts.processed_scan.build.reader import compile_reader

Fit, sha, require = rx.xyz.Fit, rx.sha, rx.require
VERSION = "v0.70-plutoplus-spf-unified"
STEM = "plutoplus-spf-unified-v070-pluto"
SINGLE = "d9f9e8380a39127cb88b6377084d36b99f2c7dcbb02527c92854c699e0d24fcb"
LEAN_BIT = "4eb0ec2a2bdc8388ceeba8b46914c4b82aba8ceaf77ebe516d4649b18fdde5c4"
# On the qualified Pluto+, mtd3 starts at 2 MiB and the first bank ends at 16 MiB.
FLASH_SIZE = 0x1000000 - 0x200000
BIT, RAM = rx.xyz.BIT, rx.scan.RAMDISK
HELPER = "usr/sbin/pluto-topology"
IIOD_SHA = "03e3741d3b58ba0936b94c0ffb74b2a8876966ac46e10edc49ee66cb9212fef5"
LIBIIO_SHA = "3bb462afa5857c8a457b086a648e92543fd9ed6068bd1e01932995b28549366b"
READER_SHA = "4f79faa40966e8a03f5bac370a9f418aec74db0a110f957e7976aef72d368a74"
LIBIIO_REVISION = "df23217e38484967e1b5314d09726709b25a0c4f"


def check_flash_size(size):
    require(0 < size <= FLASH_SIZE, f"FIT requires {size} bytes, qualified flash capacity is {FLASH_SIZE}")


def release_bitstream(data):
    # Vivado stamps the .bit container header on every run, even for identical
    # configuration packets. Restore the release timestamp and verify every byte.
    header = re.sub(
        rb"(7z010clg400\x00c\x00\x0b)\d{4}/\d{2}/\d{2}(\x00d\x00\x09)\d{2}:\d{2}:\d{2}(\x00e)",
        rb"\g<1>2026/12/07\g<2>18:38:45\g<3>",
        data[:128], count=1,
    )
    result = header + data[128:]
    require(sha(result) == LEAN_BIT, "1R1T bitstream differs from the qualified release")
    return result


def copy_node(tree, path, properties):
    parent, leaf = path.rsplit("/", 1)
    add = tree.lib.fdt_add_subnode
    add.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_char_p]
    add.restype = ctypes.c_int
    offset = tree.lib.fdt_path_offset(tree.buffer, parent.encode())
    tree.check(offset)
    tree.check(add(tree.buffer, offset, leaf.encode()))
    for key, value in properties.items():
        tree.replace(path, key, value)


def mode_dtb(data, mode):
    tree = Fit(data)
    nodes = tree.nodes()
    phy = nodes[rx.xyz.v065.PHY]
    require(("adi,2rx-2tx-mode-enable" in phy) == (mode == "2r2t"),
            "DTB topology differs from its requested bitstream")
    tree.replace("/chosen", "spf,topology", mode.encode() + b"\0")
    if nodes["/"]["model"].startswith(b"Analog Devices PlutoSDR Rev.C "):
        tree.replace("/chosen", "spf,paired-available", b"")
    return tree.packed()


def rootfs(compressed, paired_bit_sha256):
    entries = rx.scan.cpio.read_newc(gzip.decompress(compressed))
    meta, data = entries["opt/VERSIONS"]
    require(("device-fw " + VERSION).encode() in data.splitlines(), "wrong userspace version")
    old_hdl = f"+scn1.{LEAN_BIT[:12]}".encode()
    require(data.count(old_hdl) == 1, "incorrect FPGA source metadata")
    data = data.replace(old_hdl, f"+unified.{LEAN_BIT[:12]}.{paired_bit_sha256[:12]}".encode())
    entries["opt/VERSIONS"] = meta, data
    # The common ARM root also boots with the paired FPGA, where the SCN1
    # register aperture is absent. Reject direct bit-rx calls before mmap.
    reader = rx.xyz.READER
    binary = "usr/lib/bit-rx-scn1"
    reader_meta, reader_data = entries[reader]
    wrapper = Path(__file__).with_name("bit-rx").read_bytes()
    entries[reader] = reader_meta, wrapper
    inode = max(meta[0] for meta, _ in entries.values()) + 1
    additions = ((binary, reader_data, reader_meta),
                 (HELPER, Path(__file__).with_name("pluto-topology").read_bytes(), entries[rx.xyz.CONFIGURE][0]))
    for index, (name, content, original_meta) in enumerate(additions):
        require(name not in entries, "duplicate rootfs path " + name)
        new_meta = list(original_meta)
        new_meta[0], new_meta[6], new_meta[11] = inode + index, len(content), len(name) + 1
        entries[name] = new_meta, content
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=rx.scan.EPOCH, compresslevel=9) as fp:
        fp.write(rx.scan.v064.legacy.archive(entries))
    return output.getvalue()


def from_public(v069, dual, lean, arm, gcc):
    require(sha(v069) == scn1.PARENT, "expected the published v0.69 FIT")
    require(sha(dual) == rx.SCAN_FIT, "paired FIT differs from the qualified source")
    lean = release_bitstream(lean)
    stage = arm / "stage"
    daemon = (stage / rx.scan.IIOD).read_bytes()
    library = (stage / rx.scan.LIBIIO).read_bytes()
    require(sha(daemon) == IIOD_SHA and sha(library) == LIBIIO_SHA,
            "ARM artifacts differ from the qualified daemon or library")
    manifest = json.loads((arm / "arm.json").read_bytes())
    require(manifest["libiio"] == LIBIIO_REVISION,
            "unexpected ARM source revision")
    with tempfile.TemporaryDirectory() as temp:
        output = Path(temp) / "bit-rx"
        compile_reader(gcc, output)
        reader = output.read_bytes()
    require(sha(reader) == READER_SHA, "native reader differs from the qualified ARM binary")
    left, right = Fit(v069).nodes(), Fit(dual).nodes()
    native_root, _ = scn1.new_root(left[RAM]["data"], VERSION, lean, manifest, daemon, library, reader)
    require(left[rx.scan.KERNEL] == right[rx.scan.KERNEL], "kernels differ")
    # Shared userland probes physical ADC lanes before accessing the SCN1 aperture.
    changed = {BIT: lean, RAM: rootfs(native_root, sha(right[BIT]["data"]))}
    changed.update({k: mode_dtb(left[k]["data"], "1r1t") for k in rx.xyz.v065.DTBS})
    tree = Fit(v069, len(v069) + len(dual))
    expected = tree.nodes()
    for key, data in changed.items():
        tree.replace(key, "data", data)
        expected[key]["data"] = data
        checksum = key + "/hash@1"
        if checksum in left:
            algo = left[checksum]["algo"].decode().rstrip("\0")
            require(hashlib.new(algo, left[key]["data"]).digest() == left[checksum]["value"],
                    "source component hash mismatch")
            digest = hashlib.new(algo, data).digest()
            tree.replace(checksum, "value", digest)
            expected[checksum]["value"] = digest

    def add(path, props):
        require(path not in expected, "duplicate output node")
        copy_node(tree, path, props)
        expected[path] = props

    alt_bit = "/images/fpga-paired"
    add(alt_bit, right[BIT])
    add(alt_bit + "/hash@1", right[BIT + "/hash@1"])
    # The released paired device tree enables two physical lanes only on Rev.C,
    # selected by board codes 8 and 9 (Pluto+). Preserve other revision defaults.
    paired_fdt = "/images/fdt@3"
    add("/images/fdt-paired-3", {**right[paired_fdt], "data": mode_dtb(right[paired_fdt]["data"], "2r2t")})
    configs = [k for k in left if k.startswith("/configurations/config@")]
    require(len(configs) == 11, "incomplete board revision set")
    for config in configs:
        require(left[config] == right[config], "incompatible board revision")
        original = left[config]
        dt_number = original["fdt"].decode()[:-1].split("@")[1]
        if dt_number != "3":
            continue
        name = "paired-" + config.split("@")[1]
        pair = dict(original, fpga=b"fpga-paired\0", fdt=("fdt-paired-" + dt_number + "\0").encode())
        add("/configurations/" + name, pair)
        expected[config]["spf,paired-config"] = name.encode() + b"\0"
        tree.replace(config, "spf,paired-config", name.encode() + b"\0")
    fit = tree.packed()
    check_flash_size(len(fit))
    require(Fit(fit).nodes() == expected, "final FIT verification failed")
    dfu = rx.scan.cpio.add_dfu_suffix(fit)
    require(rx.scan.cpio.fit_body(dfu) == fit, "incorrect DFU")
    frm = fit + hashlib.md5(fit).hexdigest().encode() + b"\n"
    files = {STEM + ".itb": fit, STEM + ".dfu": dfu, STEM + ".frm": frm}
    manifest = dict(firmware=VERSION, schema="plutosdr-fw.unified/v1",
                    libiio_source=LIBIIO_REVISION, public_parent_sha256=scn1.PARENT,
                    base_firmware_source="17915cec857d10865c0ed24c276c72fdc70b915c",
                    iiod_sha256=IIOD_SHA, libiio_sha256=LIBIIO_SHA,
                    single_reference_sha256=SINGLE, paired_reference_sha256=rx.SCAN_FIT,
                    single_bit_sha256=LEAN_BIT, paired_bit_sha256=sha(right[BIT]["data"]),
                    kernel_sha256=sha(left[rx.scan.KERNEL]["data"]),
                    ramdisk_sha256=sha(changed[RAM]), default_topology="1r1t",
                    fit_bytes=len(fit), fit_sha256=sha(fit), frm_bytes=len(frm), frm_sha256=sha(frm),
                    dfu_bytes=len(dfu), dfu_sha256=sha(dfu),
                    files={k: dict(bytes=len(v), sha256=sha(v)) for k, v in files.items()})
    return files, manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--public-v069", type=Path, required=True, help="published v0.69 FIT")
    p.add_argument("--arm", type=Path, required=True, help="output of processed_scan/build-arm.sh")
    p.add_argument("--gcc", required=True, help="Buildroot ARM hard-float compiler used to build bit-rx")
    for flag in ("paired-itb", "lean-bit", "output"):
        p.add_argument("--" + flag, required=True, type=Path)
    args = p.parse_args()
    dual, lean = args.paired_itb.read_bytes(), args.lean_bit.read_bytes()
    assets, manifest = from_public(args.public_v069.read_bytes(), dual, lean, args.arm, args.gcc)
    rx.scan.write_assets(args.output, assets, manifest)
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
