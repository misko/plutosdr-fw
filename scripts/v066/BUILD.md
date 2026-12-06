# Build and verify the Pluto+ FPGA XYZ profile

The released FPGA was routed with Vivado 2022.2 for the XC7Z010-1. The release keeps the 1R1T kernel, device trees and base userspace of the published v0.65 wideband FIT. Packaging replaces its FPGA and installs two commands. The operator guide covers their use. [Operator guide](README.md)

## Prepare and exercise the source

Use a full Git clone with the release tag and its ancestors. Preparing the HDL requires Git, GNU patch and tar. Offline tests require Icarus Verilog, Verilator, a C++ compiler, GNU Make and Python 3.10 or newer. Run from the firmware repository root.

```sh
git submodule update --init hdl hdl-quantulum
scripts/v066/prepare-hdl.sh "$PWD/build/xyz-v066"
scripts/v066/test-hdl.sh
python3 -B -m unittest discover -s scripts/v066 -v
```

The staging script authenticates the pinned ADI, Quantulum and tandem Git objects, applies the board integration changes and verifies all receiver RTL hashes. The tests exercise measured frame periods across gaps, signed timing and carrier estimates, recorder freeze/rearm and the FFT bit decisions on known, inverted, erased and quiet symbols. To synthesize and route the staged project, use the Vivado 2022.2 environment in Bash.

```bash
source /opt/Xilinx/Vivado/2022.2/settings64.sh
make -C build/xyz-v066/hdl/projects/pluto
```

The qualified route used an incremental Vivado build. A fresh route may generate different bitstream bytes. The packager checks the exact routed bitstream and ARM reader digests from hardware qualification. The original combined HDL/reader patch is also attached to the release as `qualified-hdl.patch`. [Route and resource receipt](../../reports/v066/fpga-build.json)

## Reproduce the published files

On Linux install Python 3.10+, libfdt, GitHub CLI and the repository's standard firmware packaging dependencies. From the tagged source, download both public FITs into a new work directory. The second FIT supplies the exact routed bitstream and compiled ARM reader. The configuration helper comes from this checkout.

```sh
work=$(mktemp -d)
tag=v0.66-plutoplus-spf-fpga-xyz
stem=plutoplus-spf-fpga-xyz-v066-1r1t-pluto
parent=plutoplus-spf-wideband-fixed-v065-1r1t-pluto.itb
gh release download v0.65-plutoplus-spf-wideband-fixed --repo misko/plutosdr-fw \
    --dir "$work" --pattern "$parent"
gh release download "$tag" --repo misko/plutosdr-fw --dir "$work" \
    --pattern "$stem.*" --pattern artifact.json
python3 -B scripts/v066/package.py --parent "$work/$parent" \
    --from-release "$work/$stem.itb" --output "$work/rebuilt"
for file in "$stem.itb" "$stem.dfu" "$stem.frm" artifact.json; do
    cmp "$work/$file" "$work/rebuilt/$file" || exit 1
done
```

To reproduce the ARM reader with the Buildroot Linaro GCC 7.3.1 hard-float toolchain, use `arm-linux-gnueabihf-gcc -std=c11 -O2 -Wall -Wextra -Werror scripts/v066/bit-rx.c -o bit-rx`. To package from qualified build outputs, replace `--from-release ...` with `--bitstream /path/to/system_top.bit --reader ./bit-rx`. The packager authenticates the parent and both inputs. It produces an ITB, the corresponding USB DFU and FRM, and the digest manifest. [Package verification](../../reports/v066/package-verification.json)
