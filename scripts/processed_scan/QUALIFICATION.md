# Development radio measurements, 7 December 2026

Pluto+ serial `104000b29905000e17000800065934759d` ran the engineering SCN1 image from RAM. Its public QSPI firmware is [v0.69](https://github.com/misko/plutosdr-fw/releases/tag/v0.69-plutoplus-spf-rx1-scan-xyz). The cabled source was physical TX2 through 30 dB attenuation and a splitter into RX1. The fixtures were replayed at the nominal IFs of channels 1–8. Testing channel translation this way holds the original waveform and known bits constant.

## Coverage and decoding

RFIC and FPGA read back 60,000,000 complex samples/s in physical 1R1T with a 56 MHz filter and decimation bypass. The main grid used manual RX gain of 40 dB. All 214 visits across 34 trials covered the exact requested native samples, with zero reported drops or full queues. All 32 channel/view combinations returned measurements on their illuminated visits. Six additional observations occurred in overlapping passbands. No observations came from a visit more than 60 MHz from the cabled source. The quiet trial returned zero observations.

| Cabled source | Strict replay trials passed | On-target results | CPU comparison |
|---|---:|---:|---|
| XYZ | 7/9 | 1,164 rows | 419 complete correct triples. All 221,874 compared mask bits agreed. All 1,164 timestamps agreed within one native sample. |
| Shared ID | 8/8 | 1,050 rows | 507 complete marker-confirmed pairs. All 7,860 compared Code 5 and 8,365 compared FULLSAMP decisions agreed. Complete-pair times agreed within two samples. |
| Lower edge | 2/8 | 582 rows | 435 primary and 134 secondary matches. 13 short pilot detections fell outside the frozen full-pilot reference. |
| Upper edge | 8/8 | 439 rows | All matched the primary clock. Maximum timing difference was 13 samples and maximum CFO difference was 198 Hz. |
| TX muted | 1/1 | 0 | No observations throughout all eight covered visits. |

Replay starts and FPGA counter zero are independent. Timing comparisons used one common circular phase per playback across its visits. The independent physical edge-IQ audit below fixed that delay before matching rows.

The 26/34 strict passes reflect two repeatable limits. At gain 40, channels 3 and 8 produced no complete XYZ triples from this waveform. Both channels timed all 142 frames correctly and every compared qualified bit agreed. X bits 11 and 4 were the most frequent erasures. Keep an incomplete mask with its frame. Every channel returned complete marker-confirmed ID pairs.

Two supplemental channel-3 controls recovered complete triples at the same receiver thresholds. Reducing RX gain to 34 dB yielded 9/142 complete triples, and increasing only the transmitter LO by 100 kHz at RX gain 40 yielded 6/142. Channel 8 still returned zero complete triples under those controls, at RX gain 46 dB and with slow AGC. To distinguish a waveform limitation from a decoder mismatch, a separate sealed ADC capture recorded 75 ms of channel-8 science IQ and a contiguous 25 ms endpoint witness. On 57 blindly acquired frames, independent FULLSAMP07 on the 75 ms science window also produced zero complete X words, 57 complete Y and Z words each, and 10,507 correct compared bits with zero disagreements. ADC range was −489 to +456 codes and there was zero clipping. The CPU used the channel-8 IF bounds from its frequency plan for the marker aperture. Running the integrated RTL on those exact ADC bytes produced 56 matched frames and agreed with the CPU on all 10,315 mutually qualified bits. Its best frame had 191/192 qualified bits. On channel 2 slow AGC returned 132 complete XYZ triples and 29 complete marker-confirmed ID pairs in separate acquisitions.

A final channel-8 replay compensated the measured TX-to-RX response with a smooth magnitude correction, using the original UT-02 waveform, fixed 8 dB maximum boost and unchanged receiver thresholds. Training and held-out spectra were computed from separate cycles of the ADC capture, without using bit decisions. On the radio this produced 52 complete correct triples in 141 rows. All 26,844 hardware-qualified bits matched the known source values, including all 26,386 bits also qualified by the CPU on the compensated digital waveform. All 141 timestamps matched the independently recovered source phase. This control demonstrates physical channel-8 operation and the effect of this bench's frequency response. The original 40 dB grid and its pass count remain part of the qualification.

The secondary lower-pilot clock was independently measured in the original 250 MS/s recording. At 19 accepted epochs, held-out pilot symbols matched the independently determined timing and CFO. Its emitter identity remains unknown. The further 13 FPGA detections were within 10 native samples and 131 Hz of four previously recorded weaker secondary epochs. Their early symbols agree with the pilot template and their later symbols fall below the frozen CPU gate. They remain unqualified against the full-pilot reference. The FPGA tests up to 160 symbols per candidate. Users requiring full-pilot confirmation should retain this distinction. For the 569 qualified lower-edge comparisons, maximum absolute timing difference was 16 samples and maximum CFO difference was 416 Hz.

Over 14.312 seconds of valid dwell the grid returned 475,112 bytes of binary results, including coverage receipts. The corresponding native CI16 stream would occupy 3,434,880,000 bytes. There were zero RX IQ bytes in the processed protocol. The result rate averaged 33.2 kB/s of valid dwell for these recordings. A separate diagnostic 100 ms ADC capture was used for an independent fixed-delay timing audit. All 18 offline RTL edge results from this ADC capture matched a source epoch within 11 samples and 299 Hz.

The dense plan alternated 20 and 100 ms across 48 visits and exercised all 32 reader/channel combinations with TX muted. It verified 40 changes of frequency in reused hardware slots. Every visit covered the exact dwell. Guard plus dwell totaled 3.840 s, and elapsed time from first load to final stop was 4.108 s. The difference includes retuning and control overhead.

## Timing, implementation and provenance

The injected edge tests recovered 7 of 8 epochs at each of two independently specified CFO and period settings. Timestamp errors were at most seven native samples and CFO errors at most 21 Hz. Periods fitted over multiple timestamps were 80,002.706 and 79,998.353 samples/slot for commanded periods of 80,003 and 79,998. Edge confidence describes a pilot observation. CFO includes receiver and transmitter frequency error. Clock association requires tracking timing and CFO across multiple measurements.

The final design used 15,644 of 17,600 LUTs, 55 of 60 block RAM tiles and 79 of 80 DSPs on XC7Z010. Worst setup slack was +0.523 ns and worst hold slack was +0.021 ns. All 33,153 routable nets were routed. The full host suite passed 5,104 tests, with 14 optional skips. The acquisition tests additionally exercised the real radio and a local native iiOD fixture.

| Artifact | Identifier |
|---|---|
| Tested volatile image | `v0.69-scn1-ram-45e9f07d1ad1` |
| FIT SHA-256 | `2b55dffbe2fe73ffdac3162c217c36894c0483f367fbcbcfcaa8b3c427217821` |
| USB RAM DFU SHA-256 | `009c19a8f26eb5a1743951f3a6bbb0606e13d2dab66c023c1ec021d991a63b8b` |
| Gateware source | `ed73f8118288d7e815fde6ef06af3e8c0d95b069` |
| iiOD / libiio source | `2f06f2ae58177bdba94f51157eb0329de582076b` |
| PPU implementation | `f812e34` |

The station archive root is `/srv/bulk/leo/research/20261207-processed-60m`. The tested binaries and manifest are in `mixed-drain-image/`. The grid archives are in `hardware-drain/grid/`. Each contains a plan, binary spool, decoded JSONL, configuration readbacks and restoration receipts. `bench/final-grid-report.json` contains the comparative results. `edge/final-grid-audit/results.json` contains the weak-pilot audit. `edge/secondary-clock-audit/reference.json` contains the frozen secondary reference. The operator command and build procedure are documented in the [scan guide](README.md) and [RAM build notes](recorder/README.md).

## Weak lower-edge update, offline qualification

The full 1R1T FPGA design retains XYZ, both ID fields, lower and upper edge pilots, native RX and TX DMA, the paired-gain actuator and the board TDD sequencer. On XC7Z010, Vivado 2022.2 routed all 34,582 nets with zero routing errors. The bitstream used 15,884 LUTs, all 4,400 slices, all 60 RAM tiles and all 80 DSPs. Worst setup and hold slack were +0.696 ns and +0.026 ns. The bitstream SHA-256 is `f43515204b85d3f31c06236a3bdb7da514139373738d1b6170bf67bc18f5bdfe`. The standard compact build selects the medium area directive for detector synthesis. This update was evaluated in RTL replay and implementation tools. The radio measurements above describe the preceding image.

In 146 archived rooftop RX0 visits, the new detector recovered 59 of the 81 visits with a legacy CPU candidate and 18 of the 26 CPU-selected continuing carriers. Of 789 FPGA events, 787 matched the same timing and CFO hypothesis found by an unseeded CPU search. All 65 CPU-empty visits and all 18 negative or wrong-side controls stayed silent. Compact materialized RTL reproduced all 274 standalone replay outputs. The archive with source hashes, all visit decisions, the CPU-seeded diagnostic and Vivado reports is `/srv/bulk/leo/research/20261207-roof20-processed-scan/comparison`. [Lower-edge counting rules and operator details](edge/README.md)
