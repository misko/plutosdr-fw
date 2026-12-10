# Rev.C receiver source and rebuild

The v0.74 FPGA change applies to the Rev.C 1R1T image. The receiver runs on the native 60 MS/s sample clock. The 1R1T fallback bitstream, the 2R2T bitstream and the board's 13 FIT boot selections come from the unified v0.73 image. The v0.73 development image is identified by its FIT SHA-256 in [pins.json](pins.json). Its receiver sources and implementation inputs accompany the release as independent archives.

[receiver.patch](receiver.patch) is the combined delta from v0.73. It covers the forecast verifier and two-preamble CFO check, stronger confirmation, shared edge and payload arithmetic, repaired unsigned magnitude comparison, first-forecast diagnostic registers and the collision repair. Applied to the previous receiver, it changes five authored HDL files. The pin table records all eleven receiver files for v0.73, engineering RC1 and v0.74; each hash identifies the bytes fed to the synthesis run. The public record layout and radio ABI are retained.

A confirmed blind XYZ or ID frame may arrive after the preceding guided frame finishes extraction but before its table row commits. The new receiver starts native extraction immediately, retains the three symbols in the existing 1,024-sample IQ ring and holds its published metadata until the decoder becomes available. After draining the symbols it waits for the ADC counter to confirm that a full ring of live samples has replenished the history. It accepts one pending frame, counts overflow, and keeps the table's final slot available for the preceding row.

On the commissioned CH4 XYZ and scheduled CH1 ID recordings, the FPGA model preserved all 57 existing rows and recovered the two previously dropped 128-byte rows. Both matched v0.73 on every word. Independent CPU decoding supported the CH4 row timing and agreed on all 73 jointly qualified XYZ bits. The second row supplied an independently confirmed ID frame time and zero qualified ID payload bits.

Two deliberately offset CFO-prior controls (+35 kHz and +55 kHz) on the same held-out window, scan 59 window 14, illustrate the one-frame queue limit. In each replay 65 rows were identical to the reference. The receiver reported the CPU-confirmed blind frame at 64.706 ms (92 FPGA-qualified XYZ bits, 89 jointly qualified bits in agreement) and omitted the next CPU-confirmed blind frame at 66.039 ms (84 reference-qualified bits, 81 jointly qualified bits in agreement). The row count stayed at 66. This is a change in which valid observation is delivered under contention. The two controls use the same IQ recording.

From a release checkout, set `assets` to the absolute path to the downloaded release files. The checks use Python 3.11 or newer, GNU patch, tar and zstd. Verify the published SHA-256 inventory before unpacking. The compressed packaging input is the exact v0.73 FIT used on the development radio. Decompress it with `zstd -dc "$assets/plutoplus-spf-unified-v073-package-input.itb.zst" > v073.itb` and verify its SHA-256 against the pin table before constructing the new FIT.

```bash
repo=$PWD
work=$(mktemp -d)
cd "$work"
mkdir v073 board build
tar -xzf "$assets/plutoplus-spf-unified-v074-receiver-source.tar.gz" -C v073
tar -xzf "$assets/plutoplus-spf-unified-v074-board-inputs.tar.gz" -C board
python3 -B "$repo/scripts/v074/rtl/apply.py" v073 receiver
cp -a receiver/core receiver/wrapper board/
python3 -B "$repo/scripts/v074/rtl/check_board.py" board
```

The board archive contains the frozen XC7Z010-1 board description, placement and timing constraints, top-level synthesis checkpoint, the 20 previously synthesized peripheral IP checkpoints, and IP definitions. The gateware for the new receiver is built from source. The Rev.C VHDL/Verilog adapter from the block design, the TDD timestamp implementation and the unused I²C/SPI error responders belong to this specific board configuration. The patch requires their exact identities. The firmware ancestry uses ADI HDL `145bd47e55d5c5537e0ba49d53cb25a5393f66ba` and Quantulum HDL `364b3dc7e770c3971d1f41a75c00e6cae76e2e6d`. The package manifest identifies the unchanged kernel, device trees and fallback FPGA images.

Source Vivado 2022.2 build 3671981's environment. From the `build` directory, run the two separate Vivado invocations. The first creates the receiver IP checkpoint in the extracted board directory. The second links it into the full FPGA. Use the completed routing reports to verify the new result. The build emits a compressed `processed.bit` inside the board directory. Bitstream container timestamps can vary between builds.

```bash
cd "$work/build"
vivado -mode batch -source "$repo/scripts/v074/rtl/build.tcl" -tclargs synth "$work/board"
vivado -mode batch -source "$repo/scripts/v074/rtl/build.tcl" -tclargs route "$work/board"
```

## Embedded ARM software

Set `buildroot_host` to the Linaro GCC 7.3.1 Buildroot host SDK directory described in the [v0.71 rebuild instructions](../../v071/README.md). The patched scanner daemon is rebuilt from `1cfe3b88ddc91ed4088869386e108dd7f243b574` in the release asset `plutoplus-spf-unified-v074-iiod-source.bundle`. It applies on the publicly tagged libiio commit `3a9bcb15efecad042c4bd376443d541e23322e82`. The shipped shared library comes unchanged from that public commit. Rebuilding the newer source also generates a matching development library; the runtime intentionally retains the earlier library with SHA-256 `0085e49da5dc7866ac35fe87c064ff0b50f625749d7da0a53aaa7660633d1dd8`.

```bash
git clone https://github.com/misko/libiio.git "$work/libiio"
git -C "$work/libiio" bundle verify "$assets/plutoplus-spf-unified-v074-iiod-source.bundle"
git -C "$work/libiio" fetch "$assets/plutoplus-spf-unified-v074-iiod-source.bundle" refs/heads/codex/unified-period-retune
git -C "$work/libiio" checkout --detach 1cfe3b88ddc91ed4088869386e108dd7f243b574
bash "$repo/scripts/processed_scan/build-arm.sh" "$work/libiio" "$buildroot_host" "$work/arm" 1cfe3b88ddc91ed4088869386e108dd7f243b574
sha256sum "$work/arm/stage/usr/sbin/iiod"
```

With the qualified Pluto Buildroot SDK, the ARM daemon SHA-256 is `500e9e8caa3cc47960fb3682e00dd3b14da907dd71b0e7320e158d721521daba`. The shared libiio and the 13 boot selections remain independently verifiable in the release FIT. The ARM build helper includes the metadata provider from firmware source commit `3294365ff44da26b261be4a2ccb241b7896d23ad`. [Public v0.71 firmware release](https://github.com/misko/plutosdr-fw/releases/tag/v0.71-plutoplus-spf-unified)
