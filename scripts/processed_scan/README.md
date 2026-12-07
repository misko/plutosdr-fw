# Processed Fast Lock scans on Pluto+ at 60 MS/s

Use physical 1R1T with RX1, a native 60,000,000 complex samples/s and 56 MHz RF bandwidth. The scanner tunes, captures and decodes on the radio. Userspace receives per-visit receipts and decoded observations. The signed CI16 input would occupy 240 MB/s on one receive channel. A complete XYZ observation occupies 156 bytes on the wire, both ID observations together occupy 232 bytes, and an edge observation occupies 128 bytes. At 750 frame slots/s those correspond to 117, 174 and 96 kB/s respectively if every slot produces a result throughout its dwell. Retunes, guards, missed frames and visit receipts affect actual traffic.

In the unified v0.70 package, the 1R1T boot supports autonomous 60 MS/s ID, XYZ and edge visits alongside the 10 MS/s RX1 raw-IQ scanner. Select the reader in the visit plan. PPU checks the radio's advertised reader and channel map before starting. Select the 2R2T boot for paired raw IQ or tandem gain. Earlier v0.69 provided fixed-tuning XYZ and RX1 raw scans in 1R1T, and earlier v0.68 provided paired raw IQ on a separate image. [Unified image and mode selection](../v070/README.md) · [v0.69 receiver compatibility](../rx1_scan_xyz/README.md)

| Reader | Channel-2 receive IF | Measurements |
|---|---:|---|
| `xyz` | 1,341,810,376 Hz | 64 raw bits and an independent qualifier mask for each of X, Y and Z |
| `id` | 1,308,476,563 Hz | Both the marker-checked Code 5 low-15 suffix and the contiguous FULLSAMP D24 16-bit field, with separate masks |
| `edge-lower` | 1,209,687,500 Hz | Lower-pilot timing, mixer-relative CFO, measured inter-frame interval and detector score margin |
| `edge-upper` | 1,440,312,500 Hz | The corresponding upper-pilot measurements |

For channels 1–8 under the 9.75 GHz LNB plan, add `(channel - 2) × 250,000,000 Hz` to the corresponding channel-2 IF. One ID visit can return both ID results. Each other view has its own tuning. A confidence-mask bit of zero marks an undecided bit. Use the marker-confirmation flag with Code 5 and keep the two ID reader names with their results.

[Development-radio measurements and limitations](QUALIFICATION.md)

## Run and inspect

Use the companion PPU CLI. The following plan interleaves all four views on channel 2 and repeats the full sequence twice. Each entry specifies a channel, a reader and milliseconds of valid dwell. The 20 ms settling guard is additional. A plan admits 1–48 ordered targets, 20–100 ms per target and at most 256 visits in total. Duplicate targets can use different dwell times.

~~~sh
pluto scan processed --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
    --target 2:xyz:20 --target 2:id:100 \
    --target 2:edge-lower:100 --target 2:edge-upper:100 \
    --sweeps 2 --gain-mode manual --gain-db 40 --output /tmp/pluto-scan
pluto scan processed-verify /tmp/pluto-scan
~~~

The radio calibrates and recalls RX Fast Lock profiles. A native sample counter timestamps profile load, recall, decoder arm, and coverage end. The FPGA starts fresh for each visit. The host sends one RUN per scan and downloads a bounded binary spool. In the archive, inspect `records.jsonl` alongside the plan, configuration and restoration receipts. The terminal record and the per-visit counts distinguish covered quiet intervals, incomplete captures and dropped results. Per-frame host commands and raw RX downloads are unnecessary.

The timing fields use native samples. A signed CFO includes the transmit and receive references. Where the interval metric is valid, compute stretch in ppm as `1e6 * (period_q16 / (80000 * 65536) - 1)`. Use the lock/reacquisition flags and slip sign when associating successive rows. An unset confidence bit marks an undecided bit. SNR and absolute power are null in this implementation. Compare qualified values only on the intersection of their masks. A full-mask 64-bit X, Y and Z triple must come from one observation to represent one complete frame. The edge detector uses a small Qin-template correlation and a rotated-template control with a coherence test and frequency refinement. The calibrated CPU reference remains useful for comparison. [ID reader](id/README.md) · [Edge estimator and reproducible vectors](edge/README.md) · [FPGA recorder and RAM build](recorder/README.md)

## Build inputs

The ARM scanner can be rebuilt independently from its pinned libiio revision with the parent firmware's Buildroot SDK. Run the script from the firmware repository. It writes a staging tree and a manifest with the ARM binary hashes.

~~~sh
bash scripts/processed_scan/build-arm.sh /path/to/libiio /path/to/buildroot/output/host /tmp/scn1-arm
~~~

The full native-FDD image retains RX and TX DMA, a native sample counter and the separate board AXI TDD sequencer. The transceiver-internal ADI TDD sequencer is compiled out of that image. Use its artifact manifest and hardware qualification report to identify the specific tested image and configurations.
