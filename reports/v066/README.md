# v0.66 hardware qualification

The Pluto+ FPGA synchronizes at 60 MS/s, estimates CFO and elapsed frame periods, and extracts, FFTs and qualifies the X, Y and Z fields. Each complete field triple requires 192 qualified bits in a single frame. Qualification used the physical RX1/TX2 cabled path on the development Pluto+. The release profile, IF placement, manual gain and finite recorder operation are documented in the [operator guide](../../scripts/v066/README.md).

## Ten recordings on the qualified FPGA

The FPGA bitstream with SHA-256 `efc54cf63e5ee0b3daba47f16bbca189df032086ef2a0d03c0a9fbe10d032b38` was exercised in a RAM prototype across ten one-second recordings and compared with the production FULLSAMP07 bounded CPU reader on the same received IQ. The release contains this exact routed FPGA. There were 200 physical capture gates. After deduplicating repeated source frames, the FPGA locked 2,456 times and the CPU 2,404 times, with 2,331 common frame starts.

| Measurement | FPGA | CPU | Both |
|---|---:|---:|---:|
| Qualified bit decisions on distinct paired frames | 227,862 | 239,503 | 213,105 |
| Complete XYZ triples on distinct paired frames | 0 | 0 | 0 |
| Complete source-correct XYZ triples on the zero-offset cabled control (440 paired observations) | 295 | 252 | 220 |

All 213,105 jointly qualified decisions on distinct paired recording frames agreed. Counting every physical observation including repeats gave 14 opposite signs among 258,311 jointly qualified bits. On the most difficult recording, replaying the identical ADC samples through the old and new timing logic increased FPGA-qualified bits from 5,249 to 11,800 across the same 123 CPU-matched events. The new period estimator carried measured frame drift across missed slots. [Distinct results by recording](all-unique.csv) · [All physical observations](all-physical.csv) · [Cabled controls](controls.csv)

## Final release image on the radio

The release DFU booted in RAM on the development radio. Its installed tools selected physical RX1 in 1R1T, read back the 1,341,810,376 Hz IF, 56 MHz analog bandwidth, 40 dB manual gain and 60 MS/s at both the RFIC and FPGA, then acquired records without per-frame host commands. Comparisons use starts with complete analysis apertures in the saved IQ and a ±16-sample pairing tolerance.

| Cabled replay | FPGA / CPU locks | Paired | Jointly qualified bits | Opposite | Complete FPGA / CPU / same-frame source matches |
|---|---:|---:|---:|---:|---:|
| Known XYZ, zero added offset | 40 / 41 | 40 | 7,659 | 0 | 25 / 28 / 21 |
| Difficult recording, segment 16 | 27 / 30 | 27 | 2,449 | 0 | 0 / 0 / 0 |

Both IQ streams were counter-continuous and unclipped. A separate values-and-masks-only capture returned 40 records (1,920 bytes), including 35 complete source-correct triples. It ran with RX IQ DMA off. The release DFU, ITB and persistent FRM contain the same FIT. Persistent installation of this release was not exercised. [Final radio verification](radio-verification.json) · [Container comparison](package-verification.json) · [FPGA route and resources](fpga-build.json)

The development radio returned to its original v0.65 physical 2R2T session. Its RF settings, boot environment and all four flash partition hashes matched the initial readbacks. Both DMA buffers were idle, the TX LO was powered down and automated capture remained paused.
