# Project notes — 5G Reconfigurable DSP Transmitter FPGA Optimization

Running engineering log. Every phase appends a dated "Verification log" section listing each command run,
its exit status, wall time and the headline numbers (plan.md D16), so a reviewer can read the evidence
instead of re-running the suites. FPGA numbers (Quartus, ModelSim) are never invented: they are `TBM`
until a real Quartus run fills them in.

Project root: `/Users/bhmachhi/Downloads/5G_DSP_FPGA_Optimization`. Everything runs from the root with
`.venv/bin/python -m python.<pkg>.<module>`.

## Planning decisions D1–D16 (summary of plan.md section 0; these win over design.md text)

| # | Decision |
|---|---|
| D1 | Only `rtl/precision/precision_config.sv` and `rtl/adaptive/interp_table_pkg.sv` embed the full `cfg_hash`; `hbf_coeffs_pkg.sv`, `cordic_tables_pkg.sv`, `hybrid_points_pkg.sv` embed a `gen_hash` of their own generator inputs. The `// BEGIN GENERATED` block of `precision_config.sv` (all `OPT_*` + `CFG_HASH`) has exactly one writer, `python/config.py::write_opt_block`. `python/gen_all.py` regenerates everything in the order metrics --floor → design_hbf → cordic_reference --emit-pkg → acos_reference --emit-pkg → lut_generator --all → quantizer --emit-vectors → interpolation_selector --emit → gen_wrappers (FEAT-004). |
| D2 | Compile-time testbench control via `iverilog -P/-D`; run-time control via one generated `data/python_output/<case>/meta.plusargs` line (`+CASE +N_IN +N_OUT +MODE +MOD_SEL +BW_SEL +QP +INTERP_SEL +EXP_SEL +EXP_FB`) passed to `vvp`; testbenches use only `$value$plusargs`. |
| D3 | Quartus revisions: generated hybrid-point wrappers `dsp_top_exp_hybrid_<aw>_<ih>[_rt]`, precision wrappers `dsp_top_exp_prec_<key>_<w>_rt`, one `.qsf` per wrapper, `quartus/run_synthesis.tcl`, `extract_reports.py` (all cells `TBM` until a real run). |
| D4 | The default acos schedule does **not** pass the π/128 gate at every (W, ANG_W): it fails for W ∈ {8, 9, 11} at every ANG_W and for ANG_W ≤ 10 at every W. Tests assert pass at (16,16), (12,12), (16,11); plain schedule fails at (16,16); recomputed map == `ACOS_GATE_OK`. `precision_sweep.py` refuses gate-failed pairs. |
| D5 | Joint precision step: deterministic back-off from the one-at-a-time minima, raising the key with the largest single-key EVM degradation (fallback order cic_in, hbf3, hbf2, hbf1, cordic, ang), skipping refused values, terminating at BASE; trail recorded. |
| D6 | `interp_sel_q` resets to 2; `cic.r_sel = interp_sel_q[0]`; `tb_dsp_top` waits ≥ 4 cycles after reset; `sel_valid` only consumed by `tb_interpolation_selector`. |
| D7 | `config.evm_floor(bw_sel, L)` reads `results/tables/evm_floor.csv` lazily; `FileNotFoundError("run python -m python.metrics.metrics --floor")` when missing; no floor number is hard-coded. |
| D8 | Pre-CIC `resize_q` saturation counts into `sat_flags[3]` only when the CIC path is active (L ≥ 16). |
| D9 | Every part-select of a signed packed table is wrapped in `$signed()`; `tb_dsp_common` has a negative × negative directed product. |
| D10 | Golden paths `data/python_output/common/dsp_common_vectors.hex`, `data/python_output/selector/decisions.hex` (48 lines `{interp_sel[1:0], sel_fallback}`). |
| D11 | Demo top on `CLOCK_50` directly (no PLL in v1), `rst_n = KEY[0]`, outputs XOR-reduced onto `LEDR[9:0]`; measurement revisions constrain `clk` at 100 MHz with `VIRTUAL_PIN`s. |
| D12 | `python/` and every subdirectory are packages; absolute imports; every CLI inserts the project root into `sys.path`; tests in `python/tests/`. |
| D13 | `.gitignore` covers `data/input/*.hex`, `data/python_output/`, `data/rtl_output/`, `build/`, `*.vcd`, `.DS_Store`, `.pytest_cache/`; generated RTL packages, LUT hex, CSV/PNG/MD results are committed; hex vector sets never. |
| D14 | Sweeps at `--n-sym 512`, shipped vectors at 2048; `run_all.py -j`, `--groups`; Python experiments ≤ 15 min, RTL regression ≤ 30 min. |
| D15 | `run_all_experiments.py` runs A, B, `experiment_final.py` (C → apply → D → apply → cap assert → E → derive-profiles → re-emit → gen_wrappers) then `results_summary.py`. |
| D16 | Every FEAT appends a Verification log here; `run_all.py` writes `results/reports/run_all_summary.md`. |

## Verification log A — Phase A (FEAT-001), Python golden + fixed-point model, generators, metrics

Date: 2025-10-12. Machine: macOS (Apple Silicon), Python 3.14.7 in `.venv`, numpy 2.5.3, scipy 1.18.1,
pytest 8.4.1 (installed this phase), Icarus Verilog 13.0.

### Commands and results

| Command | Exit | Wall | Headline |
|---|---|---|---|
| `.venv/bin/pip install -r python/requirements.txt` (adds pytest==8.4.1) | 0 | ~2 s | `pytest 8.4.1` |
| `.venv/bin/python -m python.config --init` | 0 | <1 s | created `rtl/precision/precision_config.sv`, cfg_hash `430dc4ca9e4d4079d647f5ea58037d9b119330e2` |
| `.venv/bin/python -m python.filters.design_hbf` | 0 | 1.3 s | quantized stopband **62.34 / 76.98 / 74.45 dB** (targets 60/60/50), ripple 0.0065 / 0.0012 / 0.0014 dB, even-offset residuals 2.8e-5 / 5.9e-5 / 1.4e-5; taps HBF1 [154, −694, 2079, −5460, 20317], HBF2 [513, −3543, 19416], HBF3 [−2138, 18520] (Q1.15) |
| `.venv/bin/python -m python.cordic.acos_reference --emit-pkg` | 0 | 0.8 s | default schedule [0,0,1,1,2,2,3,4,…,11], gain 7.2033, ACOS_INT_BITS 3; float max err 9.77e-4 rad (0.040 half-LSB); fixed (16,16) max err 1.408e-3 rad (0.057 half-LSB), min z 0; **gate pass count 36/81**; failing W set {8, 9, 11} (every ANG_W), failing ANG_W set {8, 9, 10} (every W) — exactly plan D4. Plain schedule 0..14: float 0.440 rad, fixed(16,16) 0.095 rad → fails |
| `.venv/bin/python -m python.cordic.cordic_reference --emit-pkg` | 0 | 0.3 s | ALPHA16 head 8192, 4836, 2555, 1297, 651, 326, 163, 81, 41, 20, 10, 5, 3, 1, 1, 0; Σ_{i<15} = **18182**; KINV_Q1_15 = 19898 |
| `.venv/bin/python -m python.cordic.cordic_error` | 0 | 0.2 s | 20 000 vectors, \|v\| ∈ [0.25, 1): ITER 15 max angle err 4.78e-4 rad (5.0 BAM16 LSB), rms 1.16 LSB, max magnitude err 5.4 LSB, 0 bound violations; ITER 8: 7.9e-3 rad (82.9 LSB), mag 4.0 LSB |
| `.venv/bin/python -m python.cordic.lut_generator --all` | 0 | 0.1 s | splits (2,4)/(3,4)/(3,5)/(4,5)/(4,6) = brute-force best; Δ_max 0.0949 / 0.0730 / 0.0490 / 0.0371 / 0.0249 rad; **I0 = 4 / 4 / 5 / 5 / 6** for LUT_ADDR_W 6..10 (ITER_H-independent); tightest coverage margins 31.6 / 71.1 / 27.6 / 68.4 / 25.7 %; KINV_H(5,8) = 32747; 5 hex files (64..1024 lines, 48-bit words) |
| `.venv/bin/python -m python.metrics.metrics --floor` | 0 | 0.8 s | see floor table below; all 12 float-chain floors < 0.25 % with delta = 0; half-sample guard ratio ≥ 9.7× on every L ≥ 16 case |
| `.venv/bin/python -m python.fixed_point.quantizer --emit-vectors` | 0 | 0.1 s | 406 directed vectors (136-bit words) + `meta.plusargs` |
| `.venv/bin/python -m python.adaptive.interpolation_selector --emit` | 0 | 2.7 s | 192 rows (4 mod × 4 bw × 4 L × 3 modes, bw 3 = copy of bw 2), all delta = 0; decision table at guard targets below |
| `.venv/bin/python -m python.adaptive.interpolation_selector --derive-profiles --reuse` (dry run, result not kept — the committed package is the guard version per D1) | 0 | <1 s | reference (mod 2, bw 2): EVM(L) = 0.461 / 0.330 / 0.259 / 0.224 %, ACLR(L) = −45.5 / −48.4 / −51.4 / −53.9 dB, monotonic; derived targets x100 [39, 29, 24], x10 [−470, −499, −526]; decisions over 36 entries {0,1,2,3}, at reference {1,2,3} (= L 8/16/32 for profiles 0/1/2, as design 7.1 predicts) |
| `.venv/bin/python -m python.fixed_point.precision_sweep` (no `--apply`) | 0 | 5.4 s | one-at-a-time minima hbf1/hbf2/hbf3/cic_in/cordic/ang = 11/11/11/11/12/14; joint after 9 back-off evaluations = **13/12/12/12/14/15**; refusals: cordic 11, 9, 8 (gate), ang 13..11 (cap I0+ITER_H+1 = 14), ang 10..8 (gate). OPT not applied (experiment_final does that in FEAT-002) |
| `.venv/bin/python -m python.fixed_point.fixed_point_model --L 16` (run_chain, 512 symbols, bw100) | 0 | **0.011 s** run_chain wall (0.5 s process) | n_in 1024 → n_out 16384, zero saturations, EVM 0.260 %, ACLR −51.5 dB, delta 0 |
| `… --L 32 --bw-sel 0 --n-sym 2048` (largest shipped case) | 0 | 0.28 s run_chain wall | n_out 655 360, zero saturations, EVM 0.127 %, ACLR −56.6 dB |
| `.venv/bin/python -m python.gen_all` | 0 | **6.6 s** | 7 steps ok; cfg_hash 430dc4ca… |
| `.venv/bin/python -m pytest python/tests -q` | 0 | 3.2 s | **182 passed, 0 failed** (16 test files) |
| `iverilog -g2012 -o /tmp/pkgs.vvp rtl/filters/hbf_coeffs_pkg.sv rtl/cordic/cordic_tables_pkg.sv rtl/cordic/hybrid_points_pkg.sv rtl/precision/precision_config.sv rtl/adaptive/interp_table_pkg.sv` (also with `-Wall`) | 0 | <1 s | compiles clean; `vvp /tmp/pkgs.vvp` exit 0 (the packages' simulation-only self-check modules run) |
| `ls results/tables results/plots rtl/cordic/mem` | 0 | — | acos_error, acos_gate, cordic_error, evm_floor, hbf_coeffs, interp_table, lut_geometry, precision_sweep .csv + precision_selected.json; hbf_response.png; angle_lut_{64,128,256,512,1024}.hex |

### EVM floors (`results/tables/evm_floor.csv`, N_SYM 2048, seed 0x5A5A, 64-QAM)

| bw_sel | no-chain floor % | float chain L=4 | L=8 | L=16 | L=32 | frac-ignored L=16 / L=32 | 7-bit mode-3 floor L=16 |
|---|---|---|---|---|---|---|---|
| 0 (bw20, SPS 10) | 0.0137 | 0.0199 | 0.0194 | 0.0230 | 0.0240 | 0.462 / 0.232 | 0.135 |
| 1 (bw50, SPS 4) | 0.0191 | 0.0305 | 0.0288 | 0.0490 | 0.0552 | 1.154 / 0.579 | 0.174 |
| 2 (bw100, SPS 2) | 0.0304 | 0.0322 | 0.0316 | 0.1182 | 0.1460 | 2.311 / 1.163 | 0.264 |

D_chain = 279 / 561 / 1123.5 / 2248.5 output samples at bw100 for L = 4/8/16/32 (formula of design 9.2),
d_frac = ½ exactly on L ≥ 16, delta = 0 on every case. These reproduce the design-session numbers
(0.032 / 0.031 / 0.118 / 0.145 % and 2.36 / 1.19 % with the half sample ignored) to within rounding.

### Selector decision table at the guard targets (what `gen_all` ships, `profile_source=guard`)

Every (mod, bw, L) satisfies every guard (EVM 12.5/8/3.5 %, ACLR −25/−30/−40 dB), so profiles 0–2 all
select `interp_sel = 0` (L = 4) and profile 3 forces 3 — the degenerate outcome that design 7.1 finding 6
anticipates; the derived targets (dry run above) split the reference configuration into L = 8/16/32 and
are applied by `experiment_final.py` in Phase B.

### Findings and deviations recorded during Phase A

1. **ACLR segment rule amended (design 9.3).** `nperseg = min(4096, 2^floor(log2(N/8)))` makes the Welch bin
   width in symbol-rate units depend on the oversampling ratio: the SAME ideal span-64 RRC signal (true ACLR
   −64.8 dB by `freqz`) reads −65 dB at bw100/L4 but **−26 dB at bw20/L32** (nperseg 4096 at fs = 320 →
   bin 0.078 symbol rates, Hann main-lobe leakage across the channel edge). The rule is now
   `nperseg = M · SPS_out`, `M = min(256, 2^floor(log2(n_sym/8)))` (fixed grid of 1/M symbol rate, ≥ 8
   segments; equals the design's 4096 for bw100/L8/2048). Estimator floor: ≈ −64…−66 dB at M = 256
   (n_sym 2048) and ≈ −60 dB at M = 64 (n_sym 512), identical for every (bw_sel, L). With the amended rule
   ACLR improves monotonically with L (bw100: −45.6 / −48.6 / −51.5 / −54.3 dB), as design 7.1 expects.
2. **ACLR agreement test (design 9.4) is resolution-limited.** `|ACLR_welch − ACLR_freqz| ≤ 1 dB` holds at
   M = 1024 (n_sym 8192) for every bw_sel; at the shipped M = 256 the project seed deviates by 1.5 dB
   (other seeds 0.1–0.9 dB). `test_metrics.py` asserts ≤ 1 dB at M = 1024 and ≤ 2 dB at M = 256, and
   generates the ideal RRC at SPS_in·4 because at SPS_in = 2 the ±1.5 B band exceeds Nyquist (the guard
   of 9.3 fires, which is correct).
3. **δ search uses the normalized correlation** `|Σ ŝ* s|² / Σ|ŝ|²` (= minimum LS residual) instead of the
   raw `|Σ ŝ* s|` of design 9.2: at SPS_out = 320 a one-sample shift changes the raw metric by 1e-6
   relative and it was measured to pick δ = +1 on the FLOAT chain for (qam256, bw20, L32, 512 symbols),
   inflating EVM from 0.024 % to 0.449 %. With the normalized metric δ = 0 on all 192 characterization rows.
4. **Package self-check modules.** iverilog refuses a compilation unit with no root module, so a bare
   package cannot be compiled alone; every generated package (and `precision_config.sv`) ends with a
   `` `ifndef SYNTHESIS `` `<pkg>_check` module that asserts a few constants and gives iverilog a root. It
   vanishes under Quartus (`SYNTHESIS` defined).
5. `precision_config_pkg` does **not** derive `ACOS_W` (design 6.1 says it imports `ACOS_INT_BITS` from
   `cordic_tables_pkg`); it stays import-free so it compiles standalone. Modules compute
   `ACOS_W = W + cordic_tables_pkg::ACOS_INT_BITS` themselves.
6. `rmse_fxp["cordic_phase"]` (all samples) is dominated by near-zero-magnitude samples (≈ 1.4e3 BAM16 LSB
   rms); `rmse_fxp["cordic_phase_m25"]` restricts to |v| ≥ 0.25 (≈ 1.4 LSB). `compare_rtl.py` (FEAT-002)
   must use the same mask for Tier 2 on the phase field or compare the reconstructed complex output.
7. Baseline CORDIC magnitude clamp fires for inputs with |v| ≥ 1.0 (e.g. (32767, 0) → 32768 → 32767); this
   is the designed `sat_u(·, W−1)` behaviour and is counted on `sat_flag_mag`.
8. `precision_sweep.py` CLI: `--apply` (after a sweep) and `--apply-json PATH` (apply a stored result);
   `interpolation_selector.py`: `--emit`, `--reuse`, `--derive-profiles` (re-emits), `--n-sym`.

## Verification log B — Phase B (FEAT-002), experiments A–F (Python side), golden export, RTL comparison

Environment unchanged (macOS, Python 3.14.7 venv, iverilog 13.0; no Quartus/ModelSim, so every FPGA cell is the
literal `TBM`). Everything below was run from the project root; numbers are measured, none are estimated.

### Commands and results
| Command | Exit | Wall | Headline numbers |
|---|---|---|---|
| `time .venv/bin/python -m python.experiments.run_all_experiments` | 0 | **47.4 s** (budget 15 min) | A 2.4 s, B 1.6 s, experiment_final 41.5 s (gen_all 7.2 / C 5.9 / gen_all 7.0 / D 9.1 / gen_all 6.9 / cap 0.0 / E 3.5 / E' 0.9 / ladder 0.9 s), plot_baseline 1.7 s, results_summary 0.1 s; `results/reports/experiments_wall_times.md` |
| Experiment A (`experiment_cordic`) | 0 | 2.4 s | plain CORDIC W=ANG_W=16, 20 000 vectors: max angle error 1296.9 / 650.9 / 326.0 / 163.9 / 82.9 / 42.9 / 22.9 / 12.9 / 7.9 / 6.3 / 5.3 / **5.0 LSB16** for ITER 4..15, rms 1.16 LSB16 at ITER 15, max magnitude error 5.4 LSB, **0 bound violations** at every ITER; acos schedules: plain 0..14 fails (0/81), [0,0,1,1,2..13] 44/81 (16 stages), **default 36/81** (15 stages, fixed (16,16) 1.408e-3 rad = 0.057 half-LSB), default minus last stage 36/81 (2.366e-3 rad) |
| Experiment B (`experiment_lut`) | 0 | 1.6 s | LUT 64/128/256/512/1024: Δ_max 0.0949/0.0730/0.0490/0.0371/0.0249 rad, I0 4/4/5/5/6; LUT-only max angle error 961/740/488/383/247 LSB16 (EVM 0.73/0.54/0.40/0.33/0.30 %); hybrid ITER_H=8: **6.8/7.0/4.6/4.7/3.6 LSB16**, magnitude 3.7–4.6 LSB, EVM 0.258–0.260 % (plain-15: 5.0 LSB16, 5.4 LSB, 0.260 %) |
| Experiment C (`experiment_lut --hybrid --apply`, ANG_W 16) | 0 | 5.9 s | 36 legal grid points, 24 skipped by the cap I0+ITER_H ≤ 15 (logged in `hybrid_grid.csv`); threshold = plain-15 4.985 + 2 = 6.985 LSB16; **Pareto choice LUT_ADDR_W = 6, ITER_H = 8 (I0 4, i = 4..11)**: max angle error 6.8 LSB16, magnitude 3.7 LSB, worst SWEEP_SET EVM 0.262 % (plain-15 0.269 %), worst ACLR −51.07 dB (plain −51.12 dB); cost proxy 64·48 + 8·108 = 3936 (FPGA ALM/M10K TBM); control: plain ITER 12 = 7.9 LSB16, i.e. the LUT buys one iteration-equivalent at equal reach |
| Experiment D (`experiment_precision --apply`, hybrid 6/8) | 0 | 9.1 s | refusals: cordic 11/9/8 (gate), ang 12/11 (cap I0+ITER_H+1 = 13), ang 10/9/8 (gate); one-at-a-time minima hbf1/hbf2/hbf3/cic_in/cordic/ang = **11/11/11/11/13/14**; joint back-off: accepted at step 0 (worst EVM 0.270 %, worst ACLR −50.73 dB) → **applied OPT = 11/11/11/11/13/14**; rounding axis (chain widths jointly 16→8, 3 rules × 9 widths × 6 cases, 2.9 s): worst EVM at 16 → 8 bit: round_half_up 0.262 → 0.511 %, convergent 0.261 → 0.512 %, truncate 0.264 → 2.871 % (0.426 % already at 11 bit) — truncation is the only rule that separates visibly below 13 bit (`precision_rounding.csv`, area column TBM) |
| cap assert (experiment_final) | 0 | — | OPT_ANG_W 14 ≥ I0 + OPT_ITER_H + 1 = 4 + 8 + 1 = 13 |
| Experiment E (`experiment_interpolation --emit`, then `--reuse --derive-profiles`) | 0 | 3.5 + 0.9 s | 192 rows (48 mode-3 + 96 mode-1/2 + bw3 copies), δ = 0 everywhere; reference (qam64, bw100) EVM(L) = 0.457 / 0.331 / 0.265 / 0.227 %, ACLR(L) = −45.33 / −48.28 / −51.19 / −53.18 dB, monotonic; **derived targets EVM 0.3891 / 0.2960 / 0.2451 % → x100 [39, 30, 25]; ACLR −46.80 / −49.73 / −52.18 dB → x10 [−468, −497, −522]** (all below the guards); **degenerate gate passes: |𝒟| = {0,1,2,3}, |ℛ| = {1,2,3}**; `interp_table_pkg.sv` header `profile_source=derived` |
| Experiment F ladder (`final_comparison.csv/.md`, 2048 symbols, qam64_bw100_L16) | 0 | 0.9 s | dsp_top_baseline / _rt: EVM 0.2664 % ACLR −51.51 dB, nominal latency 55 clk; dsp_top_exp_hybrid_6_8_rt: 0.2645 % / −51.48 dB / 52 clk; dsp_top_exp_opt_hybrid_rt and dsp_top_proposed: 0.2713 % / −51.30 dB / 52 clk; all ALM/register/DSP/M10K/Fmax/power/measured-latency cells `TBM`; gen_wrappers skipped (module absent until FEAT-004) |
| `plot_baseline` (default case, both models, 2048 sym) | 0 | 1.7 s | float: EVM 0.1182 %, ACLR −66.67 dB; fixed: EVM 0.2664 %, ACLR −51.51 dB; 6 PNGs `baseline_{time,constellation,spectrum}_qam64_bw100_L16_base_cordic_{float,fixed}.png` |
| `results_summary` then `results_summary --check` | 0 / 0 | 0.1 s | `docs/results_summary.md` 348 lines, 98 `TBM` cells, re-render identical (idempotent); section 9 says the RTL regression summary is not available yet |
| `git diff rtl/precision/precision_config.sv` | — | — | only the GENERATED block changed (OPT_* 16→11/11/11/11/13/14, LUT_ADDR_W 8→6, ITER_H 8, CFG_HASH 430dc4ca… → **53c2ac03…**) |
| `iverilog -g2012 -Wall -o /tmp/pkgs.vvp` (5 packages) + `vvp` | 0 | <1 s | compiles clean with the regenerated OPT block and derived table; self-check modules run |
| `.venv/bin/python -m python.fixed_point.fixed_point_model --all-cases --cic-directed --hybrid-grid` (2048 sym) | 0 | **10.0 s** | 45 case dirs, **444.5 MB** (largest `qam64_bw20_L32_*` 46 MB with N_out 655 360; smallest `qam64_bw100_L4_*` 1.2 MB); `cic_directed/w10_w16_r2` (s = −4, 32 768 → 65 536 words); `hybrid_grid/` 36 legal points × 65 536 words (20 MB), 24 cap-skipped points logged; **zero HBF/CIC saturations on all 46 shipped sets**; `data/input/` 45 × `_iq.hex` 3.7 MB |
| `quantizer --emit-vectors`; `interpolation_selector --reuse --emit` | 0 | <1 s | `common/dsp_common_vectors.hex` 406 words; `selector/decisions.hex` 48 lines from the derived table |
| `ls data/python_output \| wc -l` | — | — | **49** = 45 + common + selector + cic_directed + hybrid_grid; `git status` shows nothing under `data/` |
| `.venv/bin/python -m pytest python/tests -q` | 0 | 3.8 s | **200 passed** (182 + 9 test_export + 9 test_compare_rtl); test_cfg_hash re-read the new hash |

### Selector decisions with the derived targets (`profile_source=derived`, L (interp_sel/fallback))
| mod \ bw | bw20 (qp0 qp1 qp2 qp3) | bw50 | bw100 |
|---|---|---|---|
| qpsk, qam16, qam64, qam256 (identical rows) | 4 (0/0), 4 (0/0), 8 (1/0), 32 (3/0) | 4 (0/0), 8 (1/0), 16 (2/0), 32 (3/0) | 8 (1/0), 16 (2/0), 32 (3/0), 32 (3/0) |
No fallback fires. The decisions do not depend on the modulation order (EVM/ACLR of the 7-bit SCS output
are set by the chain and the quantizers, not by the symbol alphabet); they do depend on the bandwidth class:
the narrower classes satisfy each profile at a lower L, which is the configuration-aware saving of contribution 3.
Selector-driven golden cases therefore resolve to L = 4/4/8/32 (bw20), 4/8/16/32 (bw50), 8/16/32/32 (bw100).

### Tier 2 bounds of the headline cases (2048 symbols; `bounds.json`)
- `qam64_bw100_L16_base_cordic`: RMSE_fxp hbf1/hbf2/hbf3/cic_in/cic/interp = 0.489/0.557/0.614/0.614/0.721/0.721 LSB,
  cordic_mag 2.16 LSB, cordic_phase 702 LSB16 (all samples; near-zero vectors), cordic_phase_m25 1.37 LSB16,
  acos_theta 6.07 LSB16, top 0.0051 full scale → bounds ×1.05; EVM_fxp 0.2664 % → bound 0.3164 %; ACLR_fxp −51.514 dB → bound −51.314 dB.
- `qam64_bw100_L16_opt_hybrid` (OPT 11/11/11/11/13/14, hybrid 6/8): RMSE_fxp hbf1..interp 0.407/0.474/0.540/0.540/1.99/1.99 LSB
  (of 11/11/11/11/13/13 bits), cordic_mag 1.60 LSB13, cordic_phase_m25 2.65 LSB14, acos_theta 2.87 LSB14, top 0.0052; EVM_fxp 0.2713 %, ACLR_fxp −51.301 dB.

### Interfaces left for FEAT-003/004 (RTL side)
- Golden layout per design 10.1; `meta.json` additionally carries `packing` (per-stage field list name/width/type
  signed|unsigned|angle, MSB-first), `word_w`, `counts`, `interp_sel`, `regression_wrappers`, `interp_sel_sources`,
  `ACOS_SCHED`, `sat`, `evm_fxp_pct`, `aclr_fxp_db`, `input_hex`. Stage files: `cordic.hex` for `_cordic` cases,
  `hybrid.hex` for `_hybrid` cases; `acos.hex` only for modes 2–3; `hbf3` only L ≥ 8; `cic_in`/`cic` only L ≥ 16.
  `top.hex` and `scs.hex` are identical 44-bit words; `top_iq.hex` is interp left-aligned to 16 bits; `top_sel.txt`
  one hex digit `{interp_sel_out[1:0], sel_fallback}`.
- `meta.plusargs` key order: `+CASE +N_IN +N_OUT +MODE +MOD_SEL +BW_SEL +QP +INTERP_SEL +EXP_SEL +EXP_FB` (QP = 0 for L cases).
  Directed sets: `cic_directed/w10_w16_r2` (input `cic_in.hex` 20-bit, output `cic.hex` 32-bit, N_IN 32 768, N_OUT 65 536),
  `hybrid_grid/h<aw>_<ih>` (input = `data/python_output/qam64_bw100_L16_base_cordic/interp.hex`, output `hybrid.hex` 32-bit,
  meta carries `I0`, `KINV_H`, `LUT_FILE`).
- `compare_rtl.py --case <case> [--stages a,b] [--rtl-dir] [--py-dir] [--reports-dir] [--no-hash-check]`: exit 0 pass,
  1 refusal or any failure (hash, rounding, plusargs disagreement, length mismatch, Tier 1, Tier 2, top_sel),
  2 usage (unknown case, missing golden or RTL directory, unknown stage). RTL stage files that are absent are
  reported as skipped (so unit testbenches that write one stage still get a verdict); `latency.txt` is copied into the
  report. Directed RTL outputs expected at `data/rtl_output/common/dsp_common_vectors.hex` (136-bit words, the
  `exp` field replaced by the RTL result), `data/rtl_output/selector/decisions.hex`, `.../cic_directed/w10_w16_r2/cic.hex`,
  `.../hybrid_grid/h<aw>_<ih>/hybrid.hex` — word-exact.
- Hybrid point for the RTL: `LUT_ADDR_W 6`, `ITER_H 8`, `I0 4`, `KINV_H = hybrid_points_pkg::kinv_h_of(6, 8)`,
  `LUT_FILE rtl/cordic/mem/angle_lut_64.hex`. Nominal latencies for `latency.txt` cross-checks: baseline out_valid 55,
  proposed ITER_H + 44 = 52, iq_valid 18 (L = 16).

### Findings recorded during Phase B
1. The Pareto cost proxy (`LUT_SIZE·48 + ITER_H·6(W+2)`) is declared in the `hybrid_grid.csv` header and in
   `docs/results_summary.md`; it is a stand-in until Quartus numbers exist and makes the smallest LUT win whenever
   it meets the error threshold. With the measured errors the 64-entry LUT at ITER_H 8 does (6.8 ≤ 6.985 LSB16),
   and ITER_H 7 does not (11.8 LSB16), so the choice is not degenerate.
2. The joint precision configuration was accepted at the one-at-a-time minima (no back-off step was needed),
   unlike the Phase A dry run at the 8/8 placeholder point (9 steps). The difference is the hybrid point: I0 4
   admits ANG_W 13–14 and the 64-entry LUT's residual CORDIC starts two iterations earlier.
3. `experiment_precision.py --rounding` sweeps the four chain widths jointly (cordic/ang at BASE) so the rounding
   rule is isolated from the acos gate and the hybrid cap; the CORDIC family uses the RTL rule unconditionally.
4. `experiment_interpolation.py` is run twice by `experiment_final.py` (`--emit`, then `--reuse --derive-profiles`);
   the first characterization is also what `gen_all` just produced, so the hash check on `--reuse` is the guard.
5. `results_summary.py --check` is the idempotency test (renders and compares without writing).

## Verification log C — Phase C (FEAT-003), datapath RTL and unit testbenches (iverilog Tier 1 bit-exact)
Environment unchanged (macOS, Python 3.14.7 venv, **Icarus Verilog 13.0 (stable)** at /opt/homebrew/bin, GNU make;
no Quartus/ModelSim). Everything run from the project root; every number below is measured.
### Modules and testbenches delivered
| RTL | Mirrors | Latency (measured = nominal, design 3.3) | Testbench | Input / output files |
|---|---|---|---|---|
| `rtl/common/dsp_common_pkg.sv` (`rnd_shr`, `sat_s`, `sat_u`, `resize_q`, `resize_q_sat`, `clz`, `rcp_of`) | `quantizer.py` | — | `tb/tb_dsp_common.sv` | `common/dsp_common_vectors.hex` (136-bit words) → same name under `data/rtl_output/common/` |
| `rtl/filters/hbf.sv` | `HbfFixed` | **3** (even phase), odd phase +HALF_PERIOD | `tb/tb_hbf.sv` (`-P tb_hbf.STAGE`, `USE_OPT`, `IN_PERIOD`) | `<case>_iq.hex` / `hbf<k-1>.hex` → `hbf<k>.hex` |
| `rtl/filters/cic.sv` | `CicFixed` | **8** for R = 2 and R = 4 | `tb/tb_cic.sv` (`-P tb_cic.W_IN/W_OUT`, `USE_OPT`, `IN_PERIOD`) | `cic_in.hex` → `cic.hex` |
| `rtl/filters/interpolator.sv` | `InterpolatorFixed` | **7 / 10 / 18 / 18** for L = 4 / 8 / 16 / 32 | `tb/tb_interpolator.sv` (`USE_OPT`) | `<case>_iq.hex` → `interp.hex` |
| `rtl/cordic/cordic_baseline.sv` | `CordicVectoringFixed` | **18** = ITER + 3 | `tb/tb_cordic.sv` (`USE_OPT`) | `interp.hex` → `cordic.hex` |
| `rtl/cordic/acos_unit.sv` | `AcosDoubleIterFixed` | **17** = ACOS_NSTAGES + 2 | `tb/tb_acos.sv` (`USE_OPT`) | `acos.hex` (t field) → `acos.hex` {t, θ_rtl} |
| `rtl/cordic/angle_lut.sv` + `rtl/cordic/hybrid_cordic.sv` | `HybridCordicFixed` | **15** = ITER_H(8) + 7 (grid: 11/16/17 at ITER_H 4/9/10) | `tb/tb_hybrid_cordic.sv` (`USE_OPT`, `LUT_ADDR_W`, `ITER_H`, `IN_HEX`) | `interp.hex` → `hybrid.hex`; ROM shadow check before stimulus |
Infrastructure: `rtl/filelist.f` (6 packages first, 7 modules), `tb/run_iverilog.sh`, `tb/tb_util.svh` (shared hex
loader / plusargs / latency writer), `tb/modelsim/<tb>.do` × 7 (untested, no Questa), root `Makefile`,
`python/verify/run_all.py` (unit group + skeleton of groups a–d3).
### Commands and results
| Command | Exit | Wall | Headline numbers |
|---|---|---|---|
| `.venv/bin/python -m python.verify.run_all --groups unit -j 4` | 0 | **16.5 s** | **14/14 PASS, Tier 1 e_max = 0 LSB on every field of every stage**: common (406 words), hbf1/hbf2/hbf3 (8192/16384/32768 words), cic R=2 (65536), cic R=4 (131072), cic_directed/w10_w16_r2 (s = −4 arm, 65536), interp L4/8/16/32 (16384/32768/65536/131072), cordic (65536), acos (65536), hybrid USE_OPT=1 (65536, W 13 / ANG_W 14 / LUT 6 / ITER_H 8 / I0 4 / KINV_H 32683); Tier 2 pass on every non-directed stage; `results/reports/run_all_summary.md` |
| `make sim-hbf sim-cic sim-interpolator sim-cordic sim-acos sim-hybrid_cordic` | 0 | 27.4 s | 8 simulations + 6 compare_rtl calls, 0 warning lines |
| `make sim-dsp_common`; `make -n verify`; `make -n verify-quick` | 0 | <1 s | prints `.venv/bin/python -m python.verify.run_all -j 4` / `--groups a,d1,unit -j 4` |
| `tb/run_iverilog.sh tb_cic - cic_directed/w10_w16_r2 -P tb_cic.W_IN=10 -P tb_cic.W_OUT=16` + `compare_rtl --case cic_directed/w10_w16_r2` | 0 | 3.0 s | Tier 1 pass, 65536 words, latency 8 — left-shift normalizer arm exercised |
| `iverilog -g2012 -Wall -f rtl/filelist.f tb/tb_<x>.sv` for all 7 testbenches | 0 | <1 s each | **0 diagnostic lines** (no warnings, no "sorry" notes) for every testbench |
| cap check: `-P tb_hybrid_cordic.LUT_ADDR_W=10 -P tb_hybrid_cordic.ITER_H=12` (ANG_W 16) | 1 | <1 s | `FATAL ... useful-iteration cap violated: I0 + ITER_H = 18 > ANG_W - 1 = 15` at elaboration |
| cadence check: `-P tb_hbf.IN_PERIOD=8` (STAGE 1, HALF_PERIOD 16) | 1 | <1 s | `FATAL ... hbf: in_valid period 8 < 2*HALF_PERIOD = 32` from both instances at the second in_valid |
| extra (not in the acceptance list): OPT widths on `qam64_bw100_L16_opt_hybrid` — tb_hbf STAGE 1/2/3 (16→11, 11→11, 11→11), tb_interpolator (11/11/11/11/13), tb_acos (13/14); tb_cic USE_OPT on `qam64_bw100_L32_opt_hybrid` (11→13, R=4, s = 2); hybrid_grid h6_8, h10_9, h8_10, h7_4 at BASE | 0 | — | all Tier 1 e_max = 0; latencies 3 / 18 / 17 / 8 / 15,16,17,11 |
| `.venv/bin/python -m python.verify.run_all --groups d1` | 1 | 0.0 s | 3 runs SKIP ("tb_dsp_top.sv not present (FEAT-004)"), exit 1 as intended |
| `.venv/bin/python -m pytest python/tests -q` | 0 | 3.8 s | 200 passed (unchanged) |
Simulation speed: ~1.3 M cycles per interpolator case in 4–9 s; whole unit group 53 s CPU / 16.5 s wall at -j 4.
### Findings and deviations recorded during Phase C
1. **Latencies equal the nominal table of design 3.3 everywhere** (hbf 3, cic 8, interpolator 18 at L = 16, cordic
   18, acos 17, hybrid ITER_H + 7). The CIC meets 8 for both R because its three integrators form a per-clock
   pipeline enabled by the slot strobe delayed one stage at a time (`sv[k]`), not a pipeline clocked on the strobe
   itself (which would give 3 strobe periods = 11 cycles at R = 2). The values are identical because each integrator
   samples its predecessor exactly once per strobe, after the predecessor's update and before its next one.
2. The CIC slot counter stops at `IN_PERIOD` after each `comb_valid` (idle value), so exactly R outputs are produced
   per input and an idle input produces nothing — this is what makes the word counts match `CicFixed` exactly.
3. `LUT_FILE` is an **untyped** parameter in `angle_lut.sv` and `hybrid_cordic.sv` (design 5.5 writes
   `parameter string`): iverilog 13 cannot bind a `parameter string` passed through two hierarchy levels
   (`tb → hybrid_cordic → angle_lut`, "Unable to bind variable LUT_FILE"); an untyped parameter holding a string
   literal works at every level and with `$readmemh`. For the same reason `tb_hybrid_cordic` selects the hex file by
   a generate `case (LUT_ADDR_W)` whose five branches share the block name `g_dut` (a string localparam built from a
   ternary or a constant function crashes/fails in iverilog 13).
4. Simulation-only `$fatal` checkers (HBF/CIC cadence) live in plain `always @(posedge clk ...)` blocks: iverilog
   -Wall warns "System task ($fatal) cannot be synthesized in an always_ff process" otherwise. They stay under
   `` `ifndef SYNTHESIS `` as designed.
5. `tb_dsp_common` evaluates all 9 vector ops, including op 6 `level_select` and op 8 `rcp` whose RTL module is
   FEAT-004: op 8 uses `dsp_common_pkg::rcp_of(k, W, N)` (added to the package as the single integer-RCP
   definition for `level_select.sv`), op 6 a testbench-local mirror of `scs_model.level_select_scalar` built on it,
   so the arithmetic of design 5.3 is pinned now and `level_select.sv` must reproduce it.
6. iverilog 13 limits that shaped the testbenches: no `ref` ports (the shared hex loader fills module-scope
   `tb_in_mem[]`), no `$readmemh` into dynamic arrays (data files are read with `$fgets`/`$sscanf "%h"`, which
   also handles the `//` comment lines of `dsp_common_vectors.hex`), no part-select of a dynamic-array element
   (copy to a temporary first), and "constant selects in always_* processes" notes (fixed by using continuous
   assigns for those expressions).
7. `tb/run_iverilog.sh` names the build artefact `build/<tb>_<wrapper|none>_<case>[_<extra args>].vvp` (the
   plan's `<tb>_<wrapper>.vvp` would collide between parallel `tb_hbf STAGE=1/2/3` runs). `run_all.py` therefore
   runs the unit group safely at any `-j`; each run's compare report goes to
   `results/reports/run_all/<run tag>/compare_<case>.*` and its console log to `results/reports/run_all/logs/`
   (both ignored by git except the summary).
8. The Makefile uses explicit `sim-<module>` targets instead of a single `sim-%` pattern because `sim-hbf` needs
   three STAGE compilations and each target names its compare stages; `UNIT_CASE`/`OPT_CASE`/`JOBS` are overridable.
9. `run_all.py` already knows the 45 top-level runs from `config.REGRESSION_CASES`; without `tb/tb_dsp_top.sv`
   they are reported as SKIP and the exit status is 1, so `make verify` cannot pass on a partial tree.
10. Word-count semantics in the testbenches: every unit testbench reads the whole input file and enforces the
    exact output count (2× for hbf, R× for cic, L× for interpolator, 1× for cordic/acos/hybrid) with a `$fatal`,
    cross-checking `+N_IN`/`+N_OUT` where the stage is at the top-level rate; `+MODE`, `+MOD_SEL`, `+BW_SEL`,
    `+QP`, `+EXP_*` are parsed but unused until FEAT-004.

## Verification log D — Phase D (FEAT-004), SCS, selector, dsp_top, wrappers and the 45-run regression (iverilog Tier 1 bit-exact)

Environment unchanged (macOS, 14 CPUs, Python 3.14.7 venv, **Icarus Verilog 13.0 (stable)** at /opt/homebrew/bin,
GNU make; no Quartus/ModelSim). Everything run from the project root; every number below is measured. Date 2026-10-12.

### Modules, wrappers and testbenches delivered
| File | Mirrors / purpose | Latency (measured = nominal, design 3.3) |
|---|---|---|
| `rtl/scs/level_select.sv` | `scs_model.level_select` (integer `RCP` from `dsp_common_pkg::rcp_of`, `force_top`, `sat_flag_lvl`) | **1** |
| `rtl/scs/scs_baseline.sv` | `ScsFixed(cordic='baseline')`: cordic_baseline → level_select → acos_unit, alignment delay `ALIGN = 1 + (ACOS_NSTAGES+2) = 18`, mode gating, 7-bit quantizers | **37** = 18 + 1 + 17 + 1 |
| `rtl/scs/scs_optimized.sv` | `ScsFixed(cordic='hybrid')`: same with hybrid_cordic | **34** = ITER_H(8) + 26 |
| `rtl/adaptive/interpolation_selector.sv` | `InterpolationSelector.select()` ($signed ACLR compare, fallback, profile 3, registered, `sel_valid`) | 1 |
| `rtl/top/dsp_top.sv` | `run_chain` (top, top_iq, top_sel): interpolator + SCS + interp_sel source mux, `interp_sel_q` reset 2 (D6), `iq_*` left-aligned, no alignment delay line, sat_flags map of design 8, elaboration checks OUT_W ≤ 16 / N_LEVELS ≤ 7 / ACOS_GATE_OK | L16: iq 18, out 55 (baseline) / ITER_H + 44 (hybrid) |
| `rtl/top/dsp_top_baseline.sv`, `dsp_top_baseline_rt.sv`, `dsp_top_exp_opt_hybrid_rt.sv`, `dsp_top_proposed.sv` | hand-written wrappers of design 8 (expose `USE_HYBRID_CORDIC`, `INTERP_SEL_SOURCE`, `FIXED_INTERP_SEL` as localparams for the testbench) | as dsp_top |
| `rtl/top/de1_soc_demo_top.sv` | D11 demo top: CLOCK_50 direct, `rst_n = KEY[0]`, `mode_sel = KEY[2:1]`, `quality_profile = KEY[3] ? 1 : 3`, 4096-word stimulus ROM (`$readmemh` of `data/input/qam64_bw100_L16_base_cordic_iq.hex`, wraps), in_valid every 32 cycles, XOR-fold of every output onto LEDR[9:0] | — |
| `rtl/top/dsp_top_exp_hybrid_<aw>_<ih>[_rt].sv` × 38, `dsp_top_exp_prec_<key>_<w>_rt.sv` × 26, `dsp_top_exp_prec_joint_rt.sv` | generated by `python/experiments/gen_wrappers.py` (D3) from one template; listed in `rtl/top/generated_wrappers.f` | as dsp_top |
| `quartus/<wrapper>.qsf` × 69, `quartus/de1_soc.qpf` (70 revisions incl. `de1_soc`), `quartus/templates/measurement.qsf.tmpl`, `results/tables/wrappers.csv` | per-wrapper measurement revisions (VIRTUAL_PIN on every non-clk/rst port, SEARCH_PATH .., VERILOG_MACRO SYNTHESIS=1, SDC de1_soc.sdc, filelist) | — |
| `tb/tb_scs.sv` (`-DSCS_VARIANT`, `USE_OPT`), `tb/tb_interpolation_selector.sv`, `tb/tb_dsp_top.sv` (`-DTOP_WRAPPER`, `+VCD`), `tb/modelsim/{tb_scs,tb_interpolation_selector,tb_dsp_top}.do` | design 10.2 testbenches; tb_dsp_top also probes every internal stage (hbf1..3, cic_in, cic, interp, cordic|hybrid, acos, scs) through hierarchical references so Tier 1 covers the whole chain | — |
| `python/verify/run_all.py` (full 45-run set, `--vcd`, `--hybrid-grid`, `--elab-wrappers`, cfg_hash check, per-group counts, two latencies, top_sel column), `tb/run_iverilog.sh` (`-s <tb>`, `+plusarg` extras to vvp), `rtl/filelist.f` (+ nested `-f top/generated_wrappers.f`), `Makefile` (`sim-scs`, `sim-selector`, `sim-dsp_top`, `elab-wrappers`, `verify-vcd`, `verify-grid`), `python/gen_all.py` / `experiment_final.py` (always run gen_wrappers), `python/tests/test_gen_wrappers.py` | infrastructure | — |

### Commands and results
| Command | Exit | Wall | Headline numbers |
|---|---|---|---|
| `time .venv/bin/python -m python.verify.run_all -j 4` | 0 | **573.4 s** (9 min 33 s; 2210 s CPU) | **62/62 PASS: 45/45 top-level + 17/17 unit.** Per group a 12/12, b 12/12, c 12/12, d1 3/3, d2 3/3, d3 3/3, unit 17/17. **Tier 1 e_max = 0 LSB on every field of every compared stage** (hbf1, hbf2, hbf3 (L ≥ 8), cic_in and cic (L ≥ 16), interp, cordic|hybrid, acos (modes 2–3), scs, top, top_iq), Tier 2 pass on all 45 top cases, `top_sel` matches the model on all 15 Q-group runs, 0 iverilog warning/sorry lines. Per-run wall 13–158 s (bw20 L32: 655 360 output words). `results/reports/run_all_summary.md` |
| `.venv/bin/python -m python.verify.run_all --elab-wrappers` | 0 | 1.7 s (-j 8) | **70/70 wrappers** (4 hand-written + 65 generated + de1_soc_demo_top) elaborate with `iverilog -g2012 -Wall -f rtl/filelist.f -s <wrapper>` and **zero diagnostic lines**; `results/reports/elab_wrappers_summary.md` |
| `.venv/bin/python -m python.verify.run_all --vcd --groups a` | 0 | 165.0 s | 12/12 PASS; VCDs written for the 4 bw100 cases: `qam64_bw100_L16_base_cordic/dsp_top_baseline.vcd` **197 046 254 bytes**, L4 73.8 MB, L8 115.1 MB, L32 279.7 MB (full `dut` hierarchy); deleted afterwards (gitignored) |
| `.venv/bin/python -m python.verify.run_all --hybrid-grid --groups unit` | 0 | 58.4 s | 53/53: unit 17/17 + **grid 36/36** legal points (aw 6..10 × ih 4..15 with I0 + ITER_H ≤ 15) word-exact against `data/python_output/hybrid_grid/h<aw>_<ih>/hybrid.hex` |
| `.venv/bin/python -m python.verify.compare_rtl --case selector` | 0 | <0.1 s | 48/48 decisions exact (e_max 0) |
| `tb/run_iverilog.sh tb_scs - <case> [-DSCS_VARIANT=scs_optimized]` + compare `--stages scs` on L16 base/opt and `_m0/_m1/_m2` of both | 0 | 5–8 s each | Tier 1 pass in all 8 runs; latency **37** (baseline) and **34** (optimized = ITER_H + 26) in every mode |
| `.venv/bin/python -m python.experiments.gen_wrappers` | 0 | 0.3 s | 65 wrappers (38 hybrid-grid, 27 precision), 69 .qsf, qpf with 70 revisions, `generated_wrappers.f`, `wrappers.csv`; refusals: hybrid_10_10 (cap 16 > 15), prec_cordic 8 (gate), prec_ang 12 (cap 13), prec_ang 10 / 8 (gate); idempotent (second run leaves `git status` clean) |
| `.venv/bin/python -m python.gen_all` | 0 | 7.2 s | all 8 steps incl. gen_wrappers; NOTE: it re-emits the selector at the D1 guard targets (see finding 9) — restored with `interpolation_selector --emit --reuse` |
| `.venv/bin/python -m pytest python/tests -q` | 0 | 3.9 s | **205 passed** (200 + 5 in `test_gen_wrappers.py`) |

### Measured top-level latencies (first `in_valid` → first `out_valid` / `iq_valid`, cycles)
| Wrapper | L = 4 | L = 8 | L = 16 | L = 32 |
|---|---|---|---|---|
| `dsp_top_baseline` / `dsp_top_baseline_rt` (plain CORDIC, ITER 15) | 44 / 7 | 47 / 10 | **55 / 18** | 55 / 18 |
| `dsp_top_exp_opt_hybrid_rt`, `dsp_top_proposed` (hybrid, ITER_H 8) | 41 / 7 | 44 / 10 | **52 / 18** (= ITER_H + 44) | 52 / 18 |
Identical in modes 0/1/2/3 (groups d1–d3). SCS alone: 37 / 34. These equal the nominal values of design 3.3, so
the latency column of `final_comparison` is confirmed (55 vs 52 at L 16: the hybrid saves 15 − 8 − 4 = 3 cycles).

### Selector decisions observed on the 15 Q-group runs (`top_sel.txt` = `{interp_sel_out, sel_fallback}`)
| Case | Q0 | Q1 | Q2 | Q3 |
|---|---|---|---|---|
| qam64_bw20 | 0/0 (L 4) | 0/0 (L 4) | 1/0 (L 8) | 3/0 (L 32) |
| qam64_bw50 | 0/0 (L 4) | 1/0 (L 8) | 2/0 (L 16) | 3/0 (L 32) |
| qam64_bw100 | 1/0 (L 8) | 2/0 (L 16) | 3/0 (L 32) | 3/0 (L 32) |
`qam64_bw100_Q1_opt_hybrid_m{0,1,2}` → 2/0 like the mode-3 case. All equal `expected_interp_sel/expected_sel_fallback`
of `meta.json` (= the derived-target decision table of Verification log B); no fallback fired.

### Findings and deviations recorded during Phase D
1. **`LUT_FILE = "auto"`** (default of `angle_lut.sv`, `hybrid_cordic.sv`, `scs_optimized.sv`, `dsp_top.sv`):
   `angle_lut` picks `rtl/cordic/mem/angle_lut_<2^LUT_ADDR_W>.hex` by a static `generate case (LUT_ADDR_W)` with
   literal `$readmemh` calls; an explicit path still overrides. Reason: a wrapper whose LUT size is a package
   constant (`OPT_LUT_ADDR_W`) cannot build the file name — iverilog 13 zero-pads an untyped string chosen by a
   ternary (`"\0rtl/..."`; `$readmemh` happens to accept it but `$display` shows the NUL) and `parameter string`
   does not pass through hierarchy (log C finding 3). Untyped string parameters DO pass through 4 levels
   (wrapper → dsp_top → scs_optimized → hybrid_cordic → angle_lut) when set to a literal. `tb_hybrid_cordic` keeps
   its explicit-path generate case (unchanged, still used for the ROM shadow check).
2. **`tb/run_iverilog.sh` now passes `-s <tb>`** and `run_all.py --elab-wrappers` passes `-s <wrapper>`: with 70
   tops in `rtl/filelist.f` every un-instantiated module would otherwise become a simulation root (70 extra
   dsp_top instances per testbench run). Side effect: the `*_pkg_check` self-check modules are no longer roots in
   simulation (they still compile). A nested `-f` inside an iverilog command file is resolved relative to the
   command file's directory, while file entries stay cwd-relative, hence `-f top/generated_wrappers.f` in
   `rtl/filelist.f` (run from the project root only, as before).
3. **Extra `+plusarg` arguments of `run_iverilog.sh` go to vvp** (everything else to iverilog); `run_all.py --vcd`
   uses it for `+VCD=data/rtl_output/<case>/<wrapper>.vcd`. The VCDs are large (74–280 MB per bw100 case).
4. **`tb_dsp_top` writes every per-stage file through hierarchical probes** (`dut.u_core.u_interp.hbf1_d[*]`,
   `dut.u_core.g_scs.u_scs.c_mag` …) in addition to `top`/`top_iq`/`top_sel`/`latency`, so the 45-run Tier 1 is
   not limited to the 44-bit word: all 10 stage files are compared bit-exactly per run (acos t/θ are paired through
   a queue; hbf3 only when `+INTERP_SEL != 0`, cic_in/cic only when `+INTERP_SEL ≥ 2`, acos only in modes 2–3,
   matching the golden stage list). Both SCS generate branches are named `g_scs` and all wrappers instantiate the
   core as `u_core`, so one probe path serves every wrapper. The wrappers expose `USE_HYBRID_CORDIC`,
   `INTERP_SEL_SOURCE` and `FIXED_INTERP_SEL` as localparams; the testbench `$fatal`s on source-0 tops whose
   `FIXED_INTERP_SEL != +INTERP_SEL`, on `L*` cases given to a source-2 top and on `Q*` cases given to a source-0/1
   top (design 13).
5. iverilog 13 "sorry: constant selects in always_* processes" notes are emitted for part-selects such as
   `k_s[LVL_W-1:0]` inside `always_comb` (and count as failures in `run_all.py`); the new modules use size casts
   (`LVL_W'(k_s)`, `7'(r)`) and the selector's priority encoder is a `casez` over the `ok[3:0]` vector with the
   four `ok_l` terms as continuous assigns in a generate loop. `string.getc()` is not supported by iverilog 13
   (the case-grammar check in tb_dsp_top uses `substr`).
6. **`gen_wrappers.py` emits BOTH families by default** (`--precision` is accepted and on; `--no-precision` skips
   the precision family) so that the argument-free calls from `gen_all.py` and `experiment_final.py` regenerate the
   complete set and `generated_wrappers.f`/`de1_soc.qpf` never list a wrapper that was not regenerated. It removes
   stale `dsp_top_exp_hybrid_*` / `dsp_top_exp_prec_*` `.sv`/`.qsf` files first. Counts at the current OPT point
   (LUT 6, ITER_H 8, OPT widths 11/11/11/11/13/14): 19 legal grid points × 2 sources = 38 (10_10 refused by the
   cap), precision 4 × 5 + cordic {16,14,12,10} + ang {16,14} + joint = 27.
7. **Quartus revision naming**: every `.qsf` and `PROJECT_REVISION` is named after the full wrapper (e.g.
   `quartus/dsp_top_baseline.qsf`, `dsp_top_proposed.qsf`), following D3 "one `quartus/<wrapper>.qsf` per wrapper",
   not the design-8 short names `baseline`/`proposed`. The qpf additionally lists the demo revision `de1_soc`
   whose `.qsf` (real pins, `demo.sdc`) and the two `.sdc` files, `run_synthesis.tcl` and `extract_reports.py` are
   FEAT-005 deliverables — until then `de1_soc.qsf`/`de1_soc.sdc` do not exist and the generated .qsf files
   reference `de1_soc.sdc` by name. The template lives in `quartus/templates/measurement.qsf.tmpl`; FEAT-005 may
   refine it (bus VIRTUAL_PIN assignments use `-to <port>[*]`).
8. The demo top's ROM file (`data/input/qam64_bw100_L16_base_cordic_iq.hex`) is gitignored like every hex set, so
   a Quartus build of the `de1_soc` revision needs `fixed_point_model --case qam64_bw100_L16_base_cordic` first
   (or `make goldens`); iverilog elaboration of `de1_soc_demo_top` does not need the file.
9. **`gen_all` resets the selector to the guard targets** (D1: `interpolation_selector --emit` at guard targets),
   overwriting the derived-target `interp_table_pkg.sv` / `interp_table.csv` / `decisions.hex` that
   `experiment_final` produced and that the 45 golden sets were generated against (same cfg_hash, different
   targets → different decisions). Restore with `.venv/bin/python -m python.adaptive.interpolation_selector --emit --reuse`
   (reproduces the committed files byte for byte) or re-run `experiment_final`. FEAT-005 docs must state this;
   `make python-model` has the same effect.
10. `run_all.py` now refuses (exit 1) when `precision_config.sv`'s `CFG_HASH` or the `cfg_hash` header of
    `interp_table_pkg.sv` differs from `config.cfg_hash()` (design 16 "stale table"), before compiling anything;
    the summary carries per-group pass counts, both latencies (`out=55 iq=18`) and the observed `top_sel`.
    Per-run artefacts: `results/reports/run_all/<tag>/compare_<case>.{json,md}`, logs under
    `results/reports/run_all/logs/`; extra summaries written this phase: `results/reports/run_all/vcd_groups_a_summary.md`,
    `results/reports/run_all/hybrid_grid_summary.md` (gitignored directory), `results/reports/elab_wrappers_summary.md`
    (committed).
11. Unit group grew from 14 to 17 runs (tb_scs baseline/optimized, tb_interpolation_selector); `make sim-all`
    additionally runs `sim-dsp_top` (`WRAPPER`/`TOP_CASE` overridable). Runtime budget: full regression 9.6 min at
    `-j 4` (≤ 30 min target, D14); the largest single run (bw20 L32, 655 360 words through the 44-bit path) is
    158 s under contention.

## Deviations from the spec's illustrative names and figures (FEAT-005 consolidation)

The project brief ("MASTER PROJECT DESCRIPTION AND IMPL.txt") and the design document use several names
and figures as illustrations; where the implementation differs, the difference and its reason are listed
here so that a reviewer finds them in one place.

| Illustrative name / figure | What the repository does | Why |
|---|---|---|
| `quartus/run_all.tcl` (design 8) | `quartus/run_synthesis.tcl` | the brief's prompt names `run_synthesis.tcl`; one script loops over every `.qsf` revision (plan D3) |
| Quartus revisions `baseline` / `proposed` (design 8) | one revision per wrapper named after the wrapper (`dsp_top_baseline`, `dsp_top_proposed`, …) **plus** thin alias revisions `baseline.qsf` / `proposed.qsf` (same settings, own output directory) | D3 "one `quartus/<wrapper>.qsf` per wrapper" for the 69 wrappers; the aliases keep the design-8 short names and the plan's acceptance criterion |
| HBF tap order "7/11/19" (brief section 6) | 19 / 11 / 7 taps for HBF1 / HBF2 / HBF3 | the first filter has the narrowest relative transition band and runs at the lowest rate (design 4.2) |
| HBF per bandwidth class | one coefficient set designed at B/f_in = 0.61 for every class | narrower classes gain margin; `remez` fails at the narrowest class with 7 taps; per-class ROMs would change the compared hardware (design 4.2) |
| "15 CORDIC iterations are enough for acos" (brief section 8) | 15 *scheduled* stages with repeated indices [0,0,1,1,2,2,3,4,…,11] | the plain schedule 0..14 does not converge near t = 1 (0.44 rad error, `acos_error.csv`) |
| acos gate "passes at every (W, ANG_W)" (design 5.2) | passes 36 of 81 pairs; fails W ∈ {8, 9, 11} and ANG_W ≤ 10 (D4) | measured by the exhaustive gate; reported as an acos-unit constraint that the precision sweep refuses |
| Welch segment rule `min(4096, 2^floor(log2(N/8)))` (design 9.3) | `nperseg = M · SPS_out`, M = min(256, 2^floor(log2(n_sym/8))) | the design rule made the estimate depend on the oversampling ratio (−26 dB for an ideal −65 dB signal at bw20/L32), log A finding 1 |
| δ search on the raw correlation (design 9.2) | normalized correlation (minimum LS residual) | the raw metric picked δ = +1 on a float chain at SPS_out 320, log A finding 3 |
| `parameter string LUT_FILE` with an explicit path (design 5.5) | untyped parameter, default `"auto"` → `angle_lut` selects the hex by a generate case on LUT_ADDR_W | iverilog 13 cannot bind a string parameter through two hierarchy levels and zero-pads strings chosen by a ternary (logs C/D) |
| `build/<tb>_<wrapper>.vvp` (plan item 19) | `build/<tb>_<wrapper|none>_<case>[_<extra>].vvp` | parallel runs of the same testbench must not collide (log C finding 7) |
| `sim-%` Makefile pattern (plan) | explicit `sim-<module>` targets | `sim-hbf` needs three compilations and each target names its compare stages |
| "Adaptive precision" (brief section 16) | experimentally determined static widths (OPT profile 11/11/11/11/13/14) | the brief itself (section 17) defers run-time variable widths |
| "Adaptive interpolation" (brief section 19) | open-loop, table-driven, configuration-aware selection; guarantees for mode 3 only | the brief itself (section 22) defers the closed loop; the table is characterized in the demonstration mode (design 7.1 finding 12) |
| `make verify-quick` writes the regression summary (plan D14) | `verify-quick` writes `results/reports/run_all/verify_quick_summary.md`; only `make verify` rewrites the committed `results/reports/run_all_summary.md` | the committed summary is the evidence of the full 62-run regression and must not be replaced by a partial run |
| Restore command after `gen_all` (log D finding 9: `interpolation_selector --emit --reuse`) | `interpolation_selector --emit --reuse --derive-profiles` | `gen_all` also rewrites the header of `interp_table.csv` to the guard targets, so `--reuse` alone re-emits guard; with `--derive-profiles` the derived package, CSV and `decisions.hex` are reproduced byte for byte (verified in log E; the Makefile `goldens` target was corrected accordingly) |
| Measured-latency column of `final_comparison.csv` "TBM for `extract_reports.py`" (log B) | filled from `results/reports/run_all_summary.md` (iverilog) for the wrapper/case pairs that are in the regression (55 / 52 / 52), `TBM` for the others | latency is an RTL-simulation measurement, not a Quartus one; the source is named in the CSV header |

## Not claimed (spec section 46)

- No FPGA resource (ALMs, registers, DSP blocks, M10K), Fmax or power figure exists; every such cell in
  `results/tables/*.csv`, `docs/results_summary.md`, `docs/PROJECT_GUIDE.md` and `README.md` is the literal
  `TBM`. `quartus/extract_reports.py` is the only writer of those cells and writes a number only when it
  parsed it from a Quartus report. `python/verify/check_docs.py` enforces this on the hand-written documents.
- The FPGA implementation is a scaled, FPGA-compatible implementation of the paper's algorithmic and
  architectural baseline (one input sample per 32 clock cycles, throughput L/32 samples per clock); it does
  not reach and does not claim the paper's 4 GHz sample rate.
- The paper's 5-nm ASIC results (4 GHz, 0.01 mm², 37.2 mW) are never compared with Cyclone V numbers; the
  only comparison is FPGA baseline versus FPGA proposed.
- No area, power or Fmax *improvement* is claimed for any contribution; what is claimed is measured in
  Python and confirmed bit-exactly in RTL: equal signal quality within the acceptance margins, 7 fewer
  CORDIC iterations and 3 fewer pipeline cycles (contribution 1), the width profile 11/11/11/11/13/14
  within 5 % EVM / 0.5 dB ACLR of the baseline (contribution 2), a non-degenerate bandwidth-dependent
  decision table reproduced exactly by the RTL (contribution 3).
- The selector's quality-profile guarantees apply to multilevel outphasing (mode 3) only.
- "Adaptive precision" is not run-time variable precision; "adaptive interpolation" is not closed-loop.
- The Power Analyzer method (RTL-level VCD onto the post-fit netlist) has an unknown node coverage until
  run; its accuracy is `TBM` together with the figures.
- The ModelSim/Questa `.do` scripts are untested (no Questa installation); Icarus Verilog is the verified
  simulator.

## Verification log E — Phase E (FEAT-005), Quartus scaffolding, documentation set, final pass

Environment unchanged (macOS, Python 3.14.7 venv, Icarus Verilog 13.0 (stable), GNU make; **no Quartus /
ModelSim**, so every FPGA cell written in this phase is the literal `TBM`). Everything run from the
project root; every number below is measured. Date 2026-10-12.

### Delivered
| File | Content |
|---|---|
| `quartus/de1_soc.qsf` | demo revision: `de1_soc_demo_top`, Cyclone V 5CSEMA5F31C6, CLOCK_50 PIN_AF14, KEY[0..3] PIN_AA14/AA15/W15/Y16, LEDR[0..9] PIN_V16,W16,V17,V18,W17,W19,Y19,W20,W21,Y21, 3.3-V LVTTL, `SEARCH_PATH ..`, `SYNTHESIS=1`, `demo.sdc`, full source list |
| `quartus/de1_soc.sdc`, `quartus/demo.sdc` | `create_clock -name clk -period 10.000 [get_ports clk]` (100 MHz direct, no PLL, decision stated in the file) + `derive_clock_uncertainty` + `rst_n` false path; `create_clock -name CLOCK_50 -period 20.000 [get_ports CLOCK_50]` |
| `quartus/run_synthesis.tcl` | per revision (all / subset / `-ladder`): `project_open -revision`, `execute_flow -compile`, `quartus_sta` report, `quartus_pow` vectorless + once per `../data/rtl_output/*/<top>.vcd`, copy `*.fit.summary *.sta.rpt *.map.rpt *.fit.rpt *.pow*.rpt` to `results/reports/quartus/<rev>/` |
| `quartus/extract_reports.py` | parsers for fit summary / sta / pow; `fpga_<rev>.csv` (columns alms, registers, dsp_blocks, m10k_bits, m10k_blocks, fmax_mhz, setup_slack_ns, static_mw, dynamic_mw, total_mw, power_coverage_pct, source), `fpga_resources.csv`, `final_comparison.csv` (ladder + reference + `delta_rt_chain` row, measured latency from `run_all_summary.md`), `hybrid_grid_fpga.csv` (38 rows), `precision_fpga.csv` (27 rows), `latency_measured.csv` (57 rows); `--dry-run`; never writes a numeric FPGA value that did not come from a report |
| `quartus/templates/measurement.qsf.tmpl` (refined), `python/experiments/gen_wrappers.py` | `{revision}` output directory, `{power}` block (POWER_USE_INPUT_FILES / POWER_INPUT_FILE_NAME / POWER_READ_INPUT_FILE of the wrapper's headline VCD; vectorless for synthesis-only wrappers), alias revisions `baseline.qsf` / `proposed.qsf` and their `PROJECT_REVISION` lines (72 revisions in `de1_soc.qpf`); `test_gen_wrappers.py` extended |
| `quartus/README.md` | prerequisites, how to run, PLL-vs-direct decision, VCD Power Analyzer method and caveat, pin table with the user-manual table numbers, "every FPGA number is TBM" |
| `README.md` | story (spec 47), quick start, directory map, status table (Python measured / RTL Tier 1 / FPGA TBM), docs links, not-claimed list (spec 46); 1025 words |
| `docs/CODE_MAP.md` | 261 rows = every file under `python/`, `rtl/`, `tb/`, `quartus/` (path, purpose, mirrors/used-by, generated-by, phase); 10 008 words |
| `docs/PROJECT_GUIDE.md` | 12 parts + appendix (glossary, cheat-sheet, file index, worked arithmetic examples); 23 948 words / 2 032 lines; every number from `results/tables` (or `TBM`) |
| `docs/architecture.md`, `docs/equations.md` | block diagram, clocking, factor map, width table (BASE and OPT), measured latency table, SCS variants, wrapper table + ladder, selector scope, tiers, future work (2 249 words); every equation of design 2.1–2.4, 4.2–4.4, 5.1–5.3, 5.5, 6.3, 7.1–7.2, 9.1–9.3, 10.3 with one-sentence explanations and the 9 × 9 acos gate map (3 069 words) |
| `docs/results_summary.md` (regenerated), `python/experiments/results_summary.py` | new section 9.1 "Measured latencies" (per wrapper × L and per unit testbench, parsed from `run_all_summary.md`), section 10 text and `final_n_sym` header parsing fixed (was "None symbols"), `delta_rt_chain` row; 465 lines, 103 `TBM` cells |
| `python/verify/check_docs.py`, `make check-docs`, `make fpga-tables` | checks (a) CODE_MAP ↔ tree, (b) every number of `results_summary.md` traces to a CSV/JSON cell, a config constant or a copied regression summary (2524 tokens checked), (c) no numeric FPGA cell / "n ALMs" phrase in `README.md`, `PROJECT_GUIDE.md`, `architecture.md` (column- and row-oriented tables); exit 1 on violation (verified with deliberate violations) |
| `Makefile` | `verify-quick` writes `results/reports/run_all/verify_quick_summary.md`; `goldens` restores the derived selector table with `--derive-profiles`; new targets `fpga-tables`, `check-docs` |

### Commands and results (final pass, plan item 35)
| Command | Exit | Wall | Headline |
|---|---|---|---|
| `.venv/bin/python quartus/extract_reports.py --dry-run && grep -c TBM results/tables/final_comparison.csv` | 0 | 0.07 s | 72 revisions, 5 `fpga_<rev>.csv` + `fpga_resources.csv`, final_comparison 0 numeric / 30 `TBM` FPGA cells, **8 lines containing TBM**, 57 measured-latency rows; second run leaves the files unchanged |
| `make python-model` | 0 | **11.8 s** | gen_all 8 steps (incl. gen_wrappers: 65 wrappers, 69 + 2 alias `.qsf`, 72-revision qpf) + **205 pytest passed** in 3.8 s |
| `.venv/bin/python -m python.adaptive.interpolation_selector --emit --reuse --derive-profiles` | 0 | 0.1 s | restores `interp_table_pkg.sv`, `interp_table.csv`, `decisions.hex` byte-identically (`git diff` 0 lines; `--emit --reuse` alone re-emits guard targets, see Deviations) |
| `make verify-quick` | 0 | **182.3 s** (705 s CPU, -j 4) | **32/32 PASS** (a 12/12, d1 3/3, unit 17/17), Tier 1 e_max 0 on every stage, Tier 2 pass, 0 iverilog diagnostics; `results/reports/run_all/verify_quick_summary.md` |
| `.venv/bin/python -m python.verify.run_all --elab-wrappers` | 0 | 1.5 s | **70/70 wrappers** elaborate with `-Wall` and zero diagnostic lines (incl. `de1_soc_demo_top`); `results/reports/elab_wrappers_summary.md` |
| `.venv/bin/python -m python.experiments.results_summary` twice, then `--check` | 0 / 0 / 0 | 0.1 s | second run: no change (`git diff --stat` identical to the first run; `--check` "identical"); 465 lines, 103 TBM cells |
| `make check-docs` | 0 | 0.3 s | (a) 261 files / 261 rows, (b) 2524 tokens OK, (c) 1 FPGA table inspected, **OK**; deliberate `| ALMs | 1234 |` injections in README.md and PROJECT_GUIDE.md are caught (exit 1) |
| `wc -w docs/PROJECT_GUIDE.md docs/CODE_MAP.md README.md` | — | — | 23 948 / 10 008 / 1 025 words |
| `.venv/bin/python -m pytest python/tests -q` | 0 | 3.8 s | 205 passed |
| `git log --oneline`, `git status --short` | — | — | scaffolding + 4 phase commits + docs commit; working tree clean (`data/`, `build/`, `.agents/` not committed) |

### Findings recorded during Phase E
1. `interpolation_selector --emit --reuse` is **not** sufficient to restore the derived table after
   `gen_all`: `gen_all` rewrites the CSV header to the guard targets and `--reuse` re-emits whatever the
   CSV says. `--emit --reuse --derive-profiles` re-derives the targets from the (unchanged) measured rows
   and reproduces the committed package, CSV and `decisions.hex` byte for byte. README, PROJECT_GUIDE,
   CODE_MAP and the Makefile `goldens` target use the corrected command.
2. `final_comparison.csv` now has two writers with disjoint responsibilities: `experiment_final.py` writes
   the ladder rows (Python EVM/ACLR, nominal latencies, FPGA cells TBM) and `extract_reports.py` fills the
   FPGA columns, the measured latency and the `delta_rt_chain` row; `make experiments` followed by
   `make fpga-tables` reproduces the committed file.
3. `results_summary.py` section 10 printed "None symbols" because the ladder header packs several
   `key=value` tokens on one line; the header parser now splits such lines.
4. `check_docs` (b) needed three tolerance rules beyond cell equality: rounding to the token's decimals,
   rad → mrad scaling of the error columns, and a pool of config constants / regression-summary numbers;
   structural integers ≤ 128 and powers of two are allowed unconditionally. The tokenizer skips hashes,
   dates, hex literals, file names, case names and cross-references ("design 9.2").
5. `check_docs` (c) must look at *row-oriented* tables too: the spec-44 final table names the FPGA metric
   in the first cell, not in a column header.
6. Documentation word counts: PROJECT_GUIDE 23.9 k, CODE_MAP 10.0 k, README 1.0 k, architecture 2.2 k,
   equations 3.1 k, quartus/README 1.3 k.

## Integration log (iteration 1) — 2026-10-12, cross-FEAT verification from a clean state

First integration pass after FEAT-001..005 (all five FEAT files `completed`). Everything below was run from
the project root on the committed tree (HEAD 41dd5b0) plus the fixes listed afterwards; iverilog 13.0,
Python 3.14.7, `-j 4` on a 14-CPU Mac.

### Commands and results
| command | exit | wall | result |
|---|---|---|---|
| `make clean` | 0 | 1.0 s | removes `build/`, `data/rtl_output/*`, caches (the 446 MB golden sets in `data/python_output/` are kept, as intended) |
| `make python-model` (before the fix) | 0 | 14.4 s | gen_all 8 steps 9.3 s, 205 pytest pass 4.3 s — **but `git status` showed `interp_table.csv` and `interp_table_pkg.sv` modified**: the selector was re-emitted at the guard targets (`profile_source=guard`, targets 1250/800/350, `decisions.hex` all `0`/`6`), i.e. the seam described in log D finding 9 / log E finding 1. Left as is, the next `make verify` fails the 15 `Q*` runs on `top_sel`, `top` and `top_iq`. **Fixed** (see below) |
| `make python-model` (after the fix, from `make clean`) | 0 | 13 s | gen_all 8.8 s, **206 pytest pass** 4.0 s, cfg_hash 53c2ac03…, **working tree unchanged** (package, CSV and `decisions.hex` byte-identical to the committed derived versions) |
| `make experiments` | — | skipped | nothing stale: gen_all reproduces every generated package byte for byte, `final_comparison.csv`, `interp_table.csv`, `precision_rounding.csv` carry the current cfg_hash, `results_summary --check` reports identical. `precision_sweep.csv` / `precision_selected.json` carry `e73768f7…` = cfg_hash(BASE widths, hybrid 6/8), the state the sweep ran from before its own `--apply` — by construction, not stale (now explained in PROJECT_GUIDE 10.4) |
| `.venv/bin/python -m python.verify.run_all -j 4` | 0 | **562.0 s** (2180 s CPU) | **62/62 PASS** (a 12/12, b 12/12, c 12/12, d1 3/3, d2 3/3, d3 3/3, unit 17/17); Tier 1 e_max = 0 LSB on every stage of every run, Tier 2 pass on all 45 top-level runs, `top_sel` matches on the 15 `Q*` runs; latencies unchanged (baseline 44/47/55/55, proposed 41/44/52/52, iq 7/10/18/18) |
| `.venv/bin/python -m python.verify.run_all --elab-wrappers` | 0 | 1.8 s | 70/70 wrappers elaborate warning-free |
| `.venv/bin/python quartus/extract_reports.py --dry-run` | 0 | 0.07 s | 72 revisions, 5 `fpga_<rev>.csv`, `final_comparison.csv` FPGA cells 0 numeric / 30 TBM (`grep -c TBM` = 8 lines), 57 measured-latency rows; no CSV changed |
| `make check-docs` (right after the regression) | 1 | 0.4 s | **35 violations**, all `(b) results_summary.md:<n>: number <wall time> is not in any results/tables cell`: section 9 of `results_summary.md` is a verbatim copy of `run_all_summary.md`, so the fresh regression's wall times made the committed copy untraceable. **Fixed** (see below) |
| `.venv/bin/python -m python.experiments.results_summary`, then `make check-docs` | 0 / 0 | 0.1 s / 0.3 s | section 9 refreshed (only the timestamp and wall-time cells differ), `check_docs: OK` (a) 261 code files + 16 root/docs/results/data rows, (b) all tokens trace, (c) no FPGA number |
| `make verify-quick` (via the Makefile, after all fixes) | 0 | **188.5 s** (727 s CPU) | 32/32 PASS (a 12/12, d1 3/3, unit 17/17); summary to `results/reports/run_all/`, committed summary and docs untouched |
| `.venv/bin/python -m python.gen_all --quiet`; `pytest`; `check-docs`; `results_summary --check`; 5 packages with `iverilog -g2012 -Wall` | 0 | 7.2 s / 3.8 s / 0.3 s / 0.1 s | gen_all idempotent (no new modified files), **206 passed**, OK, identical, all packages compile |
| `git status --short` | — | — | only the files of this pass modified (listed below); `.agents/` now ignored |

### Seam fixes made in this pass
1. **`interpolation_selector --emit` preserves a derived-target table at an unchanged `cfg_hash`.** Root
   cause: `gen_all` (hence `make python-model`) always re-emitted the guard targets, silently replacing
   the derived package / CSV / `decisions.hex` that the 45 golden sets and the regression were built
   against (same hash, different decisions). `_main` now reads the existing CSV header first; if it is
   `profile_source=derived` at the current hash the targets are re-derived after characterization, which
   reproduces the committed files byte for byte (verified: `git status` clean after `make python-model`).
   A changed profile (new hash after an `--apply`) still gets the D1 guard targets until
   `experiment_final.py` derives new ones; `--guard-targets` forces the guard table explicitly. New test
   `test_emit_preserves_derived_profile_at_same_hash` (206 tests). README, CODE_MAP (3 rows), PROJECT_GUIDE
   7.11 / 12.4 updated; the manual restore command of log E still works and is what `make goldens` runs.
2. **`make verify` runs `results_summary.py` after `run_all.py`** so `docs/results_summary.md` section 9
   always copies the summary the regression just wrote and `make check-docs` stays green after a
   regression (Makefile header, README quick start, PROJECT_GUIDE 9.8 and B explain the ordering).
3. **`docs/CODE_MAP.md` extended** with a "Root, docs/, results/ and data/" section (Makefile, README,
   .gitignore, the six docs, results tables/plots/reports, the three data directories) so the map covers
   every file of the repository, not only the four code directories; `check_docs` (a) still OK.
4. **`precision_sweep.csv` hash** explained in PROJECT_GUIDE 10.4 (it is the pre-apply hash by design).
5. Test counts 205 → 206 in README and PROJECT_GUIDE; `.agents/` added to `.gitignore`;
   `results/reports/run_all_summary.md`, `elab_wrappers_summary.md` and `docs/results_summary.md`
   refreshed by the runs above (timestamps and wall times only; every pass/fail, e_max, latency and
   `top_sel` cell is unchanged).

### Checked and found consistent (no change needed)
- All five FEAT files `completed`; the four phase commits and the docs commit are on `main`.
- CLI names in plan vs code: `run_all.py --groups/-j/--elab-wrappers/--vcd/--hybrid-grid`,
  `compare_rtl.py --case/--stages`, `fixed_point_model --case/--all-cases/--cic-directed/--hybrid-grid`,
  `quartus/run_synthesis.tcl`, `extract_reports.py --dry-run`, `check_docs`; `--skip-wrappers` is gone
  (plan item 30). Known, documented deviations only: explicit `sim-<module>` targets instead of a pattern
  rule; untyped `LUT_FILE` (iverilog limitation).
- Every hand-written RTL module header states purpose, parameters, ports, latency and the mirrored Python
  class; the generated packages are tables. No non-inclusive terms in code or docs.
- `docs/PROJECT_GUIDE.md` is long-form and end to end (24.1 k words, 12 parts + appendix with worked
  arithmetic); `docs/CODE_MAP.md` 10.6 k words. No FPGA number anywhere (all TBM); no Tier 1 bound or gate
  weakened.
