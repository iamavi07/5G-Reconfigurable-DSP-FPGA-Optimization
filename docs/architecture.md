# Architecture

This document is the structural reference of the design: what the blocks are, how they are clocked, how
wide every signal is, how long every stage takes, and which top-level configurations exist. Every
latency below was measured in the iverilog regression (`results/reports/run_all_summary.md`) and equals
the nominal value of the design; every FPGA figure is `TBM`. The reasoning behind the choices is in
`docs/PROJECT_GUIDE.md`, the equations in `docs/equations.md`.

## 1. Block diagram (design 3.2)

```
                     dsp_top (USE_HYBRID_CORDIC, INTERP_SEL_SOURCE, width profile)      f_clk fixed, in_valid 1 per 32 clk
 +------------------------------------------------------------------------------------------------------------+
 |  mod_sel[1:0]         -+                                                                                    |
 |  bw_sel[1:0]          -+--> interpolation_selector --> interp_sel_src[1:0] --> [1 reg] interp_sel_q         |
 |  quality_profile[1:0] -+        (1 clk, off the sample path)   (proposed; baseline: constant 2;             |
 |                                                                 _rt variants: interp_sel_port)              |
 |                                                                           |  --> interp_sel_out[1:0],       |
 |                                                                           v      sel_fallback               |
 |  i_in,q_in --> +------------------------- interpolator -------------------------------------------+         |
 |  Q1.15 x2      |  HBF1 (x2)      -> HBF2 (x2)     -> HBF3 (x2)  -> resize_q -> CIC3 (xR)         |  I,Q    |
 |  in_valid      |  19 taps           11 taps          7 taps        HBF3_W->     R in {2,4}        |  Q1.    |
 |  1 per 32 clk  |  W_IN=16           W_IN=HBF1_W      W_IN=HBF2_W   CIC_IN_W     W_IN=CIC_IN_W     | (OUT_W  |
 |                |  W_OUT=HBF1_W      W_OUT=HBF2_W     W_OUT=HBF3_W  (only pre-   CIC_W=CIC_IN_W+6  +-> -1)   |
 |                |  in period 32      in period 16     in period 8    CIC resize) W_OUT=OUT_W       |  out    |
 |                |  HALF_PERIOD=16    HALF_PERIOD=8    HALF_PERIOD=4               IN_PERIOD=4      | 1 per   |
 |                |  3 clk             3 clk            3 clk          0 clk        8 clk            | 32/L    |
 |                |  tap L=4 --resize_q(HBF2_W->OUT_W)--+ tap L=8 --resize_q(HBF3_W->OUT_W)--+       |  clk    |
 |                |  L=16: R=2, L=32: R=4 -- CIC tap passes unchanged (W_OUT == OUT_W) -------+-> mux |         |
 |                |  bypassed stages: in_valid gated to 0                 (+1 clk output mux reg)     |         |
 |                +-----------------------------------------------------------------------------------+         |
 |                                      | I,Q  Q1.(CORDIC_W-1)   --> iq_i_out/iq_q_out[15:0] (left-aligned)    |
 |                                      | interpolator out_valid --> iq_valid   (NO alignment delay line:       |
 |                                      v                                        iq_* lead the SCS word)        |
 |                +-------------------- scs_baseline / scs_optimized ----------------------------------+        |
 |                |  cordic_baseline (ITER=15, 18 clk)   OR   hybrid_cordic (ITER_H=8, ITER_H+7 = 15 clk)|       |
 |                |       | A  UQ1.(W-1)        | phi  BAM(ANG_W)                                      |        |
 |                |       +--> amp quantize --> amp_out[6:0]     (aligned to the acos path by a        |        |
 |                |       |                    phase_out[6:0]     localparam delay line ALIGN = 18)     |        |
 |                |       v                                                                            |        |
 |                |  level_select (N_LEVELS=4, 1 clk) --> level_out, t = min(1, A*N/k) UQ1.(W-1)        |        |
 |                |       v                                                                            |        |
 |                |  acos_unit (double-iteration CORDIC, ACOS_NSTAGES=15 scheduled stages, 17 clk)     |        |
 |                |            --> theta  BAM in [0, pi/2]                                             |        |
 |                |       v                                                                            |        |
 |                |  phi1 = phi+theta, phi2 = phi-theta (mod 2^ANG_W), round to 7 bits, mode gating (1 clk)      |
 |                |       --> theta_out[6:0], phase1_out[6:0], phase2_out[6:0], level_out[2:0], out_valid        |
 |                +------------------------------------------------------------------------------------+        |
 |  sat_flags[5:0] sticky: [0] HBF1 [1] HBF2 [2] HBF3 [3] CIC | resize [4] mag [5] level t-clamp                |
 +------------------------------------------------------------------------------------------------------------+
```

The core `rtl/top/dsp_top.sv` is instantiated by every top-level wrapper; the baseline and the proposed
design differ only in three parameters (`USE_HYBRID_CORDIC`, `INTERP_SEL_SOURCE`, the width profile),
so the comparison cannot be polluted by an accidental structural difference.

## 2. Clocking convention (design 3.1)

- One clock domain, one fixed `f_clk`, `valid` strobes everywhere, no back-pressure.
- `in_valid` arrives exactly once every `P_IN = 32` cycles for every interpolation factor. Each stage
  therefore has a compile-time input period: HBF1 32, HBF2 16, HBF3 8, CIC 4 cycles; the HBFs carry a
  `HALF_PERIOD` parameter (16 / 8 / 4) that times their odd-phase output, the CIC an `IN_PERIOD` (4)
  from which it derives its high-rate slot strobe. `hbf.sv` and `cic.sv` check the cadence themselves in
  simulation (`$fatal` under `` `ifndef SYNTHESIS ``).
- Output cadence is one sample every `32/L` cycles; throughput is `L/32` samples per clock, so
  `f_in = f_clk/32` and `f_out = f_clk·L/32`.
- Bypassed stages have `in_valid` gated to 0 and do not toggle, which is what makes a Power Analyzer
  comparison across L at the same clock like-for-like.
- `interp_sel` is registered every clock (reset value 2 = L 16, decision D6) without flush detection; a
  mid-stream change is documented as unsupported and the testbench resets between cases.

## 3. Interpolation factor map (design 4.1)

| `interp_sel` | L | HBF1 | HBF2 | HBF3 | CIC R | Output tap | Output period (clk) |
|---|---|---|---|---|---|---|---|
| 0 | 4 | on | on | idle | idle | HBF2 | 8 |
| 1 | 8 | on | on | on | idle | HBF3 | 4 |
| 2 (baseline default) | 16 | on | on | on | 2 | CIC | 2 |
| 3 | 32 | on | on | on | 4 | CIC | 1 |

## 4. Width table (design 2.2)

All signal paths are two's-complement Q1.(W−1) (range [−1, 1)); angles are binary angle measurement
(BAM), an unsigned ANG_W-bit integer with 2^ANG_W = 2π. BASE is the paper-inspired baseline profile, OPT
the measured profile applied by Experiment D (`rtl/precision/precision_config.sv`).

| Signal | Format | BASE width | OPT width (measured) | Notes |
|---|---|---|---|---|
| `i_in`, `q_in` | Q1.15 | 16 | 16 | locked I/O format |
| HBF1 / HBF2 / HBF3 output | Q1.(W−1) | 16 / 16 / 16 | 11 / 11 / 11 | the HBF's own `rnd_shr` + `sat_s` is the only rounding between HBFs |
| CIC input (`CIC_IN_W`) | Q1.(W−1) | 16 | 11 | the one standalone `resize_q(HBF3_W → CIC_IN_W)` |
| CIC registers (`CIC_W`) | Q7.(CIC_IN_W−1) | 22 | 17 | `CIC_IN_W + N·log2(R_MAX) = CIC_IN_W + 6` |
| Interpolator output = CIC output (`OUT_W = CORDIC_W`) | Q1.(W−1) | 16 | 13 | CIC normalizer lands directly on this width; HBF2/HBF3 taps pass through `resize_q` |
| `iq_i_out`, `iq_q_out` | Q1.15 | 16 | 16 | `OUT_W`-bit value left-aligned (`<< (16 − OUT_W)`), strobed by `iq_valid` |
| CORDIC x, y | Q3.(W−1) | 18 | 15 | growth by K·√2 ≈ 2.33 needs 2 integer bits |
| CORDIC z, φ | BAM | ANG_W = 16 | 14 | |
| Magnitude A | UQ1.(W−1), W-bit port | 16 | 13 | `sat_u(·, W−1)`: A ≤ 2^(W−1)−1, port MSB always 0 |
| acos x, y, t | Q4.(W−1) | 19 | 16 | `ACOS_W = W + ACOS_INT_BITS`, `ACOS_INT_BITS = 3` (norm growth 7.2033) |
| acos z | signed BAM | ANG_W + 2 = 18 | 16 | transiently negative near t = 1 |
| `amp_out` | UQ0.7 | 7 | 7 | `min(127, rnd_shr(A, W − 8))` |
| `phase_out`, `theta_out`, `phase1_out`, `phase2_out` | BAM | 7 | 7 | 1 LSB = 2π/128 |
| `level_out` | unsigned | 3 | 3 | 0 = zero amplitude, 1..N_LEVELS (mode 3), N_LEVELS in mode 2 |

The hybrid point of the OPT profile is `LUT_ADDR_W = 6` (64 entries × 48 bits), `ITER_H = 8`, `I0 = 4`
(micro-rotations i = 4..11), `KINV_H = 32683` (Q1.15).

## 5. Latency table (design 3.3, measured in RTL simulation)

Cycles from a module's first `in_valid` to its first `out_valid`. Every value was measured by the
testbenches (`latency.txt`, summarized in `results/reports/run_all_summary.md`) and equals the nominal
formula.

| Stage | Baseline | Proposed | Group delay in output samples |
|---|---|---|---|
| hbf (each) | 3 (even phase; odd phase HALF_PERIOD later) | 3 | (N_k − 1)/2, integer |
| cic | 8 (3 comb + 1 zero-stuff + 3 integrator + 1 normalize), both R | 8 | 3(R − 1)/2 = 1.5 (R 2) / 4.5 (R 4), half-integer |
| interpolator | 7 / 10 / 18 / 18 for L 4 / 8 / 16 / 32 | same | see `D_chain` in equations.md |
| cordic_baseline | 18 = ITER + 3 | — | 0 |
| hybrid_cordic | — | 15 = ITER_H + 7 | 0 |
| level_select | 1 | 1 | 0 |
| acos_unit | 17 = ACOS_NSTAGES + 2 | 17 | 0 |
| phase combine + quantize | 1 | 1 | 0 |
| scs total | 37 = 18 + 18 + 1 | 34 = ITER_H + 26 | 0 |
| interpolation_selector + `interp_sel_q` | — | 1 + 1, off the sample path | — |
| dsp_top `in_valid → iq_valid` | 7 / 10 / 18 / 18 | 7 / 10 / 18 / 18 | |
| dsp_top `in_valid → out_valid` | 44 / 47 / 55 / 55 | 41 / 44 / 52 / 52 (= ITER_H + 44 at L ≥ 16) | |
| Throughput | L/32 samples per clock | same | |

The hybrid saves 15 − 8 − 4 = 3 cycles (the LUT, normalization and pre-rotation stages cost 4 of the 7
iterations removed). The latencies are identical in modes 0–3.

## 6. SCS variants (design 5.4)

`rtl/scs/scs_baseline.sv` instantiates `cordic_baseline` (ITER = 15); `rtl/scs/scs_optimized.sv`
instantiates `hybrid_cordic` (LUT + ITER_H residual iterations). Both share `level_select`, `acos_unit`
(the acos method is a controlled variable, identical in both), an alignment delay line of depth
`ALIGN = 1 + (ACOS_NSTAGES + 2) = 18` for the polar outputs, the mode gating and the 7-bit quantizers.
`mode_sel`: 0 Cartesian (44-bit word all zero, I/Q visible on `iq_*`), 1 polar (amp/phase only), 2
outphasing (`level_out = N_LEVELS` unconditionally), 3 multilevel outphasing (level k = ceil(A·N)).
Ports are identical in both variants so the core instantiates them in two `generate` branches both
named `g_scs` (one probe path for the testbench).

## 7. Top-level wrappers and the Experiment F ladder (design 8)

| Wrapper | USE_HYBRID_CORDIC | INTERP_SEL_SOURCE | Widths / point | Purpose |
|---|---|---|---|---|
| `dsp_top_baseline` | 0 | 0 (FIXED_INTERP_SEL = 2) | BASE, ITER 15 | paper-inspired baseline; Quartus revisions `dsp_top_baseline` and alias `baseline` |
| `dsp_top_baseline_rt` | 0 | 1 (port) | BASE | fairness variant: cost of a runtime-selectable chain without any contribution |
| `dsp_top_exp_hybrid_<aw>_<ih>_rt` (38 generated incl. source-0 twins) | 1 | 1 (port) / 0 | BASE, point (aw, ih) | Experiment C resource grid; `dsp_top_exp_hybrid_6_8_rt` is the ladder's "hybrid only" rung |
| `dsp_top_exp_opt_hybrid_rt` | 1 | 1 (port) | OPT, OPT point | like-for-like Tier 1/Tier 2 partner of the baseline; "hybrid + precision" rung |
| `dsp_top_exp_prec_<key>_<w>_rt`, `dsp_top_exp_prec_joint_rt` (27 generated) | 1 | 1 (port) | one key at w, others BASE; joint = OPT | Experiment D resource sweep |
| `dsp_top_proposed` | 1 | 2 (selector) | OPT, OPT point | full proposed design; Quartus revisions `dsp_top_proposed` and alias `proposed` |
| `de1_soc_demo_top` | (proposed core) | 2 | OPT | DE1-SoC board demo: CLOCK_50 direct, KEY[0] reset, XOR-folded outputs on LEDR |

The Experiment F ladder changes one variable per rung: `dsp_top_baseline_rt` → `dsp_top_exp_hybrid_6_8_rt`
(adds the hybrid CORDIC) → `dsp_top_exp_opt_hybrid_rt` (adds the precision profile) → `dsp_top_proposed`
(adds the selector). `dsp_top_baseline` is the fixed-L reference column; its difference to
`dsp_top_baseline_rt` is the "runtime-selectable chain" cost, reported separately and never folded into a
contribution. Measured Python-model quality of the ladder at (64-QAM, 100 MHz class, L 16, mode 3,
2048 symbols): 0.2664 % / −51.51 dB (rungs reference and 0), 0.2645 % / −51.48 dB (rung 1),
0.2713 % / −51.30 dB (rungs 2 and 3). FPGA columns: TBM.

## 8. Adaptive interpolation selector: scope (design 7.1, 7.2)

The selector ROM (`rtl/adaptive/interp_table_pkg.sv`, 64 × 16-bit EVM×100 and ACLR×10 entries indexed
by {mod_sel, bw_sel, interp_sel}) was characterized in **mode 3** (multilevel outphasing) at the OPT
profile and hybrid point. The quality-profile guarantees apply to mode 3 only; modes 1 and 2 are steered
by the same decision and their EVM/ACLR are reported in `results/tables/interp_table.csv` but not
guaranteed. Profiles 0–2 use targets derived from the measured reference configuration (geometric
midpoints between adjacent L values, capped by the fixed guards 12.5 / 8 / 3.5 % and −25 / −30 / −40 dB);
profile 3 forces L = 32. Decisions are bandwidth-dependent and modulation-independent: bw20 → L 4/4/8/32,
bw50 → 4/8/16/32, bw100 → 8/16/32/32 for profiles 0/1/2/3. Closed-loop selection from on-chip EVM/ACLR
estimates is out of scope.

## 9. Verification tiers (design 10.3)

- **Tier 1 — bit-exactness.** Every RTL module mirrors an integer-exact Python class; the bound is
  `e_max = 0 LSB` on every field of every stage file, in every mode, plus an exact selector word. Status:
  met on all 62 regression runs (45 top-level + 17 unit), see `results/reports/run_all_summary.md`.
- **Tier 2 — quality.** RMSE of the RTL against the floating-point golden model within 1.05 × the
  fixed-point model's own RMSE per stage, EVM within +0.05 % and ACLR within +0.2 dB of the fixed-point
  model. Status: met on all 45 top-level runs.
- The contract (hex formats, case grammar, `meta.plusargs`, stage packings) is in design section 10 and
  explained in `docs/PROJECT_GUIDE.md` Part 9.

## 10. Future work (design 18)

Closed-loop EVM/ACLR feedback for interpolation selection; run-time variable bit widths; the paper's
4-GHz time-interleaved/unrolled CIC; a Cartesian-mode DAC interface; glitch-free mid-stream
reconfiguration of `interp_sel`; a coefficient-width (`COEF_W`) sweep axis; an OFDM stimulus; a variable
input cadence (P_IN other than 32); ANG_W above 16 (regenerate the 16-bit primaries at a larger
`ANG_W_MAX`); a PLL for the DE1-SoC demo so the board runs at the 100 MHz measurement clock; a
CIC droop-compensation filter (deliberately absent so the compared hardware matches the reference
architecture); and, first of all, the Quartus runs that turn every `TBM` into a measurement.
