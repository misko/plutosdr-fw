"""Bind a fully routed SCN1 FPGA and ARM daemon to the v0.69 RAM-only FIT."""

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from scripts.processed_scan.build.audit import inspect
from scripts.rx1_scan_xyz import release
from scripts.rx1_scan_xyz.package import scan, xyz

PARENT = "019f51bbcf921e49880188b15bbf80095921c54d236dcc00540f7280d85474dd"
sha, require = scan.sha, scan.require


def new_root(original, version, bit, arm, daemon, library, reader):
    entries = scan.cpio.read_newc(gzip.decompress(original))
    before = dict(entries)
    require(
        sha(entries[xyz.READER][1]) == xyz.HELPER_SHA, "unexpected legacy ARM reader"
    )
    conf = entries[xyz.CONFIGURE][1]
    # Keep the existing configuration tool in the same transaction as BIT1/P60Q.
    # Its internal "bit-rx info" only reads the header and never takes a second lock.
    old = b"phy= adc= dac=\n"
    require(
        conf.count(old) == 1
        and entries["usr/bin/flock"][1] == b"../../bin/busybox"
        and b"mkdir -p /run/lock/" in entries["etc/inittab"][1],
        "missing RF lease support",
    )
    conf = conf.replace(
        old,
        b"umask 077\nexec 9>/run/lock/bit-rx.lock\n"
        b'flock -n 9 || fail "radio is reserved for capture"\n' + old,
    )
    ver = entries["opt/VERSIONS"][1].decode().splitlines()
    changes = {
        "device-fw": (release.VERSION, version),
        "libiio": ("7d90e2fbfac6359c446af0e1d11379551be7bf8e", arm["libiio"]),
        "hdl": (
            xyz.HDL_BASE + "+xyz." + xyz.BIT_SHA[:12],
            xyz.HDL_BASE + "+scn1." + sha(bit)[:12],
        ),
    }
    for key, (old, new) in changes.items():
        require(
            [r for r in ver if r.startswith(key + " ")] == [key + " " + old],
            "unexpected " + key + " in parent",
        )
        ver = scan.cpio.replace_version(ver, key, new)
    replacements = {
        scan.IIOD: daemon,
        scan.LIBIIO: library,
        xyz.READER: reader,
        xyz.CONFIGURE: conf,
        "opt/VERSIONS": ("\n".join(ver) + "\n").encode(),
    }
    for name, data in replacements.items():
        entries[name] = (before[name][0], data)
    raw = scan.v064.legacy.archive(entries)
    decoded = scan.cpio.read_newc(raw)
    require(list(decoded) == list(before), "rootfs inventory changed")
    for name, (meta, data) in decoded.items():
        old, old_data = before[name]
        require(
            meta[:6] + meta[7:] == old[:6] + old[7:]
            and data == replacements.get(name, old_data),
            "unexpected rootfs alteration: " + name,
        )
    stream = io.BytesIO()
    with gzip.GzipFile(
        fileobj=stream, mode="wb", mtime=scan.EPOCH, compresslevel=9
    ) as out:
        out.write(raw)
    return stream.getvalue(), {name: sha(data) for name, data in replacements.items()}


def update_fit(parent, replacements):
    require(set(replacements) == {xyz.BIT, scan.RAMDISK}, "invalid FIT component list")
    fit = xyz.Fit(parent, len(parent) + sum(map(len, replacements.values())) + 4096)
    before = fit.nodes()
    expected = {name: dict(props) for name, props in before.items()}
    for name, data in replacements.items():
        hp = name + "/hash@1"
        algo = before[hp]["algo"].removesuffix(b"\0").decode()
        require(
            hashlib.new(algo, before[name]["data"]).digest() == before[hp]["value"],
            "invalid FIT parent hash",
        )
        digest = hashlib.new(algo, data).digest()
        expected[hp]["value"] = digest
        expected[name]["data"] = data
        fit.replace(hp, "value", digest)
        fit.replace(name, "data", data)
    result = fit.packed()
    require(
        xyz.Fit(result).nodes() == expected,
        "FIT changed outside authorized leaf data/hashes",
    )
    return result


def from_route(project):
    proof = json.loads((project / "processed-hdl.json").read_bytes())
    require(
        proof["native_period"] and proof["frozen_mode_register"],
        "obsolete SCN1 integration",
    )
    for name, h in proof["sha256"].items():
        require(
            sha((project / name).read_bytes()) == h,
            "source changed after materialization: " + name,
        )
    require(
        "SCN1_ROUTE_PASS" in (project / "route.log").read_text().splitlines(),
        "route/timing did not pass",
    )
    rpt = (project / "timing.rpt").read_text().split("WNS(ns)", 1)[1]
    row = next(
        line.split()
        for line in rpt.splitlines()[2:]
        if re.match(r"^\s*-?\d+\.\d+\s", line)
    )
    margins = dict(
        zip(
            ("WNS", "TNS", "WHS", "THS", "WPWS"),
            map(float, (row[i] for i in (0, 1, 4, 5, 8))),
            strict=True,
        )
    )
    require(min(margins.values()) >= 0, "setup, hold or pulse-width timing failed")
    impl = project / "hdl/projects/pluto/pluto.runs/impl_1"
    bit = (impl / "system_top.bit").read_bytes()
    with zipfile.ZipFile(project / "processed.xsa") as z:
        matched = [n for n in z.namelist() if n.endswith(".bit")]
        require(
            len(matched) == 1 and z.read(matched[0]) == bit,
            "XSA disagrees with routed bitstream",
        )
    return bit, proof, margins


def verify_source(ref, proof, work):
    commit = subprocess.check_output(
        ["git", "-C", ROOT, "rev-parse", "--verify", ref + "^{commit}"], text=True
    ).strip()
    archive = subprocess.check_output(
        [
            "git",
            "-C",
            ROOT,
            "archive",
            commit,
            "--",
            "scripts/processed_scan",
            "scripts/v066",
        ]
    )
    with tarfile.open(fileobj=io.BytesIO(archive)) as src:
        src.extractall(work, filter="data")
    reference = work / "scripts/v066/hdl"
    dest = work / "prepared"
    dest.mkdir()
    for name in ("core", "wrapper"):
        shutil.copytree(reference / name, dest / name)
    # Placement and address maps are independently checked from the XSA.
    board = dest / "hdl/projects/pluto/system_bd.tcl"
    board.parent.mkdir(parents=True)
    board.write_text("ad_ip_parameter axi_ad9361 CONFIG.MODE_1R1T 0\n")
    args = [
        sys.executable,
        "-B",
        work / "scripts/processed_scan/build/materialize.py",
        dest,
        "--readers",
        *proof["readers"],
    ]
    for key, flag in (
        ("native_fdd_only", "--native-fdd"),
        ("adi_single", "--adi-single"),
        ("compact_rom", "--compact-rom"),
    ):
        if proof[key]:
            args.append(flag)
    tandem = "hdl-tandem/tandem_agc_axi.v"
    if tandem in proof["sha256"]:
        (dest / tandem).parent.mkdir()
        (dest / tandem).write_bytes(
            subprocess.check_output(
                [
                    "git",
                    "-C",
                    ROOT,
                    "show",
                    "6daeac5f75e23e2c339851863404e52a1c1e27f1:" + tandem,
                ]
            )
        )
        args.append("--fixed-gain")
    subprocess.run(args, check=True, stdout=subprocess.DEVNULL)
    require(
        json.loads((dest / "processed-hdl.json").read_bytes()) == proof,
        "selected source commit does not reproduce routed RTL",
    )
    return commit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("parent", "project", "arm", "output"):
        p.add_argument("--" + flag, required=True, type=Path)
    p.add_argument("--gcc", required=True)
    p.add_argument(
        "--source",
        default="HEAD",
        help="local firmware Git revision that reproduces the routed RTL",
    )
    a = p.parse_args()
    parent = a.parent.read_bytes()
    require(sha(parent) == PARENT, "expected exact published v0.69 physical 1R1T FIT")
    bit, proof, margins = from_route(a.project)
    audit = inspect(a.project, proof)
    arm = json.loads((a.arm / "arm.json").read_bytes())
    require(
        arm["qualified_readers"] == 15 and re.fullmatch(r"[0-9a-f]{40}", arm["libiio"]),
        "unexpected ARM manifest",
    )
    daemon, library = (a.arm / "stage" / name for name in (scan.IIOD, scan.LIBIIO))
    scan.v064.legacy.check_elf(daemon)
    scan.v064.legacy.check_elf(library, library=True)
    require(
        sha(daemon.read_bytes()) == arm["iiod_sha256"]
        and sha(library.read_bytes()) == arm["libiio_sha256"],
        "ARM build manifest mismatch",
    )
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        commit = verify_source(a.source, proof, work)
        reader = work / "bit-rx"
        subprocess.run(
            [
                sys.executable,
                "-B",
                work / "scripts/processed_scan/build/reader.py",
                "--gcc",
                a.gcc,
                "--output",
                reader,
            ],
            check=True,
        )
        header = subprocess.check_output(["readelf", "-h", reader], text=True)
        require(
            "ELF32" in header and "ARM" in header and "hard-float ABI" in header,
            "bit-rx must be an ARM32 hard-float executable",
        )
        dynamic = subprocess.check_output(["readelf", "-d", reader], text=True)
        require(
            "Shared library: [libc.so.6]" in dynamic
            and "RPATH" not in dynamic
            and "RUNPATH" not in dynamic,
            "unexpected standalone bit-rx dependencies",
        )
        reader_data = reader.read_bytes()
    version = "v0.69-scn1-ram-" + sha(bit)[:12]
    nodes = xyz.Fit(parent).nodes()
    ram, files = new_root(
        nodes[scan.RAMDISK]["data"],
        version,
        bit,
        arm,
        daemon.read_bytes(),
        library.read_bytes(),
        reader_data,
    )
    body = update_fit(parent, {xyz.BIT: bit, scan.RAMDISK: ram})
    dfu = scan.cpio.add_dfu_suffix(body)
    require(scan.cpio.fit_body(dfu) == body, "DFU mismatch")
    manifest = {
        "firmware": version,
        "serial": xyz.v065.SERIAL,
        "ram_only": True,
        "hardware_qualified": False,
        "abi": 3,
        "variant": "1r1t",
        "libiio_source": arm["libiio"],
        "firmware_source": commit,
        "xyz_reader_sha256": files[xyz.READER],
        "xyz_configure_sha256": files[xyz.CONFIGURE],
        "parent_fit_sha256": PARENT,
        "fit_sha256": sha(body),
        "fit_bytes": len(body),
        "dfu_sha256": sha(dfu),
        "dfu_bytes": len(dfu),
        "bit_sha256": sha(bit),
        "iiod_sha256": files[scan.IIOD],
        "libiio_sha256": files[scan.LIBIIO],
        "helper_sha256": {
            "bit-rx": files[xyz.READER],
            "xyz-configure": files[xyz.CONFIGURE],
        },
        "rootfs_replacements": files,
        "arm": arm,
        "hdl": proof,
        "timing_ns": margins,
        "routed_design": audit,
        "paired_gain_actuator": "hdl-tandem/tandem_agc_axi.v" not in proof["sha256"],
        "kernel_sha256": sha(nodes[scan.KERNEL]["data"]),
        "table_rows": 96,
        "words_per_row": 32,
    }
    scan.write_assets(
        a.output, {"processed-ram.itb": body, "processed-ram.dfu": dfu}, manifest
    )
    print(json.dumps(manifest, indent=2))


if __name__ == "__main__":
    main()
