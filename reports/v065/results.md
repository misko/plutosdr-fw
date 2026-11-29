# v0.65 fixed-IF 1R1T bench results

**60 MS/s with a 56 MHz RX RF-bandwidth setting is the preferred tested configuration.** It captured finite native RX0 bursts in both manual and slow-attack AGC modes and met the 48 MHz relative-response target under the paired-reference assumption below. The 50 MS/s / 50 MHz configuration also passed clock, DDR and counter checks, but its measured receive passband failed the 48 MHz target. These results qualify this development-radio RAM experiment; they do not establish externally calibrated receiver bandwidth or decoded live XYZ.

The bench radio was `.15`, serial `104000b29905000e17000800065934759d`, with physical 1R1T, logical RX0 and logical DDS0 mapped to physical TX2. The confirmed fixture was TX2 through 30 dB attenuation and a splitter into RX1/RX2. The rooftop `.20` radio was untouched. RF collection is closed, and the original persistent v0.64 physical 2R2T image and receiver settings were restored.

![Conditional relative-response comparison at 50 and 60 MS/s](passband-comparison.png)

## Receive passband and XYZ margins

The fixed nominal channel-2 IF was **1,342,343,750 Hz**; the receiver read back 1,342,343,748 Hz. For the tested 24-byte directory layout, complete XYZ carrier cells span **1,319,375,000–1,365,312,500 Hz**, or **45.9375 MHz**. The 48 MHz target leaves **1.03125 MHz per side** beyond those nominal cells. Actual LNB/SDR offset was not measured on this cabled fixture.

| Sample rate / RX RF setting | Estimated −3 dB width | Width sampling bracket | Attenuation at −24 / +24 MHz | Minimum tone/noise within the 48 MHz target | 48 MHz result |
|---|---:|---:|---:|---:|---|
| 50 MS/s / 50 MHz | 39.53 MHz | 38–40 MHz | 7.680 / 7.595 dB | 35.02 dB | Conditional fail |
| 60 MS/s / 56 MHz | 49.68 MHz | 49–51 MHz | 2.659 / 2.207 dB | 43.96 dB | Conditional pass |

Both sweeps used manual RX gain 40 dB, RX FIR disabled and FPGA decimation bypassed. Tone/noise ratios use a **10 kHz noise bandwidth**. The 50 MS/s sweep retained 55 frequency points and the 60 MS/s sweep 60 points; neither reported clipped ADC samples. Sampling rate and RX RF setting changed together, so these measurements do not isolate analog-filter loss from digital-filter loss. The first failed layer at 50 MS/s is the **receive passband under that configuration**, rather than the clock or finite-DDR capture path.

At 60 MS/s, linearly interpolated −3 dB crossings were **1,317.883 MHz** and **1,367.564 MHz**. Relative to the nominal XYZ cell edges, the corresponding low/high margins are **1.492 / 2.252 MHz**. The actual measured crossing brackets were **1,317.343750–1,318.343750 MHz** and **1,367.343750–1,368.343750 MHz**. They give sampling-resolution margin intervals of **1.03125–2.03125 MHz** on the low side and **2.03125–3.03125 MHz** on the high side. For planning, retain the smaller symmetric **1.03125 MHz per-side reserve** of the 48 MHz target. These margins are conditional response margins, not independently established oscillator-drift limits.

Each crossing bracket is 1 MHz wide. Interpolation is linear in dB only inside measured brackets; no response was extrapolated. Brackets are sampling resolution, **not statistical confidence intervals**, and do not bound unmeasured LO-dependent systematic error. See the [50 MS/s analysis](/srv/bulk/leo/wideband-fixed-v065/evidence/plots/50m/passband.json), [60 MS/s analysis](/srv/bulk/leo/wideband-fixed-v065/evidence/plots/60m/passband.json), and [machine-readable qualification](qualification.json).

For each frequency, the sweep compared the **same absolute RF tone and TX settings** with RX centered near the tone and with RX held at the fixed qualification IF. This ratio removes the shared source/cable/attenuator/splitter response subject to a stable central RX response as the reference LO changes. The DDS/reference offsets read back **782,024 Hz at 50 MS/s** and **938,429 Hz at 60 MS/s**; each corrected curve was normalized at fixed-LO offset +0.5 MHz. Paired IQ and TX-setting hashes are retained. There was no external input-power calibration, and no independent bound on central RX gain, QEC, matching or filter changes across reference LOs. Accordingly the analysis records `calibrated_rx_response=false` and `conditional_pass`/`conditional_fail`. Zero numerical point uncertainty in the supplied metrics does not imply zero systematic uncertainty.

## Finite bursts, continuity and gain modes

| Rate / gain mode | Two-frame payload | Separate witness capture, including extra third frame | Cabled-CW tone/noise in 10 kHz | Clipped samples |
|---|---:|---:|---:|---:|
| 50 MS/s / manual | 2,500,000 samples; 10 MB; 50 ms | 15 MB; 75 ms | 54.37 dB | 0 |
| 50 MS/s / slow AGC | 2,500,000 samples; 10 MB; 50 ms | 15 MB; 75 ms | 58.61 dB | 0 |
| 60 MS/s / manual | 3,000,000 samples; 12 MB; 50 ms | 18 MB; 75 ms | 54.35 dB | 0 |
| 60 MS/s / slow AGC | 3,000,000 samples; 12 MB; 50 ms | 18 MB; 75 ms | 57.94 dB | 0 |

All four R2 controls, all four separate witness captures and all four cabled-CW captures passed saved native IQ/metadata verification and receiver restoration. Each refill was exactly 25 ms, with source-counter metadata, sealed-DDR flags, exact CI16 byte counts and SHA-256 checks. The measured CW was +500 kHz relative to the fixed RX LO. Slow AGC passed acquisition/readback/clipping checks; its controlled output level was **not** used to infer a linear receiver passband.

The overflow guard reads RX DMA status before accepting every burst frame, including the last, and rejects an observed overflow or read failure. Kernel resubmission clears that latch, so clear observations alone are not a cumulative overflow history. The separate witness bursts therefore retain **three** refills: the first two form the requested 50 ms payload, and the third start counter must equal its exclusive end. This closes the final payload counter boundary in all four witness cases. For example, the 60 MS/s manual payload ended at source counter **3,347,362,095**, exactly the retained witness start. The witness's own final boundary has no successor and is explicitly unbracketed. These separate captures do not retroactively provide a successor for an earlier two-refill capture.

Native evidence is retained under [R2 controls](/srv/bulk/leo/wideband-fixed-v065/evidence/captures-r2), [R2 witness captures](/srv/bulk/leo/wideband-fixed-v065/evidence/witness-r2), and [cabled-CW captures](/srv/bulk/leo/wideband-fixed-v065/evidence/tone-bursts). The qualification JSON binds each verification and measurement record by SHA-256 and preserves separate payload/witness clipping counts.

## Exact candidate and restoration

The measured RAM candidate was packaged from firmware source **`f9146994df24a28ee7cd0aa24832170b566fcb84`** and device libiio/iiOD source **`927947d80ba19a145b7e4e9d4c54bb7e3d4a56ca`**. Its Linux source remains **`5bc91a9be7dd19b8528506a025fc6a89c0273420`**. Kernel and FPGA payloads were preserved from v0.64; the candidate changed the topology device trees and bound userspace. Build-time artifact qualification placeholders precede these measurements and remain separate from this report's limited bench scope.

| R2 artifact or installed binary | SHA-256 |
|---|---|
| FIT | `9e76e90de7ef50c07663677f438334dea8dd554088e31d435c2b8eeed991c13b` |
| DFU | `26e2b00587d982ba4e31c7b75b312126e32c1079d5ac54fbfadd0023533a3bd5` |
| iiOD | `4fb57d7f7c80e741db446b62203f183c3289d3dc21cb8aa0293195932e06cbe9` |
| libiio.so.0.25 | `32c6c9cb75d2154cf7d017ced006c11b60a9d1e51043279c114ce05489dd60cf` |

The [artifact record](/srv/bulk/leo/wideband-fixed-v065/firmware/1r1t-ram/artifact.json) and [hardware runtime binding](/srv/bulk/leo/wideband-fixed-v065/evidence/r2-runtime-binding.json) identify the tested image and observed daemon hash. This was RAM qualification with reboot recovery; no persistent v0.65 deployment is claimed.

The [restore result](/srv/bulk/leo/wideband-fixed-v065/evidence/ram-r2b/restore/result.json) records **all four QSPI regions and U-Boot environment unchanged**. The radio returned to v0.64, physical 2R2T and its original static RX settings: 2.4 GHz LO, 30.72 MS/s, 18 MHz RF bandwidth, slow-attack AGC on both receivers, RX FIR disabled and buffers disabled. Live AGC gain values were allowed to change. See [post-restore identity and flash hashes](/srv/bulk/leo/wideband-fixed-v065/evidence/ram-r2b/restore/after.json) and [receiver readback](/srv/bulk/leo/wideband-fixed-v065/evidence/restored-receiver-readback.json).

The [collection ledger summary](/srv/bulk/leo/wideband-fixed-v065/evidence/rf-collection-summary.json) closes RF from **17:41:18.599–18:05:46.459 PST on November 28, 2026** (01:41:18.599–02:05:46.459 UTC on November 29), a **1,467.861-second campaign wall span** within the 30-minute cap. It records 254 attempts, two failed attempts, and 12.8 seconds of conservative reserved RF capture time. Automation remained paused and `.20` remained untouched. The wall span and reserved IQ duration are separate quantities.

Final offline checks passed **57 Python unit tests and 27 individually invoked native C test executables**; Ruff and whitespace checks passed. Configuration arrays, native/ARM build logs and test results are retained in [checks](/srv/bulk/leo/wideband-fixed-v065/checks). The [reproduction commands](/home/mouse9911/gits/plutosdr-fw-v065/scripts/v065/README.md), [minimal iiOD/libiio patch](/srv/bulk/leo/wideband-fixed-v065/source/libiio-v065.patch), and [source bindings](/srv/bulk/leo/wideband-fixed-v065/source/source-bindings.json) describe the completed source package and its comparison with the exact tested candidate.

No live Starlink/LNB feed was present, so same-frame XYZ decoding remains untested. Finite high-rate DDR capture does not qualify sustained high-rate Ethernet, instantaneous topology switching, or 50/60 MS/s Fast Lock hopping.
