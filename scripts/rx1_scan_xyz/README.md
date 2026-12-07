# RX1 raw-IQ scanning and 60 MS/s FPGA XYZ

This RAM candidate boots the Pluto+ in physical 1R1T, with RX1 and TX2 selected. The same boot supports a 10 MS/s raw-IQ scan and a 60 MS/s fixed-tuning FPGA XYZ acquisition. Finish the current scan or stop the XYZ recorder before starting another operation. Both operations own the same RX LO and sample clock.

## Record raw IQ

Use the companion Pluto Plus Utils revision `15417c3` on `codex/rx1-scan-xyz` with the ABI-3 host runtime. Pass `--rx1-only` to record one CI16 I/Q pair per sample. The client negotiates single-RX support before configuring the receiver. On the dual-RX scanner the default remains both receivers. Existing dual-RX archives retain their original byte layout.

```bash
python -m pluto_plus.position_scan_record \
  --uri ip:192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --output ./scan-rx1 --duration 3 --gain-db 40 --rx1-only \
  --if-hz 1341000000 --dwell-ms 20 \
  --if-hz 1342000000 --dwell-ms 100 \
  --if-hz 1343500000 --dwell-ms 37 \
  --if-hz 1341000000 --dwell-ms 100
python -m pluto_plus.position_scan_verify ./scan-rx1 --minimum-sweeps 2
```

The scanner accepts 1–48 IF entries, including repeated frequencies. Each visit has a separate 20 ms settling guard and 20–100 ms of valid IQ. With a single receiver at 10 MS/s, a 20 ms visit contains 200,000 complex samples (800,000 bytes), and a 100 ms visit contains 1,000,000 complex samples (4,000,000 bytes). The analog RX bandwidth is 8 MHz. A single dwell argument applies to all entries. Omit dwell for a uniform 20 ms.

## Decode XYZ at a fixed IF

After the scan drains and restores the radio, run the following on the radio. The three word/mask pairs for each frame occupy 48 bytes. The FPGA holds up to 40 records.

```sh
xyz-configure --channel 2 --if-hz 1341810376 --bandwidth-hz 56000000 --gain-db 40
bit-rx arm
sleep 1
bit-rx stop-fields > /tmp/xyz.fields
```

Read the binary file on the host with `python scripts/v066/read_fields.py xyz.fields`. This path runs at 60 MS/s and uses fixed channel-2 digital symbol geometry. Start the next raw scan through the same recorder. [XYZ receiver guide](../v066/README.md)

## Receiver compatibility

| Operation | Single-RX behavior |
|---|---|
| Adaptive scan v1/v2 | Negotiates RX1. Each complex CI16 sample takes four bytes. |
| Eight-frequency continuous scan v5 | Select RX mask 1. The operation advertises the rates available to the client. |
| Fixed or variable dwell with 1–48 IFs | Use the v8 RX1 recorder above. Uniform 20 ms dwell also covers the earlier fixed-window schedules. |
| Paired phase, dual-stream IQ and tandem gain telemetry | Require the two physical receiver inputs of a 2R2T image. |
| Legacy v4 fixed dwell | The legacy protocol requires dual RX. The current PPU has no v4 recorder. |

The single-RX image returns an unsupported-operation error for the original dual-only v3, v4, v6, v7 and v8 capability queries. The single-RX v8 query uses `SCANCAPS8RX1`. A client that expects two receivers can therefore detect the mismatch before tuning.

## Build the RAM image

Use the two released ITBs and the libiio revision pinned in [arm.json](arm.json). Use the matching Linaro ARM hard-float Buildroot SDK. The packager verifies the parent FIT hashes and the resulting FPGA, device trees, kernel and ARM executables.

```bash
gh release download v0.66-plutoplus-spf-fpga-xyz --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs
gh release download v0.68-plutoplus-spf-variable-dwell --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs

bash scripts/rx1_scan_xyz/build-arm.sh ../libiio "$PLUTO_HOST_SDK" build/rx1-arm
python3 scripts/rx1_scan_xyz/package.py \
  --xyz-itb inputs/plutoplus-spf-fpga-xyz-v066-1r1t-pluto.itb \
  --scan-itb inputs/plutoplus-spf-variable-dwell-v068-2r2t-pluto.itb \
  --stage build/rx1-arm/stage --output build/rx1-candidate
```

The DFU is for a volatile RAM boot. Check the candidate's `artifact.json` against the image and use the returned radio identity, installed helper hashes, and physical RX layout to attest the boot.
