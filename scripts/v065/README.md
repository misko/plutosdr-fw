# Fixed-IF wideband DDR capture, v0.65

The existing 24-target scanner captures dual RX at 10 MS/s while changing the
shared LO. This experiment asks a separate question: can one physical RX capture
the full XYZ frequency span at a fixed LO, with enough measured analog bandwidth
to leave useful drift margin? It records a short burst into onboard DDR, closes
the hardware capture, and then downloads the sealed cache. Ethernet throughput
is not used as evidence of sustained 50/60 MS/s streaming.

The fixed IF is **1,342,343,750 Hz**. The XYZ edges from the currently tested
24-byte directory mapping are **1,319,375,000–1,365,312,500 Hz**, or
±22,968,750 Hz around that center: 45,937,500 Hz total. The grid also measures
±24 MHz for a 48 MHz coverage goal. These are tuning and bandwidth targets;
this bench work has no actual Starlink feed and does not establish XYZ decoding,
coordinate association, or rooftop sensitivity.

## Small device change and image variants

The inherited v0.64 kernel and FPGA images are unchanged. The userspace delta at
libiio commit `927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca`, in the local source
checkout `/home/mouse9911/gits/libiio-v065`,
uses the existing 32-byte SPFC1 counter request with the existing finite DDR
request extension. It admits manual and slow-attack AGC in physical 1R1T,
preserves the first-sample counter meaning for RX0's two-sample packing, and
rejects missing counter support or an observed RX DMA overflow latch.
Only after every requested frame is stored and the capture buffer/provider are
closed does it add `DDR_SEALED` (bit 24) to the existing 80-byte SPC1 metadata.
A failed or incomplete burst emits no sealed IQ cache. Ordinary non-DDR counter
requests retain their existing behavior.

The overflow check reads the existing latch; it does not create a cumulative
overflow history. A separate retained third-frame witness brackets the end of
the two-frame payload with its next hardware start counter. The witness's own
final boundary has no successor and is not given that stronger claim.

`package.py` creates artifacts over the SHA-pinned v0.64 image. Its default
`--variant both` retains the original `2r2t` and `1r1t-ram` outputs;
`--variant 1r1t` explicitly selects the persistent promotion:

| Variant | Physical topology | Intended use |
| --- | --- | --- |
| `2r2t` | Inherited dual RX/TX device trees | Default v0.65 artifact; no high-rate 1R1T qualification is implied. |
| `1r1t-ram` | RX selector 1 = RX0/physical RX1; TX selector 2 = physical TX2 | RAM-only development-radio experiment; logical DDS0 drives physical TX2. |
| `1r1t` | Identical RX0/TX2 device trees and firmware payload to `1r1t-ram` | Explicit persistent artifact for .15, admitted through the qualified deployment guard; recovery requires a v0.64 reflash. |

All variants replace only the approved iiOD/libiio userspace files and version
metadata. The 1R1T variants additionally change only the reviewed PHY/DDS topology
properties in the three device trees. It keeps the PHY compatible with AD9361
so the existing counter lease remains available. Packaging verifies the kernel,
FPGA, unrelated files, FIT configuration, and file metadata are preserved.
Artifact bindings remain `hardware_qualified: false`; qualification is separate
evidence, not a flag silently changed in the image.
The persistent variant uses the distinct `-1r1t-pluto` asset basename and adds
an FRM container; its FIT and DFU bytes remain identical to the tested RAM
variant. Generating that container does not establish postflash qualification.

The exact tested candidate R2 is retained under
`/srv/bulk/leo/wideband-fixed-v065/firmware`. Its artifact JSON binds the
image, source pins, topology, iiOD and libiio hashes. Final source bundles and
the source-binding manifest are under `source/` in that same delivery directory;
the qualification report is in `reports/`. The final packaging check compares
the completed source checkout's firmware bytes against the tested R2 bytes.

## Exact capture and proof scope

The tools admit only `ip:192.168.1.15`, serial
`104000b29905000e17000800065934759d`, and physical RX0 I/Q scan elements
`voltage0`/`voltage1`. Enabling only RX0 in a physical 2R2T design does not meet
this requirement. Each complex sample is two signed 12-bit ADC values stored in
two little-endian signed 16-bit words: **4 bytes**, with clipping rails
−2048/+2047.

| Source rate | Samples per exact 25 ms refill | Two-frame 50 ms payload | Separate third-frame witness | Entire witness run |
| --- | ---: | ---: | ---: | ---: |
| 50,000,000 samples/s | 1,250,000 | 2,500,000 samples / 10,000,000 bytes | 1,250,000 samples / 5,000,000 bytes | 75 ms / 15,000,000 bytes |
| 60,000,000 samples/s | 1,500,000 | 3,000,000 samples / 12,000,000 bytes | 1,500,000 samples / 6,000,000 bytes | 75 ms / 18,000,000 bytes |

The requested and admitted DDR byte counts and frame counts must agree exactly;
the host does not silently round 25 ms to a device-selected geometry. Existing
DDR admission requires at least 12 ms per refill and a reported maximum cache
size; both are checked before DMA. A 60 MS/s attempt requires a saved passing
50 MS/s marker for this same serial and fixed IF.

Before and after capture the tools attest the RFIC sampling rate, RXSAMP clock,
FPGA sampling rate, physical channel layout, ADC format, RF bandwidth and gain
mode. RX FIR is disabled through the RX channel's `filter_fir_en` attribute;
FPGA decimation bypass is checked separately through the available rate pair
and `ADC_GP_CONTROL` bit 0 at IIO register `0x800000BC`. Requested and ordinary
cached LO readback are retained separately, with at most 4 Hz readback rounding.
RF bandwidth defaults are 50 MHz at 50 MS/s and 56 MHz at 60 MS/s. A bandwidth
setting is not a measurement of usable passband.

`capture.json`, two native `.ci16` payloads and two 80-byte metadata receipts
retain the admitted geometry, readbacks, hashes, hardware counters, gain,
restoration and clipping/power statistics. `verify.py` independently reopens
these files, checks CRCs, exact sealed flags, sample support, consecutive
counters and hashes, and recomputes ADC statistics. It reports
`no_observed_overrun` within the recorded source's latch/counter proof scope.
`witness.py` adds separately named `witness.ci16` and a third metadata receipt;
its verifier requires the next start counter to equal the payload's exclusive
end. RX settings are restored on success and failure. Ordinary capture and
witness commands do not enable TX.

## Bench boundary and reproduction

This campaign is authorized for **.15 only**. All five RF automation services
and their timers must remain paused: `leo-v052-adaptive`,
`leo-satellite-id-capture`, `leo-xyz-fast-capture`, `leo-qualification`, and
`leo-release-qualification`. `bench.py` verifies their inactive state, holds
the station lock, and uses one persistent budget ledger. Each capture is
bounded to at most one second. The campaign has a 30-minute wall limit from
the first attempt, with one minute of admission headroom; failed attempts do
not reset or refund the ledger. Download time does not extend the requested
finite RF interval. Do not initialize a replacement ledger to extend a run.

Run from this firmware checkout with the ABI-3 runtime and matching Python
binding. These are the campaign's local paths; private credentials and SSH
host pins are supplied separately and must not be included in public evidence.

```bash
cd /home/mouse9911/.codex/worktrees/wideband-fixed-v065/firmware
V065_RUNTIME=/home/mouse9911/.cache/pluto-v064-radio20-runtime
V065_BUILD=/home/mouse9911/.cache/pluto-v065-build
V065_EVIDENCE=/home/mouse9911/.cache/pluto-v065-radio15
V065_PPU_SRC=/srv/bulk/leo/continuous-scan-v064/ppu/src
V065_LIBIIO_SRC=/home/mouse9911/gits/libiio-v065
export PYTHONPATH="$V065_PPU_SRC:$V065_LIBIIO_SRC/bindings/python${PYTHONPATH:+:$PYTHONPATH}"
export LD_LIBRARY_PATH="$V065_BUILD/native:$V065_RUNTIME/lib${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
V065_PYTHON="$V065_RUNTIME/bin/python"
```

Initialize the ledger once before a new authorized campaign. The completed
campaign's ledger is closed and rejects further capture reservations; inspect
it without reinitializing it. Close a new campaign's ledger after collection:

```bash
"$V065_PYTHON" scripts/v065/bench.py init --ledger "$V065_EVIDENCE/bench-budget.json"
"$V065_PYTHON" scripts/v065/bench.py status --ledger "$V065_EVIDENCE/bench-budget.json"
# Once the authorized collection is finished:
"$V065_PYTHON" scripts/v065/bench.py close --ledger "$V065_EVIDENCE/bench-budget.json"
```

RAM boot and restore use the exact serial, physical USB5-1, unchanged persistent
v0.64 image and original evidence directory. The tool checks all four QSPI
partition hashes and the U-Boot tuple across transitions. It requests no flash
or U-Boot environment write. Use a fresh evidence directory for a new boot;
without `--execute` the boot command only prepares a plan.

```bash
: "${RADIO_PASSWORD_FILE:?set the private password-file path}"
: "${RADIO_KNOWN_HOSTS:?set the attested private LAN host-pin path}"
"$V065_PYTHON" scripts/v065/ram.py \
  --image-dir "$V065_BUILD/candidate-r2/1r1t-ram" \
  --evidence "$V065_EVIDENCE/ram-reproduction" \
  --known-hosts "$RADIO_KNOWN_HOSTS" --password-file "$RADIO_PASSWORD_FILE" \
  --execute

# After the bounded capture campaign, restore through the same boot receipt:
"$V065_PYTHON" scripts/v065/ram.py --restore \
  --evidence "$V065_EVIDENCE/ram-reproduction" \
  --known-hosts "$RADIO_KNOWN_HOSTS" --password-file "$RADIO_PASSWORD_FILE" \
  --execute
```

Capture and independently verify 50 MS/s first. Every output directory must be
new. Repeat with `--gain-mode slow_attack` in a separate directory for the AGC
case; passband response uses fixed manual gain.

```bash
"$V065_PYTHON" scripts/v065/capture.py \
  --output "$V065_EVIDENCE/reproduce-50m" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 50000000 --bandwidth 50000000 --gain-mode manual --gain-db 40
"$V065_PYTHON" scripts/v065/verify.py "$V065_EVIDENCE/reproduce-50m" \
  --output "$V065_EVIDENCE/reproduce-50m/verified.json"
"$V065_PYTHON" scripts/v065/capture.py \
  --output "$V065_EVIDENCE/reproduce-60m" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 60000000 --bandwidth 56000000 --gain-mode manual --gain-db 40 \
  --prior-50-pass "$V065_EVIDENCE/reproduce-50m/verified.json"
"$V065_PYTHON" scripts/v065/verify.py "$V065_EVIDENCE/reproduce-60m" \
  --output "$V065_EVIDENCE/reproduce-60m/verified.json"
```

The witness requires a source-binding JSON made from the current exact-image
RAM attestation and hardware-observed iiOD SHA-256. An assertion of a source
commit alone is insufficient. R2's retained binding is
`r2-runtime-binding.json`; regenerate that readback proof after a different
boot. The witness capture saves `verification.json` automatically.

```bash
"$V065_PYTHON" scripts/v065/witness.py capture "$V065_EVIDENCE/reproduce-witness-50m" \
  --source-binding "$V065_EVIDENCE/r2-runtime-binding.json" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 50000000 --bandwidth 50000000 --gain-mode manual --gain-db 40
"$V065_PYTHON" scripts/v065/witness.py verify "$V065_EVIDENCE/reproduce-witness-50m"
"$V065_PYTHON" scripts/v065/witness.py capture "$V065_EVIDENCE/reproduce-witness-60m" \
  --source-binding "$V065_EVIDENCE/r2-runtime-binding.json" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 60000000 --bandwidth 56000000 --gain-mode manual --gain-db 40 \
  --prior-50-pass "$V065_EVIDENCE/reproduce-witness-50m/verification.json"
"$V065_PYTHON" scripts/v065/witness.py verify "$V065_EVIDENCE/reproduce-witness-60m"
```

## Conditional cable passband measurement

The confirmed fixture is **physical TX2 → 30 dB external attenuation → splitter
→ RX1/RX2**, with the 1R1T image selecting RX0/physical RX1. The source uses
one logical DDS0 complex tone, scale 0.25, with TX gain starting at −60 dB and
never above −30 dB. The retained full sweeps use −30 dB TX gain after the bounded
smoke checks. This is a gain setting, not a calibrated input power in dBm.

At each physical RF, the tool first captures a centered reference with RX LO
equal to TX LO, then captures at the fixed IF. Both use the same TX settings,
RF bandwidth and 40 dB manual RX gain; source-setting hashes must match. The
positive DDS offset uses odd driver tuning word 1025: requested 782,025 Hz at
50 MS/s or 938,430 Hz at 60 MS/s, with its actual readback retained. The driver
uses divisor 65535 and an odd-word constraint, so an arbitrary requested 1 MHz
does not read back exactly. Actual RF is bound within 4 Hz and the FFT also
records the measured tone frequency. Shared DDS `raw` enable is valid on an
inactive F2 oscillator only when its scale is zero. Cleanup mutes all DDS
scales, restores TX LO/bandwidth/powerdown, and leaves gain at −80 dB on errors.

Dividing the fixed-LO tone power by its same-RF reference cancels the common
TX and cable/splitter response, **conditional on stable central RX response
as the reference LO changes**. This is not external absolute calibration.
The saved output states that assumption and keeps every paired raw IQ frame.
Tone power uses a Hann PSD; SNR uses a documented 10 kHz noise bandwidth and
clipping uses the 12-bit ADC rails. Slow AGC data is not used to infer linear
receiver bandwidth.

```bash
# A bounded smoke grid can add: --offsets -24000000 500000 24000000
"$V065_PYTHON" scripts/v065/tone_sweep.py \
  --output "$V065_EVIDENCE/reproduce-sweep-60m" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 60000000 --bandwidth 56000000 --tx-gain-db -30 \
  --prior-50-pass "$V065_EVIDENCE/reproduce-50m/verified.json"
"$V065_PYTHON" scripts/v065/tone_sweep.py \
  --output "$V065_EVIDENCE/reproduce-sweep-50m" \
  --budget-ledger "$V065_EVIDENCE/bench-budget.json" \
  --rate 50000000 --bandwidth 50000000 --tx-gain-db -30
"$V065_PYTHON" scripts/v065/passband.py \
  "$V065_EVIDENCE/reproduce-sweep-60m/measurements.json" \
  --output "$V065_EVIDENCE/reproduce-passband-60m" --goal-width-hz 48000000
"$V065_PYTHON" scripts/v065/passband.py \
  "$V065_EVIDENCE/reproduce-sweep-50m/measurements.json" \
  --output "$V065_EVIDENCE/reproduce-passband-50m" --goal-width-hz 48000000
```

Full grids have spacing no larger than 1 MHz, explicit ±24 MHz and XYZ-edge
points, and coverage to ±24.75 MHz at 50 MS/s or ±28 MHz at 60 MS/s. The plot
command writes `passband.json`, `passband.png` and `passband.svg`. Missing
coverage, clipping, inadequate SNR or an unbracketed −3 dB crossing remain
explicit limitations. An edge outside the measured span yields a bounded
observation, not an extrapolated usable bandwidth.

## Verification evidence and remaining interpretation

The R2 records below have independently verified geometry, hashes, counters,
sealed metadata and restoration. All four two-frame cases and all four
three-frame witness cases have zero clipped complex samples. Actual CW fixture
captures also pass in all four rate/gain combinations, with no clipping; their
native files, independent receipts and tone measurements are under
`tone-bursts/{50m-manual,50m-slow-agc,60m-manual,60m-slow-agc}`.

| Case | Two-frame record | Third-frame witness |
| --- | --- | --- |
| 50 MS/s manual | `captures-r2/50m-manual/verified.json` — pass | `witness-r2/50m-manual/verification.json` — pass |
| 50 MS/s slow AGC | `captures-r2/50m-slow-agc/verified.json` — pass | `witness-r2/50m-slow-agc/verification.json` — pass |
| 60 MS/s manual | `captures-r2/60m-manual/verified.json` — pass | `witness-r2/60m-manual/verification.json` — pass |
| 60 MS/s slow AGC | `captures-r2/60m-slow-agc/verified.json` — pass | `witness-r2/60m-slow-agc/verification.json` — pass |

Paths in this section are relative to
`/home/mouse9911/.cache/pluto-v065-radio15`. The completed paired-reference
reports measure the following conditional relative RX response:

| Rate / RF setting | Analysis report | −3 dB edges / usable span | 48 MHz goal |
| --- | --- | --- | --- |
| 60 MS/s / 56 MHz | `plots/60m/passband.json` | 1317.882686–1367.564002 MHz / **49.681316 MHz**; sampled width bracket 49–51 MHz | **Conditional pass** |
| 50 MS/s / 50 MHz | `plots/50m/passband.json` | 1322.029515–1361.562872 MHz / **39.533358 MHz**; sampled width bracket 38–40 MHz | **Conditional fail** |

At the required −24/+24 MHz edges, attenuation is 2.65883/2.20746 dB for
60 MS/s, versus 7.68032/7.59475 dB for 50 MS/s. Minimum goal-band SNR is
43.963 dB and 35.0207 dB respectively, with a 10 kHz noise bandwidth and zero
clipping. Corresponding `passband.png` and `passband.svg` plots are beside each
JSON; full paired inputs remain under `sweeps/passband-{60m,50m}`.

For the 60 MS/s case, the interpolated −3 dB edges extend approximately
1.4923 MHz below and 2.2515 MHz above the XYZ span. The weaker measured margin
is therefore about 1.49 MHz; each edge is bracketed by samples 1 MHz apart,
and the conservative sampled interior extends 1.03125 MHz beyond the weaker
XYZ edge. This is conditional frequency headroom inferred from a fixed-LO
response measurement, not a demonstrated LNB drift experiment. The 50 MS/s,
50 MHz RF setting fails the 48 MHz bandwidth requirement at this first layer.
The 60 MS/s result is a conditional relative width near 49.7 MHz, not an
externally calibrated absolute receiver bandwidth. A cable tone result does
not establish reception or decoding of the actual feed.

The RF campaign lasted **1467.86 seconds (24 minutes 27.86 seconds)**. Its
ledger reserved **12.8 seconds of nominal sample acquisition across 254
attempts**, including two fixture readback checks that failed before DMA and
were corrected. This acquisition total is not a measurement of total TX-on
time, which also includes fixture settling and control work. The ledger was
closed after collection and now rejects additional reservations.

`ram-r2b/restore/result.json` records restoration with all four QSPI partition
hashes and the U-Boot tuple unchanged. Returned RX settings are 30.72 MS/s,
18 MHz RF bandwidth, 2.4 GHz LO, slow-attack gain on both RX channels, and all
four ADC scan elements disabled. All five automation timers and services
remain paused; radio .20 was untouched. The retained candidate and evidence
are copied under `/srv/bulk/leo/wideband-fixed-v065/{firmware,evidence}`.
The closeout report and plots are in `reports/v065` and the delivery directory's
`reports/`; their manifest records source and test identities without changing
these measured claims. Final offline checks passed **64 Python tests and 27
native test executables**, plus Ruff and whitespace checks.

## Explicit persistent installation on .15

The subsequent authorized installation promotes the exact tested R2 1R1T
payload on **192.168.1.15 / 104000b29905000e17000800065934759d only**. Radio .20
is outside this installation and all five automation services and timers remain
paused. The installation is recorded separately from the completed RAM campaign:

```bash
V065_RAM_PACKET=/srv/bulk/leo/wideband-fixed-v065
V065_PERSISTENT_EVIDENCE=/home/mouse9911/.cache/pluto-v065-persistent-radio15
V065_PERSISTENT_PACKET=/srv/bulk/leo/wideband-fixed-v065-persistent
```

The existing `"$V065_EVIDENCE/bench-budget.json"` stays closed. Any explicitly
authorized postflash capture campaign uses its own ledger under
`V065_PERSISTENT_EVIDENCE`; it does not reopen or extend the RAM campaign.
The persistent installation and postflash verification are complete on .15.
Fresh 60 MS/s manual and slow-attack captures passed, with each 12 MB payload
end bracketed by the retained third-frame counter witness and zero clipping.
Separate CW captures measured 54.63/58.24 dB SNR in 10 kHz without clipping.
Five attempts reserved 0.30 seconds of IQ and the driver took 9.55 seconds;
the new ledger is closed. The radio remains in persistent v0.65 physical
1R1T, with DDS muted and buffers closed; standby is 30.72 MS/s, 18 MHz
bandwidth and 2.4 GHz LO. Captures explicitly apply 60 MS/s. Software reboot
was verified; a physical power cycle was not performed.

The [postflash results](../../reports/v065/persistent-results.md) and
[machine-readable qualification](../../reports/v065/persistent-qualification.json)
retain the exact-image QSPI, protected-state and capture proof. Current
offline checks pass 64 Python tests and 27 native executables. These records
supplement the closed RAM campaign; the full passband sweep was not repeated
after flashing, and its conditional calibration and actual-feed limitations
still apply.

Build a persistent artifact with the same matched ARM binaries used above:

```bash
python3 scripts/v065/package.py \
  --parent /srv/bulk/leo/continuous-scan-v064/release/plutoplus-spf-position-scan-v064-pluto.dfu \
  --output "$V065_BUILD/reproduced-persistent" --variant 1r1t \
  --iiod "$V065_BUILD/stage/usr/sbin/iiod" \
  --libiio "$V065_BUILD/stage/usr/lib/libiio.so.0.25" \
  --libiio-source "$V065_LIBIIO_SRC" \
  --libiio-source-commit 927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca
V065_PERSISTENT_IMAGE="$V065_BUILD/reproduced-persistent/1r1t"
```

`deploy.py` reopens the retained RAM image, qualification receipts, native IQ
and counter witnesses. It requires the persistent DFU to match the qualified
RAM DFU exactly, the FRM to wrap that same FIT, and both 60 MS/s gain cases to
pass. The source must currently be v0.64 paired 2R2T. The guard holds the
station and per-user radio locks, verifies paused automation, and requires
fresh serial-bound USB5-1 and LAN snapshots to agree before staging anything.
Use a fresh evidence directory for every prepared plan or execution; the
guard refuses rewriting an already reported v0.65 source.

```bash
: "${RADIO_PASSWORD_FILE:?set the private password-file path}"
: "${RADIO_KNOWN_HOSTS:?set the current attested private LAN host-pin path}"
"$V065_PYTHON" scripts/v065/deploy.py \
  --host 192.168.1.15 --serial 104000b29905000e17000800065934759d \
  --image-dir "$V065_PERSISTENT_IMAGE" \
  --qualification-root "$V065_RAM_PACKET" \
  --evidence "$V065_PERSISTENT_EVIDENCE/flash-reproduction" \
  --known-hosts "$RADIO_KNOWN_HOSTS" --password-file "$RADIO_PASSWORD_FILE" \
  --execute
```

Without `--execute`, this only prepares a plan. The guarded PPU updater backs
up recovery data, verifies the staged FRM, reads back the exact mtd3 FIT, and
attests the returned physical 1R1T runtime through both USB and LAN. It mutes
TX and retains uncertain outcomes for read-only reconciliation; it never
automatically retries a dispatched updater.

Persistent installation intentionally replaces mtd3. **mtd0 (bootloader) and
mtd2 (NVM) must remain unchanged.** The sole permitted decoded U-Boot
environment change is `fit_size`; mtd1's bytes and CRC may therefore change.
The guard checks the environment again after reboot. Root board models and
the `mode=2r2t`, `compatible=ad9361`, `attr_name=compatible`, `attr_val=ad9361`
tuple stay unchanged: this U-Boot mode does not re-add the removed 2RX property.
There is no request to change topology through the saved environment.

Once installed persistently, reboot returns to v0.65 1R1T. `ram.py --restore`
does not roll back a persistent installation. Rollback requires a prepared
guarded v0.65-to-v0.64 reflash using the saved recovery bundle and the
SHA-pinned parent DFU (`b9aeeb8f4e6e8e88c3b88b8af5d69fd1e7e0ed7b5fb5bb31a22b65eea9e31ddc`).
This promotion does not extend the RAM passband measurement, actual-feed proof
or high-rate hopping qualification.

Offline firmware/Python regressions and the recorded manually invoked native targets
can be repeated without opening a radio:

```bash
"$V065_PYTHON" -m unittest discover -s scripts/v065 -v
cmake --build "$V065_BUILD/native" --parallel 4
"$V065_PYTHON" - <<'PY'
import json
import subprocess
from pathlib import Path
build = Path('/home/mouse9911/.cache/pluto-v065-build')
recorded = json.loads((build / 'native-tests.json').read_text())
assert recorded and len({row['test'] for row in recorded}) == len(recorded)
results = []
for row in recorded:
    result = subprocess.run([str(build / 'native/tests' / row['test'])],
                            cwd=build / 'native', check=False)
    results.append({'test': row['test'], 'returncode': result.returncode})
(build / 'native-tests-repeated.json').write_text(json.dumps(results, indent=2) + '\n')
assert all(row['returncode'] == 0 for row in results)
PY
```

`/home/mouse9911/.cache/pluto-v065-build/configure-commands.json` retains both
native and ARM CMake argument arrays; the build logs and `native-tests.json`
retain the actual target results. Native targets are run individually rather
than claiming an empty CTest registration as coverage. Unit tests exercise
rehashed counter gaps, metadata flags/CRC, wrong geometry/topology/identity,
restoration and TX cleanup failures, DDS quantization, centered-reference
identity and sparse/unqualified passband rejection.

To reproduce the userspace builds on this station, replay the recorded argument
arrays using `subprocess.run(command, check=True)`, build both CMake directories,
and install the ARM build with
`DESTDIR="$V065_BUILD/stage" cmake --install "$V065_BUILD/arm"`. The ARM
toolchain is the inherited v0.64 Buildroot toolchain; its absolute path is in
those arrays. The delivery directory's `source/metadata-support.tar.gz`
preserves the additional provider/header inputs, and `checks/` preserves the
configuration arrays and logs. Package the resulting binaries as follows:

```bash
python3 scripts/v065/package.py \
  --parent /srv/bulk/leo/continuous-scan-v064/release/plutoplus-spf-position-scan-v064-pluto.dfu \
  --output "$V065_BUILD/reproduced-candidate" \
  --iiod "$V065_BUILD/stage/usr/sbin/iiod" \
  --libiio "$V065_BUILD/stage/usr/lib/libiio.so.0.25" \
  --libiio-source "$V065_LIBIIO_SRC" \
  --libiio-source-commit 927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca
```

The output directory must be new and both source checkouts must have clean
tracked files. Packaging itself does not access a radio. RAM experiments use
the `1r1t-ram` DFU/ITB with the serial-bound RAM procedure above; that variant
deliberately omits a persistent `.frm`. Persistent installation uses the
explicit `1r1t` artifact and qualified deployment procedure. The default
`2r2t` artifact has a separate topology and qualification scope.

## Hopping follow-up

The existing qualified path remains the 24-target 10 MS/s dual-RX scanner with
its own target/slot identity, guard, counter and restoration contract. Physical
2R2T↔1R1T switching requires a topology transition and reinitialization; it is
not an instantaneous capture-mode toggle. High-rate Fast Lock hopping needs a
separate implementation and measured settling guard at the new sample rate,
RF bandwidth, gain and topology. This fixed-LO DDR experiment does not extend
the existing hopping qualification. Ordinary retuning **between closed, sealed
bursts** could recenter a separately measured LNB drift without fast hopping;
that requires a new tuning/readback decision between bursts. The fixed RX LO
in the actual wideband captures was held at 1,342,343,750 Hz.
