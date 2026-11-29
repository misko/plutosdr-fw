# v0.65 persistent 1R1T qualification

Development radio **192.168.1.15**, serial `104000b29905000e17000800065934759d`, was flashed through the guarded PPU LAN updater and rebooted from QSPI into **v0.65 physical 1R1T**. Fresh 60 MS/s finite-DDR captures passed in manual gain and slow-attack AGC. Radio .20 was untouched and automated RF capture remains paused.

The persistent 1R1T FIT/DFU contains the **exact bytes previously qualified in RAM**. Promotion adds distinct filenames and a flashable FRM; the kernel and FPGA are unchanged. This supplements the [historical RAM results](results.md), whose restoration proof and closed collection ledger remain intact.

| Postflash case | Two-frame payload | Extra witness | CW SNR in 10 kHz | Clipped samples |
| --- | ---: | ---: | ---: | ---: |
| 50 MS/s manual prerequisite | 2.5 million samples / 10 MB / 50 ms | None | Not measured | 0 |
| 60 MS/s manual, gain 40 dB | 3 million samples / 12 MB / 50 ms | 1.5 million samples / 6 MB / 25 ms | 54.63 dB | 0 |
| 60 MS/s slow AGC | 3 million samples / 12 MB / 50 ms | 1.5 million samples / 6 MB / 25 ms | 58.24 dB | 0 |

The requested IF was **1,342,343,750 Hz**, with **56 MHz RF bandwidth** at 60 MS/s. Saved readback proves matching RFIC/RXSAMP and FPGA rates, RX FIR disabled, FPGA decimation bypassed and physical RX0 I/Q in signed-12 little-endian CI16. Independent verifiers reopen native IQ, hashes and CRC-protected sealed metadata. The payload exclusive-end counters equal the next witness start: **3,184,870,596** in manual mode and **3,340,554,522** with slow AGC. Per-frame DMA overflow observations passed. The diagnostic witness frame itself has no successor, and latch observations are not cumulative overflow history.

Separate CW captures used the confirmed **TX2 → 30 dB attenuation → splitter → RX1/RX2** fixture, DDS scale 0.25 and TX gain −30 dB. Both measured the expected **+500 kHz** tone without clipping. Cleanup muted all DDS oscillators and restored receiver settings. The radio remains flashed in 1R1T; standby returns to inherited boot defaults of **30.72 MS/s, 18 MHz bandwidth and 2.4 GHz LO**, with buffers closed. Captures apply the verified 60 MS/s configuration explicitly.

The new authorized campaign ran **18:52:44.251–18:52:53.398 PST on November 28, 2026**. Five attempts passed, reserving **0.30 seconds** of IQ acquisition; the complete driver took **9.55 seconds**, within the 30-minute cap. Its ledger is closed. No further RF collection was used for release preparation.

## Persistent integrity

PPU backed up protected regions and the exact v0.64 rollback FIT before dispatch. Updater completion, QSPI readback, protected-region verification and software reboot passed. Serial-bound USB and LAN snapshots attest the same returned boot, topology and binary hashes. A physical power cycle was not performed.

- Bootloader **mtd0** and NVM **mtd2** are unchanged.
- All **61 decoded U-Boot keys** match except the expected `fit_size`: **C3905F → C393B7**. Topology-setting keys are unchanged.
- The firmware partition changed; its FIT prefix was verified after reboot and again after capture: `9e76e90de7ef50c07663677f438334dea8dd554088e31d435c2b8eeed991c13b`.
- Flashed DFU: `26e2b00587d982ba4e31c7b75b312126e32c1079d5ac54fbfadd0023533a3bd5`.
- Device libiio/iiOD source: `927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca`.

Offline checks passed **64 v0.65 Python tests** and **27 native C executables**. Protected PR checks additionally cover source closure, counter/DDR regressions, legacy scanner behavior, gadgets, RTL and offline release oracles. Exact check identities and merged-source bindings are retained in the release packet.

## Evidence and limitations

[Machine-readable qualification](persistent-qualification.json) hashes **51 evidence files**. The [permanent evidence directory](/srv/bulk/leo/wideband-fixed-v065-persistent/evidence) contains **70,000,000 IQ bytes**, metadata, deployment receipts and the reproducible capture driver. [Deployment commands](../../scripts/v065/README.md) describe the guarded workflow. Credentials, host pins and raw protected-region recovery backups are excluded from public assets; the local recovery bundle is retained.

The earlier matched-tone sweep on identical firmware bytes measured **49.68 MHz relative −3 dB width** at 60 MS/s / 56 MHz, with 1 MHz edge brackets and a **conditional** 48 MHz result. Postflash CW verifies the center signal path; the full edge sweep was not repeated. The reference assumption is stable central RX response as its LO changes; there is no independent external source-power calibration. The 50 MS/s / 50 MHz configuration measured 39.53 MHz and failed that bandwidth goal.

No live Starlink/LNB feed was present, so same-frame XYZ decoding remains untested. High-rate hopping and sustained high-rate Ethernet remain follow-ups. Use the explicitly named **1R1T** asset for this qualified path. Generic main full-build **2R2T** outputs retain a separate topology and qualification scope.
