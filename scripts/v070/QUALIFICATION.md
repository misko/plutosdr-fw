# v0.70 qualification on the development Pluto+

The development radio is `192.168.1.15`, serial `104000b29905000e17000800065934759d`. The cabled fixture drives physical TX2 through a 30 dB attenuator and splitter to RX1 and RX2. The processed 1R1T reader uses RX1. All tests use one station lock and a cumulative RF budget.

## Exact release image

The installed FIT SHA-256 was `5235c6a737095a859ea068a6c141e2c9c93b2b10b8cd067c90c652ee93bd1523`. Both topologies booted in RAM before the PPU Ethernet update. Following installation, the operator removed power twice. The same development serial returned on the same USB port and Ethernet in 2R2T and then 1R1T, with two new Linux boot IDs. Reading the stored FIT through the radio confirmed the same digest on both returns.

| 60 MS/s reader or control | 1R1T RAM | Installed 1R1T after power removal |
| --- | --- | --- |
| XYZ | 18 correct complete triples, 5,364 qualified bits, 0 opposite | 19 correct complete triples, 5,365 qualified bits, 0 opposite |
| Both ID fields | 31 matching complete pairs, 0 wrong completes | 32 matching complete pairs, 0 wrong completes |
| Lower pilot | 36/36 ordinary reference matches | 43/45 ordinary matches, 2 additional matches on the frozen weak list |
| Upper pilot | 31/31 reference matches | 30/30 reference matches |
| TX-off quiet | 0 rows | 0 rows |
| Independent CH3 lower-edge crop | 5 folded observations at −42,725 Hz | 9 folded observations at −42,725 Hz |

The installed lower-edge trial failed its original strict-only grade. The two additional events each fell four native samples from a separately recorded CPU candidate, with CFO errors of 29.26 and 126.43 Hz. Both met the preregistered timing and CFO gates. No unmatched event remained. Every off-target visit stayed empty, both positive visits returned observations and the captures reported zero inconsistent period comparisons.

The separate 10 MS/s ordered raw scans used 20/100 ms windows in both RAM and installed modes. All four scans completed seven windows per IF, with 33,600,000 bytes for RX1 or 67,200,000 bytes for paired RX1/RX2. Archive verification checked the sample geometry, counters, transport and host restoration. These raw scans had no independent RF-frequency signature. The cabled 60 MS/s reader visits provided the signal-specific evidence.

The release campaign's conservative RF time was 926 seconds across 70 reservations and one pre-ledger capture, including failed trials and wall-time overruns. The radio finished in 1R1T with 1R1T queued, TX at −80 dB, the TX LO powered down, both DMA engines idle and station capture automation paused.

## FPGA and userspace regressions

| Regression | Test and result |
| --- | --- |
| Quiet lower-edge detections | The full-reader RAM baseline emitted 108 rows with the transmitter powered down. Replaying an identical recorded quiet ADC block into the earlier and corrected RTL reproduced the failure. The corrected midpoint and spectrum mapping removed the DC artifact. Sixteen noise controls returned zero rows. Weak positive controls at −2441.4, 0 and +2441.4 Hz matched 3, 4 and 3 independent references. |
| Lower-edge sensitivity | The fixed design reproduced the preceding candidate's rows across 274 archived test inputs. Across 146 lower-edge rooftop windows it returned 789 events, 787 of which matched the legacy reference in both time and CFO. Of 26 CPU-qualified windows, 18 met the strict selected-reference criterion. |
| Frame-period arithmetic | A three-slot interval with a one-sample correction could report an error of about 170 native samples on the FPGA during the RAM test. The repaired compact divider passed the exhaustive synthesized-netlist regression for 4,092 admitted input combinations. |
| Folded weak-edge scores | Three FPGA table rows from a cabled roof100-000 replay had peak/runner-up scores 304/77. The prior ARM serializer rejected all three. The corrected native and cross-compiled ARM serializers reproduced the three complete observations, including CRC, as sent by the development radio. Their margins were 443,359 ppm and their CFOs were −42,725 Hz. |
| Implementation | The 1R1T design uses 15,491/17,600 LUTs, 4,399/4,400 slices, 58/60 BRAM tiles and 78/80 DSPs. Routed worst setup slack is +1.258 ns, hold +0.008 ns and pulse width +0.264 ns. The 2R2T configuration reuses the v0.68 bitstream. |

Both lower-edge cabled grades are retained. The strict grade uses the original primary and secondary reference list. The supplementary grade accepts an additional candidate only when its source timing and CFO both match the frozen weak-epoch list within 48 native samples and 1 kHz. The reference includes the source IQ hash. [Reference](lower-cabled-reference.json) · [Scorer](cabled_lower.py)

## Paired metadata capture

Open a fresh network libiio context, verify the radio serial and physical 2R2T topology, enable `cf-ad9361-lpc` scan elements `voltage0` through `voltage3`, and set two kernel buffers. Open an ABI 3 `iio.MetadataBuffer` directly on that context with 65,536 complex samples per receiver per refill and a 65,536-byte metadata capacity. Decode the returned metadata as `RadioMetadataV6` and inspect its tandem state, ownership epoch, gain table and both gain indices. The development gate requests HOLD and AUTO separately and reads 12 refills in each mode. [Executable test](qualify_paths.py)

A legacy host helper that first performed an ordinary PyADI receive and then immediately opened a metadata buffer returned EIO during these bench tests. The fresh-context sequence completed with the same network transport. The separate cabled 2R2T trial used a 100 kHz TX2 DDS tone with −12 dB hardware gain, switching the DAC amplitude between 0.001 and 0.9. Across 230 AUTO refills, the returned events recorded 64 increases and 32 decreases, the two indices stayed equal throughout (38–67), and all fault flags were zero. TX1 stayed muted.

## Firmware storage and recovery

The radio's qualified Ethernet updater can write the first 16 MiB of its flash. The firmware partition begins at 0x200000, leaving 14,680,064 bytes for the FIT. The initial 14,957,001-byte dual-image package passed RAM tests and the updater stopped during preflight. The release uses Vivado's native bitstream compression on the same routed 1R1T design. The resulting FIT is 13,996,405 bytes and both FPGA nodes retain FIT compression `none`. The 2R2T payload, kernel and receiver code are shared with the earlier RAM trials. The original v0.69 installed FIT was verified before the persistent update. The development tests checked that a dual-mode selection followed by a single-mode selection restored the original ADI boot fixups byte for byte.

## Repeating the station checks

The RAM and persistent tests pin the development serial, ETH address and USB port. Each boot directory stores the DUT snapshot and the enrolled SSH host key. The `proc60-rf-budget/v1` ledger is shared across both topologies and every cabled replay. Supply the same ledger for all commands in a campaign. The raw and paired gates use the PPU development Python environment with the metadata-capable libiio bindings.

```sh
python -m scripts.v070.qualify_paths raw --boot "$BOOT" --ledger "$LEDGER" --password "$PASSWORD_FILE"
python -m scripts.v070.qualify_paths paired --boot "$DUAL_BOOT" --ledger "$LEDGER" --password "$PASSWORD_FILE"
python scripts/v070/cabled_lower.py "$SINGLE_BOOT/processed"
python -m scripts.v070.campaign "$LEDGER" --preledger-seconds 40
python scripts/v070/verify_installed.py --image-dir "$IMAGE_DIR" --dual "$COLD_DUAL" --single "$COLD_SINGLE"
```

The pre-ledger charge of 40 seconds covers this particular campaign's initial full-reader raw capture. The folded-score regression replays the first 3,000,000 complex samples of the pinned roof100-000 IQ file on physical TX2 with 2× digital amplitude. Cross-compile the read-only SCN1 table reader for ARM and capture its output immediately after the two visits. Match the FPGA timestamps and scores to the PPU records. [Cabled replay](roof_replay.py) · [Completed-table reader](read_table.c) · [Wire comparison](flash.py)
