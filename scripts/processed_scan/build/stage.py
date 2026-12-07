"""Copy the qualified v0.66 Vivado project to an empty incremental-build directory."""

import argparse
import hashlib
import subprocess
from pathlib import Path

FPGA = Path("hdl/projects/pluto/pluto.runs")
PINS = {
    FPGA
    / "impl_1/system_top.bit": "efc54cf63e5ee0b3daba47f16bbca189df032086ef2a0d03c0a9fbe10d032b38",
    FPGA
    / "impl_1/system_top_routed.dcp": "fac212f0c7763fac928cf8c21886465b1428dae22cb8e04ba103c84ac379811e",
    FPGA
    / "system_i_frame_sync_0_synth_1/system_i_frame_sync_0.dcp": "fb532f4cbe9b491d7e58471f45d423edb140d9dce38d546fd9bc3e305eec55a1",
}
FW = Path(__file__).resolve().parents[3]


def stage(source, dest):
    source, dest = source.resolve(), dest.resolve()
    if source == dest or source in dest.parents:
        raise ValueError("the build must be separate from the reference project")
    dest.mkdir(parents=True, exist_ok=False)
    for name, sha in PINS.items():
        if hashlib.sha256((source / name).read_bytes()).hexdigest() != sha:
            raise ValueError(f"unverified reference project file {name}")
    for name in ("hdl", "core", "wrapper", "hdl-tandem", "hdl-quantulum", "compat"):
        subprocess.run(["cp", "-a", "--reflink=auto", source / name, dest], check=True)
    subprocess.run(
        ["sha256sum", "-c", FW / "scripts/v066/hdl/SHA256SUMS"], cwd=dest, check=True
    )
    # Generated IP project files can contain absolute paths, including source paths.
    # Never reset or rebuild jobs pointing into the qualified parent.
    types = {
        ".tcl",
        ".xpr",
        ".prj",
        ".xci",
        ".xdc",
        ".sh",
        ".xml",
        ".bd",
        ".v",
        ".vhd",
        ".xco",
        ".json",
        ".mk",
    }
    for f in (dest / "hdl").rglob("*"):
        if f.suffix in types and not f.is_symlink() and f.is_file():
            old = f.read_bytes()
            if bytes(source) in old:
                f.write_bytes(old.replace(bytes(source), bytes(dest)))
    (dest / "work-shm").mkdir(mode=0o700)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path)
    ap.add_argument("destination", type=Path)
    opts = ap.parse_args()
    stage(opts.reference, opts.destination)
