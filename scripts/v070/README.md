# Pluto+ v0.70 unified firmware

One FIT contains physical 1R1T and 2R2T FPGA configurations. Rev.C Pluto+ boards identified by U-Boot board codes 8 and 9 support both. Each boot loads one FPGA image, its matching device tree and the common Linux kernel and userspace.

| Function | Physical 1R1T | Physical 2R2T |
|---|---|---|
| Raw Fast Lock scan | RX1, one CI16 pair per sample | RX1 or paired RX1/RX2, one or two CI16 pairs per sample |
| Scan targets and dwell | 1–48 ordered slots at 10 MS/s, 20–100 ms valid dwell per slot, plus 20 ms settling | Same |
| Autonomous FPGA XYZ, Code 5 low-15 ID, FULLSAMP D24 ID, lower/upper edge | 60 MS/s on RX1 | Requires switching to 1R1T |
| Native transmit DMA | Physical TX2 | Physical TX1 and TX2 |
| Paired phase capture and tandem gain control | Requires switching to 2R2T | v0.68 paired gateware |

## Select the physical configuration

The default is 1R1T. On the radio, use the following commands between acquisition sessions.

~~~sh
pluto-topology status
pluto-topology select 2r2t
sync && reboot
~~~

After reboot, check `pluto-topology status`. Both `active` and `next` should say `2r2t`. Select `1r1t` and reboot to return to RX1/TX2. The helper verifies its U-Boot write. It follows the board revision detected at startup and checks for the configuration in the FIT being booted. Selecting 1R1T restores the original ADI boot fixups. Older FITs lacking the paired configuration follow their own revision defaults.

Use the companion PPU command on the host to inspect the physical ports, ADC and DAC scan lanes, RFIC and FPGA clock readbacks, and negotiated scan capabilities over Ethernet. A read-only query can show the idle clock. Each recorder verifies the required rate again after configuring the radio. [PPU operator guide](https://github.com/misko/pluto-plus-utils/blob/9ca4e3f01e2174608b54dc4793d5663945546eca/docs/processed-scan-60m.md)

~~~sh
python -m pluto_plus.cli scan capabilities \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d
~~~

## Run a scan

For raw scanning, pass `--rx1-only` in physical 1R1T. In 2R2T, omit this option for paired IQ. Give each IF its valid IQ duration, then verify the resulting capture.

~~~sh
python -m pluto_plus.position_scan_record \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --rx1-only --if-hz 1341000000 --dwell-ms 20 \
  --if-hz 1342000000 --dwell-ms 100 --duration 5 --output raw-visit
python -m pluto_plus.position_scan_verify raw-visit --minimum-sweeps 2
~~~

The raw scanner accepts user-supplied IFs and configures 8 MHz RF bandwidth. On RX1, a 20 ms visit yields 200,000 complex samples, or 800,000 CI16 bytes. A 100 ms visit yields 1,000,000 samples, or 4,000,000 bytes. Paired capture doubles the bytes per visit. IQ starts after the guard. Read the device counters in `visits.bin` and the verifier output for the actual revisit times.

For autonomous decoded results, select 1R1T. This host command alternates XYZ and ID on channel 2, collecting 20 ms and 100 ms of valid signal respectively. One run covers two full sweeps. Each sweep also includes the separate 20 ms guard on each visit.

~~~sh
pluto scan processed \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --target 2:xyz:20 --target 2:id:100 --sweeps 2 --output processed-ch2
pluto scan processed-verify processed-ch2
~~~

The processed scanner sets both receive clocks to 60 MS/s, bypasses decimation and sets the analog RX bandwidth to 56 MHz. Each `CHANNEL:READER:DWELL_MS` selects a center from the firmware's 9.75 GHz LNB frequency plan. For channel 2 the IFs in Hz are 1,341,810,376 for `xyz`, 1,308,476,563 for `id`, 1,209,687,500 for `edge-lower`, and 1,440,312,500 for `edge-upper`. Add `(channel − 2) × 250,000,000 Hz` for channels 1–8. The firmware admits the selected center within 2 Hz for tuner rounding. Use the raw scanner for arbitrary IFs. [Processed scan geometry and readout](../processed_scan/README.md)

`configured.json` records clock, bandwidth and gain readbacks. `records.jsonl` contains the actual IF and hardware coverage for each visit, plus each decoded observation. An ID visit can return both `code5-low15` and `fullsamp-d24`. For a complete XYZ frame require all 64 confidence bits on **each** of X, Y and Z in the same row. An empty, fully covered visit is valid. Check `report.json` for drops, missing coverage and restoration before interpreting the decoded rows. [PPU archive format](https://github.com/misko/pluto-plus-utils/blob/9ca4e3f01e2174608b54dc4793d5663945546eca/docs/processed-scan-60m.md#read-the-archive)

Discovery reports the engineering flag on this release because the ARM daemon uses that flag to enable translated channel centers. Use the firmware version, per-reader channel masks and published qualification report to identify the installed build and its measured coverage.

The weak lower-edge path centers the quantized CIC sample within its bin before despreading, shifts the FFT input by half its sample rate, and maps the selected output bin back to signed physical CFO. A true 0 Hz CFO is searchable. The on-radio serializer accepts nine-bit peak and background scores for a weak lower-edge acquisition and normalizes their difference by 512. The measured fingerprint path retains its scale of 256. [Edge detector and reference vectors](../processed_scan/edge/README.md)

## Reproduce and check the image

Use the v0.66 reference project checked by `stage.py` for the Vivado route. The materializer verifies the source digest of each replaced HDL file. The packager restores the release date and time in the Xilinx file header and verifies the SHA-256 of the entire bitstream. The following host commands assemble the release from the published v0.68 and v0.69 parent FITs, the qualified 1R1T bitstream, and the ARM binaries rebuilt with the Linaro GCC 7.3.1 Buildroot SDK. Set `LIBIIO_SOURCE` to a clean checkout of the libiio revision below. [ARM build script](../processed_scan/build-arm.sh)

~~~sh
python3 scripts/v070/materialize.py "$V066_PROJECT" "$BUILD_DIR"
bash scripts/processed_scan/build/route.sh "$BUILD_DIR" > "$BUILD_DIR/route.log" 2>&1
vivado -mode batch -source scripts/v070/compress-bit.tcl -tclargs \
  "$BUILD_DIR/hdl/projects/pluto/pluto.runs/impl_1/system_top_routed.dcp" "$BUILD_DIR/qualified-compressed.bit"
QUALIFIED_BIT="$BUILD_DIR/qualified-compressed.bit"
gh release download v0.68-plutoplus-spf-variable-dwell --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs
gh release download v0.69-plutoplus-spf-rx1-scan-xyz --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs
V068_ITB=inputs/plutoplus-spf-variable-dwell-v068-2r2t-pluto.itb
V069_ITB=inputs/plutoplus-spf-rx1-scan-xyz-v069-1r1t-pluto.itb
LIBIIO_REVISION=df23217e38484967e1b5314d09726709b25a0c4f
bash scripts/processed_scan/build-arm.sh "$LIBIIO_SOURCE" "$PLUTO_HOST_SDK" "$ARM_OUTPUT" "$LIBIIO_REVISION"
python3 scripts/v070/package.py --public-v069 "$V069_ITB" --paired-itb "$V068_ITB" \
  --lean-bit "$QUALIFIED_BIT" --arm "$ARM_OUTPUT" \
  --gcc "$PLUTO_HOST_SDK/bin/arm-linux-gnueabihf-gcc" --output "$OUTPUT"
SPF_V070_IMAGE_DIR="$OUTPUT" SPF_V070_LEGACY_FITS="$V069_ITB:$V068_ITB" \
  SPF_V070_ARM="$ARM_OUTPUT" SPF_V070_GCC="$PLUTO_HOST_SDK/bin/arm-linux-gnueabihf-gcc" \
  python3 -m unittest discover -s scripts/v070 -v
~~~

The release provides one FIT body as an ITB, a DFU-suffixed image and the FRM used by the radio updater. Verify the published SHA-256 digest of the file you use. The package checks a 14,680,064-byte FIT limit for the qualified first QSPI bank. Vivado applies native Xilinx compression to the 1R1T bitstream from the final routed checkpoint. The FPGA decodes this format during configuration. The standalone processed reader checks the active device tree before opening its FPGA registers. The published v0.70 FPGA predates three-bin CFO refinement. This branch implements refinement and a blind upper-edge search in the 1R1T engineering build. [Engineering receiver details](../processed_scan/edge/README.md#unified-fpga-engineering-build)

To reproduce the package with the shipped 1R1T bitstream, extract image 5 (`fpga@1`) from the verified v0.70 ITB. The package command above checks its SHA-256 before use.

~~~sh
dumpimage -T flat_dt -p 5 -o "$QUALIFIED_BIT" plutoplus-spf-unified-v070-pluto.itb
sha256sum "$QUALIFIED_BIT"
# 4eb0ec2a2bdc8388ceeba8b46914c4b82aba8ceaf77ebe516d4649b18fdde5c4
~~~
