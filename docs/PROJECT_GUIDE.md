# Project Guide — FPGA Optimization of a Reconfigurable 5G DSP Transmitter

### How to read this guide

This is the long, didactic, end-to-end description of the project. It is written for the person who has
to *defend* the work: it explains the origin of the project, every piece of signal-processing and
arithmetic theory the design rests on, each of the three contributions in depth, every Python file and
every RTL module, the verification method, every experiment and how to read its numbers, the FPGA flow
that still has to be run, and finally how to present the work and which claims not to make.

Two rules govern every sentence here. First, every number is either a measurement that exists in a
file under `results/tables/` (or in a regression report under `results/reports/`), or it is the literal
`TBM` — "to be measured" — which marks the FPGA quantities that need Quartus Prime, a tool that was not
available on the development machine. Nothing is estimated by hand. Second, where the project deviates
from the original project brief or from the design document, the deviation is named and the reason is
given, because a reviewer will find it anyway.

The guide is organized in twelve parts plus an appendix:

| Part | Content |
|---|---|
| 1 | Origin: the reference paper, the professor's condition, the three contributions |
| 2 | Signal basics: complex baseband, QAM, Gray coding, RRC pulse shaping, bandwidth, EVM, ACLR |
| 3 | Multirate basics: zero insertion, half-band filters, polyphase, CIC, register growth, droop, group delay |
| 4 | The Signal Component Separator: polar, outphasing, multilevel outphasing, CORDIC, acos |
| 5 | Fixed-point arithmetic: Q formats, rounding, saturation, the one-rounding rule, width-independent constants |
| 6 | The three contributions in depth |
| 7 | The Python model, file by file |
| 8 | The RTL, module by module |
| 9 | The verification flow |
| 10 | Experiments A–F and how to read every CSV and PNG |
| 11 | The Quartus flow and what it will measure (all TBM) |
| 12 | How to present and defend the project |
| Appendix | Glossary, command cheat-sheet, file index pointer |

Companion documents: `docs/architecture.md` (the structural reference: block diagram, widths,
latencies, wrapper table), `docs/equations.md` (every formula with a one-sentence explanation),
`docs/CODE_MAP.md` (one row per file), `docs/results_summary.md` (every measured table, regenerated
from the CSVs), `docs/project_notes.md` (decisions, deviations, verification logs), `quartus/README.md`
(the FPGA flow).

---

# Part 1 — Origin of the project

## 1.1 The reference paper

The project starts from one research paper: *"Reconfigurable Signal Processing and DSP Hardware
Generator for 5G and Beyond Transmitters"* by Agnimesh Ghosh and co-authors, published in the IEEE
Transactions on Very Large Scale Integration (VLSI) Systems in 2024. The paper describes a hardware
*generator* — a parameterized description from which many concrete digital signal processing (DSP)
front ends for 5G transmitters can be produced — together with a Python modelling environment that
evaluates the generated hardware before it is built.

The DSP front end that the generator produces does two things to a complex baseband signal. First, it
*interpolates*: it raises the sample rate of the in-phase and quadrature (I/Q) samples by a configurable
factor using three cascaded half-band filters (HBFs) followed by a third-order cascaded
integrator-comb (CIC) filter. Second, a *Signal Component Separator* (SCS) converts the interpolated
Cartesian samples into the quantities that non-Cartesian transmitter architectures need: the amplitude
and phase of a polar transmitter, or the two phase components (and, for the multilevel variant, a
discrete amplitude level) of an outphasing transmitter. The SCS is built on CORDIC, a shift-and-add
algorithm that computes magnitudes, angles and inverse trigonometric functions without multipliers or
dividers.

The paper's hardware is extremely fast. It reports operation at a 4 GHz sample rate, obtained by
time-interleaving several SCS instances and unrolling the CIC integrators, and it was synthesized in a
5 nm CMOS process. It reports a demonstrated error vector magnitude (EVM) of 0.78 % and an adjacent
channel leakage ratio (ACLR) of −48 dB for one multilevel-outphasing configuration. These numbers belong
to the paper and to its ASIC technology; they are quoted here only to describe the reference, never as
something this project competes with.

## 1.2 Why this paper was chosen

The paper was selected for a VLSI/DSP/FPGA major project because it combines, in one coherent design,
almost every topic such a project is expected to exercise: multirate signal processing, FIR and CIC
filters, CORDIC, fixed-point arithmetic, pipelining, parallelism and time interleaving, area and power
optimization, reconfigurable hardware and the 5G transmitter architectures themselves. It is also
unusually well suited to a model-first methodology, because the original authors themselves built a
Python model of the hardware before generating it.

## 1.3 The professor's condition

The project was approved with one condition that shapes everything that follows: **the project must
contribute toward improving the techniques proposed in the paper.** A pure re-implementation — "I built
the paper's architecture on an FPGA" — would be a reproduction exercise, not a research project. The
required flow is therefore: understand the reference architecture, implement a baseline that is
faithful to it, analyse the baseline's limitations and trade-offs, propose improvements, implement the
improved architecture, compare baseline and proposed designs with the same metrics, and demonstrate a
measurable difference.

This condition explains why the repository contains *two* top-level designs built from *one* core:
`dsp_top_baseline` (the paper-inspired reference) and `dsp_top_proposed` (the reference plus the three
contributions). It also explains the "ladder" of intermediate designs in Experiment F: to attribute
an improvement to a specific idea, the designs must differ in exactly one idea at a time.

## 1.4 The trade-offs that create room for improvement

The paper's hardware is already optimized; the project does not claim to have found errors in it. What
it found are engineering trade-offs that leave room for a different balance:

1. **CORDIC accuracy versus hardware complexity.** A vectoring CORDIC needs one add/subtract stage per
   bit of angular resolution; the reference uses about 15 iterations for its inverse-trigonometric
   calculations. Every iteration costs registers, adders and switching activity, and the paper itself
   reports that the SCS accounts for more than 80 % of the switching activity because of its multiple
   time-interleaved instances.
2. **Precision versus area, power and signal quality.** The paper uses a Q(1.14) representation and
   reports a measurable switching-activity reduction compared with Q(15.0); it treats precision as a
   single global choice.
3. **Interpolation factor versus signal reconstruction versus computation.** A higher interpolation
   factor improves EVM and ACLR but multiplies the number of samples every downstream block processes.
   The reference supports many factors but uses a fixed one for a given deployment.
4. **High-speed operation versus parallelism versus resources.** The 4 GHz operation requires time
   interleaving, which multiplies hardware.

The fourth trade-off is a property of the ASIC target and is explicitly not pursued; a Cyclone V FPGA
does not run at 4 GHz, and the project never pretends otherwise (see Part 12). The first three became
the three contributions.

## 1.5 The three contributions

**Contribution 1 — Hybrid LUT + CORDIC.** Instead of asking a 15-iteration CORDIC to resolve the angle
of an I/Q sample from scratch, a small look-up table (LUT) indexed by the top bits of the normalized I/Q
pair gives a coarse estimate of the angle and the matching cosine/sine; the sample is pre-rotated by
that coarse angle and a *reduced* CORDIC with only 8 iterations resolves the small residual. The size of
the table and the number of residual iterations were not assumed; they were measured over a grid of 36
legal combinations (Part 6 and Part 10).

**Contribution 2 — Optimized (stage-wise) fixed-point precision.** The minimum word length of each
processing stage — HBF1, HBF2, HBF3, the CIC input, the CORDIC datapath and the angle path — was
determined experimentally under an EVM/ACLR acceptance rule and then applied to the proposed design.
The result is 11, 11, 11, 11, 13 and 14 bits respectively instead of 16 everywhere. "Adaptive precision"
in this project means experimentally determined *static* widths, not run-time variable widths.

**Contribution 3 — Configuration-aware adaptive interpolation.** A characterization table, measured in
Python for every supported modulation, bandwidth class and interpolation factor, is stored in a ROM; a
small selector picks the *smallest* interpolation factor that meets the quality profile requested for
the current configuration. Version 1 is open-loop and table-driven; closed-loop EVM feedback is
recorded as future work.

The three contributions are complementary: the hybrid CORDIC shortens the SCS pipeline, the precision
profile narrows every datapath that remains, and the selector reduces how many samples the whole chain
has to process when the configuration permits it.

## 1.6 The methodology: Model → Verify → Implement → Measure

The project follows the order the brief prescribes and never skips ahead: a floating-point Python
golden model establishes the mathematics; an integer-exact Python fixed-point model defines the bit-level
behaviour that the hardware must reproduce; SystemVerilog RTL mirrors that model one module per Python
class; Icarus Verilog runs every module and the whole chain against Python-generated stimulus and golden
output files and demands bit-exact agreement; and Quartus Prime synthesizes the two top-level designs
for the resource, timing and power comparison. The last step is the one that could not be run here; the
scaffolding for it exists and every quantity it would produce is marked TBM.

The practical consequence of this order is that debugging mathematics and debugging hardware never
happen at the same time. When an RTL module disagreed with its Python mirror during development, the
question was always "which integer operation differs?", never "is the algorithm right?".

---

# Part 2 — Signal basics

This part explains the signal that flows through the design and the two metrics that judge it. A
reader who knows digital communications can skim it; the specific choices (RRC span, the chosen
bandwidth classes, the half-sample timing issue) matter for the later parts.

## 2.1 Complex baseband

A radio transmitter modulates a carrier at frequency f_c with a slowly varying complex envelope
x(t) = I(t) + jQ(t): the transmitted real signal is Re{x(t)·e^{j2πf_c t}} = I(t)cos(2πf_c t) −
Q(t)sin(2πf_c t). Everything a digital transmitter front end computes happens on x(t) sampled at some
rate f_s, i.e. on pairs of numbers (I[n], Q[n]). In this project the input of the design is exactly such a
stream of pairs, each component a 16-bit two's-complement fraction (format Q1.15, see Part 5).

The Cartesian representation (I, Q) is what a conventional "Cartesian" transmitter needs: two digital-
to-analog converters and a quadrature mixer. Polar and outphasing transmitters need other
representations of the *same* signal, which is the job of the SCS (Part 4).

## 2.2 M-QAM and Gray coding

Quadrature amplitude modulation maps groups of log₂M bits onto one of M points of a square grid in the
complex plane. The project supports QPSK (M = 4), 16-QAM, 64-QAM (the default) and 256-QAM, selected by
the two-bit `mod_sel` input (0..3). Gray coding assigns the bit patterns so that neighbouring
constellation points differ in exactly one bit; a receiver that picks a neighbouring point therefore
makes a single bit error. For this project the coding does not change what the DSP chain sees — the chain
processes samples, not bits — but it is used because it is what a real system would transmit and because
the symbol generator doubles as the reference for the EVM estimator.

The symbols are normalized so that the pulse-shaped complex baseband has a *peak* magnitude of 0.8
(about −1.9 dB below full scale). The headroom serves two purposes: the interpolation filters overshoot
slightly between input samples, and the magnitude must stay at or below 1.0 so that the largest
multilevel-outphasing level can be defined as A_max = 1.0 without a divider. The fixed-point model counts
saturation events in every stage and the shipped test vectors are required to produce none in the filter
path; the measured count on all 46 shipped vector sets is zero.

## 2.3 Root-raised-cosine pulse shaping

A sequence of symbols is a sequence of impulses; transmitting impulses directly would occupy infinite
bandwidth. A pulse-shaping filter limits the bandwidth while keeping the symbols separable at the
receiver. The raised-cosine pulse is the classic choice because it has zero crossings at every other
symbol instant (no inter-symbol interference when sampled at the right moments) and a bandwidth of
(1 + α)·R_sym, where R_sym is the symbol rate and α ∈ [0, 1] the roll-off. Splitting the raised cosine
into two identical halves — a root-raised-cosine (RRC) filter at the transmitter and a matched RRC at
the receiver — gives the same overall response while also maximizing the signal-to-noise ratio at the
receiver. The project uses the LTE/5G value α = 0.22.

The RRC filter has infinite duration and must be truncated. The *span* in symbols is a design choice
with a direct influence on the measurements: a short span truncates the pulse, destroys the perfect
zero crossings and leaves a residual EVM even when nothing else is wrong. During design the span was
measured and chosen as 64 symbols; with that span and a matched receiver the EVM of the pure
transmitter–receiver pair *without any DSP chain* is 0.0137 %, 0.0191 % and 0.0304 % for the three
bandwidth classes (`results/tables/evm_floor.csv`, rows with L = 0). These are the floors every later
EVM figure must be read against. A shorter span was measured during the design phase to leave floors
more than ten times larger and, worse, floors that differ between bandwidth classes, which would have
biased the interpolation characterization table of Contribution 3 between classes. The one RRC
prototype (`rrc_taps()` in `python/signal_generator.py`) is shared with the EVM estimator so that the
receive filter is exactly matched.

## 2.4 Bandwidth and the three bandwidth classes

The occupied two-sided bandwidth of the signal is B = (1 + α)·R_sym. Expressed relative to the input
sample rate f_in, with an integer number of samples per symbol SPS_in at the input, this is
B/f_in = (1 + α)/SPS_in. The design supports three classes selected by `bw_sel`:

| `bw_sel` | Label | SPS_in | B/f_in |
|---|---|---|---|
| 0 | 20 MHz class | 10 | 0.122 |
| 1 | 50 MHz class | 4 | 0.305 |
| 2 | 100 MHz class | 2 | 0.610 |
| 3 | reserved, treated as class 2 | 2 | 0.610 |

The labels are relatable to 5G NR channel bandwidths if the input sample rate is taken as 163.84 MHz,
but the hardware is rate-agnostic: it only sees the ratio B/f_in. Because of the fixed-clock convention
(Part 3.9), the physical input rate on a board would be f_clk/32. The classes matter for three reasons.
A wider relative bandwidth leaves less room between the signal and its spectral images, so the
half-band filters were designed for the widest class and simply have more margin for the narrower ones.
A wider relative bandwidth also sees more of the CIC passband droop. And the three classes are what makes
the selector of Contribution 3 non-trivial: the narrow classes meet a quality profile at a lower
interpolation factor than the wide class does.

A case produces N_in = N_SYM · SPS_in input samples and N_out = N_in · L output samples. With the
shipped N_SYM = 2048 symbols this ranges from 4096 inputs and 16 384 outputs (100 MHz class, L = 4) to
20 480 inputs and 655 360 outputs (20 MHz class, L = 32).

## 2.5 EVM: definition and the timing issue that almost spoiled it

The error vector magnitude compares the symbols a receiver recovers from the transmitted signal with
the symbols that were actually sent. The estimator in `python/metrics/evm.py` does what a measurement
receiver does: it filters the design's output with the matched RRC at the output rate, samples the
result at the symbol instants, removes one complex least-squares gain g (allowed by the 3GPP
specification, because a constant gain and phase rotation is not distortion), and reports

EVM(%) = 100 · sqrt( Σ|g·ŝ_k − s_k|² / Σ|s_k|² ),

where ŝ_k are the recovered and s_k the transmitted symbols. The first and last 64 symbols are excluded
because the RRC filters have not settled there. The whole computation uses `scipy.signal.fftconvolve`
rather than a direct convolution because at the largest case (655 360 samples, a 20 481-tap receive
filter) a direct convolution would take seconds and the experiments run the estimator hundreds of
times.

The subtle part is *where* the symbol instants are. The chain delays the signal by the group delay of
the transmit RRC, of every active half-band filter and of the CIC, all expressed in output samples. The
RRC and HBF delays are integers at the output rate. The third-order CIC, however, has a group delay of
3(R − 1)/2 output samples: 1.5 samples for R = 2 and 4.5 samples for R = 4. For the two largest
interpolation factors the symbol instants therefore fall exactly *between* output samples, where no
integer sampling index can land. An estimator that assumed integer delays and searched ±2 samples around
them would sample half a symbol-period/SPS_out away from the true instant and report a large spurious
EVM — and it would do so precisely for the interpolation factors that Contribution 3 compares, biasing
the whole comparison against the CIC paths.

The fix is to compute the chain delay as an exact rational number D_chain = D_tx + D_hbf + D_cic, split
it into an integer part and a fractional part D_frac ∈ {0, ½}, and build the receive matched filter as
the RRC sampled on a grid shifted by D_frac. The total delay then becomes an integer again and the ±2
search is only a guard against an off-by-one in the pipeline model. The worked values for the 100 MHz
class are D_chain = 279, 561, 1123.5 and 2248.5 output samples for L = 4, 8, 16, 32
(`evm_floor.csv`, column `d_total`), and the search chose δ = 0 on every one of the 192 characterization
rows and every floor row. The size of the effect is measured and recorded: with the fractional delay
deliberately ignored, the float chain at the 100 MHz class reads 2.31 % EVM at L = 16 and 1.16 % at
L = 32 instead of 0.118 % and 0.146 % (`evm_floor.csv`, column `floor_fracignored_pct`). A pytest
"half-sample guard" requires that ignoring D_frac at least doubles the EVM on every L ≥ 16 case, so a
regression of this fix cannot go unnoticed.

A second, smaller amendment concerns how δ is chosen. The design text used the raw correlation
|Σ ŝ_k* s_k|; at an output rate of 320 samples per symbol a one-sample shift changes that metric by
about one part in a million and the search was measured to pick δ = +1 on a *floating-point* chain. The
implementation uses the normalized correlation |Σ ŝ_k* s_k|²/Σ|ŝ_k|², which is equivalent to minimizing
the least-squares residual, and the problem disappeared (δ = 0 everywhere).

Every EVM table in `results/tables/` carries an `evm_floor_pct` column: the EVM of the *floating-point*
chain (float HBFs and CIC, float SCS, no 7-bit output quantization) for that bandwidth class and L. This
tells the reader how much of a reported EVM is the stimulus and the ideal chain, and how much is the
fixed-point hardware. The float-chain floors are 0.032 / 0.032 / 0.118 / 0.146 % at the 100 MHz class
for L = 4 / 8 / 16 / 32. They rise at L ≥ 16 because the CIC's sinc³ passband droop is not compensated
anywhere in the chain — a deliberate choice, since the reference architecture has no droop compensation
and adding one would change the hardware under comparison.

## 2.6 ACLR: definition and the Welch estimator

The adjacent channel leakage ratio measures how much power the transmitter leaks into the neighbouring
channels. The estimator in `python/metrics/aclr.py` computes the power spectral density of the design's
reconstructed output with Welch's method (Hann window, 50 % overlap, two-sided), integrates it over the
in-channel band [−B/2, B/2] and over the two adjacent bands [B/2, 3B/2] and [−3B/2, −B/2], and reports

ACLR(dB) = 10·log₁₀( max(P_adj+, P_adj−) / P_ch ),

a negative number; the *worse* adjacent channel is reported. A guard asserts that 1.5·B lies inside the
Nyquist band of the output rate, which it does for every case (for L = 4 and the 100 MHz class the
output rate is 6.56 times B).

Welch's method trades frequency resolution against variance through the segment length. The design
rule `nperseg = min(4096, 2^floor(log2(N_out/8)))` was found during Phase A to make the estimate depend
on the oversampling ratio: the same ideal RRC signal read about −65 dB at the 100 MHz class with L = 4 but
−26 dB at the 20 MHz class with L = 32, because the bin width in units of the symbol rate differed by a
factor of 40 and the Hann window's main lobe leaked across the channel edge. The implemented rule is
`nperseg = M · SPS_out` with M = min(256, 2^floor(log2(n_sym/8))), which fixes the frequency grid at 1/M
symbol rates for every case and keeps at least eight segments. The estimator floor — what it reads for a
signal with no leakage — is about −65 dB at 2048 symbols (M = 256) and about −60 dB at the 512-symbol
sweep length (M = 64), identical for every class and L. This floor is why the ACLR figures of the whole
project sit between −45 dB and −56 dB: the 7-bit outputs and the fixed-point chain set the leakage, and
the estimator is good enough to see it, but a figure much below −60 dB would be the estimator, not the
hardware.

A pytest compares the Welch estimate of the ideal RRC signal with the analytic ACLR of the RRC
frequency response integrated over the same bands and requires agreement within 1 dB at the finer
resolution (M = 1024) and within 2 dB at the shipped resolution.

## 2.7 The 7-bit output floor

The SCS outputs — amplitude, phase, outphasing angle and the two branch phases — are 7 bits wide, as in
the reference architecture's targets for this project. Seven bits of phase means an angular step of
2π/128 ≈ 0.049 rad; seven bits of amplitude means a step of 1/128. Reconstructing the complex signal from
these quantized fields leaves a quantization-noise floor that no amount of CORDIC accuracy can lower once
the CORDIC error is below the output step. `metrics.py --floor` measures this floor per mode
(`evm_q7_m1/m2/m3_pct` in `evm_floor.csv`): at the 100 MHz class and L = 16 it is 0.293 % in polar mode,
0.467 % in outphasing mode and 0.264 % in multilevel outphasing. Two consequences follow. Experiments B
and C judge the CORDIC variants on their *pre-quantization* angular and magnitude error, because EVM
would hide a fourfold change in CORDIC error behind this floor. And the floor is itself a function of the
interpolation factor — the quantization noise spreads over a wider output band at higher L, so less of it
falls in channel — which is one of the two mechanisms behind Contribution 3 (Part 6.3).

---

# Part 3 — Multirate basics

## 3.1 Why interpolate at all

Polar and outphasing transmitters apply non-linear operations — magnitude, phase, arccosine — to the
baseband signal. A non-linear function of a band-limited signal is not band-limited: the paper notes that
the bandwidth of the amplitude and phase components can be five to ten times that of the Cartesian
signal. If the baseband were processed at a sample rate just above its own bandwidth, these expanded
components would alias back into the channel. The chain therefore raises the sample rate *before* the
SCS by the interpolation factor L, and the SCS runs at the higher rate.

## 3.2 Zero insertion and spectral images

Interpolation by an integer factor L is conceptually two steps: insert L − 1 zeros between consecutive
input samples (which raises the sample rate by L without changing the signal's spectrum shape but
creates L − 1 copies, the *images*, of the baseband spectrum at multiples of the old sample rate), then
low-pass filter to remove the images. The filter is what costs hardware. A single FIR filter that
removes all the images of a factor-16 or factor-32 interpolation in one step would need hundreds of taps
at the highest rate. The reference architecture — and this project — instead cascade cheap factor-2
stages and finish with a CIC, so that each stage's filter only has to remove the images that *its own*
zero insertion created, and the longest filter runs at the lowest rate.

## 3.3 Half-band filters and why half the taps are zero

A half-band low-pass filter has a passband edge f_p and a stopband edge f_s that are symmetric about a
quarter of the sample rate: f_p + f_s = 0.5 in cycles per sample. This symmetry forces every other
impulse-response coefficient, except the centre one, to be exactly zero. For a filter with N = 4K − 1
taps (19, 11 and 7 here, giving K = 5, 3 and 2), the non-zero taps sit at *odd* offsets from the centre
and there are K unique values on each side thanks to the even symmetry of a linear-phase FIR. The centre
tap is 0.5 in the prototype; scaling the whole filter by 2 to restore unity gain after zero insertion
makes it exactly 1.0.

The consequence for interpolation by 2 is remarkable. Write the output as two phases, the even output
samples and the odd ones. The even phase is a K-multiplier FIR over the non-zero taps applied to the
input; the odd phase is the centre tap alone, i.e. a *pure delayed copy of the input* with no
multiplication at all. This is the polyphase form,

y[2n] = Σ_{j=0}^{2K−1} h[2j]·x[n − j],   y[2n + 1] = x[n − (K − 1)],

and it is exactly how `rtl/filters/hbf.sv` and `HbfFixed` are built: K constant-coefficient
multiplications per input sample for the even phase (further halved by pre-adding the symmetric taps) and
a delay-line tap for the odd phase. Compared with a general 19-tap FIR this is a reduction from 19
multiplications per output pair to 5.

The project designs the three filters once, with `scipy.signal.remez`, for the *widest* bandwidth
class (B/f_in = 0.61). Stage k runs at an output rate of 2^k·f_in, so its passband edge in cycles per
sample at that rate is f_p(k) = 0.61/2^(k+1): 0.1525 for HBF1, 0.07625 for HBF2 and 0.038125 for HBF3
(`results/tables/hbf_coeffs.csv`). The transition band widens at every stage, which is why the first
filter needs the most taps (19) and the last the fewest (7) — the opposite of the "7/11/19" order the
original brief listed as an illustration, and a deliberate reversal: the narrowest relative transition
band sits at the lowest rate, where the long filter also costs the fewest multiplications per second.
The achieved stopband attenuations after quantizing the coefficients to 16 bits are 62.34 dB, 76.98 dB
and 74.45 dB against targets of 60, 60 and 50 dB, with passband ripples of 0.0065, 0.0012 and 0.0014 dB
(`hbf_coeffs.csv`, `results/plots/hbf_response.png`). The narrower classes use the same coefficients
and simply see more margin; designing per class was ruled out because `remez` does not converge at the
narrowest class with 7 taps and because a per-class coefficient ROM would change the hardware under
comparison.

`design_hbf.py` protects itself against a mis-specified band: it checks that every tap that *should* be
zero comes out of `remez` below 1e-3 before forcing it to exactly zero (the measured residuals are of
order 1e-5), and it exits with an error if the quantized response misses the stopband or ripple target.
The coefficients it ships are 154, −694, 2079, −5460, 20317 (HBF1), 513, −3543, 19416 (HBF2) and
−2138, 18520 (HBF3) in Q1.15; the largest side tap is 0.62, so 16-bit coefficients never saturate.

## 3.4 The CIC interpolator

The cascaded integrator-comb filter is the standard way to change a sample rate by a large factor
without multipliers. Its transfer function for order N and rate change R is

H(z) = [(1 − z^−R)/(1 − z^−1)]^N,

a cascade of N moving-average filters of length R. For an *interpolator* the structure is: N comb
stages (each y = x − x[−1]) at the low rate, zero-stuffing by R, then N integrators (each y = y[−1] + x)
at the high rate. The reference uses N = 3; this project supports R = 2 and R = 4, selected by one bit
(`r_sel`), giving total interpolation factors of 16 and 32 after the three half-band stages.

Three properties of the CIC shape the design:

**DC gain and normalization.** A zero-stuffing CIC interpolator has a DC gain of (RM)^N/R = R^(N−1):
exactly 4 for R = 2 and 16 for R = 4. Because the gain is a power of two, normalization back to the
Q1.(W−1) scale is a right shift by 2 or 4 bits — no multiplier. The design folds this shift together with
the change from the CIC's input width to the interpolator's output width into *one* signed shift count
s(R) = (N − 1)·log₂R − (W_OUT − W_IN), applied as a rounding right shift when s ≥ 0 and as an exact left
shift when s < 0, followed by one saturation. This matters for Contribution 2: when the precision sweep
narrows the CIC input to 11 bits while the output stays at 13, s becomes 0 and 2 at the two rates; in
the directed test configuration (10-bit input, 16-bit output, R = 2) it is −4 and the left-shift arm is
exercised.

**Register growth.** The integrators accumulate; their registers must be wide enough that the
wrap-around of two's-complement arithmetic never corrupts the *final* result. Hogenauer's bound for the
widest register is B_in + N·log₂(RM) = 16 + 3·2 = 22 bits at R_MAX = 4. The design sets
CIC_W = CIC_IN_W + 6 (22 bits at the baseline, 17 at the optimized profile), two bits above the tighter
interpolator-specific bound. Intermediate wrap-around inside the integrators is harmless: modular
arithmetic guarantees the correct result whenever the register covers the output's range, which is the
standard CIC argument and is stated in the module header. The Python model reproduces the wrap exactly
with `numpy.cumsum` followed by a modular sign restore after each integrator pass.

**Passband droop.** The CIC's frequency response is a sinc^N; it is not flat in the passband. At the
widest class the amplitude droop at the channel edge is a fraction of a percent, which the EVM estimator
sees as a small spectral tilt — the reason the float-chain floor rises from 0.032 % at L = 8 to 0.118 % at
L = 16 (`evm_floor.csv`). No droop compensation is added because the reference architecture has none.

## 3.5 Group delay, including the half sample

A linear-phase FIR with N taps delays the signal by (N − 1)/2 samples. For the half-band filters with
N = 4K − 1 this is 2K − 1 samples at the filter's *input* rate, an integer, which becomes (N − 1)/2 ×
L/2^k output samples for stage k in the chain. The CIC's group delay is N(R − 1)/2 = 3(R − 1)/2 output
samples: 1.5 for R = 2, 4.5 for R = 4. Summing everything (the transmit RRC contributes SPAN/2 symbols =
32·SPS_in·L output samples) gives the rational D_chain of Part 2.5. The CIC is the only term that can
make it half-integer, and it does so for every L ≥ 16. This is the single most consequential numerical
fact of the metrics layer; it is handled in the EVM estimator, verified by the half-sample guard test
and recorded in every CSV row as `d_total` and `d_frac`.

## 3.6 The interpolator as a whole: the factor map

The two-bit `interp_sel` selects the total factor. HBF1 and HBF2 are always active; HBF3 is bypassed for
L = 4; the CIC is bypassed for L ∈ {4, 8}:

| `interp_sel` | L | HBF1 | HBF2 | HBF3 | CIC R | Output tap | Output period (clock cycles) |
|---|---|---|---|---|---|---|---|
| 0 | 4 | on | on | idle | idle | HBF2 | 8 |
| 1 | 8 | on | on | on | idle | HBF3 | 4 |
| 2 | 16 | on | on | on | 2 | CIC | 2 |
| 3 | 32 | on | on | on | 4 | CIC | 1 |

"Idle" means that the stage's `in_valid` is gated to zero: it holds its state and does not toggle. This
is not only a correctness device; it is the basis of the power methodology (Part 11), because a Power
Analyzer run at the same clock for every L then measures the switching activity that L actually
requires.

## 3.7 Width conversion inside the interpolator

Every width change is a potential rounding, and every rounding is a potential point of disagreement
between Python and RTL. The design therefore pins exactly where conversions happen. Each HBF takes its
input width from the previous stage and produces its own output width, so its single output rounding is
the *only* rounding between consecutive HBFs. One standalone `resize_q` converts HBF3's output width to
the CIC input width (the pruning point Contribution 2 sweeps as `cic_in`). The CIC's normalizer lands
directly on the interpolator output width, so the CIC tap passes through the output multiplexer
unchanged. The HBF2 and HBF3 taps (used for L = 4 and L = 8) pass through a `resize_q` in the output mux,
which is the identity at the baseline and a rounding at the optimized profile (11 → 13 bits is a
widening, so in fact an exact shift there too). On the L = 16/32 path a sample is therefore rounded at
most four times plus the pre-CIC prune; the stage files `hbf1`, `hbf2`, `hbf3`, `cic_in`, `cic` and
`interp` that the golden exporter writes are recorded at exactly these widths.

## 3.8 Saturation flags

The interpolator exposes four sticky saturation flags (HBF1, HBF2, HBF3, and "CIC or either resize"),
which the top level forwards together with the SCS's magnitude and level clamps as `sat_flags[5:0]`.
The flags are an observability device: the shipped vectors produce none in the filter path, and a flag
that fired during an experiment would mean the amplitude normalization of Part 2.2 needs attention.

## 3.9 The fixed-clock convention

One decision from the design phase simplifies every later part and deserves to be stated here because it
is not how one might first imagine a multirate chain on an FPGA. **There is one clock, `f_clk`, for every
interpolation factor; an input sample arrives exactly once every P_IN = 32 cycles; the output appears
once every 32/L cycles.** The hardware is therefore throughput-limited to L/32 samples per clock (one
sample per clock only at L = 32), but every stage's input period is a *compile-time constant*: HBF1 32,
HBF2 16, HBF3 8, CIC 4 cycles. Each HBF carries a HALF_PERIOD parameter (16, 8, 4) that tells it when to
emit its odd-phase sample; the CIC carries IN_PERIOD = 4 from which it derives the high-rate slot strobe
that feeds the integrators. No separate tick signal exists. The HBF and CIC modules check in simulation
that their inputs really arrive no faster than their period and abort the simulation otherwise, so every
testbench inherits the check.

The convention makes the comparison across interpolation factors like-for-like (same clock, fewer
toggling samples at lower L) and it fixes the relationship between the clock and the real sample rates:
f_in = f_clk/32 and f_out = f_clk·L/32. With the 100 MHz timing target of the Quartus flow this would be
an input rate of 3.125 MHz, a scaled demonstration of the architecture rather than a 5G-rate deployment,
which is exactly what Part 12 says the project claims.

---

# Part 4 — The Signal Component Separator

## 4.1 Polar, outphasing and multilevel outphasing

A Cartesian transmitter needs I and Q. A **polar** transmitter needs the amplitude A = sqrt(I² + Q²) and
the phase φ = atan2(Q, I): the phase modulates a constant-envelope carrier and the amplitude modulates
the supply or the gain of the power amplifier, which can then run in a more efficient non-linear
regime. An **outphasing** transmitter goes one step further and avoids amplitude modulation entirely: it
represents the signal as the sum of two *constant-amplitude* phasors,

A·e^{jφ} = (A_max/2)·(e^{j(φ+θ)} + e^{j(φ−θ)}),   with   cos θ = A/A_max,

so that two switching-mode amplifiers each see a constant envelope and only the *outphasing angle* θ
between them encodes the amplitude. The price is that when A is small, θ approaches π/2 and the two
branches almost cancel, wasting power. **Multilevel outphasing** reduces that waste by letting the
common amplitude take one of N discrete levels A_k = k/N (N = 4 in this project): the level k is the
smallest one that can represent A, i.e. k = ceil(A·N), and the outphasing angle only has to bridge the
gap between A and A_k: cos θ = A/A_k. The reconstruction identity

(A_k/2)·(e^{jφ₁} + e^{jφ₂}) = A_k·cos θ·e^{jφ} = A·e^{jφ},   φ₁ = φ + θ,   φ₂ = φ − θ,

is exact, which has an important consequence for the whole project: the SCS adds no distortion of its
own in exact arithmetic, so whatever quality difference the metrics see between configurations comes
from the interpolation chain and from the finite word lengths, never from the outphasing
decomposition itself. `python/metrics/metrics.py::reconstruct` uses exactly this identity.

The SCS supports four modes selected by `mode_sel`: 0 Cartesian (the I/Q samples are passed to the
`iq_*` ports and the SCS fields are zero), 1 polar (amplitude and phase), 2 outphasing (`level_out` is
forced to N, so A_k = 1.0 and θ = acos(A)), 3 multilevel outphasing (the default and the thesis's
demonstration mode). Modes gate `in_valid` into the blocks that are not needed, so unused logic is idle
for the power measurement.

## 4.2 CORDIC in vectoring mode

CORDIC (COordinate Rotation DIgital Computer) rotates a vector by a sequence of fixed angles
α_i = atan(2^−i), i = 0, 1, 2, …, each rotation needing only shifts and adds because tan α_i = 2^−i. In
*vectoring* mode the goal is to rotate the input vector (x, y) onto the positive x axis; the accumulated
rotation angle is then the vector's phase and the final x is its magnitude times a known constant. Each
micro-rotation is

x_{i+1} = x_i − d_i·y_i·2^−i,   y_{i+1} = y_i + d_i·x_i·2^−i,   z_{i+1} = z_i − d_i·α_i,

with the direction d_i chosen to drive y toward zero: d_i = −1 if y_i ≥ 0, +1 otherwise. After ITER
iterations, x ≈ K·|v| with the CORDIC gain K = Π sqrt(1 + 2^−2i) ≈ 1.6468 (for 15 or more iterations), and
z ≈ atan2 of the folded input. The convergence range of the plain rotation sequence is about ±99.9°, so
the input is first *folded* into the right half-plane: if x < 0 the vector is negated and π is added to
the final angle.

Two details of the integer implementation matter enough to be stated as project-wide rules. The
direction rule at y = 0 is *exactly* "y ≥ 0 → d = −1" in both languages — the RTL tests the sign bit, the
Python uses `np.where(y >= 0, -1, 1)` and never `np.sign`, whose value at zero would skip a rotation
and produce a one-LSB divergence. And the gain compensation is a single multiplication by the Q1.15
constant K⁻¹ = round(0.607253·2¹⁵) = 19898 followed by a rounding shift and an unsigned saturation to
2^(W−1) − 1, so that the magnitude port's most significant bit is always zero and the downstream level
selection can rely on A < 1.0 without a second clamp.

For the zero vector the plain CORDIC has no special case: every stage sees y = 0 ≥ 0, so d = −1
throughout and the output phase is Σα_i = 18 182 BAM16 units (about 99.9°), while the magnitude is 0.
This is a don't-care — the reconstruction of a zero-magnitude sample is zero whatever its phase — and the
Python mirror reproduces it bit-exactly because it runs the same rule. The hybrid CORDIC (Part 6.1) does
special-case zero and emits phase 0, a harmless, documented difference.

**Accuracy of the integer CORDIC.** The textbook bound 2^−(ITER−1) rad describes the floating-point
algorithm. The integer datapath adds a second term: each stage floors its shifted x and y by up to one
LSB of the W+2-bit register, and the angular effect of a positional error scales as 1/|v|. The accepted
bound, tested on vectors with |v| ≥ 0.25, is |φ̂ − φ| ≤ 2^−(ITER−1) + 2·ITER·2^−(W−1)/|v|. Experiment A
(`results/tables/cordic_error.csv`, 20 000 vectors) measured, at W = ANG_W = 16, a maximum angle error of
4.78e-4 rad = 5.0 BAM16 LSB and a maximum magnitude error of 5.4 LSB at ITER = 15, with zero bound
violations at every iteration count; the error roughly halves per iteration from 1296.9 LSB at ITER = 4
down to about 8 LSB at ITER = 12, after which positional truncation dominates and the curve flattens
(7.9, 6.3, 5.3, 5.0 LSB at ITER 12..15). All of this is far below the 7-bit output step of 0.049 rad =
512 BAM16 LSB, which is precisely why the hybrid experiment can afford fewer iterations.

## 4.3 Angle representation: BAM

Angles are stored in *binary angle measurement*: an unsigned ANG_W-bit integer where 2^ANG_W represents
one full turn. The representation has one overwhelming advantage for hardware: adding or subtracting
angles with a plain modular adder implements the wrap-around at ±π for free, so φ ± θ never needs a
range check. One BAM16 LSB is 2π/65536 ≈ 9.6e-5 rad; the 7-bit outputs are simply the top seven bits of
the BAM word after rounding.

## 4.4 The arccosine by double-iteration CORDIC

The outphasing angle is θ = acos(t) with t = A/A_k ∈ [0, 1]. Two ways of computing it were considered:
vectoring on the pair (t, sqrt(1 − t²)) — which needs a square root, i.e. another CORDIC or a large table,
so it moves the cost rather than removing it — and the double-iteration CORDIC that the reference paper
uses. The project uses the latter, identically in the baseline and the proposed SCS, so that
Contribution 1 is isolated to the magnitude/phase CORDIC and the acos unit is a controlled variable.

The algorithm (Mazenc, Merrheim and Muller) rotates the unit vector (1, 0) until its x component equals
the target t. Each scheduled stage applies the micro-rotation of index i *twice*, so the vector norm grows
by the rational factor (1 + 2^−2i), which can be applied to the target t with a single shift-add
(t ← t + t·2^−2i) to keep the comparison x ≥ t exact. The angle accumulates 2·d·α_i per stage. The
"double" is thus not redundancy but the trick that keeps the comparison scale-consistent without a
multiplier.

**Why the plain schedule fails.** With the index sequence 0, 1, …, 14 the method does not converge near
t = 1: the first rotation by atan(1) = 45° twice overshoots and later stages cannot recover. Measured in
Experiment A (`results/tables/acos_error.csv`): the plain schedule's maximum error is 0.44 rad — about 18
times the 7-bit half-step — and its final angle at t = 1 is −0.345 rad instead of 0. The known fix (Lang
and Antelo) is to repeat the early indices. The project's `acos_reference.py` searched schedules and
selected **[0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]** — fifteen stages, the same stage count as the
paper's fifteen iterations — with a measured maximum error of 9.77e-4 rad in floating point and
1.408e-3 rad in 16-bit integer arithmetic, i.e. 0.057 of a 7-bit half-step. The alternative with one
fewer stage (ending at index 10) measures 2.366e-3 rad and also passes the gate, but with half the
margin; the sixteen-stage alternative [0,0,1,1,2,3,…,13] passes at more width pairs (44 of 81) at the
cost of an extra stage. The default was kept because it matches the paper's stage count.

**The gate.** The schedule is accepted only if, over *every* representable t (2^(W−1) + 1 values) and for
every width pair (W, ANG_W) in 8..16 × 8..16, the integer-exact model's maximum error stays within
π/128 rad (half a 7-bit step) and the accumulator never goes below −2^(ANG_W−2). The 81 results are
stored as the bit vector `ACOS_GATE_OK` in `rtl/cordic/cordic_tables_pkg.sv` and in
`results/tables/acos_gate.csv`. The design document expected the default schedule to pass everywhere; the
reviewer recomputed the map and found that it does not: it fails for CORDIC widths 8, 9 and 11 at every
angle width and for angle widths 8, 9 and 10 at every CORDIC width, passing 36 of the 81 pairs (decision
D4). This is not a defect to hide but a *constraint of the acos unit* that the precision sweep respects:
the sweep refuses to evaluate the failing pairs, which is why the CORDIC width could not be swept to 11,
9 or 8 and the angle width not to 10, 9 or 8 (Part 6.2). The top level additionally checks the gate bit
of its own width pair at elaboration time and refuses to build an unverified combination.

**Widths.** The norm growth of the default schedule is G = Π(1 + 2^−2i) = 7.2033 (the plain schedule's is
K² = 2.7118), so the acos datapath needs ceil(log₂ 7.2033) = 3 integer bits: ACOS_W = W + 3 (19 bits at the
baseline). The angle accumulator z is a *signed* ANG_W + 2-bit register because the sum of the doubled
angles exceeds 2π and z is transiently negative near t = 1; the output stage clamps it to [0, 2^(ANG_W−2))
so θ never exceeds π/2. The unit's latency is NSTAGES + 2 = 17 cycles (input register, fifteen stage
registers, output clamp register), measured in RTL simulation.

## 4.5 Level selection without a divider

Multilevel outphasing needs k = ceil(A·N) and t = A·N/k. A divider is avoided by an integer reciprocal
table RCP[k] = floor((N·2^W + k)/(2k)), which equals round(N·2^(W−1)/k) for every W and N of interest and
is a legal constant expression in both SystemVerilog and Python. Then t = min(2^(W−1), rnd_shr(A·RCP[k],
W − 1)); the clamp fires only when rounding pushes A·N/k a hair above 1.0 and is counted on
`sat_flag_lvl`. For A = 0 in mode 3, k = 0 and t is forced to 1.0 so θ rounds to 0; in mode 2 (`force_top`)
k = N unconditionally, which for A = 0 gives t = 0, θ = π/2 and a reconstruction of exactly zero, so no
special case is needed there either. The precondition k ≤ N holds because the CORDIC magnitude stage
guarantees A ≤ 2^(W−1) − 1; a directed vector in the common test set pins the corner A = 2^(W−1) − 1 →
k = N, t = 2^(W−1) − 1 for W ∈ {8, 12, 16} and N ∈ {2, 4, 8}.

## 4.6 Output quantization and the SCS word

The SCS produces, on every `out_valid`, a 7-bit amplitude A₇ = min(127, rnd_shr(A, W − 8)), and four
7-bit BAM angles: φ, θ, φ₁ = φ + θ and φ₂ = φ − θ, each rounded with the same rule
floor((φ + 2^(ANG_W−8))/2^(ANG_W−7)) mod 128, plus the 3-bit level. The testbenches and the golden files
pack these into one 44-bit word {amp, phase, theta, phase1, phase2, level3, 6 zero bits}, recorded once
per output sample. In Cartesian mode this word is legitimately all zeros, which is why the I/Q path has
its own verification stream (`top_iq`, Part 9).

## 4.7 The two SCS variants

`scs_baseline` and `scs_optimized` are structurally identical except for the CORDIC that computes
magnitude and phase: the baseline uses the 15-iteration `cordic_baseline` (latency 18 cycles), the
optimized SCS uses `hybrid_cordic` (latency ITER_H + 7 = 15 cycles at the chosen point). Both share the
level selector, the acos unit, a delay line that aligns the polar outputs with the longer outphasing path
(depth 1 + (NSTAGES + 2) = 18, derived from the parameters so it can never drift), the mode gating and the
output quantizers. The measured SCS latencies are 37 cycles (baseline) and 34 cycles (optimized), in
every mode.

---

# Part 5 — Fixed-point arithmetic

## 5.1 Q formats

A fixed-point number is an integer with an implied binary point. The project uses **Q1.(W−1)** for every
signal path: one sign bit and W − 1 fraction bits, so a W-bit two's-complement integer x_int represents
x = x_int/2^(W−1) in the range [−1, 1). Because every stage uses the same convention, a change of width
between stages is a pure shift of the binary point: widening appends zero fraction bits, narrowing drops
fraction bits (with rounding). Internal registers that must hold values above 1.0 use more integer bits:
the CORDIC's x and y are Q3.(W−1) (W + 2 bits, because the gain K and the √2 of a diagonal input can
reach 2.33), the acos datapath is Q4.(W−1) (growth 7.2), the CIC integrators Q7.(CIC_IN_W−1).

Angles use BAM (Part 4.3): unsigned, 2^ANG_W = 2π. Magnitudes are *unsigned* Q1.(W−1) carried in a W-bit
port with the top bit always zero.

## 5.2 Rounding versus truncation

Dropping fraction bits by truncation (floor) introduces a bias of half an LSB on average, and bias
accumulates through a chain of filters. Rounding to nearest removes the bias at the cost of one adder.
The project's **one rounding rule** is *round-half-up*: add 2^(s−1), then shift right arithmetically by
s. It is implemented once in SystemVerilog (`dsp_common_pkg::rnd_shr`) and once in Python
(`Quantizer.rnd_shr`), tested against each other with directed vectors, and used at every width
reduction in the design. Round-half-up has a tiny residual bias (exact halves always round up), which
*convergent* rounding (round half to even) avoids; Experiment D's rounding axis measured all three rules
jointly on the four chain widths from 16 down to 8 bits (`results/tables/precision_rounding.csv`): at 16
bits the worst EVM over the sweep set is 0.264 % (truncate), 0.262 % (round-half-up) and 0.261 %
(convergent), indistinguishable; at 11 bits truncation has already degraded to 0.426 % while both
rounding rules sit at 0.274 %; at 8 bits truncation reads 2.871 % against 0.511 % and 0.512 %. Truncation
is the only rule that separates visibly below 13 bits, and convergent rounding buys nothing measurable
over round-half-up, so the simpler rule was kept in the RTL.

A corollary of the rule is that `rnd_shr` is never called with a negative shift count. Where a width
change may require a *left* shift — `resize_q` when widening, the CIC normalizer when s(R) < 0 — the
direction is selected on the sign of an elaboration-time constant and the left-shift branch is an exact
shift with no rounding. Python raises `ValueError` and the RTL has a simulation-only `$fatal` on a
negative count, so the contract is enforced in both languages.

## 5.3 Saturation versus wrap

When a result exceeds the representable range, two's-complement arithmetic wraps around (a large positive
value becomes a large negative one), which is catastrophic for a signal. Saturation clamps the value at
the range limit instead, which is a small distortion. The design saturates at every width reduction
(`sat_s` for signed values, `sat_u(v, N)` for unsigned values with an explicit N-bit *ceiling*) and sets
a sticky flag so the event is observable. One deliberate exception is the CIC integrators, which must wrap
(Part 3.4). The Python `Quantizer` can also wrap, but only for exploration; the model that generates
golden vectors is locked to saturate, and the comparison tool refuses a golden set whose metadata
records a different overflow or rounding rule.

The distinction between a *port* width and a *ceiling* width is the one trap in this area. `sat_u(·, W−1)`
on the magnitude means "clamp to 2^(W−1) − 1 and zero-extend into a W-bit port": A ≤ 0.99997, the port's
MSB is always zero, and `level_select`'s k ≤ N follows without a second clamp. Writing `sat_u(·, W)` would
allow A ∈ [1, 2), make k reach 2N and overflow the 3-bit level field. The directed vector set pins the
correct behaviour.

## 5.4 The one-rounding principle and width-independent constants

Two further principles make the bit-exact comparison between Python and RTL possible across every width
the precision sweep may choose.

**At most one rounding per boundary.** Each place where a width is reduced rounds exactly once, and the
design document pins where those places are (Part 3.7). An implementation that rounded twice — say, the
CIC normalizing to 16 bits and then a resize to 13 — would produce a different integer than one that
rounds once, and *both* languages would have to agree on which to do. Pinning one datapath removes the
ambiguity.

**Width-independent generated constants.** The CORDIC angle table, the LUT's coarse angles, the acos
schedule constants and the level reciprocal are all needed at every width from 8 to 16 bits. Rather than
regenerating a table per width (and risking a Python/RTL mismatch in the regeneration), every table is
generated *once* at the maximum width (16 bits) and narrowed with the same `rnd_shr` rule at elaboration
time: α_i(ANG_W) = rnd_shr(α_i^(16), 16 − ANG_W), and likewise for the LUT's φ_c on the ROM read port. The
gain constants K⁻¹ and K_H⁻¹ are Q1.15 literals independent of W because the multiplier is (W + 2) × 16
and the product is shifted by 15 regardless of W. A verified consequence of the narrowing rule is that
α_i(ANG_W) ≥ 1 for i ≤ ANG_W − 2 and α_(ANG_W−1) = 0 for every ANG_W in 8..16 except 15, which is where the
hybrid CORDIC's *useful-iteration cap* I0 + ITER_H ≤ ANG_W − 1 comes from (Part 6.1).

## 5.5 Where the numbers live

The width profiles are the package `precision_config_pkg` in `rtl/precision/precision_config.sv`: BASE_*
widths (all 16, ITER 15) that define the paper-inspired baseline, and a `// BEGIN GENERATED` block of
OPT_* widths plus the hybrid point (OPT_LUT_ADDR_W, OPT_ITER_H) that has exactly one writer,
`python/config.py::write_opt_block`, called by the sweeps' `--apply` options. The block also carries
`CFG_HASH`, a SHA-1 of the OPT dictionary, the hybrid point, the acos schedule, the HBF tap counts and
the sweep parameters; the selector table package carries the same hash, and the regression refuses to
run if the two disagree (a stale table). Every testbench prints the hash next to its result.

---

# Part 6 — The three contributions in depth

## 6.1 Contribution 1: the hybrid LUT-CORDIC

### The idea

A vectoring CORDIC spends its first iterations resolving the coarse part of the angle (45°, 26.6°,
14.0°, …) and its last iterations the fine part. A look-up table can supply the coarse part in one clock
cycle: if the input vector's angle is known to lie within a small cell, a *coarse angle* φ_c stored for
that cell, together with cos φ_c and sin φ_c, lets us pre-rotate the vector by −φ_c, leaving only a small
residual angle that a CORDIC can resolve starting from a *later* iteration index I0 and running only
ITER_H iterations. The hybrid thus trades (15 − ITER_H) micro-rotation stages for one small ROM, four
constant-width multipliers for the pre-rotation, a leading-zero counter and three barrel shifters.
Whether that trade wins on FPGA resources is exactly what the Quartus flow must measure; what Python and
RTL simulation can establish is that it wins on latency and holds the signal quality.

### Indexing the table: normalization first

How should the table be indexed? A ratio Q/I needs a divider in front of the table, which costs more
than the iterations it saves. The raw top bits of I and Q fail for small-amplitude samples: a cell of
the table would then span a huge angular range and the residual CORDIC would have to start at i = 0
anyway. The design's answer is **octant folding followed by block normalization**: take |x| and |y|,
swap them if |y| > |x| so that 0 ≤ y ≤ x (the angle is now in [0, π/4]), count the leading zeros of x and
shift *both* components left by that count. The angle atan(y/x) is scale-invariant, so the shift does
not change it, but after it x's most significant bit is always 1, and the next B_X bits of x together with
the top B_Y bits of y form an address whose cell has a bounded angular extent. The cost is a CLZ and two
barrel shifters on the way in and one right shift to undo the scaling on the magnitude.

The address is split as B_X = floor((LUT_ADDR_W − 1)/2), B_Y = LUT_ADDR_W − B_X: y gets the extra bit
because the derivative of atan(y/x) with respect to y is between 0.5 and 1 on the normalized octant while
the derivative with respect to x is at most 0.5. `lut_generator.py` checks this rule against a brute-force
evaluation of every split and refuses to run if the rule is not within 1 % of the best; the measured
worst-case residual angles Δ_max are 0.0949, 0.0730, 0.0490, 0.0371 and 0.0249 rad for LUT_ADDR_W = 6..10,
i.e. 990, 762, 511, 387 and 259 BAM16 LSB (`results/tables/lut_geometry.csv`).

Each ROM word is 48 bits: the cell-centre angle φ_c as 16-bit BAM, and cos φ_c and sin φ_c as Q1.15. The
ROM is read with a registered port that narrows φ_c to the configured ANG_W by the common rounding rule,
so *one hex file per LUT size serves every angle width*. Cells with y > x are unreachable and filled with
the diagonal value.

### The residual CORDIC: where to start and how long to run

After the pre-rotation the residual angle is at most Δ_max. A CORDIC that starts at iteration index I0
and runs ITER_H iterations can resolve any angle up to Σ_{i=I0}^{I0+ITER_H−1} α_i + α_last (the standard
range condition). The *largest* I0 satisfying that condition for the given Δ_max is the right choice —
every iteration skipped at the front is a stage saved — and the set of valid I0 is downward-closed, so
"max" is the only meaningful choice. The measured values are I0 = 4 for LUT sizes 64 and 128, 5 for 256
and 512, 6 for 1024, essentially independent of ITER_H because the coverage is dominated by its first
term (`lut_geometry.csv`). The generator also asserts a coverage margin of at least 20 % for every
datapath width from 8 to 16 bits (the tightest measured margins are 31.6 %, 71.1 %, 27.6 %, 68.4 % and
25.7 % for the five sizes at ITER_H = 4), and it refuses an I0 below 1, because the Q3.(W−1) datapath can
only hold the residual CORDIC's gain if the sequence does not include i = 0.

Two more facts follow from I0 ≥ 4. The residual CORDIC's gain K_H = Π_{i=I0}^{I0+ITER_H−1} sqrt(1 + 2^−2i)
is at most 1.0026, so its Q1.15 reciprocal is close to one (32683 for I0 = 4; `hybrid_grid.csv`,
`kinv_h`). And because α_i(ANG_W) is zero for i ≥ ANG_W − 1, iterations beyond that index would change the
angle by nothing while still adding positional truncation error; the design therefore imposes the
**useful-iteration cap** I0 + ITER_H ≤ ANG_W − 1. At ANG_W = 16 and I0 = 4 this allows ITER_H ≤ 11 and it
excluded 24 of the 60 grid points of Experiment C; it also became a lower bound on the angle width the
precision sweep may choose: ANG_W ≥ I0 + ITER_H + 1 = 13 at the chosen point.

### The pipeline

`hybrid_cordic.sv` and `HybridCordicFixed` implement six steps: (1) octant fold, one cycle; (2)
normalize by CLZ, one cycle, with the zero input detected here (magnitude 0, phase 0); (3) ROM read, one
cycle; (4) pre-rotation x' = rnd_shr(x_n cos φ_c + y_n sin φ_c, 15), y' = rnd_shr(y_n cos φ_c −
x_n sin φ_c, 15), two cycles; (5) ITER_H residual micro-rotations with the same equations and direction
rule as the plain CORDIC; (6) gain compensation by K_H⁻¹, the inverse normalization shift, the saturation
to 2^(W−1) − 1, and the angle unfold φ_oct = φ_c + z_end, then undo the swap (π/2 − φ), the x sign (π − φ)
and the y sign (−φ), two cycles. Latency ITER_H + 7 = 15 cycles at the chosen point, measured.

### How the point was chosen (Experiments B and C)

Experiment B (`results/tables/lut_error.csv`) first asked what the table alone can do: with no residual
CORDIC the maximum angle error is simply Δ_max plus the φ_c quantization — 961, 740, 488, 383 and 247
BAM16 LSB for sizes 64 to 1024, with end-to-end EVM of 0.73 % down to 0.30 % at 64-QAM, 100 MHz class,
L = 16. The table alone is nowhere near the plain CORDIC's 5.0 LSB. Adding eight residual iterations
(the placeholder ITER_H = 8) brings every size to 6.8, 7.0, 4.6, 4.7 and 3.6 LSB, with EVM 0.258–0.260 %
versus the plain CORDIC's 0.260 % — the LUT size hardly matters once the residual CORDIC runs, because
the residual CORDIC's own positional error dominates.

Experiment C (`results/tables/hybrid_grid.csv`) then swept the full grid LUT_ADDR_W ∈ 6..10 × ITER_H ∈
4..11 under the cap (36 legal points, 24 skipped), measuring maximum angle error, magnitude error and the
worst EVM/ACLR over the six-case sweep set, together with a *control* series: a plain CORDIC with
ITER = I0 + ITER_H iterations and no LUT, which isolates the LUT's incremental benefit from the trivial
observation that 7-bit outputs do not need 15 iterations. The acceptance threshold was the plain
15-iteration CORDIC's error plus 2 LSB: 4.985 + 2 = 6.985 BAM16 LSB. Among the points meeting it, the
one with the smallest *cost proxy* (LUT entries × 48 bits + ITER_H × 108, the latter counting three adders
and three registers of W + 2 bits per stage) was chosen: **LUT_ADDR_W = 6 (64 entries), ITER_H = 8, I0 = 4**
(micro-rotations i = 4..11), cost proxy 3936, maximum angle error 6.77 LSB, magnitude error 3.7 LSB, worst
sweep-set EVM 0.262 % against the plain CORDIC's 0.269 %, worst ACLR −51.07 dB against −51.12 dB. The
choice is not degenerate: ITER_H = 7 at the same size measures 11.8 LSB and fails the threshold, and the
control point "plain CORDIC with 12 iterations" measures 7.9 LSB — so the 64-entry table buys roughly one
iteration-equivalent of accuracy at the same total reach, which is the honest size of the gain. The cost
proxy is declared in the CSV header and in the summary as a stand-in until Quartus numbers exist; it
makes the smallest table win whenever it meets the error threshold, and the FPGA resource columns of the
grid remain TBM.

The end-to-end effect on the ladder (`results/tables/final_comparison.csv`, 2048 symbols, 64-QAM,
100 MHz class, L = 16, mode 3): the baseline reads 0.2664 % EVM and −51.51 dB ACLR; the hybrid at BASE
widths reads 0.2645 % and −51.48 dB; and the output latency falls from 55 to 52 cycles. The hybrid is at
least as good on signal quality at 15 − 8 = 7 fewer iterations and 3 fewer cycles; its resource and power
cost against the removed stages is TBM.

## 6.2 Contribution 2: optimized stage-wise precision

### The question

Which word length does each stage actually need? Sixteen bits everywhere is the conservative baseline;
every bit removed from a stage removes adders, registers, multiplier width and switching activity
downstream. The project asks the question stage by stage for six keys: the three HBF output widths, the
CIC input width (the pruning point before the CIC), the CORDIC datapath width (which is also the
interpolator output width) and the angle width.

### The acceptance rule

A candidate width w for one key is accepted if, on *every* case of a fixed sweep set, the EVM is at most
5 % worse than the baseline's and the ACLR at most 0.5 dB worse, and both stay inside the absolute
profile-1 guard (8 % EVM, −30 dB ACLR). The baseline for this comparison is the BASE profile *with the
same hybrid point*, so the sweep measures Contribution 2 on top of Contribution 1, matching the ladder.
The sweep set is {64-QAM, 256-QAM} × {20, 50, 100 MHz class} × L = 16 × mode 3 — six cases — because
256-QAM at the widest bandwidth is the width-sensitive corner and sweeping only 64-QAM at one bandwidth
would pick widths that fail elsewhere. "At most 5 % worse than the baseline" is what the brief's success
Scenario A ("area down while EVM ≈ baseline") means in numbers. Sweeps run at 512 symbols for speed
(recorded in every CSV header); the shipped vectors use 2048.

Two kinds of candidate are refused *before* simulation and logged as `# refused` lines in the CSV
header: a (CORDIC width, angle width) pair whose acos gate bit is 0 (Part 4.4), and an angle width below
I0 + ITER_H + 1 (the useful-iteration cap of Part 6.1). With the chosen hybrid point this refused the
CORDIC widths 11, 9 and 8 (gate) and the angle widths 12 and 11 (cap) and 10, 9 and 8 (gate); the
admissible angle range was 13..16.

### The procedure and the result

`precision_sweep.py` first sweeps each key *one at a time* from 16 down to 8 bits with every other key at
16, recording EVM and ACLR per case and the accept flag. The measured minimum accepted widths
(`results/tables/precision_selected.json`, `precision_sweep.csv`) are **11, 11, 11, 11 bits for HBF1,
HBF2, HBF3 and the CIC input, 13 bits for the CORDIC datapath and 14 bits for the angle**. Below these the
EVM degrades beyond 5 % (for example the BASE EVM at 64-QAM/100 MHz is 0.2599 % and the worst-case
degradation allowed is therefore about 0.273 %).

The joint configuration — all six keys at their minima simultaneously — must then pass the same rule,
because errors add. The design prescribes a deterministic back-off (decision D5): start at the minima
and, while the joint configuration is rejected, raise by one bit the key whose single-key degradation at
its current width is largest, skipping refused values, until acceptance (BASE accepts by construction).
In this project the joint configuration at the one-at-a-time minima was **accepted at step 0** with a
worst EVM of 0.270 % and a worst ACLR of −50.73 dB over the sweep set, so no back-off was needed; the
trail of one entry is recorded in `precision_selected.json`. (A dry run during Phase A at the
placeholder hybrid point 8/8 had needed nine back-off steps and ended at 13/12/12/12/14/15; the
difference is the hybrid point: I0 = 4 admits angle widths down to 13 and the 64-entry table's residual
CORDIC starts two iterations earlier.) The `--apply` step wrote the result into the GENERATED block of
`precision_config.sv`; the configuration hash changed accordingly, and `experiment_final.py` asserted
the cap OPT_ANG_W = 14 ≥ I0 + OPT_ITER_H + 1 = 13 before any table was characterized against the new
profile.

The end-to-end effect on the ladder: hybrid + OPT widths reads 0.2713 % EVM and −51.30 dB ACLR at the
reference configuration, within the acceptance margins of the 0.2664 % / −51.51 dB baseline. What the
precision profile saves in ALMs, registers and power is TBM.

### The rounding axis

The same experiment also answers the brief's "analyse truncation versus rounding" question
(`precision_rounding.csv`, Part 5.2): the three rules are indistinguishable at 16–14 bits, truncation
separates below 13 bits and is 5.6 times worse at 8 bits, and convergent rounding offers no measurable
benefit over round-half-up. The RTL implements round-half-up only.

## 6.3 Contribution 3: configuration-aware adaptive interpolation

### Why L changes the quality at all

The SCS reconstruction identity is exact, so L does not act through the outphasing decomposition. It
acts through two mechanisms that the thesis must name. First, **oversampling gain on the 7-bit output
quantization noise**: the quantization noise of the amplitude and phase outputs is spread over the output
Nyquist band, so the fraction that falls inside the channel drops as 1/L — roughly 3 dB better ACLR and
√2 less quantization-noise EVM per doubling of L, until the chain's own filter residuals dominate. Second,
**the tap point**: L = 4 exits after HBF2, L = 8 after HBF3, L ≥ 16 passes through the CIC with its sinc³
droop and its own images, so the filter residuals differ per L. Neither mechanism is visible unless the
EVM estimator samples the symbol instants exactly, which is why the half-sample delay of Part 2.5 had to
be solved first.

### The characterization table

`interpolation_selector.py` runs the fixed-point model — at the OPT profile and hybrid point, i.e. the
datapath the selector will steer, which is why Experiment E runs *after* C and D — for every modulation
(4), bandwidth class (3) and interpolation factor (4) in mode 3, 512 symbols each, and records EVM and
ACLR (`results/tables/interp_table.csv`, 48 mode-3 rows plus 96 reported rows for modes 1 and 2 plus the
class-3 copies). The values are stored as integers evm_x100 = round(100·EVM%) and aclr_x10 =
round(10·ACLR_dB) in two 64-entry × 16-bit ROMs (`rtl/adaptive/interp_table_pkg.sv`), and *only the
integers are ever compared* — by the Python selector and by the RTL — so no float-versus-integer boundary
case can make the model and the hardware disagree.

At the reference configuration (64-QAM, 100 MHz class) the measured mode-3 values are EVM 0.457, 0.331,
0.265 and 0.227 % and ACLR −45.33, −48.28, −51.19 and −53.18 dB for L = 4, 8, 16, 32: both improve
monotonically with L, as the two mechanisms predict. The narrow 20 MHz class at 64-QAM reads 0.213 %
already at L = 4 and 0.135 % at L = 32, and the decisions below follow from exactly this difference
between classes.

### Quality profiles: derived from measurement, with a guard

The requested quality is a two-bit `quality_profile`: 0 relaxed, 1 standard, 2 strict, 3 "maximum"
(force L = 32). Fixed thresholds alone (the 3GPP-flavoured 12.5 % / −25 dB, 8 % / −30 dB, 3.5 % / −40 dB)
were kept as absolute *guards* a profile may never exceed — but the design anticipated, and Phase A
confirmed, that every L satisfies every guard, so a selector built on the guards alone would always pick
L = 4 for profiles 0–2 and contribution 3 would prove nothing (the "degenerate selector"). The targets are
therefore *derived from the measurement*: for the reference configuration, the target of profile p is
the geometric midpoint of the measured EVM at L_p and 2L_p (arithmetic midpoint in dB for ACLR), with
(L_0, L_1, L_2) = (4, 8, 16), capped by the guard. Measured: EVM targets 0.3891, 0.2960 and 0.2451 %,
ACLR targets −46.80, −49.73 and −52.18 dB, stored as the integers 39, 30, 25 and −468, −497, −522.

Because each target lies strictly between the two adjacent measured values, the smaller factor fails its
own profile at the reference configuration and the next one passes: profiles 0/1/2 select L = 8/16/32
there by construction. L = 4 is selected only where the measured table is *better* than the reference —
narrower bandwidth classes. A degenerate-selector gate (at least two distinct decisions over the 36
profile-0..2 entries *and* at least two distinct decisions over the three profiles at the reference
configuration; profile 3's forced value is excluded so it cannot mask a collapse) is evaluated by
`--derive-profiles` and exits 1 on failure; the measured sets are {0, 1, 2, 3} over the 36 decisions and
{1, 2, 3} at the reference.

### The decisions

The resulting decision table is bandwidth-dependent and modulation-independent (the EVM/ACLR of the
7-bit SCS output are set by the chain and the quantizers, not by the symbol alphabet):

| Bandwidth class | profile 0 | profile 1 | profile 2 | profile 3 |
|---|---|---|---|---|
| 20 MHz | L = 4 | L = 4 | L = 8 | L = 32 |
| 50 MHz | L = 4 | L = 8 | L = 16 | L = 32 |
| 100 MHz | L = 8 | L = 16 | L = 32 | L = 32 |

No fallback (no L satisfying the targets) fires anywhere. This is the configuration-aware saving: a
20 MHz-class signal at the standard profile is interpolated by 4 where the 100 MHz class needs 16, and the
whole chain then processes a quarter of the samples at the same clock. The RTL selector
(`interpolation_selector.sv`) reproduces every one of the 48 decisions exactly (unit testbench), and the
45-run regression confirmed the 15 selector-driven cases end to end: the top-level `top_sel` word
matched the model's expectation in every run.

### Scope and what is not claimed

The table was characterized in mode 3 and the profile guarantees apply to mode 3 only; modes 1 and 2
are steered by the same decision and their quality is *reported* in `interp_table.csv` (at the reference
configuration mode 2 reads 0.855 % at L = 4 down to 0.356 % at L = 32) but not guaranteed. Version 1 is
open-loop: the brief explicitly defers a closed-loop design with on-chip EVM and ACLR estimation to
future work because it would need an FFT, estimators and dynamic reconfiguration, multiplying the
project's scope. The selector's cost (one register and two 64-entry ROM comparisons, off the sample
path) and its power saving at lower L are TBM.

---

# Part 7 — The Python model, file by file

The Python tree is a package (`python/__init__.py` and one `__init__.py` per sub-package) with absolute
imports, run from the project root as `.venv/bin/python -m python.<pkg>.<module>`; every command-line
tool also inserts the project root into `sys.path` so `python python/x/y.py` works too. The tests live in
`python/tests/` and run with `.venv/bin/python -m pytest python/tests -q` (206 tests, about four seconds).
`docs/CODE_MAP.md` has the one-line summary of every file; this part explains what each one does, how it
is invoked, what it writes and who consumes it, in the order the data flows.

## 7.1 `python/config.py` — the single source of constants

Everything that more than one file needs lives here: the stimulus parameters (N_SYM = 2048 shipped
symbols, SWEEP_N_SYM = 512, seed 0x5A5A, RRC span 64 and roll-off 0.22, peak normalization 0.8), the
clocking constants (P_IN = 32, L_MAX = 32, the map interp_sel → L, the CIC rate per L), the half-band tap
counts (19, 11, 7) and half periods (16, 8, 4), the bandwidth classes (SPS 10/4/2 and their labels), the
modulation map, the quality-profile guards (12.5/8/3.5 % and −25/−30/−40 dB), the sweep set, the
acceptance margins (5 %, 0.5 dB), N_LEVELS = 4, the acos schedule and gate threshold, the rounding and
overflow mode names, and every file path.

It also owns three mechanisms. The **case grammar** `<mod>_<bw>_<L<L>|Q<q>>_<profile>_<cordic>[_m<mode>]`
(for example `qam64_bw100_L16_base_cordic` or `qam64_bw20_Q2_opt_hybrid_m1`) is parsed by `parse_case()`
and produced by `canonical_case()`; `_m3` is implied and never written, an `L` case names a fixed
interpolation factor, a `Q` case a quality profile for the selector. The 45-case regression list of the
design is generated from the grammar as `REGRESSION_CASES`. The **hashes**: `cfg_hash()` is the SHA-1 of
the current OPT profile, hybrid point, acos schedule, HBF taps and sweep parameters, embedded in
`precision_config.sv` and `interp_table_pkg.sv`; `gen_hash()` is a per-generator hash of its own inputs,
embedded in the three generator-owned packages (decision D1). And the **single writer**
`write_opt_block(updates)`, which rewrites only the `// BEGIN GENERATED … // END GENERATED` block of
`precision_config.sv` and recomputes the hash; `read_profiles()` reads the BASE and OPT profiles back.
`evm_floor(bw_sel, L)` reads the floor table lazily and raises a clear error asking for
`metrics --floor` when it does not exist, so no floor number is ever hard-coded (D7).

CLI: `--init` creates the initial `precision_config.sv` (OPT = BASE), `--hash` prints the hash,
`--cases` lists the regression, `--parse <case>` shows a parsed case.

## 7.2 `python/signal_generator.py` — the stimulus

`generate(mod_sel, bw_sel, n_sym, seed)` draws Gray-coded M-QAM symbols with `numpy.random.default_rng`,
upsamples them by SPS_in, applies the span-64 RRC, normalizes the peak magnitude to 0.8 and returns the
complex baseband together with the symbols and the taps. `rrc_taps(span, sps, alpha)` is the one RRC
prototype, also used by the EVM estimator. `write_iq_hex(path)` writes the 32-bit words
{I[15:0], Q[15:0]} in Q1.15, one per line, which is the input format of every testbench. The generator
refuses n_sym < 256 because the 64-symbol edge exclusion at each end would otherwise leave nothing to
measure.

## 7.3 `python/fixed_point/quantizer.py` — the arithmetic contract

The `Quantizer` class and module functions are the Python half of the fixed-point contract (Part 5):
`rnd_shr` (ValueError on a negative count), `sat_s`, `sat_u(v, N)` with the ceiling convention,
`resize_q`, `to_q`, `to_bam`, `cordic_dir` (`np.where(y >= 0, -1, 1)`), `alpha(i, ang_w)` from the
32-entry 16-bit angle table, `rcp(k, W, N)`, `clz`, the three rounding modes and the two overflow modes.
Everything is vectorized over numpy int64 arrays. `--emit-vectors` writes the 406 directed test vectors
(`data/python_output/common/dsp_common_vectors.hex`, 136-bit words {op, a, b, c, expected}) that the RTL
package test consumes: corner cases of every function, negative × negative products, the level-select
corner, reciprocals for several (W, N). These vectors are the first thing the RTL regression checks.

## 7.4 `python/filters/design_hbf.py` and `hbf_model.py`

`design_hbf.py` is a generator: it runs `remez` for the three filters at the single design point, performs
the self-checks of Part 3.3, quantizes to Q1.15, verifies the quantized response against the targets and
writes `rtl/filters/hbf_coeffs_pkg.sv` (tap counts, K, packed coefficient vectors, a gen_hash header),
`results/tables/hbf_coeffs.csv` and `results/plots/hbf_response.png`. It exits 1 if a target is missed, so
it can never silently ship coefficients that do not meet the specification.

`hbf_model.py` holds `HbfFloat` and `HbfFixed(w_in, w_out, coeffs)`. The fixed class computes the even
phase as an int64 `np.convolve` over the non-zero taps with one `rnd_shr`/`sat_s` at the output (shift
count (COEF_W − 1) + (W_IN − 1) − (W_OUT − 1)), the odd phase as `resize_q` of the delayed input, and
interleaves them. Every `*Fixed` class in the project has a vectorized `run()` over whole arrays and a
scalar `step()` that processes one sample with Python integers; `test_vectorization.py` asserts they
agree on 1000 random samples, so the scalar version is the oracle and the vectorized one is what the
experiments run.

## 7.5 `python/filters/cic_model.py` and `interpolation_model.py`

`CicFixed(w_in, w_out, R, N=3)` mirrors `cic.sv`: three comb passes by shifted subtraction, zero-stuffing
by stride assignment, three `cumsum` integrator passes each followed by the modular sign restore, then the
two-direction normalizer and saturation of Part 3.4. `test_cic.py` checks it against direct difference
equations at five (W_IN, W_OUT, R) configurations including the two with a negative shift count.

`InterpolatorFixed(cfg)` composes the three HBFs, the single pre-CIC `resize_q`, the CIC with its output
width equal to the interpolator output width, the gating per `interp_sel` and the output mux resize on
the L = 4/8 taps, and returns the per-stage integer arrays `hbf1, hbf2, hbf3, cic_in, cic, interp` plus
saturation counts (the CIC-path resize counted only on L ≥ 16, decision D8). `InterpolatorFloat` is the
floating-point reference used for the Tier 2 bounds and the float-chain floor.

## 7.6 The CORDIC family: `python/cordic/`

`cordic_reference.py` holds `CordicVectoringFixed(W, ANG_W, ITER)` and the float reference, and —
through `--emit-pkg` — writes `rtl/cordic/cordic_tables_pkg.sv` in one piece: the ALPHA16 table and
`alpha_of()`, KINV_Q1_15 = 19898, and the acos constants that `acos_reference.py` computes (the two
scripts share one writer so the package is never half-updated).

`acos_reference.py` holds `AcosDoubleIterFixed`, the schedule search, the exhaustive 81-pair gate of
Part 4.4, and writes `results/tables/acos_error.csv` (per-schedule errors) and `acos_gate.csv` (the map).
It exits 1 only if the *default* schedule fails at (16, 16); the per-pair results are data for the sweep.
`acos_constants()` exposes the schedule, stage count, integer bits and gate bits to other tools, and
`acos_gate_idx(w, ang_w)` the bit index convention shared with the RTL package.

`cordic_error.py` measures the plain CORDIC on 20 000 random vectors with magnitude ≥ 0.25 for ITER
4..15 and writes `cordic_error.csv` (Part 4.2).

`lut_generator.py --all` builds the five angle LUTs: the split rule and its brute-force check, the
cell-centre angles, Δ_max from the cell corners, I0 for every (size, ITER_H) with the 20 % margin
assertion over W 8..16, KINV_H, and writes `rtl/cordic/mem/angle_lut_{64,128,256,512,1024}.hex`,
`rtl/cordic/hybrid_points_pkg.sv` (I0_TBL, KINV_H_TBL, DMAX_BAM_TBL, `hp_idx()`, `i0_of()`,
`kinv_h_of()`) and `results/tables/lut_geometry.csv`. It knows nothing about the useful-iteration cap,
which depends on ANG_W and is applied only where ANG_W is known (the experiments, the sweep, the RTL
elaboration check).

`hybrid_cordic.py` holds `HybridCordicFixed(W, ANG_W, LUT_ADDR_W, ITER_H, I0, KINV_H, lut)` — the six
steps of Part 6.1 — and the helper `hybrid_point(aw, ih)` returning (I0, KINV_H) for a point.

## 7.7 `python/scs/scs_model.py`

`level_select` and its scalar twin implement the integer level selection; `ScsFixed(cordic='baseline' |
'hybrid')` composes the chosen CORDIC, the level selector, the acos unit, the phase combination, the
7-bit quantizers and the mode gating, producing the fields of the 44-bit SCS word exactly as the RTL
registers them; `ScsFloat` is the floating-point reference.

## 7.8 `python/metrics/` — EVM, ACLR, reconstruction, floors

`evm.py` is the estimator of Part 2.5 with the rational chain delay, the shifted matched filter, the
normalized-correlation δ search and the LS gain; its result dictionary records `d_chain`, `d_frac`, `n_c`,
`delta` and `sps_out`, which `metrics.py` writes into every EVM CSV row. `aclr.py` is the Welch estimator
of Part 2.6 with the amended segment rule. `metrics.py` provides `reconstruct(outputs, mode)`,
`evaluate(x_hat, symbols, bw_sel, L)` returning EVM and ACLR with the delay fields, and the `--floor` CLI
that writes `results/tables/evm_floor.csv`: per bandwidth class the no-chain floor (row L = 0) and, per L,
the float-chain floor, the frac-ignored floor, the delay fields and the three 7-bit mode floors.

## 7.9 `python/fixed_point/fixed_point_model.py` — the chain and the golden exporter

`run_chain(cfg, iq)` composes `InterpolatorFixed` and `ScsFixed` from a configuration dictionary (widths,
iteration counts, hybrid flag and point, L or quality profile, mode, N_LEVELS, rounding and overflow
rules) and returns per-stage integer arrays, the CORDIC/acos fields, the SCS fields and the packed 44-bit
word, the left-aligned I/Q top word, saturation counts, the reconstructed complex output and, when asked,
the floating-point reference and the RMSE of every stage against it (`rmse_fxp`, the Tier 2 basis). For
a selector-driven (`Q`) case it calls `InterpolationSelector.select()` to derive L and records the
expected decision. A full 512-symbol case runs in about ten milliseconds of model time.

The exporter half writes the golden sets: `--case <name>` (repeatable), `--all-cases` (the 45 regression
cases), `--cic-directed` (the negative-shift CIC set) and `--hybrid-grid` (36 legal hybrid points). For
each case it writes `data/input/<case>_iq.hex`, the stage files under `data/python_output/<case>/`
(`hbf1.hex`, `hbf2.hex`, `hbf3.hex` for L ≥ 8, `cic_in.hex` and `cic.hex` for L ≥ 16, `interp.hex`,
`cordic.hex` or `hybrid.hex`, `acos.hex` in modes 2–3, `scs.hex`, `top.hex`, `top_iq.hex`),
`top_sel.txt`, `meta.json` (every width, count, packing, expected selector decision, EVM/ACLR, hash),
`meta.plusargs` (the one line of `+KEY=value` arguments the testbench reads) and `bounds.json` (Tier 1 =
0 LSB, Tier 2 = 1.05 × RMSE_fxp, EVM + 0.05 %, ACLR + 0.2 dB). It asserts zero HBF/CIC saturations for
every shipped case. The whole 45-case export is about ten seconds and 445 MB, which is why `data/` is
gitignored and regenerated with `make goldens`.

## 7.10 `python/fixed_point/precision_sweep.py`

The Experiment D engine of Part 6.2: one-at-a-time sweep, refusals, acceptance rule, deterministic joint
back-off, `results/tables/precision_sweep.csv` (with `# refused` and `# backoff` header lines),
`precision_selected.json` (parameters, minima, joint result, back-off trail, refusals, base results,
accepted widths), and `--apply` / `--apply-json` through `config.write_opt_block`.

## 7.11 `python/adaptive/interpolation_selector.py`

The Experiment E engine of Part 6.3. Characterization (`interp_table.csv`), `--emit` (the package
`interp_table_pkg.sv` with the ROMs and the targets, plus the 48-line `decisions.hex` and its
`meta.plusargs` for the RTL selector test), `--derive-profiles` (midpoint targets, guard cap,
degenerate-selector gate, re-emit with `profile_source=derived`), `--reuse` (re-emit from the existing
CSV without re-simulating, hash-checked). The class `InterpolationSelector` loads the table with a hash
check and `select(mod_sel, bw_sel, quality_profile)` returns (interp_sel, sel_fallback) using the integer
columns only.

An operational note: `gen_all.py` (and therefore `make python-model`) re-characterizes this table at the
current precision profile. Before the integration pass this re-emitted the package at the *guard* targets
and silently overwrote the derived-target package, table and `decisions.hex` that the golden vectors and
the regression were built against (same hash, different targets, different decisions — 15 `Q*` runs would
then fail on `top_sel`). `--emit` now reads the existing CSV first: if it is `profile_source=derived` at
the current `cfg_hash`, the targets are re-derived after characterization and the three files come out
byte-identical to the committed ones. A changed profile (after an `--apply`, hence a new hash) still gets
the D1 guard targets until `experiment_final.py` derives new ones, and `--guard-targets` forces the guard
table explicitly. The manual restore `.venv/bin/python -m python.adaptive.interpolation_selector --emit
--reuse --derive-profiles` still works and is what `make goldens` runs.

## 7.12 `python/gen_all.py`

The bootstrap: `metrics --floor` → `design_hbf` → `cordic_reference --emit-pkg` → `acos_reference
--emit-pkg` → `lut_generator --all` → `quantizer --emit-vectors` → `interpolation_selector --emit` →
`gen_wrappers`, aborting on the first failure. It regenerates every generated package and table in about
seven seconds and is the first half of `make python-model` (the second half is pytest).

## 7.13 `python/experiments/`

`experiment_cordic.py` (A), `experiment_lut.py` (B, and C with `--hybrid`, `--apply`),
`experiment_precision.py` (D, `--apply`, `--rounding`), `experiment_interpolation.py` (E, `--emit`,
`--reuse`, `--derive-profiles`) are thin orchestration layers over the engines above that add the plots
listed in Part 10. `experiment_final.py` enforces the mandated order C → apply → D → apply → cap assert → E
→ derive-profiles → re-emit → `gen_wrappers`, calling `gen_all` before and after each apply, and writes the
Experiment F ladder skeleton `final_comparison.csv/.md` with the Python EVM/ACLR of every rung and TBM in
every FPGA cell. `gen_wrappers.py` generates the 65 experiment wrappers, the 69 per-wrapper Quartus
revisions plus the two alias revisions, the project file, the nested compile list and `wrappers.csv`,
deleting stale generated files first so the set is always consistent with the current OPT point.
`plot_baseline.py` draws the Phase-1 time-domain, constellation and spectrum plots for one case and both
models. `results_summary.py` renders `docs/results_summary.md` from the CSVs and the regression summary,
idempotently (`--check` compares without writing). `run_all_experiments.py` runs A → B → final →
plot_baseline → results_summary as subprocesses and records the wall times (47.4 s in total on the
development machine, well inside the 15-minute budget) in `results/reports/experiments_wall_times.md`.

## 7.14 `python/verify/`

`hexio.py` is the hex exchange contract shared by the exporter and the comparator (`pack`/`unpack`
MSB-first fields, `write_hex`/`read_hex`, plusargs rendering). `compare_rtl.py` compares a case's RTL
output files with the golden files (Part 9.5). `run_all.py` is the one-command regression (Part 9.6).
`check_docs.py` checks this documentation set against the tree and the tables (Part 9.8).

## 7.15 `python/tests/`

Twenty test files, 206 tests. Beyond the per-module checks listed in `docs/CODE_MAP.md`, four tests
protect project-wide invariants: `test_vectorization.py` (scalar = vectorized for every fixed class, and a
grep that forbids `np.sign` in the model files), `test_cfg_hash.py` (the generated packages carry the
current hashes), `test_metrics.py` (the floors, the half-sample guard and the ACLR-versus-`freqz`
agreement), and `test_gen_wrappers.py` (the committed generated set is exactly what the generator would
produce now, and the regression inventory has 45 top-level runs, 12 VCD cases, 36 grid points and 70
elaboratable tops).

---

# Part 8 — The RTL, module by module

The RTL is SystemVerilog-2012 restricted to a conservative subset (`always_ff`/`always_comb`, `logic`,
packages, packed arrays, `$readmemh`, explicitly sized signed arithmetic; no interfaces, classes,
unpacked-array ports or `let`). Every module header states its purpose, parameters, ports, latency in
cycles and the Python class it mirrors. Every simulation-only construct — elaboration `$fatal` checks,
cadence checkers, `$dump*` — is wrapped in `` `ifndef SYNTHESIS ``, and the Quartus settings define
`SYNTHESIS` explicitly so the synthesizer never sees them. Part-selects of signed packed tables are
wrapped in `$signed()` (decision D9) and package constants in parameter lists carry an explicit package
scope. The compile order is `rtl/filelist.f`: the six packages first, then modules in dependency order,
then the tops and the nested list of generated wrappers.

## 8.1 `rtl/common/dsp_common_pkg.sv`

The RTL half of the fixed-point contract: `rnd_shr`, `sat_s`, `sat_u`, `resize_q`, `resize_q_sat`, `clz`
and `rcp_of(k, W, N)` as `function automatic` on 64-bit values, so one definition serves every width.
`rnd_shr` carries the simulation-only `$fatal` on a negative count. Mirrors `quantizer.py`; tested
word-for-word by `tb_dsp_common` on the 406 directed vectors, all nine operations (including the
level-select arithmetic and the reciprocal, whose RTL module arrived a phase later and had to reproduce
the pinned result).

## 8.2 `rtl/filters/hbf.sv`

Parameters W_IN, W_OUT, COEF_W (16), NTAPS, K, the packed COEFFS from `hbf_coeffs_pkg`, HALF_PERIOD.
Ports: clock, reset, `in_valid`, `din`, `out_valid`, `dout`, `sat_flag`. On each `in_valid` the 2K-entry
delay line shifts; stage A registers the K symmetric pre-adds (W_IN + 1 bits), stage B the K products
and their adder-tree sum at full width, stage C applies the single `rnd_shr`/`sat_s` and emits the even
phase three cycles after the input. A down-counter loaded with HALF_PERIOD emits the odd phase — the
delay-line tap x[n − (K − 1)] through `resize_q` — exactly HALF_PERIOD cycles after the even one. The
multipliers are constant-coefficient; whether Quartus maps them to DSP blocks or to logic is left to the
tool and will be read from the fit report (TBM). The simulation-only cadence checker aborts if two inputs
arrive closer than 2·HALF_PERIOD cycles. Latency 3 cycles, measured. Mirrors `HbfFixed`; instantiated
six times (I and Q for three stages) by the interpolator.

## 8.3 `rtl/filters/cic.sv`

Parameters W_IN, W_OUT, N = 3, R_MAX = 4, CIC_W = W_IN + 6, IN_PERIOD = 4. Ports include `r_sel`
(0 → R = 2, 1 → R = 4; a change clears all state). Three comb stages, each a register and a subtractor
with one pipeline register, make `comb_valid` three cycles after `in_valid`; the comb output is loaded
into the zero-stuff register and the slot counter is cleared on `comb_valid`; a slot strobe fires every
IN_PERIOD/R cycles (slots 0 and 2 for R = 2, every slot for R = 4), feeding the comb output once and zeros
R − 1 times into three wrap-around integrators. The integrators are a per-clock pipeline enabled by the
strobe delayed one stage at a time, which is why the latency is 8 cycles for *both* rates (a pipeline
clocked on the strobe itself would be 11 at R = 2). The normalizer is the two-direction shift of Part 3.4
with `localparam int S_R2 = 2 − (W_OUT − W_IN)` and `S_R4 = 4 − (W_OUT − W_IN)`, each arm a ternary on the
sign of its own constant so no shift operator ever sees a negative or run-time count, followed by one
`sat_s`. The slot counter parks after each `comb_valid`, so an idle input produces no output and the word
counts match `CicFixed` exactly. Latency 8, measured at both rates and in the directed negative-shift
configuration. Mirrors `CicFixed`.

## 8.4 `rtl/filters/interpolator.sv`

Parameters HBF1_W, HBF2_W, HBF3_W, CIC_IN_W, OUT_W (= CORDIC_W), COEF_W, P_IN = 32. Ports: clock, reset,
`interp_sel[1:0]`, `in_valid`, `i_in[15:0]`, `q_in[15:0]`, `out_valid`, `i_out`, `q_out` (OUT_W bits),
`sat_flags[3:0]`. Two identical chains for I and Q with the pinned width wiring of Part 3.7, HBF half
periods 16/8/4 and CIC input period 4, `in_valid` to HBF3 gated by `interp_sel != 0` and to the CIC by
`interp_sel[1]`, `r_sel = interp_sel[0]`, and a registered output multiplexer. Latency 7 / 10 / 18 / 18
cycles for L = 4 / 8 / 16 / 32, measured. Mirrors `InterpolatorFixed`; instantiated by `dsp_top` as
`u_interp`, whose internal stage registers the system testbench probes hierarchically.

## 8.5 `rtl/cordic/cordic_baseline.sv`

Parameters W, ANG_W, ITER. The quadrant fold (one cycle, W + 2-bit registers so negating −2^(W−1) cannot
overflow), ITER micro-rotation stages each with `alpha_of(i, ANG_W)` evaluated in a localparam, the gain
stage (one (W + 2) × 16 multiplier, `rnd_shr` by 15, `sat_u(·, W − 1)`, zero-extended, `sat_flag_mag`),
and the phase add. Latency ITER + 3 = 18, measured. Mirrors `CordicVectoringFixed`.

## 8.6 `rtl/cordic/acos_unit.sv`

Parameters W, ANG_W, ACOS_INT_BITS, NSTAGES and the packed SCHED from `cordic_tables_pkg` (explicit
package scope in the parameter list, because a bare package name is not visible there before an import).
One pipeline register per scheduled stage, two cascaded add/subtract levels per stage (the double
rotation), the scaled t with its shift-add, the signed (ANG_W + 2)-bit accumulator and the output clamp.
Latency NSTAGES + 2 = 17, measured. Mirrors `AcosDoubleIterFixed`.

## 8.7 `rtl/cordic/angle_lut.sv`

Parameters LUT_ADDR_W, ANG_W, LUT_FILE. A `logic [47:0] mem [0:2^LUT_ADDR_W − 1]` initialized by
`$readmemh` in an `initial` block — the pattern Quartus is expected to infer as M10K memory, which the
fit report must confirm (TBM). `LUT_FILE` defaults to the string "auto", which selects
`rtl/cordic/mem/angle_lut_<size>.hex` through a static generate case on LUT_ADDR_W; an explicit path still
works. The reason for "auto" is an iverilog limitation found in Phase D: a wrapper whose LUT size is a
package constant cannot build the file name as a string expression (a ternary on untyped strings is
zero-padded, and `parameter string` does not pass through several hierarchy levels), while an untyped
string *literal* passes through four levels fine. The read port is registered and narrows φ_c with
`rnd_shr(phi_c16, 16 − ANG_W)`. Latency 1.

## 8.8 `rtl/cordic/hybrid_cordic.sv`

Parameters W, ANG_W, LUT_ADDR_W, ITER_H, I0, KINV_H, LUT_FILE. The six steps of Part 6.1 as a pipeline
with one register per step and per residual iteration; the zero input is detected at the normalization
step; the elaboration-time `$fatal` enforces the useful-iteration cap I0 + ITER_H ≤ ANG_W − 1 (verified to
fire for LUT_ADDR_W 10 with ITER_H 12 at ANG_W 16). Latency ITER_H + 7 = 15 at the chosen point, measured
(and 11, 16, 17 at ITER_H 4, 9, 10 in the grid runs). Mirrors `HybridCordicFixed`.

## 8.9 `rtl/scs/level_select.sv`

Parameters W, N_LEVELS (1..7), LVL_W. Computes k by the constant multiply of Part 4.5, `force_top` → N,
t through the integer RCP table built from `dsp_common_pkg::rcp_of` in a constant function, the clamp
with `sat_flag_lvl`. Latency 1. Mirrors `scs_model.level_select`.

## 8.10 `rtl/scs/scs_baseline.sv` and `scs_optimized.sv`

Ports: clock, reset, `mode_sel[1:0]`, `in_valid`, `i_in`, `q_in` (W bits), `out_valid`, `amp_out[6:0]`,
`phase_out[6:0]`, `theta_out[6:0]`, `phase1_out[6:0]`, `phase2_out[6:0]`, `level_out[LVL_W−1:0]`,
`sat_flag_mag`, `sat_flag_lvl`. The CORDIC feeds the amplitude quantizer and the polar delay line on one
side and the level selector and acos unit on the other; the final stage combines φ ± θ modulo 2^ANG_W,
rounds the four angles to 7 bits and applies the mode gating (amplitude and phase computed in modes 1–3,
zero in mode 0; the outphasing fields computed in modes 2–3, zero otherwise); `out_valid` and the latency
are identical in every mode. Latencies 37 (baseline) and 34 (optimized = ITER_H + 26), measured in all
four modes. Mirror `ScsFixed(cordic='baseline' | 'hybrid')`.

## 8.11 `rtl/adaptive/interpolation_selector.sv`

Parameters: the two 64 × 16-bit packed ROMs and the two 4 × 16-bit target vectors, defaulted from
`interp_table_pkg`. Ports: clock, reset, `mod_sel`, `bw_sel`, `quality_profile`, `interp_sel`, `sel_valid`,
`sel_fallback`. For profiles 0–2 four `ok_l` terms are continuous assigns in a generate loop (the ACLR
slices compared as `$signed` — a part-select is unsigned and negative dB values would otherwise compare
wrongly), a `casez` priority encoder picks the smallest satisfying l, no match gives 3 with the fallback
flag, profile 3 gives 3 without it; the output is registered and `sel_valid` is held high after the first
evaluation. Latency 1, off the sample path. Mirrors `InterpolationSelector.select()`; the unit testbench
sweeps all 48 inputs and matched `decisions.hex` exactly.

## 8.12 `rtl/top/dsp_top.sv` and the wrappers

The one parameterized core (Part 1.3): parameters USE_HYBRID_CORDIC, INTERP_SEL_SOURCE (0 constant
FIXED_INTERP_SEL, 1 the `interp_sel_port` input, 2 the selector), the six widths and ITER, the hybrid point
(LUT_ADDR_W, ITER_H, I0, KINV_H, LUT_FILE), N_LEVELS, P_IN. Ports: clock, reset, `in_valid`, `i_in`, `q_in`,
`mode_sel`, `mod_sel`, `bw_sel`, `quality_profile`, `interp_sel_port`, `iq_valid`, `iq_i_out`, `iq_q_out`,
`out_valid`, the five 7-bit SCS fields, `level_out[2:0]`, `interp_sel_out`, `sel_fallback`,
`sat_flags[5:0]`. The interpolator's registered output is left-aligned to 16 bits onto the `iq_*` ports
and strobed by `iq_valid`; the SCS word appears SCS_LATENCY cycles later on `out_valid`. There is
deliberately **no alignment delay line** between the two: it would cost 1184 (baseline) or 1088 (proposed)
flip-flops that exist only as a test hook, would differ between the two tops and would pollute the
register and power columns of the comparison. `interp_sel_q` is one register with reset value 2 (D6).
Elaboration checks: OUT_W ≤ 16, N_LEVELS ≤ 7 (the fixed 3-bit level port), and the acos gate bit of the
configured (CORDIC_W, ANG_W). Both SCS generate branches are named `g_scs` and every wrapper instantiates
the core as `u_core`, so one hierarchical probe path serves every wrapper in the testbench. Mirrors
`run_chain` (stages `top`, `top_iq`, `top_sel`). Measured latencies: 55 cycles baseline and 52 cycles
proposed at L = 16 (44/47/55/55 and 41/44/52/52 across L = 4/8/16/32), `iq_valid` after 7/10/18/18.

The four hand-written wrappers fix the three parameters by localparams (exposed so the testbench can
check that a case is compatible with the wrapper): `dsp_top_baseline` (plain CORDIC, constant L = 16,
BASE widths), `dsp_top_baseline_rt` (plain CORDIC, port-driven L), `dsp_top_exp_opt_hybrid_rt` (hybrid,
OPT widths, port-driven L) and `dsp_top_proposed` (hybrid, OPT widths, selector). The 65 generated
wrappers (`dsp_top_exp_hybrid_<aw>_<ih>` and `_rt` for the 19 legal grid points, `dsp_top_exp_prec_<key>_<w>_rt`
for the 26 non-refused one-key precision points and `dsp_top_exp_prec_joint_rt`) exist so that Quartus can
measure Experiments C and D point by point; they are synthesis-only — the generic modules are proven
bit-exact once at the OPT point and optionally on the whole grid — and every one of them elaborates
warning-free under `iverilog -Wall` (70 of 70 tops, 1.7 seconds).

`de1_soc_demo_top.sv` is the board demo (decision D11): the proposed core driven directly from the
50 MHz oscillator, reset on KEY[0], `mode_sel` on KEY[2:1], `quality_profile` 1 or 3 on KEY[3], a
4096-word stimulus ROM read from the gitignored input hex file, `in_valid` every 32 cycles, and every
output XOR-folded onto the ten red LEDs so synthesis prunes nothing. It is an "alive" indicator for the
lab, not a measurement target.

---

# Part 9 — The verification flow

## 9.1 The principle

Every RTL module mirrors an integer-exact Python class that starts from zero state exactly like the
hardware, so the expected agreement is *bit-exact*: zero LSB of difference on every output word of every
stage. This is Tier 1 and it is the acceptance criterion. Tier 2 — the quality of the RTL output against
the floating-point golden model, within bounds derived from the fixed-point model's own error — exists for
diagnosis and for the end-to-end case; it never substitutes for Tier 1. A Tier 1 failure that is still
inside Tier 2 is a rounding divergence to be fixed, not accepted. The project ended with Tier 1 met on all
62 regression runs and Tier 2 on all 45 top-level runs.

## 9.2 The hex contract

Stimulus and golden data are exchanged as ASCII hex files, one word per line, written by Python
(`hexio.write_hex`) and by the testbenches (`$fwrite(fd, "%0h\n", word)`, no zero padding) and read with
`$readmemh`-compatible parsing on the RTL side and `int(line, 16) & mask` on the Python side, so leading
zeros are irrelevant. Multi-field words are packed MSB-first in a fixed order recorded per stage in
`meta.json` (field name, width, type signed/unsigned/angle): `{I, Q}` for the filter stages, `{mag, phase}`
for the CORDICs, `{t, theta}` for the acos unit, the 44-bit SCS word, the 32-bit left-aligned `top_iq`
word. The input file `data/input/<case>_iq.hex` holds `{I[15:0], Q[15:0]}`.

## 9.3 The case grammar and the directories

A case name encodes everything a testbench needs: modulation, bandwidth class, either a fixed L or a
quality profile, the width profile (`base` or `opt`), the CORDIC (`cordic` or `hybrid`) and an optional
mode suffix (`_m0`, `_m1`, `_m2`; `_m3` implied). Golden data lives in `data/python_output/<case>/`, RTL
output in `data/rtl_output/<case>/`, and because the directories are keyed by the full name the four
modes of a configuration never overwrite each other. Directed sets have their own directories:
`common/` (the 406 package vectors), `selector/` (the 48 decisions), `cic_directed/w10_w16_r2/` (the
negative-shift CIC), `hybrid_grid/h<aw>_<ih>/` (36 points). All of `data/` is gitignored and regenerated.

## 9.4 Compile-time and run-time control: `-P`/`-D` and `meta.plusargs`

Values that change the hardware under test go through the iverilog command line (decision D2):
`-DTOP_WRAPPER=<wrapper>` selects which top `tb_dsp_top` instantiates; `-P tb_<x>.USE_OPT=1` makes a unit
testbench pick the OPT widths from `precision_config_pkg`; `-P tb_hbf.STAGE=k`, `-P tb_cic.W_IN/W_OUT`,
`-P tb_hybrid_cordic.LUT_ADDR_W/ITER_H`, `-DSCS_VARIANT=scs_optimized` select instances and points. Values
that only steer the simulation go through one generated line of plusargs,
`data/python_output/<case>/meta.plusargs` — `+CASE +N_IN +N_OUT +MODE +MOD_SEL +BW_SEL +QP +INTERP_SEL
+EXP_SEL +EXP_FB` — which `tb/run_iverilog.sh` passes to `vvp`; the testbenches use only `$value$plusargs`,
and the comparator checks that the plusargs file agrees with `meta.json`. The script also names the build
artefact after the testbench, wrapper, case and extra arguments so parallel runs never collide, passes
`-s <testbench>` so that only the requested top is elaborated (with 70 tops in the file list every
un-instantiated module would otherwise become a simulation root), and routes extra `+` arguments (such as
`+VCD=<path>`) to `vvp`.

## 9.5 What each testbench does, and `compare_rtl.py`

Each unit testbench reads the *previous stage's golden file* as its input — `tb_hbf` STAGE 2 reads
`hbf1.hex`, `tb_cic` reads `cic_in.hex`, `tb_cordic`/`tb_hybrid_cordic`/`tb_scs` read `interp.hex`,
`tb_acos` reads the t field of `acos.hex` — so every module is tested in isolation on realistic data,
drives `in_valid` at the module's cadence (every 32/16/8/4 cycles for the filters, every cycle for the
cadence-agnostic CORDIC-family modules), records every `out_valid` word, enforces the exact expected word
count (2× for an HBF, R× for the CIC, L× for the interpolator, 1× otherwise) with a `$fatal`, and writes
`latency.txt`. `tb_dsp_top` additionally reads `mode_sel`, `mod_sel`, `bw_sel`, `quality_profile` and
`interp_sel_port` from the plusargs, resets for at least four cycles, keeps *two* independent word
counters for the `top` stream (on `out_valid`) and the `top_iq` stream (on `iq_valid`) and fails per
stream on a shortfall or excess, writes `top_sel.txt` from the DUT's `interp_sel_out`/`sel_fallback`,
writes the two-line `latency.txt`, aborts on 10 000 silent cycles, checks that an `L` case is not given
to a selector top or a `Q` case to a fixed top, and — beyond the design's requirement — probes every
internal stage hierarchically (`dut.u_core.u_interp.*`, `dut.u_core.g_scs.u_scs.*`) and writes all ten
stage files, so the 45-run regression compares the *whole chain* bit-exactly, not just the output word.
`tb_dsp_common` evaluates the 406 directed vectors; `tb_interpolation_selector` sweeps the 48 inputs.

`python -m python.verify.compare_rtl --case <case> [--stages a,b]` then, per stage, checks the lengths
(a mismatch is a hard failure with both lengths printed), unpacks the fields, differences RTL against
golden (angles modulo 2^ANG_W, shortest arc), reports e_max and RMSE per field, applies the Tier 1 bound
(e_max = 0) and, for the top case, the Tier 2 bounds, checks `top_sel` against the expected decision, the
plusargs against `meta.json`, the rounding rule and the hash, and writes
`results/reports/compare_<case>.json` and `.md`. Exit 0 means every stage passed; 1 a refusal or any
failure; 2 a usage error. Stage files the testbench did not write are reported as skipped, which is how
a unit testbench that writes one stage still gets a verdict.

## 9.6 The regression: `run_all.py`

`python -m python.verify.run_all [--groups ...] [-j N]` runs the design's 45 top-level cases in six groups
on `tb_dsp_top` plus 17 unit runs, in parallel, each run being `run_iverilog.sh` followed by the comparator,
and writes `results/reports/run_all_summary.md` with one row per run (group, testbench/wrapper, case,
stages compared, Tier 1 e_max, Tier 2 verdict, latency, selector word, wall time, status). The groups:

| Group | Wrapper | Cases | Count | What it proves |
|---|---|---|---|---|
| a | `dsp_top_baseline` (L 16) and `dsp_top_baseline_rt` (other L) | `qam64_{bw20,bw50,bw100}_L{4,8,16,32}_base_cordic` | 12 | the baseline is bit-exact for every L and class |
| b | `dsp_top_exp_opt_hybrid_rt` | the same 12 configurations with `opt_hybrid` | 12 | contributions 1 + 2 bit-exact, like-for-like with group a |
| c | `dsp_top_proposed` | `qam64_{bw20,bw50,bw100}_Q{0,1,2,3}_opt_hybrid` | 12 | the selector decision end to end, the full chain at the selected L |
| d1 | `dsp_top_baseline` | `qam64_bw100_L16_base_cordic_m{0,1,2}` | 3 | mode gating of the baseline SCS (Cartesian, polar, outphasing) |
| d2 | `dsp_top_exp_opt_hybrid_rt` | `qam64_bw100_L16_opt_hybrid_m{0,1,2}` | 3 | the same through the hybrid SCS |
| d3 | `dsp_top_proposed` | `qam64_bw100_Q1_opt_hybrid_m{0,1,2}` | 3 | the same with the selector in the loop |
| unit | all unit testbenches | `qam64_bw100_L16_base_cordic` / `_opt_hybrid`, directed sets | 17 | every module in isolation |

The measured full run: **62 of 62 pass, Tier 1 e_max = 0 LSB on every field of every compared stage,
Tier 2 pass on all 45 top-level runs, the selector word correct on all 15 selector-driven runs, zero
iverilog warnings, 573.4 s of wall time at four parallel jobs** (the largest single run, the 20 MHz class
at L = 32 with 655 360 output words, takes about 130 s). Options: `--elab-wrappers` elaborates every one of
the 70 tops with `-Wall` and demands zero diagnostics (met, 1.7 s); `--hybrid-grid` runs the hybrid unit
test on all 36 legal grid points against their goldens (36 of 36 word-exact); `--vcd` dumps the twelve
Power Analyzer traces of Part 11. The tool refuses to run when the hash in `precision_config.sv` or
`interp_table_pkg.sv` differs from the current configuration, or when a generated package is missing. The
Makefile exposes `verify` (full), `verify-quick` (groups a, d1, unit), `verify-grid`, `verify-vcd`,
`elab-wrappers` and `sim-<module>` targets.

## 9.7 How to read a compare report

`results/reports/compare_<case>.md` lists, per stage and field, the word count, e_max, RMSE, the Tier 1
verdict and (where applicable) the Tier 2 RMSE against the float model with its bound, then the EVM and
ACLR of the RTL output against the fixed-point model's values with their bounds, the selector check and
the latency. A healthy report shows `e_max 0` in every row. If a row shows a non-zero e_max, the stage
name tells which module diverged and the RMSE tells whether it is a rounding difference (RMSE below one
LSB, a few isolated words) or a structural error (RMSE growing with the word index, or a length mismatch).
The `run_all_summary.md` is the condensed view: one row per run with the maximum e_max over all stages.

## 9.8 Documentation checks

`python -m python.verify.check_docs` (also `make check-docs`) verifies that `docs/CODE_MAP.md` lists every
file under `python/`, `rtl/`, `tb/` and `quartus/` and nothing that does not exist; that every number in
`docs/results_summary.md` is a cell of a table under `results/tables/` (with formatting tolerance), a
configuration constant, a value of the regression summaries it copies, or `TBM`; and that no table of this
guide, of `README.md` or of `docs/architecture.md` carries a numeric FPGA value under an ALM, register,
DSP, memory, Fmax or power column, nor any prose line a number of ALMs. It exits 1 on any violation.

One ordering consequence: section 9 of `results_summary.md` is a verbatim copy of
`results/reports/run_all_summary.md`, wall times included, so a fresh regression makes the copied numbers
untraceable until `results_summary.py` is re-run. `make verify` therefore runs `results_summary.py` after
`run_all.py`; `make verify-quick` and the other partial regressions write their summaries under
`results/reports/run_all/` and leave the committed full summary (and the docs) untouched.

---

# Part 10 — Experiments A–F and how to read every CSV and PNG

All Python-side experiments are run by `make experiments` (`python -m python.experiments.run_all_experiments`),
which took 47.4 s in total on the development machine. Sweeps use 512 symbols, shipped vectors and the final
ladder 2048; every CSV header records `n_sym`, the seed, the hash and the parameters of the run. The
results are rendered into `docs/results_summary.md`; this part explains what each table and plot means and
quotes the headline numbers. Every number below is in `results/tables/`.

## 10.1 Experiment A — CORDIC convergence and the acos schedule

**Files:** `cordic_error.csv`, `acos_error.csv`, `acos_gate.csv`; plots `cordic_convergence.png`,
`acos_schedules.png`.

`cordic_error.csv` has one row per iteration count ITER = 4..15 of the plain 16-bit CORDIC on 20 000
random vectors with magnitude in [0.25, 1): the maximum and RMS angle error in radians and in BAM16 LSB,
the maximum and RMS magnitude error in LSB, the minimum value of the per-sample bound and the number of
bound violations (zero in every row). Read it as a convergence curve: the maximum angle error is 1296.9,
650.9, 326.0, 163.9, 82.9, 42.9, 22.9, 12.9 LSB for ITER 4..11 — halving per iteration as the theory
predicts — then 7.9, 6.3, 5.3 and 5.0 LSB for ITER 12..15, where positional truncation in the 18-bit
datapath takes over and extra iterations stop paying. The magnitude error moves the other way, from 4.0
LSB at ITER 8 to 5.4 LSB at ITER 15, because every iteration adds a little positional noise. The plot
overlays the measured curve on the design bound evaluated at the worst magnitude. The take-away for the
defence: at 7-bit outputs (512 LSB16 per step) *every* ITER from about 9 upward is "accurate enough", so
the question Contribution 1 answers is not "can we use fewer iterations" but "how much does a LUT buy at a
given reach".

`acos_error.csv` has one row per candidate schedule: stage count, the index list, the norm gain, the
integer bits, the floating-point and 16-bit-integer maximum error in radians and in units of the 7-bit
half-step, the minimum accumulator value, θ(1), the pass flag at (16, 16) and the number of (W, ANG_W)
pairs passing the gate out of 81. The plain schedule fails everywhere (0 of 81, 0.44 rad); the default
passes 36 of 81 with a 16-bit error of 1.408e-3 rad (0.057 half-steps); the sixteen-stage variant passes
44 of 81; the fourteen-stage variant passes 36 of 81 with half the margin. `acos_gate.csv` is the full
81-row map of the default schedule (W, ANG_W, max error, worst t, minimum z, θ(1), ok) and
`docs/equations.md` prints it as a 9 × 9 grid: the failing rows are W ∈ {8, 9, 11} and the failing columns
ANG_W ≤ 10.

## 10.2 Experiment B — LUT size

**File:** `lut_error.csv`; plot `lut_size_error.png`.

One row per (LUT size, curve): the size, the address split, Δ_max in radians and BAM16 LSB, I0, the curve
name (`plain_iter15` reference, `lut_only`, `hybrid_iter_h8`), the LUT bits, the maximum and RMS angle
error, the magnitude error, and EVM/ACLR at 64-QAM, 100 MHz class, L = 16. Reading across the sizes
64 → 1024: Δ_max shrinks from 0.0949 to 0.0249 rad and the LUT-only error from 961 to 247 LSB, i.e. a
table alone, even at 1024 entries, is 50 times worse than the 15-iteration CORDIC (5.0 LSB); with eight
residual iterations every size lands between 3.6 and 7.0 LSB and the EVM is 0.258–0.260 % against the
plain CORDIC's 0.260 %. The plot shows the two curves on a log scale with the plain reference as a
horizontal line. The lesson, visible in the numbers, is that the residual CORDIC — not the table size —
sets the final accuracy, so the table should be as small as the error threshold allows.

## 10.3 Experiment C — the hybrid grid

**File:** `hybrid_grid.csv`; plots `hybrid_iterations_error.png`, `hybrid_iterations_evm.png`.

The header records the cap (I0 + ITER_H ≤ 15), the reference figures of the plain 15-iteration CORDIC
(4.985 LSB angle, 5.371 LSB magnitude, worst sweep-set EVM 0.2685 %, worst ACLR −51.12 dB), the threshold
(plain + 2 = 6.985 LSB), the cost-proxy definition, the counts (36 legal points, 24 skipped) with one
`# skipped` line per excluded point and the chosen point. The body has one row per legal (LUT_ADDR_W,
ITER_H) point: I0, KINV_H, the total iteration index reached, the cost proxy, the angle and magnitude
errors, the worst and the reference EVM/ACLR, `meets_threshold`, `chosen`, and the FPGA column `TBM`; then
eight `plain_control` rows (plain CORDIC with ITER = 8..15, no LUT) and the `plain_iter15` reference. Read
a size's rows downward: for the 64-entry table the angle error is 82.5, 41.8, 21.8, 11.8, 6.8, 4.6, 3.6,
3.6 LSB for ITER_H 4..11 — the first point under the threshold is ITER_H = 8, which is the chosen point;
the 128-entry table also first passes at ITER_H 8 (7.0 LSB), the 256- and 512-entry tables at ITER_H 7
(6.7 LSB), the 1024-entry table at ITER_H 6 (6.8 LSB). The control rows show what a plain CORDIC reaches at
the same final index: 7.9 LSB at ITER 12 against the hybrid's 6.8 at I0 + ITER_H = 12, so the table is
worth about one iteration of accuracy at equal reach. The EVM column is flat (0.260–0.282 % everywhere)
because of the 7-bit floor, which is why the angle error, not EVM, decides. The error plot shows error
versus ITER_H with one curve per size and the control curve; the EVM plot the same for EVM. In the
defence, the honest statement of this experiment is: a 64-entry table lets an 8-iteration residual
CORDIC match a 15-iteration plain CORDIC within 2 LSB16 of angle error, which is 7 fewer iterations and
3 fewer pipeline cycles; what the table, the four multipliers and the shifters cost in ALMs and M10K
against the seven removed stages is TBM.

## 10.4 Experiment D — precision

**Files:** `precision_sweep.csv`, `precision_selected.json`, `precision_rounding.csv`; plots
`precision_evm.png`, `precision_aclr.png`, `precision_rounding.png`.

`precision_sweep.csv` starts with header lines for the sweep set, margins, symbol count, seed, hybrid
point, I0, the admissible angle range (13..16), the rounding rule, the profile-1 guard, the hash, the area
column (TBM), one `# refused key=w reason=…` line per refused candidate (CORDIC 11, 9, 8 by the gate;
angle 12, 11 by the cap; angle 10, 9, 8 by the gate) and one `# backoff` line per joint evaluation (one,
accepted). Note that this header `cfg_hash` is deliberately *not* the one in `precision_config.sv`: the
sweep runs from the state it is about to change (BASE widths at the hybrid point 6/8, i.e. the hash right
after the Experiment C apply), and `--apply` then writes the joint widths, which produces the hash that
every other table and package carries. The body has one row per (key, width, sweep-set case): EVM and the baseline EVM, ACLR and the
baseline ACLR, the float floor, the accept flag and the full width configuration; the rows with key `base`
are the BASE reference (EVM 0.138, 0.175, 0.260 % for 64-QAM at the three classes and 0.127, 0.164,
0.262 % for 256-QAM; ACLR −54.8 to −51.1 dB) and the rows with key `joint` the applied configuration.
Reading one key downward, say `hbf1`: the EVM barely moves from 16 to 11 bits (0.2599 → 0.2623 % at
64-QAM/100 MHz) and the accept flag stays 1; at 10 bits it reads 0.2759 % there (6.2 % worse than the
baseline) and the flag drops. The rejections are instructive: the CORDIC width 12 keeps every EVM within
2.2 % of the baseline but degrades the ACLR of 256-QAM at the 20 MHz class by 0.57 dB, just over the
0.5 dB margin; the angle width 13 degrades the EVM of the narrow classes by 7–10 % while the wide class
barely moves — the angle quantization matters most where the chain's own noise is smallest. The minimum accepted widths are 11, 11, 11, 11, 13, 14 and `precision_selected.json`
records them, the joint result (identical), the one-step back-off trail with the worst EVM 0.270 % and
worst ACLR −50.73 dB over the sweep set, the refusals and, for every key, the list of accepted widths
(for example CORDIC {13, 14, 15, 16}, angle {14, 15, 16}). The two plots show, per key, the worst
sweep-set EVM and ACLR against the width with the baseline and the 5 % margin drawn in.

`precision_rounding.csv` has one row per (rule, width, case) for the four chain widths set jointly to the
width with the CORDIC widths at BASE; the summary condenses it to the worst EVM and ACLR per rule and
width (Part 5.2). The plot shows the three rules diverging below 13 bits.

## 10.5 Experiment E — the interpolation table

**File:** `interp_table.csv`; plots `interp_evm.png`, `interp_aclr.png`.

The header records the hash, the symbol count, the OPT profile and hybrid point the table was
characterized with, the guards, the derived targets as percentages/dB and as the integers stored in the
ROM, `profile_source=derived` and the monotonicity flag of the reference configuration. One row per
(mod_sel, bw_sel, interp_sel, mode): L, EVM, the float floor, ACLR, the ROM integers, the delay fields and
the symbol count. Only the mode-3 rows go into the ROM. Read it by bandwidth class: at the 20 MHz class
every modulation reaches 0.21 % at L = 4 and 0.12–0.14 % at L = 32 with ACLR from −51.4 to −55.5 dB; at the
100 MHz class the same L span runs from 0.45–0.48 % to 0.21–0.23 % and −45.3 to −53.7 dB. The two plots
draw EVM and ACLR against L with one curve per (modulation, class), the targets as horizontal lines; the
decision for a profile is the first L whose curve lies below the target in *both* plots. `docs/results_summary.md`
section 8 prints the 48-entry decision table (Part 6.3) and the modes 1–2 rows at the reference
configuration.

## 10.6 Experiment F — the ladder and the final comparison

**Files:** `final_comparison.csv` and `.md`, `wrappers.csv`, `hybrid_grid_fpga.csv`, `precision_fpga.csv`,
`fpga_<revision>.csv`, `fpga_resources.csv`, `latency_measured.csv`.

`final_comparison.csv` is the table the thesis's final comparison is built from. Its rows are the
reference (`dsp_top_baseline`, fixed L), the four ladder rungs — rung 0 `dsp_top_baseline_rt` (runtime-
selectable L, no contribution), rung 1 `dsp_top_exp_hybrid_6_8_rt` (adds the hybrid CORDIC), rung 2
`dsp_top_exp_opt_hybrid_rt` (adds the precision profile), rung 3 `dsp_top_proposed` (adds the selector) —
and a `delta_rt_chain` row (rung 0 minus the reference, the cost of making L selectable at all, which is
reported separately and never folded into a contribution). The columns are the configuration (hybrid
flag, selector source, widths, hybrid point, stimulus, L), the Python-model EVM and ACLR at 2048 symbols,
the nominal `out_valid` and `iq_valid` latencies, the FPGA columns (ALMs, registers, DSP blocks, M10K
blocks, Fmax, dynamic power) and the measured latency, and a note. The measured values that exist today:

| Rung | Wrapper | Widths | Hybrid point | EVM % | ACLR dB | Latency (cycles, nominal / measured) |
|---|---|---|---|---|---|---|
| reference | `dsp_top_baseline` | 16/16/16/16/16/16 | — | 0.2664 | −51.51 | 55 / 55 |
| 0 | `dsp_top_baseline_rt` | 16/16/16/16/16/16 | — | 0.2664 | −51.51 | 55 / not in the regression at L 16 |
| 1 | `dsp_top_exp_hybrid_6_8_rt` | 16/16/16/16/16/16 | 64 entries / 8 iterations | 0.2645 | −51.48 | 52 / synthesis-only wrapper |
| 2 | `dsp_top_exp_opt_hybrid_rt` | 11/11/11/11/13/14 | 64 / 8 | 0.2713 | −51.30 | 52 / 52 |
| 3 | `dsp_top_proposed` | 11/11/11/11/13/14 | 64 / 8 | 0.2713 | −51.30 | 52 / 52 |

Every FPGA column of every row is `TBM`. `quartus/extract_reports.py` is the only tool that fills them,
and only from Quartus report files (Part 11). `wrappers.csv` is the inventory of all 69 wrappers with their
parameters and their `.qsf`; `hybrid_grid_fpga.csv` joins the 38 hybrid-grid wrappers with their
Experiment C error and quality columns and the FPGA columns (TBM); `precision_fpga.csv` does the same for
the 27 precision wrappers with the worst sweep-set EVM/ACLR of their width point; `fpga_resources.csv`
lists every revision with its FPGA metrics (TBM) and the report it came from; `latency_measured.csv` lists
the iverilog-measured `out_valid`/`iq_valid` latency of every regression run (57 rows).

## 10.7 The Phase-1 baseline plots

`plot_baseline.py` produced six PNGs for `qam64_bw100_L16_base_cordic`, three per model (float and fixed):
`baseline_time_*` shows I/Q and the SCS amplitude/phase over four symbols after the chain delay;
`baseline_constellation_*` shows the recovered symbols after the matched filter and symbol sampling with
the ideal 64-QAM points overlaid — the fixed-point cloud is visibly tighter than its 7-bit output steps
would suggest, because the matched filter averages the quantization noise; `baseline_spectrum_*` shows
the Welch spectrum with the in-channel and adjacent bands shaded and the ACLR printed in the title. The
fixed-point plot reads EVM 0.2664 % and ACLR −51.51 dB; the floating-point plot EVM 0.1182 % and ACLR
−66.67 dB — the difference is the fixed-point chain and the 7-bit outputs, and the float ACLR is at the
estimator's floor.

## 10.8 The regression summaries

`results/reports/run_all_summary.md` (the 62-run Tier 1 regression), `elab_wrappers_summary.md` (70
tops elaborated warning-free) and `experiments_wall_times.md` are measurements too; `docs/results_summary.md`
copies the first verbatim as its section 9 and derives the measured-latency table of section 9.1 from it.
Per-run comparison reports live under `results/reports/run_all/` (gitignored) and the headline cases'
reports under `results/reports/compare_<case>.md` (committed).

---

# Part 11 — The Quartus flow and what it will measure (all TBM)

## 11.1 What exists

Quartus Prime is not installed on the development machine, so nothing in this part has been *run*;
everything has been *prepared* so that the run is a single command on a machine with Quartus 20.1 or
newer (`quartus/README.md` is the operator's manual):

- `quartus/de1_soc.qpf`, the project, listing 72 revisions: `de1_soc` (the board demo), `baseline` and
  `proposed` (the design document's short names, aliases of the two headline wrappers) and one revision
  per wrapper named after the wrapper (the four hand-written ones, 38 hybrid-grid and 27 precision
  wrappers).
- One `.qsf` per revision, generated from `quartus/templates/measurement.qsf.tmpl`: device 5CSEMA5F31C6,
  the top entity, every port except `clk` and `rst_n` declared a `VIRTUAL_PIN` (so the comparison measures
  the core, not I/O buffers), `SEARCH_PATH ..` so the project-root-relative `$readmemh` paths resolve from
  `quartus/`, `SYNTHESIS=1` defined explicitly, the SDC file, the Power Analyzer input VCD of the wrapper's
  headline case, a per-revision output directory and the full source list in compile order.
- `quartus/de1_soc.qsf`, the hand-written demo revision with the DE1-SoC pins (CLOCK_50 on PIN_AF14,
  KEY[0..3] on PIN_AA14/AA15/W15/Y16, LEDR[0..9] on PIN_V16, W16, V17, V18, W17, W19, Y19, W20, W21, Y21,
  all 3.3-V LVTTL, from the DE1-SoC user manual).
- `quartus/de1_soc.sdc` (`create_clock -name clk -period 10.000 [get_ports clk]`, 100 MHz starting target,
  direct constraint, no PLL, `derive_clock_uncertainty`, reset false path) and `quartus/demo.sdc`
  (`create_clock -name CLOCK_50 -period 20.000 [get_ports CLOCK_50]`).
- `quartus/run_synthesis.tcl`, which for every revision (or a chosen subset, or the five ladder revisions
  with `-ladder`) opens the project, runs the full compile flow, writes the timing report, runs the Power
  Analyzer vectorless and once per available RTL VCD, and copies the fit summary, timing, map, fit and power
  reports to `results/reports/quartus/<revision>/`. The name follows the project brief; the design
  document's illustrative `run_all.tcl` was superseded.
- `quartus/extract_reports.py`, which parses those reports into the FPGA columns of the result tables and
  writes `TBM` wherever a report is absent. Its `--dry-run` is what the repository ships with.

## 11.2 The clock decision

The measurement revisions constrain the core clock directly at 100 MHz. No PLL is used, for two reasons:
the measurement tops have no physical pins, so a PLL would add nothing to the comparison, and the reported
Fmax should depend on the datapath under test and not on PLL settings. The 100 MHz figure is a *target*
chosen as a round number comfortably above what the fixed-clock convention needs; the *achieved* Fmax is
whatever the Timing Analyzer reports for the slow 1100 mV, 85 °C corner — TBM. If timing does not close at
10 ns the constraint is relaxed, never the design, and the achieved value is what the table shows. The
demo revision runs the proposed core straight from the board's 50 MHz oscillator without a PLL either; a
PLL to drive the demo at the measurement clock is listed as future work.

## 11.3 The power methodology and its caveat

The design's power argument (Part 3.9) is that every revision and every L is simulated and analysed at the
same clock and the same input period, so a difference in dynamic power is a difference in switching
activity. The activity source is a VCD dumped by `tb_dsp_top +VCD=<path>` (`$dumpvars(0, dut)`, the full
hierarchy, because the Power Analyzer needs internal toggle rates) for the twelve cases of the design:
the 100 MHz class at L = 4, 8, 16, 32 on the baseline wrappers, the same four on `dsp_top_exp_opt_hybrid_rt`,
and the four quality profiles on `dsp_top_proposed`. `python -m python.verify.run_all --vcd --groups a,b,c`
writes them (74 to 280 MB each; the L = 16 baseline trace was measured at 197 MB) into `data/rtl_output/`,
gitignored. Each generated `.qsf` names the wrapper's headline VCD and `run_synthesis.tcl` runs the Power
Analyzer once per VCD it finds, keeping one report per case so the contribution-3 power-versus-L plot can
be filled per L.

The caveat that must accompany every power figure: the VCDs are RTL-level, with pre-synthesis signal
names. The Power Analyzer matches them to the post-fit netlist by name; registers usually match,
synthesized combinational nodes often do not, and unmatched nodes fall back to a default toggle rate. The
share of nodes that received a simulated toggle rate is in the report's confidence section and is carried
into the tables as `power_coverage_pct`. A dynamic-power number is only as good as that percentage, and
whether the coverage is acceptable for this design is itself TBM.

## 11.4 What will be measured, and the final table

Per revision, from the reports (spec section 26): logic utilization in ALMs, registers, DSP blocks, block
memory bits and M10K blocks (`*.fit.summary`); Fmax of `clk` and the worst setup slack at the 100 MHz
constraint (`*.sta.rpt`); static, dynamic and total thermal power and the VCD coverage (`*.pow.rpt`).
Latency and throughput do not come from Quartus: latency is measured in the iverilog regression (55 and 52
cycles at L = 16, already in the table) and throughput is L/32 samples per clock by construction (at a
100 MHz clock this would be an output rate of 50 million samples per second at L = 16 — a direct
consequence of the constraint, not a measurement). EVM and ACLR come from the Python model and are
confirmed by the bit-exact RTL; a Quartus run changes neither.

The final comparison table of the thesis (spec section 44) then reads, with every "measured" cell to be
filled by `extract_reports.py`:

| Parameter | Paper-inspired FPGA baseline (`dsp_top_baseline`) | Proposed FPGA (`dsp_top_proposed`) |
|---|---|---|
| Interpolation | fixed L = 16 | adaptive, table-driven (L 4/8/16/32 by configuration and profile) |
| CORDIC | full, 15 iterations | hybrid: 64-entry LUT + 8 residual iterations |
| LUT | no | yes (64 × 48 bits) |
| CORDIC iterations | 15 | 8 (I0 = 4, i = 4..11) |
| Precision (HBF1/HBF2/HBF3/CIC in/CORDIC/angle) | 16/16/16/16/16/16 | 11/11/11/11/13/14 |
| ALMs | TBM | TBM |
| Registers | TBM | TBM |
| DSP blocks | TBM | TBM |
| Memory (M10K bits / blocks) | TBM | TBM |
| Fmax | TBM | TBM |
| Latency (cycles, in_valid → out_valid, L 16) | 55 (measured, RTL) | 52 (measured, RTL) |
| Throughput | L/32 samples per clock | L/32 samples per clock |
| Power (static / dynamic / total) | TBM | TBM |
| EVM (64-QAM, 100 MHz class, L 16, mode 3) | 0.2664 % | 0.2713 % |
| ACLR (same case) | −51.51 dB | −51.30 dB |

## 11.5 How to fill the table

On a machine with Quartus: `make venv python-model`, restore the derived selector table
(`python -m python.adaptive.interpolation_selector --emit --reuse --derive-profiles`), `make goldens` (the demo revision
needs its input hex), optionally `python -m python.verify.run_all --vcd --groups a,b,c` for the power
traces; then `cd quartus && quartus_sh -t run_synthesis.tcl -ladder` (the five Experiment F revisions
first; the full set of 72 revisions takes hours), then from the project root
`.venv/bin/python quartus/extract_reports.py` and `.venv/bin/python -m python.experiments.results_summary`.
The FPGA columns of `final_comparison.csv`, `hybrid_grid_fpga.csv`, `precision_fpga.csv` and
`fpga_resources.csv`, and sections 5, 6 and 10 of `docs/results_summary.md`, stop saying TBM for exactly
the revisions that were compiled. Run `make check-docs` afterwards: it still passes because the checker
only forbids FPGA numbers in the *hand-written* documents; this guide and the README are to be updated by
hand from the regenerated summary, quoting the numbers with their source.

---

# Part 12 — How to present and defend the project

## 12.1 The story in one paragraph (spec section 47)

"We started from the reconfigurable DSP architecture proposed in the reference paper for 5G
transmitters. We first developed a software golden model and then implemented a paper-inspired baseline
architecture on FPGA consisting of an interpolation chain and a CORDIC-based signal component separator.
After analysing the architecture, we identified three optimization opportunities: the computational cost
of the CORDIC-based SCS, finite-precision trade-offs, and the use of a fixed, conservative interpolation
factor. We therefore proposed a hybrid LUT-CORDIC architecture to reduce CORDIC computation, optimized
the fixed-point precision of the individual processing stages, and developed an adaptive
interpolation-factor selection mechanism that selects the minimum interpolation factor satisfying the
signal-quality requirements. The baseline and proposed architectures are compared using EVM, ACLR, FPGA
resource utilization, timing, latency, throughput and power." To which this repository adds, truthfully:
EVM, ACLR, latency and throughput are measured in Python and confirmed bit-exactly in RTL simulation;
resources, Fmax and power are prepared for measurement and not yet measured.

## 12.2 The claims that are supported, with their evidence

- The Python fixed-point model and the RTL agree bit for bit on every stage of every one of 45 top-level
  configurations and 17 unit tests (`results/reports/run_all_summary.md`).
- The hybrid LUT-CORDIC with a 64-entry table and 8 residual iterations matches the 15-iteration CORDIC's
  angular accuracy within 2 BAM16 LSB (6.8 versus 5.0) and its EVM/ACLR within the acceptance margins,
  with 3 fewer pipeline cycles (`hybrid_grid.csv`, `final_comparison.csv`, the regression latencies).
- The stage widths 11/11/11/11/13/14 keep every sweep-set case within 5 % EVM and 0.5 dB ACLR of the
  16-bit baseline at the same hybrid point (`precision_selected.json`).
- The selector chooses, from a measured table, L = 4/4/8/32, 4/8/16/32, 8/16/32/32 for the three bandwidth
  classes across the four profiles, independently of modulation, and the RTL reproduces every decision
  (`interp_table.csv`, the 48-entry decision table, groups c and d3 of the regression).
- The whole design runs from one clock with one input sample per 32 cycles; latency 55 → 52 cycles at
  L = 16; throughput L/32 samples per clock.

## 12.3 The claims that must not be made (spec section 46)

- Do not say the FPGA achieves the paper's 4 GHz performance. It does not and was never meant to; say
  "a scaled, FPGA-compatible implementation of the paper's algorithmic and architectural baseline was
  developed on the Cyclone V DE1-SoC and the proposed optimizations were evaluated relative to that FPGA
  baseline".
- Do not compare the paper's 5 nm ASIC area, power or clock with Cyclone V ALMs, milliwatts or MHz. They
  are different technologies; the paper itself warns that cross-technology comparison is unreliable.
  Compare FPGA baseline with FPGA proposed, and discuss the paper's results separately as the reference.
- Do not quote any FPGA resource, Fmax or power number until the Quartus flow has produced it. Every
  such cell is TBM and saying so is the correct answer.
- Do not call the precision work "run-time adaptive" or the interpolation work "closed-loop". They are
  experimentally determined static widths and an open-loop table-driven selector, respectively; the
  closed-loop variant is future work and is named as such.
- Do not claim the selector's guarantees for polar or plain-outphasing mode; the table was characterized
  in multilevel outphasing and the other modes are reported, not guaranteed.
- Do not claim that the hybrid "reduces area" or "saves power" before the measurement; claim what is
  measured — fewer iterations, fewer cycles, equal quality — and that the resource trade is to be measured.

## 12.4 Likely viva questions, with grounded answers

**Why did you not just implement the paper?** Because the professor's condition requires a contribution,
and because a reproduction proves nothing about the trade-offs. The ladder of Experiment F isolates each
idea: rung 0 to rung 1 adds only the hybrid CORDIC, rung 1 to 2 only the precision profile, rung 2 to 3
only the selector.

**How do you know the RTL is correct?** Every module mirrors an integer-exact Python class and the
regression demands zero LSB of difference on every stage word of 62 runs; the Python model itself is
tested against floating-point references (HBF against `upfirdn`, CIC against difference equations, CORDIC
against the analytic bound, acos against `arccos` exhaustively, the EVM estimator against measured floors)
and every vectorized class against a scalar oracle.

**Why is your EVM so much larger than the float model's?** Because the outputs are 7 bits (the paper's
format for these ports). The float chain reads 0.118 % at the reference case, the 7-bit floor alone
0.264 %, the fixed-point hardware 0.266 %. The hardware is within 1 % of the quantization floor; the
CORDIC and the widths are not what limits it.

**Why 64 entries and 8 iterations, and not something else?** Because they are the cheapest grid point (by
the declared cost proxy) whose angle error stays within 2 LSB16 of the 15-iteration CORDIC; 7 iterations
fail the threshold at 11.8 LSB, and a plain 12-iteration CORDIC without the table reaches only 7.9 LSB. The
grid, the control points and the threshold are in `hybrid_grid.csv`. The *resource* optimality is TBM.

**Why is the acos unit the same in both designs?** It is a controlled variable: changing it would confound
the hybrid CORDIC's effect. It also carries its own constraint — the schedule passes the π/128 gate only at
36 of 81 width pairs — which bounded the precision sweep; that is reported as a constraint, not hidden.

**Why these widths? Why not go below 11 bits?** At 10 bits the chain widths exceed the 5 % EVM margin on
the sweep set (hbf1 at 10 bits reads 6.2 % worse at 64-QAM/100 MHz; the CSV shows the accept flag
dropping). The CORDIC width stops at 13 because 12 breaks the 0.5 dB ACLR margin at 256-QAM/20 MHz
(0.57 dB) and 11 is refused by the acos gate; the angle width stops at 14 because 13 degrades the EVM of the
narrow classes by 7–10 % and 12 is refused by the useful-iteration cap I0 + ITER_H + 1 = 13 (10, 9 and 8 by
the gate).

**Isn't the adaptive selector trivial if every L meets every threshold?** It would be, and the design
anticipated it: the fixed thresholds are guards, the real targets are derived from the measured table at
the reference configuration so that each profile splits adjacent L values, and a gate refuses a degenerate
table. The result is a bandwidth-dependent decision table with four distinct values over the 36
profile-0..2 entries.

**Why does L change EVM at all if the outphasing identity is exact?** Through the oversampling gain on the
7-bit quantization noise and through the different filter residuals of the tap points; both are visible
in `interp_table.csv` and both require the half-sample CIC delay to be handled in the estimator, which it
is (δ = 0 everywhere, half-sample guard test).

**Why one clock with an input every 32 cycles?** It makes every stage's cadence a compile-time constant,
removes a tick network, and — most importantly — makes the power comparison across L like-for-like: same
clock, fewer toggling samples. The price is throughput of L/32 samples per clock, which is appropriate
for a scaled FPGA demonstration.

**What are the FPGA numbers?** To be measured. The flow is scaffolded (`quartus/`), every top elaborates
warning-free, the tables have `TBM` in every FPGA cell, and `extract_reports.py` fills them from the real
reports and from nothing else.

**What did not go as designed?** The acos gate map (36 of 81, not 81 of 81); the ACLR segment rule (the
design's rule depended on the oversampling ratio and was amended); the δ search metric (normalized
correlation); `parameter string` and string-expression limits of Icarus Verilog (untyped parameters and
`LUT_FILE = "auto"`); `gen_all` resetting the selector to guard targets (fixed in the integration pass: a derived table at an unchanged hash is preserved). All
are recorded in `docs/project_notes.md` with the measurements that motivated them.

## 12.5 Suggested presentation order

Problem and paper (Part 1) → the three trade-offs → the methodology picture (Python → fixed point → RTL →
Quartus) → the baseline architecture with the block diagram and the fixed-clock convention → the metrics
and their floors (so every later number has a reference) → contribution 1 with the grid plot and the
chosen point → contribution 2 with the width plot and the rule → contribution 3 with the decision table →
the verification evidence (62/62 bit-exact) → the ladder table with the measured columns and the TBM
columns clearly separated → what is not claimed → future work (closed loop, PLL, droop compensation, the
Quartus runs).

---

# Appendix

## A. Glossary

- **ACLR** — adjacent channel leakage ratio: the power leaked into the neighbouring channel relative to
  the in-channel power, in dB (negative, lower is better).
- **ALM** — adaptive logic module, the Cyclone V logic cell unit reported by Quartus (TBM here).
- **BAM** — binary angle measurement: an unsigned integer angle where 2^ANG_W = 2π.
- **Baseline / proposed** — the paper-inspired reference design (`dsp_top_baseline`) and the design with the
  three contributions (`dsp_top_proposed`), both built from the one core `dsp_top`.
- **Case** — a named stimulus/configuration, `<mod>_<bw>_<L|Q>_<profile>_<cordic>[_m<mode>]`.
- **CIC** — cascaded integrator-comb filter; here third order, rate change 2 or 4.
- **CORDIC** — coordinate rotation digital computer; shift-and-add vector rotation.
- **D1–D16** — the planning decisions recorded in `docs/project_notes.md`.
- **EVM** — error vector magnitude, in percent (lower is better).
- **Golden set** — the Python-generated per-stage integer outputs of a case (`data/python_output/<case>/`).
- **HBF** — half-band filter; interpolate-by-2 FIR with every other tap zero.
- **Hybrid point** — a (LUT_ADDR_W, ITER_H) pair of the hybrid CORDIC; the chosen point is (6, 8).
- **I0** — the first iteration index of the residual CORDIC (4 at the chosen point).
- **interp_sel / L** — the two-bit interpolation selection and the factor it names (0..3 → 4/8/16/32).
- **KINV, KINV_H** — Q1.15 reciprocals of the CORDIC gains (19898 and 32683).
- **Ladder** — the Experiment F sequence of designs differing by one contribution each.
- **meta.plusargs** — the one-line run-time control file of a case.
- **Mode** — `mode_sel`: 0 Cartesian, 1 polar, 2 outphasing, 3 multilevel outphasing.
- **OPT / BASE** — the measured and the 16-bit width profiles of `precision_config_pkg`.
- **P_IN** — the input sample period in clock cycles (32).
- **Q1.(W−1)** — the signed fixed-point format with W − 1 fraction bits.
- **Quality profile** — `quality_profile` 0..3: relaxed, standard, strict, maximum (force L = 32).
- **rnd_shr** — the one rounding rule: round-half-up right shift.
- **SCS** — signal component separator (magnitude, phase, outphasing angle, level).
- **TBM** — to be measured: an FPGA quantity that requires the Quartus flow.
- **Tier 1 / Tier 2** — bit-exact RTL-vs-Python agreement / RTL quality within derived bounds.
- **top, top_iq, top_sel** — the three output streams of a top-level case (SCS word, I/Q word, selector word).
- **VIRTUAL_PIN** — a Quartus assignment that removes a port's I/O buffer from the measurement.
- **Wrapper** — a thin top that fixes the core's parameters (hand-written or generated).

## B. Command cheat-sheet (run from the project root)

```sh
make venv                       # create .venv and install python/requirements.txt
make python-model               # gen_all (all generated packages/tables) + 206 pytest tests
.venv/bin/python -m python.adaptive.interpolation_selector --emit --reuse --derive-profiles   # restore the derived selector table after gen_all
make experiments                # experiments A-F (Python), plots, docs/results_summary.md
make goldens                    # export the 45 golden sets + directed sets into data/ (gitignored)
make verify                     # full RTL regression (62 runs, ~10 min at -j 4) -> results/reports/run_all_summary.md, then results_summary.py (docs section 9)
make verify-quick               # groups a, d1, unit
make elab-wrappers              # elaborate all 70 tops with iverilog -Wall
make sim-hbf | sim-cic | sim-interpolator | sim-cordic | sim-acos | sim-hybrid_cordic | sim-scs | sim-selector | sim-dsp_common
make sim-dsp_top WRAPPER=dsp_top_proposed TOP_CASE=qam64_bw100_Q1_opt_hybrid
tb/run_iverilog.sh tb_dsp_top dsp_top_baseline qam64_bw100_L16_base_cordic      # one simulation by hand
.venv/bin/python -m python.verify.compare_rtl --case qam64_bw100_L16_base_cordic  # one comparison by hand
.venv/bin/python -m python.verify.run_all --vcd --groups a,b,c                    # the 12 Power Analyzer VCDs
.venv/bin/python -m python.verify.run_all --hybrid-grid --groups unit            # the 36 hybrid grid points
.venv/bin/python quartus/extract_reports.py --dry-run                            # FPGA tables, every cell TBM
make fpga-tables                # the same, or the real parse when results/reports/quartus/ has reports
make check-docs                 # documentation consistency checks
cd quartus && quartus_sh -t run_synthesis.tcl -ladder                            # on a machine with Quartus
```

## C. File index

`docs/CODE_MAP.md` has one row for every file under `python/`, `rtl/`, `tb/` and `quartus/` with its
purpose, what it mirrors or who uses it, its generator and its phase. `docs/architecture.md` is the
structural reference, `docs/equations.md` the formula reference, `docs/results_summary.md` the measured
tables, `docs/project_notes.md` the decisions, deviations and verification logs A–E, `quartus/README.md`
the FPGA flow.

## D. Worked arithmetic examples

These are small hand calculations with the design's constants — not measurements — meant to make the
fixed-point rules of Part 5 concrete. Every one of them can be reproduced with `python/fixed_point/quantizer.py`
in a Python shell.

**Q1.15 conversion.** The peak amplitude 0.8 of the stimulus becomes round(0.8 · 2¹⁵) = round(26214.4) =
26214; the most negative representable value is −32768 = −1.0 and the most positive 32767 = 0.99997. A
13-bit Q1.12 value (the OPT CORDIC width) of the same amplitude is round(0.8 · 2¹²) = 3277.

**rnd_shr.** Narrowing the 16-bit value 26214 to 13 bits is `rnd_shr(26214, 3)` = floor((26214 + 4)/8) =
floor(3277.25) = 3277, the same as the direct conversion above, which is the point of the Q1.(W−1)
convention: a width change is a shift of the binary point. Truncation would give floor(26214/8) = 3276, one
LSB low; the bias of always rounding down is what Experiment D's rounding axis measured as the 2.871 %
EVM at 8 bits.

**Saturation.** `sat_s` to 13 bits of the value 4100 (above 4095 = 2¹² − 1) returns 4095 and sets the
flag; `sat_u(4100, 12)` — a 12-bit *ceiling* — also returns 4095, which is how the magnitude is kept at
A ≤ 2^(W−1) − 1 inside a W-bit port.

**BAM angles.** π/4 is 2¹⁶/8 = 8192 in BAM16, which is also α₀ = atan(1) in the CORDIC table (the first
entry, 8192). The angle −π/4 is 65536 − 8192 = 57344; adding π/2 = 16384 to it gives 73728 mod 65536 =
8192 = +π/4, the wrap-around for free. One 7-bit output step is 65536/128 = 512 BAM16 units; the acos gate
threshold π/128 is half of that, 256 units.

**Narrowing the angle table.** α₀ at ANG_W = 14 (the OPT angle width) is `rnd_shr(8192, 2)` = 2048 =
2¹⁴/8, still exactly π/4; α₁₂ = 1 at 16 bits becomes `rnd_shr(1, 2)` = floor((1 + 2)/4) = 0 at 14 bits,
which is the "useful-iteration cap" in action: at ANG_W = 14 the micro-rotation i = 12 contributes nothing,
so I0 + ITER_H = 4 + 8 = 12 ≤ 13 is the last useful index.

**HBF output shift.** The even-phase sum of HBF1 at BASE widths has (W_IN − 1) + (COEF_W − 1) = 15 + 15 = 30
fraction bits and is rounded to W_OUT − 1 = 15: `rnd_shr(sum, 15)`. At the OPT widths (16-bit input,
11-bit output) the shift is 30 − 10 = 20. For HBF2 at OPT (11-bit input and output) it is 10 + 15 − 10 = 15.

**CIC normalization count.** s(R) = (N − 1)·log₂R − (W_OUT − W_IN). BASE (16 → 16): s = 2 at R = 2 and 4
at R = 4, both rounding right shifts. OPT (11 → 13): s = 2 − 2 = 0 (no shift, no rounding) at R = 2 and
4 − 2 = 2 at R = 4. Directed test (10 → 16, R = 2): s = 2 − 6 = −4, an exact left shift by 4.

**Level selection.** A = 0.6 at W = 16 is A_int = 19661, N = 4: k = floor((19661 · 4 + 32767)/32768) =
floor(3.4) = 3, so the third level A_k = 0.75 is used and t = A/A_k = 0.8; with RCP[3] = floor((4 · 65536 +
3)/6) = 43691, `rnd_shr(19661 · 43691, 15)` = 26215 (the exact quotient is 26214.87) ≈ 0.8 · 32768 =
26214.4, one LSB of rounding. The outphasing angle is then θ = acos(0.8) = 0.6435 rad = 6712 BAM16 units, and the two branch
phases are φ ± 6712.

**Reconstruction.** With A_k = 0.75 and θ = 0.6435: (0.75/2)·(e^{j(φ+θ)} + e^{j(φ−θ)}) = 0.75·cos(0.6435)·e^{jφ}
= 0.75 · 0.8 · e^{jφ} = 0.6 · e^{jφ}, the original amplitude — the identity the metrics rely on.

**Chain delay.** 100 MHz class (SPS_in = 2), L = 16, R = 2: D_tx = 32 · 2 · 16 = 1024; D_hbf = 9 · 16/2 + 5 ·
16/4 + 3 · 16/8 = 72 + 20 + 6 = 98; D_cic = 3 · (2 − 1)/2 = 1.5; D_chain = 1123.5 output samples, D_frac = ½,
matching the `d_total` column of `evm_floor.csv`.

**Latency.** Baseline at L = 16: interpolator 3 + 3 + 3 + 8 + 1 = 18, CORDIC 15 + 3 = 18, level select 1,
acos 15 + 2 = 17, combine 1: total 55. Proposed: the CORDIC becomes 8 + 7 = 15, total 52. Both measured in
the regression.
