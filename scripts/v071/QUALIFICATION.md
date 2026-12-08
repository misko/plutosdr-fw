# v0.71 qualification

## Upper-edge replay

The improved FPGA returned 119 upper-edge rows on 32 archived rooftop windows. Each paired with independent GLRT timing and CFO from the same IQ. The 32 windows cover channels 1–4 at 60 MS/s, with 100 ms per visit. Each reference is a carrier in a 20 ms probe. Multiple rows matching the same reference count once. The joint gates are ±36 native samples modulo 80,000 and ±1 kHz on the same carrier in the same probe.

| Same IQ | Matched references / 184 |
|---|---:|
| Published v0.70 upper detector | 0 |
| Six-slot blind prototype with interpolated CFO | 37 |
| v0.71 blind detector | 60 |
| Spectral verification supplied with GLRT timing | 138 |

All 60 blind matches belonged to the timing-assisted set. The new search gained 26 references and lost three relative to the six-slot prototype. It matched at least one reference in 15 of 26 GLRT-positive windows. Median and 90th percentile absolute errors were 85 / 240 Hz CFO and 7.26 / 16.86 native samples in timing. All six naturally quiet upper windows and ten constructed nulls produced zero rows. An independent lower-edge replay reproduced all 121 rows of the interpolated baseline across 32 windows. These recordings form a retrospective cohort.

A passive FPGA trace located the remaining 78 timing-assisted matches. For 58, the blind search issued no FFT request within the timing gate. The other 20 received time-compatible requests that fell below the spectral threshold. On known-frequency upper controls, the new detector matched 22 of 27 distinct injected tones, up from 20. A wire replay of 871 frozen rows produced byte-identical complete records with the ARM and native iiOD encoders.

Each v0.71 visit starts its timing search blind. GLRT-supplied timing, per-carrier alpha–beta and Kalman prediction across visits, and a dedicated second verifier were evaluated offline. The shipped receiver uses the existing spectral verifier.

## FPGA and release image

Vivado 2022.2 routed all 33,866 nets for the XC7Z010-1. Worst setup slack was +0.150 ns and hold slack was +0.021 ns under the 16.270 ns RX constraint. The 1R1T configuration uses 15,827 of 17,600 LUTs, all 4,400 slices, 58 of 60 BRAM tiles and 78 of 80 DSPs. The release retains the two timestamp-related critical CDC crossings present in v0.70.

The two independent packaging runs cross-compiled the ARM binaries and generated the compressed bitstream from the same routed checkpoint. The ITB, DFU and FRM transports were byte-identical. FIT verification covered all 13 boot configurations, their device trees, all component hashes, and first-bank capacity. The 14,025,917-byte FIT has SHA-256 `295d4fd3126107c057b448b4579101d778fcf8e7eafc3d39b042854c2f069007`. [Packaging source](package.py) · [Release-byte tests](test_package.py)

## Development-radio qualification

The same FIT booted from RAM in both physical modes on a Rev.C Pluto+. With TX2 cabled through 30 dB attenuation and a splitter to RX1, the weak upper-edge control was replayed at 60 MS/s. Both 100 ms visits returned folded detections. The FPGA reported 33 rows for the planted −125,244.14 Hz carrier. In a separate replay of the same waveform, a 6,000,000-complex-sample ADC capture provided four consecutive, unclipped refills. A CPU search across ±800 kHz, aligned using the known waveform, estimated −125,244.22 Hz over 73 complete pilot slots. The 33 FPGA estimates had median and maximum absolute differences of 156 and 218 Hz from this CPU estimate.

All 31 upper and all 30 lower observations from the strong fixtures matched reference epochs, with maximum timing errors of 10 and eight native samples respectively. The TX-off control produced zero rows. In physical 2R2T, the radio returned paired 10 MS/s IQ at eight bytes per sample time with 20 and 100 ms dwells. The paired metadata check passed 12 HOLD and 12 AUTO refills, with matching RX gain indices. The capability probe reported the 60 MS/s processed reader unavailable in this topology.

### Installed image

PPU flashed the production DFU over Ethernet from v0.70 physical 1R1T. After reboot, the full 14,025,917-byte FIT read back from QSPI matched the published SHA-256. PPU verified the protected regions and the radio reported 1R1T as both the active and next topology.

| 60 MS/s cabled test after flash | Result |
|---|---|
| Weak upper, first run | 18 folded and 4 period-tracked rows across two visits. All 22 CFOs matched the planted carrier. The folded-only gate failed because four rows used the coherent path. |
| Same weak fixture, repeat | 30/30 folded rows, 13 and 17 in the two visits. Median absolute error was 199 Hz against the planted carrier. |
| Independent ADC witness | The CPU measured −125,244.20 Hz across 73 full pilot slots. The first run's 18 folded rows differed by 164 Hz median and 259 Hz maximum. |
| Strong upper | All 31 reported observations matched reference epochs. |
| Strong lower | 40/42 observations matched the primary reference. The other two matched the previously frozen second-carrier reference within 11 native samples and 181 Hz. |
| TX-off | Zero observations. |

The release includes the per-run machine-readable results in `hardware-qualification.json`.
