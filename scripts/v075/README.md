# Unified Pluto+ v0.75

On Rev.C Pluto+ in physical 1R1T, the FPGA supports fractional edge timing for one carrier per visit at 60 MS/s. A blind lower-edge acquisition can retry using samples halfway between the original coarse grid points after three sweeps. It reuses the fold memory, FFT and native preamble scorer. The second search can first return a qualified frame around 65–67 ms after arm. Use an 80–100 ms science window when you want the retry. The unified FIT includes the paired 2R2T image and all 13 parent boot selections. [Physical mode selection](../v070/README.md)

## Selecting a reader

| Reader | Recorder mode | Output |
| --- | ---: | --- |
| Lower and upper pilots in the normal processed scanner | 3, 4 | Original edge table and CFO |
| Native single-carrier timing, lower | 5 | ETF1 native timing and pilot CFO, with the second blind phase |
| Native single-carrier timing, upper | 6 | ETF1 native timing and pilot CFO |

Ordinary processed scans use the two legacy edge readers through iiOD. The companion collector explicitly arms mode 5 for a sparse lower-edge IQ capture at the chosen channel IF. Configure the RX1 LO, RF bandwidth and gain before arming. The 60 MS/s ADC counter defines the dwell. The recorder has a single owner per visit. The regular scanner and companion take turns. [Sparse witness](witness/README.md) · [Scan targets](../processed_scan/README.md) · [Per-carrier XYZ and ID](../processed_scan/period/README.md)

For direct recorder access on the radio, select physical 1R1T and 60,000,000 samples/s, tune to the pilot IF and complete the settling guard.

1. Verify the capability register at AXI base `0x7c460000` plus `0x8c` returns `0x45544631`. With the recorder idle and disarmed, write mode 5 or 6 at `+0x40` and the window in samples at `+0x44`. A 100 ms window is 6,000,000 samples. Read both back and write zero to the hint count at `+0x54` for blind search.
2. Arm at `+0x04`. Wait for the current generation to seal at `+0x08`. Verify the 64-bit start and end at `+0x20` and `+0x28` span the requested window, the sealed/nonpartial status, zero drops at `+0x10`, zero partial at `+0x34` and a row count at `+0x0c` of at most 96.
3. Read the rows at `+0x4000`. Disarm and restore the previous recorder settings before the next owner runs.

Each little-endian row contains 32 words (128 bytes). Words 0–1 give the native sample count, word 2 the signed pilot CFO in Hz, word 3 flags, word 4 the signed Q12 correction in sample ticks and word 5 the ETF1 signature. For a qualified measurement require flag bit 0, clear overload bit 2 and the expected signature. Bit 3 marks a seeded row. For a fractional arrival relative to capture start, subtract the integer start count before converting to float and add the signed correction divided by 4096. Multiply by 1e9/60e6 to convert to ns. Accuracy depends on the signal and reference.

## Qualification

The selected retry recovered 19/20 archived s058 starts versus 10/20 previously. Across six recordings with correlated arm shifts it added 105 confirmed frames and lost zero. On four fresh cabled starts the FPGA acquired all four versus three when the prior receiver replayed identical ADC data. The rescued start added ten confirmed frames beginning at 67.284 ms in an 80 ms visit. Of 90 rooftop dwells, 89 tables matched byte for byte and one gained ten CPU-associated lower-edge frames. Both additional 12-visit panels matched exactly. All 40 quiet/null controls produced zero rows. The baseline was the preceding FIR-Q5 engineering receiver. The design used all 4,400 slices, 59.5/60 BRAM tiles and 80/80 DSPs. Setup and hold slack were +0.008 and +0.001 ns. [Rebuild and packaging](rtl/README.md)

## Installing

Verify the downloaded files against `SHA256SUMS`. The unified DFU supports USB RAM boot and digest-pinned PPU Ethernet installation. The ITB is the FIT body read back from QSPI. The FRM is for mass-storage update. Use the PPU profile matching the installed source firmware and intended serial. Verify the new FW version, topology and FIT SHA-256 after reboot. [Firmware installation](../../flashing.md)
