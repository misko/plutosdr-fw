# Pluto+ variable-length Fast Lock scan

Use the v0.67 dual-RX image and matching Pluto Plus Utils to scan **1 through 48 ordered IFs** in one device-timed session. Frequencies are integer RX local oscillator settings in Hz. The radio prepares one calibrated AD9361 RX profile per list entry before START, then loads and recalls profiles in its eight physical Fast Lock slots. The stored IQ from each COMPLETE visit contains 200,000 complex CI16 samples per receiver, with a shared RX LO at 10 MS/s and an 8 MHz RX bandwidth. A 20 ms guard after recall precedes each 20 ms valid window. Profile loading, lock and scheduling add time between windows. The host downloads each record and issues one STOP for the session.

## Record and verify

The following host-side command cycles three IFs ordered X, Y, Z from the existing channel-1 high-bit plan for five seconds. Install the pinned PPU companion and its ABI-3 libiio runtime. Run the commands from that environment using a new output directory and the serial of the intended dual-RX radio.

```sh
python -m pluto_plus.position_scan_record \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --output ./three-ifs --duration 5 --gain-db 40 \
  --if-hz 1081328125 --if-hz 1096328125 --if-hz 1111328125

python -m pluto_plus.position_scan_verify ./three-ifs --minimum-sweeps 2
```

Supply one `--if-hz` per list entry. Explicit frequencies select protocol 7 even for an eight- or 24-entry list. Omitting all IF flags selects the existing protocol 6 station plan with 24 entries. Existing v5/v5M eight-frequency clients keep their original wire formats. A v7 client confirms the device capabilities before changing receive settings.

Each visit identifies the sweep, list index, physical slot, slot generation, requested and verified IF, and sample-counter interval. The slot number is `(visit % list_length) % 8`. The stored plan supplies the order and digest recorded with the IQ. Use a long enough duration for the desired number of sweeps, and read the verifier's measured revisit times. The example at three IFs records three distinct observation times. Satellite identification, X/Y/Z decoding and interpretation require separate evidence from the signal. Generic IF lists use numerical target labels.

This firmware runs the raw-IQ scanner in physical 2R2T. The v0.66 60 MS/s 1R1T FPGA XYZ decoder has its own fixed-tuning image. [v0.66 operator guide](../v066/README.md)
