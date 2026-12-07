# Pluto+ v0.69 · RX1 scanning and fixed 60 MS/s FPGA XYZ

The v0.69 image boots the Pluto+ in physical 1R1T, with RX1 and TX2 selected. The same boot supports a 10 MS/s raw-IQ scan and a 60 MS/s fixed-tuning FPGA XYZ acquisition. Finish the current scan or stop the XYZ recorder before starting another operation. Both operations own the same RX LO and sample clock.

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

## Build the release images

Use the two released ITBs and the libiio revision pinned in [arm.json](arm.json). Use the matching Linaro ARM hard-float Buildroot SDK. Buildroot supplies the Linaro GCC 7.3.1 toolchain. The firmware checkout must contain metadata commit `3294365ff44da26b261be4a2ccb241b7896d23ad`, used by the ARM build script. The packager verifies the parent FIT hashes and the resulting FPGA, device trees, kernel and ARM executables.

```bash
gh release download v0.66-plutoplus-spf-fpga-xyz --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs
gh release download v0.68-plutoplus-spf-variable-dwell --repo misko/plutosdr-fw --pattern '*.itb' --dir inputs

bash scripts/rx1_scan_xyz/build-arm.sh ../libiio "$PLUTO_HOST_SDK" build/rx1-arm
python3 scripts/rx1_scan_xyz/package.py \
  --xyz-itb inputs/plutoplus-spf-fpga-xyz-v066-1r1t-pluto.itb \
  --scan-itb inputs/plutoplus-spf-variable-dwell-v068-2r2t-pluto.itb \
  --stage build/rx1-arm/stage --output build/rx1-candidate

python3 scripts/rx1_scan_xyz/release.py \
  --candidate build/rx1-candidate --output build/v069-release
python3 -m unittest discover -s scripts/rx1_scan_xyz -v
```

The release packager checks the complete candidate FIT and manifest, changes the `device-fw` line in `/opt/VERSIONS`, and emits one FIT in ITB, DFU and FRM containers. The release manifest binds all three SHA-256 digests. Use the v0.69 DFU for RAM qualification and the same payload for persistent installation.

## Qualify and install on the development radio

The lab transition script expects development radio `192.168.1.15`, serial `104000b29905000e17000800065934759d`, its USB connection, a private pinned LAN known-hosts file, its password file, the ABI-3 PPU environment and the exact v0.68 dual-RX firmware in flash. It checks the installed FIT and physical topology before changing the radio. Stop automated collection for the bench session.

```bash
args=(--image-dir build/v069-release --hardware-root "$EVIDENCE"
      --known-hosts "$LAN_KNOWN_HOSTS" --password-file "$PPU_PASSWORD_FILE")
python3 scripts/rx1_scan_xyz/deploy.py ram "${args[@]}" --execute
```

On the returned RAM boot, record mixed-dwell RX1 IQ and run the known 60 MS/s fields-only XYZ replay. Save the boot ID, exact image hashes, capture and replay results and hashed supporting evidence in `$EVIDENCE/ram-qualification.json`. The flash check validates that record against the returned RAM boot. The `qspi` operation reboots to the previous persistent v0.68 image for its identity and protected-partition checks. Plan commands omit `--execute` and use separate evidence directories.

```bash
python3 scripts/rx1_scan_xyz/deploy.py qspi "${args[@]}" --execute
python3 scripts/rx1_scan_xyz/deploy.py flash "${args[@]}"
python3 scripts/rx1_scan_xyz/deploy.py flash "${args[@]}" --execute
```

After flashing, repeat the RX1 scan and XYZ replay, restore the radio to idle, and run `python3 scripts/rx1_scan_xyz/deploy.py postflight "${args[@]}" --execute` to check the installed FIT, the USB and LAN identities, the muted transmit path and the absence of an active scan owner.
