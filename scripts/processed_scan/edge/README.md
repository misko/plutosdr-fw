# Edge pilot measurements at 60 MS/s

Tune RX0 to the channel center IF minus 115,312,500 Hz for the lower pilot or plus 115,312,500 Hz for the upper pilot. Use 60 MS/s native complex samples. The reported CFO includes receive frequency reference error.

A three-stage CIC decimates the 12-bit input by 12. At 5 MS/s, an OFDM symbol occupies 22 samples. The receiver compares quadrant changes one symbol apart to the corresponding Qin pilot template. It uses four sample positions across each of 64 symbols and scores both the expected template and a 17-symbol rotation. The coarse gate requires an exact score of at least 42 and a margin of at least 36 over the control.

The clock tracker retains a peak per nominal 80,000-native-sample slot. A repeated phase within 36 samples of a peak in the preceding 12 slots admits a candidate. Fine CFO uses up to 160 template symbols, complex correlations at five separations, phase unwrapping, and a coherence gate at the three longest separations. An accepted record covers native samples `[start, start + 42240)`. Only a completed measurement within ±800 kHz produces a result. A cold visit needs at least two compatible observations. Coarse peaks without fine confirmation can affect the clock history. The exact and rotated correlation scores help rank a candidate. A rotated periodic template can match at a different time without an independent time reference.

Each result carries the native start count, mixer-relative CFO, phase modulo 80,000 samples in Q16, observed average period in samples per slot in Q16, gap count, signed timing residual in native samples, and exact and control scores. Single-interval period estimates are quantized by the 12-sample decimator grid. Fit multiple timestamps within one acquisition to estimate long-term stretch.

## Weak lower-edge acquisitions

The `edge-lower` reader also searches for pilots that recur below the single-slot detector's threshold. The operator selects the usual lower-edge IF and dwell. The FPGA searches without a host-supplied time, frequency offset or frame command.

At 2.5 MS/s it accumulates the complex product of samples 44 positions apart at matching phases in six successive 80,000-tick slots. It correlates this data against 128 signed lower-pilot coefficients across 3,333 timing bins. The first pair of candidate phases is available about 15.4 ms into a visit. Longer visits allow additional integration and new searches. For each candidate, it reads a complete pilot epoch from the IQ ring, checks nearby timing offsets and computes a 2,048-point spectrum of the despread samples. An in-band peak must be at least six times the mean spectral magnitude. The frequency bin spacing is 1,220.7 Hz. The original detector has priority, and a successful original-path observation suppresses further fallback work for that visit.

An observation from this search reports a measured start, phase and CFO. It sets the new-lock flag and clears period-valid. Treat its zero period, missed-slot count and slip as unavailable. On those rows the score fields are the timing peak and background on a shared nine-bit scale. The background sums the searched-bin magnitudes and divides by 4,096. An original-path row retains its exact-versus-rotated-template scores. The published v0.70 upper-edge reader uses the original detector.

In offline replay on 146 archived rooftop visits of 100 ms, the legacy CPU found candidates in 81 visits. The new FPGA detector matched a CPU candidate in 59 and remained silent on all 65 CPU-empty visits. It recovered the CPU-selected continuing carrier in 18 of 26 visits. A joint match required timing within 36 native samples and CFO within 1 kHz on the same CPU carrier in the same 20 ms tile. Of 789 emitted rows, 787 met that blind criterion. The IQ was native 10 MS/s interpolated to 60 MS/s. Native 60 MS/s cabled controls, a separate 96-window rooftop cohort and phase-randomized negatives were also checked. The weakest legacy candidates account for most misses.

## Unified FPGA engineering build

In physical 1R1T at 60 MS/s, select `edge-upper` using the same channel, IF and dwell controls as v0.70. The upper timing search applies a three-tap [1, 2, 1]/4 filter to the 5 MS/s complex stream before downsampling to 2.5 MS/s. It folds products 28 samples apart in groups of nine frame slots and correlates against 128 upper-pilot coefficients. It can accumulate seven groups before clearing the fold. The FPGA compensates the filter’s 12-native-sample delay when setting the timing origin. A 100 ms dwell allows several searches. Each visit starts blind.

On either edge, the spectral verifier first qualifies a peak against the six-times-mean threshold. It estimates the fractional bin position from the two adjacent FFT magnitudes when the peak is isolated, strictly greater than its neighbors and inside the search band. An ambiguous or edge-bin peak retains its integer-bin CFO. A narrower numerical estimate alone does not qualify a detection.

Use the companion iiOD change that decodes folded acquisition on either edge. The unmeasured new-lock metric signature selects the nine-bit timing-score scale. The wire format and the measured fingerprint score scale are the same as in v0.70.

## Reproduce the RTL check

Use Verilator, a C++ compiler and Python 3.11 or later with NumPy, SciPy and the ALGO08v3 implementation providing `leo.analysis.starlink.templates.qin_edge_pilot_frame`. The input is the original 250 MS/s, 50 ms public channel-6 recording with its accompanying JSON tuning information. The script verifies its SHA-256 and separately reads the FULLSAMP frame ledger and the ALGO08v3 per-edge CPU CFO measurements.

~~~sh
python replay_edge.py \
  --iq /path/to/exemplar250-257/exemplar250-257.bin \
  --reports /path/to/leo-tracker-reduxredux/reports \
  --output /tmp/edge-replay
~~~

The output contains signed CI16 native fixtures, text measurement rows, and `verification.json`. The native IQ files contain right-justified ADC codes. Scale them to the DAC's packing when preparing a cyclic TX waveform. Run `python generate_pilots.py` to regenerate the two embedded pilot coefficient tables.

| 60 MS/s RTL input | Observations / reference epochs | Maximum timing error | Maximum CFO difference |
|---|---:|---:|---:|
| Measured channel 6, lower pilot | 7 / 10 | 10.63 native samples | 188.33 Hz vs CPU |
| Measured channel 6, upper pilot | 8 / 10 | 5.18 native samples | 170.44 Hz vs CPU |
| Injected −685,000 Hz, 80,003 samples/slot with gaps | 7 / 8 | 7 native samples | 13 Hz vs injected |
| Injected +634,250 Hz, 79,998 samples/slot with gaps | 7 / 8 | 6 native samples | 21 Hz vs injected |
| Gaussian noise, 20 ms | 0 | — | — |
| Scrambled phase with measured spectral magnitude, 20 ms | 0 | — | — |

All reported events on the measured IQ matched the independent full-band frame ledger. These are RTL simulation results.
