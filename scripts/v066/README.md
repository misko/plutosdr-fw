# Pluto+ FPGA XYZ receiver · v0.66

The Pluto+ receives the downconverter IF on **physical RX1**. The FPGA locks to one frame train, tracks carrier offset and frame period, and returns three 64-bit XYZ words with per-bit confidence masks. The qualified profile is **Starlink channel 2, 1,341,810,376 Hz IF, 56 MHz RX RF bandwidth and 60 MS/s complex**.

## Get the image and tools

The tag contains the host-side fields reader. The release supplies the prebuilt 1R1T firmware. From a Linux host with GitHub CLI, Git and jq, download both and verify the firmware hashes against the release manifest. [v0.66 release](https://github.com/misko/plutosdr-fw/releases/tag/v0.66-plutoplus-spf-fpga-xyz)

```sh
tag=v0.66-plutoplus-spf-fpga-xyz
gh repo clone misko/plutosdr-fw pluto-xyz-v066 -- --branch "$tag" --depth 1
cd pluto-xyz-v066
stem=plutoplus-spf-fpga-xyz-v066-1r1t-pluto
gh release download "$tag" --repo misko/plutosdr-fw --dir release-v066 \
    --pattern "$stem.dfu" --pattern "$stem.frm" --pattern artifact.json
(cd release-v066 && jq -er --arg stem "$stem" \
    '($stem + ".dfu", $stem + ".frm") as $f | .files[$f].sha256 + "  " + $f' \
    artifact.json | sha256sum -c -)
```

### Reversible USB RAM boot

The `.dfu` asset runs from RAM. Stop captures and replay first. The example targets the bench radio and checks its serial through both USB and SSH. Set `usb_port` to the physical USB path shown on your host for this device. Once both serials match, the first command group reboots that radio into **RAM DFU**.

```sh
radio=root@192.168.1.15
serial=104000b29905000e17000800065934759d
usb_port=5-1
test "$(cat "/sys/bus/usb/devices/$usb_port/serial")" = "$serial" &&
    ssh "$radio" sh -s -- "$serial" <<'RADIO'
set -eu
test "$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)" = "$1"
/bin/sync
/usr/sbin/device_reboot ram
RADIO
```

Wait for USB to re-enumerate. The second command group verifies the two alternate names exposed by the Pluto+ RAM bootloader, downloads the image on the selected port and detaches into the new firmware. A power cycle after a RAM boot returns to the previous flash image.

```sh
(
    set -eu
    alts=$(sudo dfu-util -p "$usb_port" -d 0456:b673,0456:b674 -l |
        sed -n 's/.*alt=[0-9]*, name="\([^"]*\)".*/\1/p' | LC_ALL=C sort)
    test "$alts" = "$(printf '%s\n' dummy.dfu firmware.dfu)" || {
        echo "Expected Pluto RAM DFU on USB port $usb_port" >&2
        exit 1
    }
    sudo dfu-util -p "$usb_port" -d 0456:b673,0456:b674 -a firmware.dfu -D "release-v066/$stem.dfu"
    sudo dfu-util -p "$usb_port" -d 0456:b673,0456:b674 -a firmware.dfu -e
)
```

### Persistent USB installation

The `.frm` asset wraps the same firmware for the Pluto+ USB mass-storage updater. For an authorized persistent installation, set `frm_image="$PWD/release-v066/$stem.frm"`, identify the intended Pluto volume by serial, copy that file to its root as `pluto.frm`, and safely eject. The updater writes the firmware partition and reboots the radio. See the release notes for the qualification scope before choosing persistent installation. Stock PPU's LAN installer requires an exact release profile. The v0.65 deployment wrapper is pinned to the older image. [USB mass-storage procedure](../../flashing.md#identify-and-mount-one-radio)

## Check physical 1R1T

The image selects physical RX1 and TX2 at boot. Linux exposes RX1 as logical RX0, comprising the `voltage0` I lane and `voltage1` Q lane. TX2 is used for optional cabled replay. Receiving fields only needs the RX1 connection.

Run these examples on the host with SSH access to the radio. Set `radio` to the device you intend to use. The bench example uses the development radio.

```sh
radio=root@192.168.1.15
ssh "$radio" 'cat /opt/VERSIONS && /usr/sbin/bit-rx info'
```

Expect firmware `v0.66-plutoplus-spf-fpga-xyz` and a BIT1 recorder with `capacity: 40` and `words: 16`. Verify the active device tree with the following readback. The expected RX and TX selectors are `00000001` and `00000002`. This checks the mode the kernel actually booted. Enabling one IIO scan channel in 2R2T leaves the radio in 2R2T.

```sh
ssh "$radio" 'sh -s' <<'RADIO'
set -eu
phy=/sys/firmware/devicetree/base/amba/spi@e0006000/ad9361-phy@0
test ! -e "$phy/adi,2rx-2tx-mode-enable"
for port in rx tx; do
    file="$phy/adi,1rx-1tx-mode-use-$port-num"
    printf '%s selector: ' "$port"
    od -An -tx1 "$file" | tr -d ' \n'
    echo
done
RADIO
```

## Configure channel, bandwidth and IF

Apply the receive settings after boot, with the recorder and IIO buffers idle. Use the installed `xyz-configure` helper on the radio. Frequencies are in **Hz**. The following command reproduces the cabled replay receive settings and powers down the TX LO.

```sh
ssh "$radio" /usr/sbin/xyz-configure \
    --channel 2 --bandwidth-hz 56000000 --if-hz 1341810376 --gain-db 40
```

| Setting | What it controls |
|---|---|
| `--channel 2` | The compiled channel-2 profile for the nominal 24-byte XYZ directory. Channel numbers other than 2 are unsupported. This number is distinct from the RX1 connector. |
| `--if-hz 1341810376` | The AD9361 RX local oscillator, centered on the incoming downconverted IF. On the station’s 9.75 GHz low-side LNB plan, channel 2 has an OFDM center at 1,325 MHz IF. The XYZ capture center is 16.810376 MHz above it. PLL readback can round by a few Hz. |
| `--bandwidth-hz 56000000` | The AD9361 analog RX filter setting. The 192 XYZ bit positions span 45.9375 MHz. A narrower filter can erase edge bits. |
| `--gain-db 40` | Manual gain on logical RX0, in dB. Set this for the input level at physical RX1. |
| 60,000,000 complex samples/s | The RFIC and FPGA rates must both read 60 MS/s with RX FIR disabled and native-rate bypass selected. The FPGA frame timing and FFT bin spacing use this rate. |

The parent v0.65 cabled sweep at 60 MS/s and 56 MHz RF bandwidth measured a **49.68 MHz conditional relative −3 dB span**. Attenuation was 2.66 dB at −24 MHz and 2.21 dB at +24 MHz relative to that sweep's center. This is a paired loopback measurement on the development radio. Usable bandwidth on a different receiver or feed requires a measurement of that setup. [v0.65 sweep and conditions](../v065/README.md#conditional-cable-passband-measurement)

The RX LO and analog filter are runtime settings. For a different downconverter, set `--if-hz` to the translated center that places the same XYZ tones at the same offsets from the RX LO. Use `--bandwidth-hz` to program the desired analog bandwidth. Alternate IF/filter combinations need independent qualification. A new digital bin layout, subcarrier spacing or sample rate requires updated FPGA timing, preamble references and XYZ geometry, followed by a firmware build and replay test. The installed image has one fixed tuning per acquisition and exposes no channel-hopping table.

## Capture one batch

Use Python 3.10 or newer. Run from the tagged firmware checkout on the host. A single arm starts autonomous frame detection and XYZ extraction. The FPGA freezes at 40 completed records. At the nominal 80,000-sample frame interval, 40 consecutive slots span about 53 ms. The example waits one second before issuing the stop command. Frames arriving after the table fills and before the next arm are outside the recording. For a weak signal it can return fewer frames, including zero. Ethernet carries the result batch. The fields-only path uses no RX IQ DMA.

```sh
ssh "$radio" '/usr/sbin/bit-rx arm >&2 && sleep 1 && /usr/sbin/bit-rx stop-fields' > xyz-fields.part &&
    mv xyz-fields.part xyz-fields.bin &&
    python3 scripts/v066/read_fields.py xyz-fields.bin
```

Each frame occupies **48 bytes**, or **1,920 bytes** for a full batch. The six little-endian 64-bit fields are X value, X mask, Y value, Y mask, Z value and Z mask. A set mask bit qualifies the corresponding value bit. A clear mask bit means unknown, including when the corresponding value bit is zero. A complete triple requires `ffffffffffffffff` for **each** mask in the **same** record. These are received field words. Interpreting them as an orbital trajectory requires further processing.

`stop-fields` lowers the arm control so the next `arm` can start a fresh batch. It reports an error if a previous decision was still busy when a frame arrived or an early stop interrupted a decision. The frozen diagnostic table remains available after the stop.

```sh
ssh "$radio" /usr/sbin/bit-rx dump > xyz-diagnostics.bit1
```

The diagnostic file contains a 48-byte header and a 64-byte row per completed frame. It adds frame start in native sample counts, signed CFO in Hz and detector flags. The header includes the complete count, dropped count and partial-record indicator. Read or copy a frozen batch before the next arm.

[RF configuration helper](configure-rx.sh) · [Fields-only reader](read_fields.py) · [Build and package](BUILD.md) · [Hardware qualification](../../reports/v066/README.md)
