# SCN1 native visit recorder

SCN1 shares the BIT1 FFT, corrected timing, CFO and processor register aperture at 0x7c460000. The sample gate advances on native RX I/Q and stops accepting IQ at the requested deadline even when the CPU is delayed. At 60 MS/s, a 20–100 ms visit spans 1,200,000–6,000,000 samples. A full table seals early and sets the full flag. At a natural deadline the radio freezes the input history and finishes arithmetic and serialization for observations supported by that window. The exclusive end counter remains the last native exposure boundary. Frames crossing either window edge are excluded. Explicit early STOP or a stalled in-window result sets the partial flag. The bounded drain permits up to 131,072 processing-clock cycles. Reads expose only complete frozen rows.

| Offset | Access | Meaning |
|---|---|---|
| 0x00–0x34 | Existing BIT1 | Control, status, count, drops, frozen native timestamps and partial flag |
| 0x38 | R | SCN1 magic 0x53434e31 |
| 0x3c | R | Compiled readers, XYZ 1, Code5 2, D24 4, edge 8 |
| 0x40 | R/W idle | Mode 0 legacy, 1 XYZ, 2 shared ID, 3 lower edge, 4 upper edge |
| 0x44 | R/W idle | Native complex samples in a processed visit |
| 0x48, 0x4c | R | Extended capacity 96 rows, stride 32 words |
| 0x50 | R | Mode of the last acquisition, latched at arm |
| 0x1000 | R | Legacy frozen rows, 40 × 16 words |
| 0x4000 | R | Processed frozen rows, 96 × 32 words |

SCN1 reports measured period, skipped slots and signed timing displacement on XYZ and ID once the native tracker supplies two qualifying timestamps. For a gap of one through four slots, period is their mean spacing in Q16 native ticks. Lock acquisition, invalid spans and signed slips outside ±511 suppress these metrics. The shared tracker resets for each tune. A result's current IQ support includes 256 native samples before its corrected start and ends at offset 792 exclusive. Edge support runs from the measured start through offset 42,240 exclusive. The daemon converts signed CFO, masked bits and qualified edge observations into the public processed-scan records. The legacy reader takes the same radio lease as the daemon to prevent simultaneous table access.

## Reproduce a RAM build

The incremental flow starts from the qualified v0.66 Vivado 2022.2 project. It verifies the parent bitstream, routed checkpoint, receiver checkpoint and RTL before cloning the project. Run from the firmware repository root on the development build host. The following paths refer to archived build inputs.

```bash
base=/srv/bulk/leo/research/20261206-radio15-cfo-ten/build/period-work
campaign=/srv/bulk/leo/research/20261207-processed-60m
project=$campaign/new-build
builder=scripts/processed_scan/build
python3 -B scripts/processed_scan/recorder/test.py
python3 -B "$builder/stage.py" "$base" "$project"
python3 -B "$builder/materialize.py" "$project" --adi-single --native-fdd --compact-rom
python3 -B scripts/v066/tests/check.py "$project/core"
"$builder/route.sh" "$project" >"$project/route.log" 2>&1
arm_out=$campaign/new-arm
sdk=/home/mouse9911/gits/plutosdr-fw/buildroot/output/host
bash scripts/processed_scan/build-arm.sh /path/to/pinned/libiio "$sdk" "$arm_out"
parent=/home/mouse9911/.codex/worktrees/rx1-scan-xyz/firmware/build/rx1-scan-xyz/v069-release/plutoplus-spf-rx1-scan-xyz-v069-1r1t-pluto.itb
python3 -B "$builder/package.py" --parent "$parent" --project "$project" \
    --arm "$arm_out" --gcc "$sdk/bin/arm-linux-gnueabihf-gcc" \
    --output "$campaign/new-ram-image"
```

The mixed-reader profile uses the ADI native one-channel datapath and FDD sample-valid flow. Its transceiver-internal legacy TDD sequencer is disabled. The separate board AXI TDD sequencer, native RX and TX DMAs, hardware counter, timestamped TX synchronization and RFIC gain modes are retained. The artifact manifest records both TDD settings, actual compiled reader inventory, software source, clock-domain checks and exact FIT/DFU hashes. RAM builds use the v0.69 kernel and all three physical RX1/TX2 device trees. The ARM build manifest identifies which engineering reader/channel masks are admitted for bench qualification.
