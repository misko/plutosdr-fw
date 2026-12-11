# Capture a native lower-edge timing witness

The receive-only helper runs on the Pluto+ ARM. It arms the lower-edge native timing reader (mode 5, blind) for 6,000,000 ADC samples and captures those same samples through the physical 1R1T RX0 sealed-DDR path. FPGA decisions continue through the dwell without host intervention. A quiet RF input can produce a valid empty table.

## Build and arm

From a v0.75 firmware checkout, use the Pluto ARM hard-float toolchain, the matching extended libiio headers, and the ARM libiio from the radio image. The helper needs the sealed-DDR metadata API. Build on the host:

```sh
cd scripts/v075/witness
"$CC" -O2 -std=gnu99 -Wall -Wextra -Werror -I"$IIO_SOURCE" witness-arm.c \
   -L"$IIO_ARM_LIB" -liio -lpthread -o witness-arm
```

Copy the executable to the radio as `/tmp/witness-arm`. Use physical 1R1T, RX1 routed to RX0, RFIC and FPGA both at 60,000,000 samples/s, RX RF bandwidth 56,000,000 Hz, FIR and FPGA decimation bypassed, and a muted transmitter. The qualified receive-only sparse setup uses manual 30 dB gain. Reserve the recorder so the normal scanner is idle, park TX LO, leave RX and TX DMA disabled, and clear any pending hints. Preserve the previous RF settings for restoration. With at least 48,000 KiB free under `/tmp`, run this once in a fresh working directory on the radio:

```sh
set -eu
serial=$(cat /sys/kernel/config/usb_gadget/composite_gadget/strings/0x409/serialnumber)
for d in /sys/bus/iio/devices/iio:device*; do
  if [ "$(cat "$d/name")" = cf-ad9361-lpc ]; then adc=$d; fi
done
test "$(cat "$adc/buffer/enable")" = 0
mkdir -m 700 /tmp/edge-example
cd /tmp/edge-example
/tmp/witness-arm "$serial" 3 "$adc/buffer/enable" edge-lower v0.75-plutoplus-spf-unified
sha256sum edge-lower* > SHA256SUMS
```

Channel 3 selects 1,459,687,500 Hz. Channels 1, 2 and 4 select 959,687,500, 1,209,687,500 and 1,709,687,500 Hz. The helper reads back the selected IF (within 4 Hz), waits 20 ms to settle, and restores the original LO, kernel buffer count, recorder mode and window. The caller restores its gain, bandwidth and rate settings. Download the directory before removing it from the radio. Use a new empty directory for every shot.

## Read exactly the same samples on CPU

From the host checkout, pointing `folder` at the downloaded directory:

```sh
(cd "$folder" && sha256sum -c SHA256SUMS)
python3 scripts/v075/witness/etf.py "$folder" > "$folder/timing.csv"
python3 scripts/v075/witness/iq_span.py "$folder" > "$folder/iq-span.json"
```

The first command compares the host files to the on-radio hashes. The two Python commands require only the standard library. The table decoder checks the register receipt, generation aperture, seal, loss counters, row size, row tags and flags even when no candidate qualified. Invalid or partial tables exit with an error. An unqualified attempted row remains in the CSV with `qualified=False`.

The IQ verifier checks the metadata CRC and counters on all six 25 ms refills, including the unused padding refill. Five retained refills total 30,000,000 bytes. Concatenate `edge-lower-{0,1,2,3,4}.iq` in index order, or use the station’s existing joined `samples.ci16`. The verifier returns a byte offset, a 24,000,000-byte science length and SHA-256 for both the exact 100 ms segment and the full 125 ms file. Samples are little-endian interleaved CI16 carrying signed 12-bit ADC values. Save the five `.meta` files, padding `.meta`, `.trim`, `.scn`, `.clock`, `.etf`, `.table`, `.if`, and the hashes with that file.

For a qualified ETF1 row, keep its `center_counter` as an integer. The estimated frame arrival in samples from the beginning of the science segment equals `(center_counter - arm) + offset_samples_q12 / 4096`. At 60 MS/s each native sample is 16.667 ns. The fractional field represents the receiver estimate. Its numerical resolution and agreement with CPU on the same ADC are separate from absolute timing accuracy.

## Integration with the scanner

The v0.75 iiOD processed API still dispatches the ordinary lower/upper endpoints to native modes 3/4. The separate lower witness chooses mode 5, whose ETF1 row layout differs from P60. To select it in ordinary visits, add an explicit reader in the scanner and use the [documented recorder registers](../README.md). A native timing visit tracks one candidate. Preserve multiple legacy candidates when your downstream association requires them. Store the mode, row family, serial, firmware, boot ID, channel, IF, arm/end counters and completeness with every visit. Keep the native timestamp and signed fractional correction in separate columns. The per-slot CFO is the acquisition pilot estimate held by this tracker. Count qualified attempts, time to first qualified row and valid empty visits separately. A 100 ms valid dwell allows the second lower-edge search to finish on the measured late-lock case.

For a first paired trial, retain legacy ordinary scans and change only sparse lower-edge witnesses to mode 5. Run the legacy receiver and native CPU scorer offline against the exact native ADC interval of each witness. A later ordinary visit has different RF samples. With 60 ten-minute runs and one witness every 30 s rotating four readers, 300 of the 1,200 witnesses are lower edge. Balance those 300 over CH1–4 if the repeat uses the previous schedule. All 1,200 full retained files total 36 GB in decimal units. The scheduling choice belongs to the capture operator.
