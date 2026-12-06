# Pluto+ variable-length Fast Lock scan

The v0.67 physical **2R2T** firmware scans **1 through 48 ordered IFs**. Supply integer RX local oscillator settings in Hz, from 70 MHz through 6 GHz. Both receivers share the LO and record the same IF at the same time. Before starting, the host prepares one calibrated AD9361 profile per list entry. The radio then repeats the list autonomously and the host drains the results until STOP.

| Per visit | Setting |
|---|---|
| RX0 and RX1 | 10 MS/s each, 8 MHz analog bandwidth |
| Timing | 20 ms guard after recall, then 20 ms of valid IQ |
| COMPLETE payload | 200,000 complex CI16 samples per receiver, 1,600,000 bytes total |
| Revisit lower bound | 40 ms × list length. At 21 IFs this is 840 ms, at 48 IFs it is 1.92 s. Loading, locking and scheduling add time. |

The v0.66 physical 1R1T image provides the fixed-tuning 60 MS/s FPGA XYZ decoder. This v0.67 image uses the v0.64 dual-RX FPGA design and returns raw IQ. [v0.66 operator guide](../v066/README.md)

## Install the released image

On a compatible Pluto+, verify the release checksums, identify the USB mass-storage volume by radio serial, and copy the v0.67 2R2T FRM to that volume as `pluto.frm`. Sync, safely eject, and verify the returned firmware version and both RX lanes. The development-bench network installer binds the exact source image, target serial and qualification evidence for `.15`. General PPU network installation requires a reviewed v0.67 flash profile for the intended source and target layouts. [USB installation procedure](../../flashing.md#identify-and-mount-one-radio)

## Record and verify

Use the Pluto Plus Utils revision in `sources.json` with the ABI-3 native capture runtime. The example visits the three channel-1 IFs in X, Y, Z order on the development radio. Choose a new local output directory for each run. [Source pins](sources.json) · [PPU runtime installation](https://github.com/misko/pluto-plus-utils/blob/8c176ed09fb8031026dd67efea43af774dab57dc/docs/METADATA_CAPTURE_RUNTIME.md)

```sh
python -m pluto_plus.position_scan_record \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --output ./three-ifs --duration 5 --gain-db 40 \
  --if-hz 1081328125 --if-hz 1096328125 --if-hz 1111328125

python -m pluto_plus.position_scan_verify ./three-ifs --minimum-sweeps 2
```

Each `--if-hz` adds a list entry and explicitly selects protocol 7, including at lengths 8 and 24. Omitting the IF flags selects the original protocol 6 station plan with 24 entries. Existing v5/v5M clients use their original eight-frequency wire formats. PPU checks `SCANCAPS7` and the kernel profile-bank capability before programming a variable plan.

The AD9361 has eight physical slots. For zero-based visit `v` and list length `N`, the target is `v % N`, the slot is `(v % N) % 8`, and the sweep is `v // N`. Up to eight profiles stay resident. Longer lists replace the contents of a slot when needed and increment its generation on each replacement. Protocol 7 carries the active count in its 2,080-byte setup and each 232-byte visit receipt. Its two-part eligibility mask covers all 48 logical targets. [Wire layout](https://github.com/misko/libiio/blob/9bc40eefac6fc8a516886151db05b6ad84abd68d/doc/variable-scan-v7.md)

Keep `plan.json`, `setup.bin`, `visits.bin` (receipts and interleaved IQ), `iq-hashes.jsonl` and `capture.json` together. The offline verifier rereads the archive, checks slot generations, counter intervals, IQ hashes and terminal accounting, and reports measured revisit times. Each IF has its own observation interval. Matching satellite frames or decoding XYZ requires separate signal analysis. The cabled bench procedure grades a known TX2 tone in saved samples from both receivers. [Bench qualification](qualify.py)

## Reproduce the images

Run from the firmware release checkout with Python 3, GNU binutils (`readelf`), GitHub CLI and `tar`. The following downloads the published v0.64 dual-RX DFU and the v0.67 build components, repacks the FIT, DFU and FRM into a fresh directory, and compares their hash inventory against the release. The packager enforces a pinned parent SHA-256 and a separate hash for each replaced component. The release retains the parent's FPGA bitstream and device trees.

```sh
tag=v0.67-plutoplus-spf-variable-scan
parent=v0.64-plutoplus-spf-position-scan
work=$(mktemp -d)
gh release download "$parent" --repo misko/plutosdr-fw --dir "$work" \
  --pattern plutoplus-spf-position-scan-v064-pluto.dfu
gh release download "$tag" --repo misko/plutosdr-fw --dir "$work" \
  --pattern variable-scan-build-inputs.tar.gz --pattern artifact.json \
  --pattern sources.json --pattern kernel.config --pattern daemon-build.sh
tar -xzf "$work/variable-scan-build-inputs.tar.gz" -C "$work"
cmp scripts/v067/sources.json "$work/sources.json"
python3 scripts/v067/package.py \
  --parent "$work/plutoplus-spf-position-scan-v064-pluto.dfu" \
  --sources "$work/sources.json" --kernel "$work/zImage" \
  --iiod "$work/iiod" --libiio "$work/libiio.so.0.25" --output "$work/rebuilt"
cmp "$work/artifact.json" "$work/rebuilt/artifact.json"
python3 -m unittest discover -s scripts/v067
```

To compile the components from source, use the same `work` directory, `jq`, Git, CMake and a prepared Pluto Buildroot SDK. Set `PLUTO_HOST_SDK` to the absolute path of the firmware's Buildroot `output/host` containing Linaro ARM hard-float GCC 7.3.1 (2018.05), the CMake toolchain file, target libraries and ADI headers. The external metadata source supplies the iiOD sampler. The kernel includes the AD9361 driver.

```sh
git clone --no-checkout --filter=blob:none https://github.com/misko/plutosdr-linux.git "$work/linux"
git -C "$work/linux" checkout --detach "$(jq -r .linux "$work/sources.json")"
git clone --no-checkout https://github.com/misko/libiio.git "$work/libiio"
git -C "$work/libiio" checkout --detach "$(jq -r .libiio "$work/sources.json")"
git clone --depth=1 --branch iio-throughput-sampler-wake-v5-source/metadata-v1 \
  https://github.com/misko/plutosdr-fw.git "$work/metadata"
test "$(git -C "$work/metadata" rev-parse HEAD)" = 3294365ff44da26b261be4a2ccb241b7896d23ad
mkdir "$work/kbuild"
cp "$work/kernel.config" "$work/kbuild/.config"
export ARCH=arm CROSS_COMPILE="${PLUTO_HOST_SDK:?Set PLUTO_HOST_SDK}/bin/arm-linux-gnueabihf-"
export KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=plutoplus KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='Sun Dec 06 00:00:00 UTC 2026' LOCALVERSION=-v067-variable-scan
make -C "$work/linux" O="$work/kbuild" olddefconfig
make -C "$work/linux" O="$work/kbuild" -j8 zImage modules
bash "$work/daemon-build.sh" arm "$work/libiio" "$work/metadata" "$PLUTO_HOST_SDK" "$work/arm"
cmp "$work/zImage" "$work/kbuild/arch/arm/boot/zImage"
cmp "$work/iiod" "$work/arm/stage/usr/sbin/iiod"
cmp "$work/libiio.so.0.25" "$work/arm/stage/usr/lib/libiio.so.0.25"
```

## Repeat the bench qualification

Run the phase command with the release's PPU source and ABI-3 native runtime. Use the documented cabled TX2 fixture on the development serial. The output directory retains per-target plans, IQ, hashes and restoration receipts. Set `TMPDIR` to fast local storage with room for at least one complete scan archive. The recorder flushes its temporary archive, closes the fixture, then copies the data to the evidence directory.

```sh
python scripts/v067/campaign.py ram --hardware-root ./hardware --artifact ./artifact.json
# Following persistent installation and the matching USB/LAN return
python scripts/v067/campaign.py flash --hardware-root ./hardware --artifact ./artifact.json
```

The `ram` and `flash` phase names label the acquisition. The deployment helper separately binds the boot and the persistent FIT readback to the release hash. [Bench results and example IQ](../../reports/v067/README.md) · [Firmware installation](../../flashing.md)
