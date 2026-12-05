# Reconfigurable 5G-Oriented Transmitter DSP on FPGA

**Hybrid LUT-CORDIC, stage-wise precision and adaptive interpolation on an Intel Cyclone V (Terasic DE1-SoC)**

M.Tech major project, Communication Engineering and Networks, Department of ECE, NITK Surathkal
Avinash Tanti (252CN034), guided by Prof. Prashantha Kumar, November 2026

The complete write-up is [`docs/report/Major_Project_Report_252CN034.pdf`](docs/report/Major_Project_Report_252CN034.pdf). This README explains the project end to end so you can follow it without opening the report first.

**Contents**
1. [The project in one minute](#1-the-project-in-one-minute)
2. [Background](#2-background)
3. [Architecture](#3-architecture)
4. [Test signal and quality metrics](#4-test-signal-and-quality-metrics)
5. [Contribution I: hybrid LUT-CORDIC](#5-contribution-i-hybrid-lut-cordic)
6. [Contribution II: stage-wise precision](#6-contribution-ii-stage-wise-precision)
7. [Contribution III: adaptive interpolation](#7-contribution-iii-adaptive-interpolation)
8. [Results](#8-results)
9. [Verification](#9-verification)
10. [DE1-SoC hardware demo](#10-de1-soc-hardware-demo)
11. [Repository layout](#11-repository-layout)
12. [How to run](#12-how-to-run)
13. [Scope and limitations](#13-scope-and-limitations)
14. [Reference](#14-reference)

---

## 1. The project in one minute

A digital transmitter takes modulated I/Q samples, raises the sample rate (interpolation), and turns the signal into amplitude and phase components that a power amplifier can handle (signal component separation, SCS). I started from the reconfigurable architecture published by Ghosh et al. (IEEE TVLSI, 2024), built it in SystemVerilog for a Cyclone V FPGA, and then asked three practical questions:

| Question | Idea tried |
|---|---|
| CORDIC is expensive. Can a lookup table do part of the work? | A 64-entry angle table plus 8 residual iterations instead of 15 |
| Do all stages really need 16-bit words? | Find the narrowest word per stage that keeps EVM and ACLR acceptable |
| Does every setting need the same interpolation factor? | A ROM-driven selector that picks the smallest factor meeting a quality profile |

Everything was modelled in Python first (floating point, then a bit-exact fixed-point model), implemented in RTL, compared against the Python reference, synthesized with Quartus, and finally demonstrated on a DE1-SoC board with switches, seven-segment status, a CRC-32 self-check and VGA output.

The honest summary of the outcome: **stage-wise precision gave the clearest hardware saving**, the hybrid CORDIC and the selector are useful but their area benefit is small, and the optimized builds do **not** reach 100 MHz. Section 8 has the numbers.

This is a research prototype of selected baseband blocks. It is not a full 3GPP 5G NR physical layer, has no RF front end, and nothing was measured over the air.

---

## 2. Background

### Why a transmitter needs this

OFDM and high-order QAM signals have a large peak-to-average power ratio. A power amplifier run in its linear region wastes energy, and one run near saturation distorts. Polar and outphasing transmitters sidestep this by splitting the signal into constant-envelope pieces that the amplifier can handle efficiently. The digital front end has to produce those pieces accurately and quickly, and ideally on hardware that can be reconfigured for different bandwidths and modulations.

### The signal maths

The complex baseband signal is

$$x[n] = I[n] + jQ[n]$$

and its amplitude and phase are

$$A[n] = \sqrt{I^2[n] + Q^2[n]}, \qquad \phi[n] = \operatorname{atan2}\big(Q[n], I[n]\big)$$

Computing a square root and an arctangent directly is costly in hardware, which is exactly what CORDIC avoids: it uses only shifts and adds.

### Outphasing

For multilevel outphasing with $N_{levels} = 4$, the SCS picks a level $k$ from the amplitude, computes a normalized value $t$, and derives an angle $\theta$ with an arccosine CORDIC:

$$k = \lceil A\,N_{levels} \rceil, \qquad t = \min\!\Big(1, \frac{A\,N_{levels}}{k}\Big), \qquad \theta = \cos^{-1}(t)$$

The two constant-envelope component phases are then

$$\phi_1 = \phi + \theta, \qquad \phi_2 = \phi - \theta$$

Plain outphasing forces $k = N_{levels}$. The four SCS modes in the design are: 0 interpolation only, 1 polar, 2 outphasing, 3 multilevel outphasing.

---

## 3. Architecture

```mermaid
flowchart LR
    IN["I/Q input<br/>Q1.15"] --> H1["HBF1<br/>x2"]
    H1 --> H2["HBF2<br/>x2"]
    H2 --> H3["HBF3<br/>x2"]
    H3 --> CIC["3rd-order CIC<br/>R = 2 or 4"]
    CIC --> SCS
    subgraph SCS["Signal component separator"]
        V["Vectoring CORDIC<br/>amplitude A, phase phi"] --> LS["Level select +<br/>arccos CORDIC (theta)"]
        LS --> PH["phi1,2 = phi +/- theta"]
    end
    SCS --> OUT["Outputs, capture,<br/>CRC, VGA / HEX"]
    SEL["Adaptive selector<br/>(EVM/ACLR ROM -> L)"] -. "sets L" .-> H2
    PREC["Precision profile<br/>11/11/11/11/13/14 bits"] -. widths .-> H1
    HYB["Hybrid LUT-CORDIC<br/>64 entries, 8 iterations"] -. used by .-> V
```

### Interpolation path per factor

The interpolation factor $L$ decides which filters are active. The input is accepted once every 32 clock cycles, so the output period is $32/L$ cycles.

| L | Active half-band stages | CIC | Output tap | Output period |
|---|---|---|---|---|
| 4 | HBF1, HBF2 | bypassed | HBF2 | 8 clocks |
| 8 | HBF1, HBF2, HBF3 | bypassed | HBF3 | 4 clocks |
| 16 | HBF1, HBF2, HBF3 | R = 2 | CIC | 2 clocks |
| 32 | HBF1, HBF2, HBF3 | R = 4 | CIC | 1 clock |

Bypassed stages have their valid strobes disabled so they do not toggle needlessly.

### The filters

- **Half-band filters** (19, 11 and 7 taps, Q1.15 coefficients, Parks-McClellan design) are implemented in polyphase form. The centre coefficient is 1, so the odd output phase is just a delayed input and only the even phase needs multipliers. After coefficient quantization the stopband attenuation measures about 62.3, 77.0 and 74.5 dB for HBF1 to HBF3, against design targets of 60, 60 and 50 dB.
- **CIC** is third order with differential delay 1. Comb stages run at the low input rate, zeros are inserted, and the integrators run at the output rate. It has an eight-cycle first-input-to-first-output latency.

![Half-band filter responses](results/plots/hbf_response.png)

### Fixed-point contract

A signed value with $W$ bits and $F$ fractional bits represents $x = X_{int}\,2^{-F}$. Whenever a product or accumulator is narrowed, the RTL and the Python model use the same rule, round-half-up followed by saturation:

$$\operatorname{rnd\_shr}(x, s) = \left\lfloor \frac{x + 2^{s-1}}{2^{s}} \right\rfloor, \qquad \text{then saturate to } [-2^{W-1},\, 2^{W-1}-1]$$

Matching the widths alone is not enough for bit-exact results; rounding, saturation and sign extension have to match too, and they do.

---

## 4. Test signal and quality metrics

### Stimulus

A Python generator creates Gray-coded QPSK, 16-QAM, 64-QAM or 256-QAM symbols, applies a root-raised-cosine pulse shape, and scales the peak to 0.8 before Q1.15 quantization.

| Parameter | Value |
|---|---|
| RRC roll-off / span | 0.22 / 64 symbols |
| Samples per symbol | 10, 4, 2 for the 20, 50, 100 MHz classes |
| Symbols (end-to-end vectors) | 2,048 |
| Symbols (sweeps and selector table) | 512 |
| Random seed | 0x5A5A (23,130) |

### EVM

After the fixed-point chain, the output goes through a matched RRC filter, the known chain delay is compensated, a least-squares complex gain $g$ is fitted, and the first and last 64 symbols are ignored:

$$\mathrm{EVM}(\%) = 100\sqrt{\frac{\sum_{k}\,|g\,\hat{s}_k - s_k|^2}{\sum_{k}\,|s_k|^2}}$$

### ACLR

From a Welch power spectral density estimate (Hann window, 50% overlap), with the channel width $B = 1 + \alpha = 1.22$ in symbol-rate units:

$$\mathrm{ACLR(dB)} = 10\log_{10}\!\left(\frac{\max(P_{adj,upper},\,P_{adj,lower})}{P_{main}}\right)$$

More negative ACLR means less leakage into the neighbouring channel. Both metrics are computed offline in Python on the project stimulus. They are for comparing design choices and building the selector table, not for claiming 3GPP conformance.

---

## 5. Contribution I: hybrid LUT-CORDIC

### The idea

A plain vectoring CORDIC rotates the vector toward the x axis in small steps:

$$x_{i+1} = x_i - d_i\,y_i\,2^{-i}, \qquad y_{i+1} = y_i + d_i\,x_i\,2^{-i}, \qquad z_{i+1} = z_i - d_i\,\alpha_i$$

with $d_i = -1$ when $y_i \ge 0$ and $+1$ otherwise. Each iteration buys roughly one more bit of accuracy, so a conventional design runs 15 of them starting at $i = 0$.

The hybrid version gets the first few bits from a table. The input is folded into the first octant, normalized by a leading-zero shift, and a coarse angle plus a cosine/sine pair are read from a 64-entry LUT. The vector is pre-rotated by that pair, leaving only a small residual angle, so the iterative part can start at $i = I_0 = 4$ and run just 8 iterations. Finally the gain is compensated, the normalization is undone and the phase is unfolded back into the original quadrant.

![CORDIC convergence](results/plots/cordic_convergence.png)

![LUT size versus error](results/plots/lut_size_error.png)

### Choosing the design point

The search covered LUT address widths and residual iteration counts. Of the candidates, 36 were legal and 24 were rejected by the angle-iteration admissibility rule. The pick came from those that passed the angle-error and end-to-end quality guards, ranked by a hardware-cost proxy $48\,N_{LUT} + 108\,N_{iter}$.

| Item | Selected point |
|---|---|
| LUT address width / entries | 6 bits / 64 |
| Residual iterations / start index | 8 / $I_0 = 4$ |
| Cost proxy | 3,936 |
| Max angle error | 6.77 LSB (limit 6.99 LSB, 16-bit scale) |
| Max magnitude error | 3.73 LSB |
| CORDIC module latency | 15 cycles (baseline 18) |
| First input to first output | 52 cycles (baseline 55) |

The RTL was compared word for word against the Python model for four hybrid configurations (65,536 words each) with zero mismatches.

---

## 6. Contribution II: stage-wise precision

Rather than shrinking every word by the same amount, each stage was swept one at a time from 16 bits down to 8 while the others stayed at baseline. A width was accepted only if EVM and ACLR stayed within the acceptance margins, and some narrow CORDIC and angle widths were rejected outright by the arccosine accuracy gate and the angle admissibility rule.

| Stage | Baseline | Selected |
|---|---|---|
| HBF1 | 16 | 11 |
| HBF2 | 16 | 11 |
| HBF3 | 16 | 11 |
| CIC input | 16 | 11 |
| CORDIC | 16 | 13 |
| Angle | 16 | 14 |

The filters tolerate narrow words, while the CORDIC and angle paths need more headroom. That asymmetry is the reason for a per-stage profile instead of a blanket reduction.

| Sensitivity of EVM | Sensitivity of ACLR |
|---|---|
| ![EVM sweep](results/plots/precision_evm.png) | ![ACLR sweep](results/plots/precision_aclr.png) |

Rounding strategies (truncate, round-half-up, convergent) were compared at model level only. No FPGA area difference is attributed to any rounding mode.

![Rounding comparison](results/plots/precision_rounding.png)

---

## 7. Contribution III: adaptive interpolation

### The idea

A bigger $L$ gives cleaner output but costs more. For each modulation, bandwidth and quality profile, EVM and ACLR were measured offline for every $L$ and stored in two 64-entry ROMs as integers:

- `EVM_X100 = 100 x EVM(%)`, so 0.23% is stored as 23
- `ACLR_X10 = 10 x ACLR(dB)`, a signed value, so -52.1 dB is stored as -521

At run time the selector tests the candidates in ascending order and takes the first one that passes both limits:

$$\mathrm{PASS}(L) = \big(\mathrm{EVM}_L \le \mathrm{EVM}_{lim}\big) \wedge \big(\mathrm{ACLR}_L \le \mathrm{ACLR}_{lim}\big), \qquad L \in \{4, 8, 16, 32\}$$

The comparison is signed, which matters because a more negative ACLR is better.

```mermaid
flowchart TD
    A["Modulation, bandwidth, profile"] --> B{"Profile Q3?"}
    B -- yes --> F["L = 32 (forced)"]
    B -- no --> C["Read EVM/ACLR for L = 4, 8, 16, 32 from ROM"]
    C --> D{"First L passing<br/>both limits"}
    D -- found --> E["Use that L"]
    D -- none --> G["L = 32 and fallback flag"]
```

### Profiles

The Q0 to Q2 limits are project-defined operating points, derived from the 64-QAM, 100 MHz, mode 3 reference. Each EVM target is the geometric midpoint between neighbouring $L$ values and each ACLR target is the arithmetic midpoint in dB, then capped by a guard and rounded to integers. The RTL decides with the rounded integers, not the unrounded values.

| Profile | EVM limit | ACLR limit | ROM entry (EVM x100, ACLR x10) |
|---|---|---|---|
| Q0 | 0.39 % | -46.8 dB | (39, -468) |
| Q1 | 0.30 % | -49.7 dB | (30, -497) |
| Q2 | 0.25 % | -52.2 dB | (25, -522) |
| Q3 | forced L = 32 | not used | inactive |

### What it selects

The decision depends on the bandwidth class and the profile, and is the same for all four modulations (index 3 aliases the 100 MHz class, which gives 48 unique decisions).

| Bandwidth | Q0 | Q1 | Q2 | Q3 |
|---|---|---|---|---|
| 20 MHz | 4 | 4 | 8 | 32 (forced) |
| 50 MHz | 4 | 8 | 16 | 32 (forced) |
| 100 MHz | 8 | 16 | 32 | 32 (forced) |

For the 64-QAM, 100 MHz class the resulting end-to-end operating points are:

| Profile | Selected L | EVM | ACLR | Output latency |
|---|---|---|---|---|
| Q0 | 8 | 0.3363 % | -48.498 dB | 44 cycles |
| Q1 | 16 | 0.2713 % | -51.301 dB | 52 cycles |
| Q2 | 32 | 0.2337 % | -53.918 dB | 52 cycles |
| Q3 | 32 | 0.2337 % | -53.918 dB | 52 cycles |

Q2 reaches 32 through the threshold search while Q3 forces it, so they have identical numbers but different semantics. The selector looks values up; it never measures EVM or ACLR live.

| EVM versus L | ACLR versus L |
|---|---|
| ![EVM vs L](results/plots/interp_evm.png) | ![ACLR vs L](results/plots/interp_aclr.png) |

---

## 8. Results

All resource and timing figures below are Quartus Prime Lite 25.1 results for the Cyclone V 5CSEMA5F31C6 under a 100 MHz clock constraint, at 64-QAM, 100 MHz class, L = 16, mode 3, 2,048 symbols.

### The comparison ladder

Each rung changes one thing, so every difference can be attributed to a single design change.

| Revision | EVM (%) | ACLR (dB) | ALMs | Registers | DSP | Fmax (MHz) |
|---|---|---|---|---|---|---|
| Reference: fixed L, plain CORDIC | 0.266361 | -51.5142 | 2,411 | 3,218 | 16 | 79.03 |
| Rung 0: runtime-selectable L | 0.266361 | -51.5142 | 2,513 | 3,254 | 16 | 75.38 |
| Rung 1: hybrid LUT-CORDIC | 0.264473 | -51.4806 | 2,492 | 3,207 | 18 | 78.34 |
| Rung 2: hybrid + precision | 0.271257 | -51.3010 | 2,088 | 2,731 | 18 | 78.58 |
| Rung 3: full proposed (with selector) | 0.271257 | -51.3010 | 2,085 | 2,732 | 18 | 77.63 |

### Reading the table

- **Precision is the real win.** Hybrid plus precision cuts ALMs by about 13.4 % and registers by about 15.1 % against the reference, at the cost of two extra DSP blocks.
- **Hybrid alone does not shrink the design.** ALMs rise slightly. Its benefit is fewer iterations and a three-cycle latency reduction (55 to 52), not area.
- **The selector is nearly free but also nearly neutral.** It changes ALMs by only three and registers by one relative to Rung 2. Its value is the operating policy, not area.
- **Quality is held, not improved.** At L = 16 the proposed design has slightly higher EVM and slightly less negative ACLR than the reference. Both stay inside the Q1 limits.
- **100 MHz is not met.** Fmax lands between about 77.6 and 79.0 MHz and slow-corner setup slack is negative for every optimization revision.

### Timing of the board build

The integrated DE1-SoC demo is a separate build with a 50 MHz constraint, and it closes timing.

| Check | Slack |
|---|---|
| Slow 85 C setup / hold | +6.322 ns / +0.220 ns |
| Slow 0 C setup / hold | +6.187 ns / +0.209 ns |
| Fast 85 C setup / hold | +12.439 ns / +0.132 ns |
| Fast 0 C setup / hold | +12.902 ns / +0.121 ns |

The 100 MHz and 50 MHz results are different builds and should not be compared with each other.

### Power

Quartus power estimates are low confidence because they rest mostly on vectorless activity. For the only like-for-like pair (baseline versus full proposed) the proposed estimate is about 3 mW higher, roughly 0.7 %. No power improvement is claimed.

### Waveform check

ModelSim views of the hybrid-plus-precision revision at L = 16, cross-checked against the archived simulation dump, confirm a 32-clock input cadence, a 2-clock output cadence, an 18-cycle I/Q latency and a 52-cycle first-output latency.

![Top-level datapath waveform](waveforms/Top-level%20DSP%20datapath%2020ns.png)

![Interpolator waveform](waveforms/Interpolator%20pipeline%202ns.png)

---

## 9. Verification

| What was checked | Method | Result |
|---|---|---|
| Python test suite | pytest, 206 tests | All pass (one metadata test needed a stale project-file inventory fixed in an audit copy) |
| RTL against Python model | Icarus Verilog regression, bit-exact | 62 runs, 62 pass |
| Hybrid CORDIC | 4 configurations, 65,536 words each | 0 mismatches |
| Adaptive selector | All 48 decisions vs Python reference | 0 mismatches |
| Optimized level selector | Exhaustive, 16-bit (131,072 comparisons) and 13-bit (16,384) | 0 mismatches |
| CIC and common path | Directed vectors | 0 mismatches |
| RTL wrappers | Elaborated in Icarus Verilog | 70 of 70, zero diagnostics |
| Board | DE1-SoC | 23 of 23 cases match the expected display |

A zero-mismatch result covers only the vectors and settings that were tested. It is strong evidence, not a proof for every input.

Two experiments are kept for completeness but are not part of the board design: a balanced half-band filter variant (worst slack about +0.86 ns in isolation) and a more aggressive adder-balancing variant that made Quartus crash with an internal error and produced no result.

---

## 10. DE1-SoC hardware demo

The final demo lives in `selfcheck_demo/` with the Quartus project `quartus/de1_soc_selfcheck_demo.qpf`. It runs at 50 MHz and combines four things:

1. **Switch control** of modulation, bandwidth, quality profile and SCS mode.
2. **Status display** on the six seven-segment digits and the LEDs.
3. **CRC-32 self-check.** The core's I/Q stream and SCS stream are accumulated into CRC-32 values and compared with constants generated by the Python model for the selected mode and L. A P on the display means the digital stream matches the reference. It says nothing about analogue quality.
4. **VGA visualization.** 1,024 valid I/Q pairs are captured into memory and the first 640 are drawn on a 640 x 480 monitor.

### Controls

| Input | Function |
|---|---|
| KEY0 | Reset (display shows `P32P33`) |
| KEY1 | Apply the switch settings |
| SW9 | 0 = Normal mode, 1 = Explore mode |
| Normal: SW2 | Down = Q3, up = Q1 |
| Normal: SW1:SW0 | SCS mode 0 to 3 |
| Explore: SW8:SW7 | Bandwidth: 00 = 20, 01 = 50, 10 = 100, 11 = 100 MHz alias |
| Explore: SW6:SW5 | Modulation: QPSK, 16-QAM, 64-QAM, 256-QAM |
| Explore: SW4:SW3 | Profile Q0 to Q3 |
| Explore: SW1:SW0 | SCS mode 0 to 3 |

### Reading the display

HEX5 to HEX0, left to right:

| Digit | Meaning |
|---|---|
| HEX5 | I/Q CRC: P pass, F fail |
| HEX4, HEX3 | Selected interpolation factor |
| HEX2 | SCS CRC: P pass, F fail |
| HEX1 | Quality profile |
| HEX0 | SCS mode (0 interpolation only, 1 polar, 2 outphasing, 3 multilevel) |

For example `P16P12` means both CRCs pass, L = 16, profile Q1, mode 2. In the LED row, LEDR0 and LEDR1 blink with input-valid and I/Q-valid activity, LEDR2 shows that a configuration was applied, LEDR3 mirrors SW2, and LEDR4 to LEDR9 are the saturation flags of the HBF1, HBF2, HBF3, CIC, CORDIC-magnitude and level-select stages.

### Test plan

The 23 recorded cases are: A1 (reset), B1 to B8 (Normal mode, Q1 and Q3 across modes 0 to 3), C1 to C4 (Explore mode profile sweep at 64-QAM, 100 MHz, mode 3), and D1 to D10 (assorted modulation and bandwidth combinations). Some examples:

| Case | Setting | Expected display |
|---|---|---|
| A1 | Reset | `P32P33` |
| B1 | Normal, Q1, mode 0 | `P16P10` |
| B8 | Normal, Q3, mode 3 | `P32P33` |
| C1 | Explore, 64-QAM, 100 MHz, Q0, mode 3 | `P 8P03` |
| D1 | Explore, QPSK, 20 MHz, Q0, mode 3 | `P 4P03` |
| D10 | Explore, 256-QAM, 100 MHz, Q1, mode 2 | `P16P12` |

One caution: the on-chip stimulus ROM always holds the 64-QAM, 100 MHz vector. The D-series cases therefore demonstrate how the selector and configuration logic respond, not independent signal-quality measurements for every modulation and bandwidth.

### VGA details

| Parameter | Value |
|---|---|
| Active resolution | 640 x 480 (800 x 525 with blanking) |
| Pixel clock | 25 MHz, from the 50 MHz board clock |
| Capture memory | 1,024 I/Q pairs, first 640 shown |
| Traces | I green, Q cyan, zero amplitude near y = 240 |

The picture shows that captured digital samples reach the display path. It does not show EVM, ACLR or RF quality. The ready-made bitstream is `quartus/bitstream/de1_soc_selfcheck_demo.sof`.

---

## 11. Repository layout

```
.
├── python/             models, signal generator, metrics, experiments, verification tools, tests
├── rtl/                SystemVerilog design
│   ├── common/         fixed-point package
│   ├── filters/        half-band filters, CIC, interpolator
│   ├── cordic/         plain CORDIC, arccos unit, angle LUT, hybrid CORDIC
│   ├── scs/            level select, baseline and optimized SCS
│   ├── adaptive/       interpolation selector and its ROM package
│   ├── precision/      stage-wise width profile
│   └── top/            core, wrappers, capture memory, VGA display
├── tb/                 Icarus Verilog testbenches and ModelSim .do mirrors
├── selfcheck_demo/     board demo: top level, CRC unit, testbench, sim scripts
├── quartus/            projects, SDC files, synthesis script, report extractor, bitstream
├── experiments/        level-selector comparison
├── waveforms/          ModelSim views used in the report
├── results/            tables, plots, archived Quartus reports
├── docs/               guide, architecture, equations, code map, report PDF
└── data/               generated vectors (untracked) and the demo ROM
```

`docs/CODE_MAP.md` has one row for every file under `python/`, `rtl/`, `tb/` and `quartus/`.

### Tools used

| Tool | Version | Use |
|---|---|---|
| Intel Quartus Prime Lite | 25.1 | Synthesis, fitting, timing, programming files |
| ModelSim Intel FPGA Edition | 2020.1 | Waveform inspection |
| Icarus Verilog | 13 | Regression simulation |
| Python | 3.11+ | Models, characterization, tests |
| Board | Terasic DE1-SoC (Cyclone V 5CSEMA5F31C6) | Hardware demo |

---

## 12. How to run

```sh
make venv            # create .venv and install python/requirements.txt
make python-model    # regenerate packages and tables, then run pytest
make experiments     # experiments A to F on the Python side
make goldens         # export reference vector sets into data/ (large, untracked)
make verify          # RTL regression against the Python model
make check-docs      # check the docs and code map against the tree
```

Simulate the board design from anywhere in the repo, giving the switch word as three hex digits:

```sh
bash selfcheck_demo/sim/run_iverilog.sh 007 Q1_mode3
```

Build for the board by opening `quartus/de1_soc_selfcheck_demo.qpf` in Quartus Prime Lite 25.1 and compiling, or program `quartus/bitstream/de1_soc_selfcheck_demo.sof` directly. To rerun the measurement builds:

```sh
cd quartus
quartus_sh -t run_synthesis.tcl -ladder     # the five comparison-ladder revisions
cd .. && python quartus/extract_reports.py   # fill the result tables from the reports
```

---

## 13. Scope and limitations

- Not a full 3GPP 5G NR PHY, no RF front end, no over-the-air link. The VGA output is a digital-sample view, not an RF measurement.
- EVM and ACLR are computed offline in Python. The FPGA only looks up stored values.
- The Q0 to Q2 limits are project-defined, characterized on one seed and one stimulus family, and need broader validation.
- The optimization builds miss the 100 MHz target. The 50 MHz demo is a separate build.
- Power figures are low-confidence tool estimates.
- No per-rounding-mode FPGA area data exists.
- The FPGA prototype is not compared against the source paper's own implementation, since the technology and context differ. The fair comparison is this project's baseline against its own proposed revisions.
- The board build reports a high-fanout reset warning and non-dedicated clock routing for the global clock. Both are worth cleaning up in a future revision.

Possible next steps: close timing at 100 MHz, validate the thresholds over more seeds and modulations, redo power analysis with representative switching activity, and synthesize the rounding variants before making any area claim.

---

## 14. Reference

A. Ghosh et al., "Reconfigurable Signal Processing and DSP Hardware Generator for 5G and Beyond Transmitters," IEEE Transactions on VLSI Systems, vol. 32, no. 1, pp. 4-15, Jan. 2024.
