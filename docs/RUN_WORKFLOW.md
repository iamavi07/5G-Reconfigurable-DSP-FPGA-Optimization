# RUN WORKFLOW — How To Run This Project On Your Own Machine

**Project:** FPGA-Based Optimization of a Reconfigurable DSP Architecture for 5G Transmitters
(Hybrid LUT-CORDIC + Adaptive Precision + Adaptive Interpolation)

This document is the single place that tells you, in order:

1. what software you need and which part of the project each tool runs,
2. the exact sequence of files/commands from a clean clone to a full set of results,
3. **why** each file exists and **how** the files are connected (what produces what, what consumes what),
4. what runs here on a laptop vs. what needs the Intel Quartus FPGA tools.

Read it top to bottom the first time. After that, the "Quick command sequence" near the end is all you need.

> Golden rule of this project (from the master spec): **Model → Verify → Implement → Measure → Optimize → Re-measure.**
> Python establishes the mathematical truth first; RTL is then proven bit-for-bit against Python; FPGA numbers come only from Quartus. **No performance number is invented.**

---

## PART 1 — SOFTWARE YOU NEED AND WHAT EACH TOOL RUNS

| Tool | Needed for | Runs which files | Mandatory? |
|---|---|---|---|
| **Python 3.12–3.14 + venv** (numpy, scipy, matplotlib, pandas) | The golden model, fixed-point model, all experiments, coefficient/LUT/table generation, EVM/ACLR, plots, and the RTL-vs-Python checker | everything under `python/` | **Yes** — this is the brain of the project |
| **Icarus Verilog** (`iverilog`, `vvp`), version with `-g2012` | Compiling and simulating the SystemVerilog RTL and testbenches on your laptop | everything under `rtl/` and `tb/` | **Yes** for RTL verification (free, tiny) |
| **GNU Make** | Convenience front-end that chains the Python and iverilog steps | the root `Makefile` | Recommended (you can run raw commands instead) |
| **Intel Quartus Prime Lite** (free, supports Cyclone V / DE1-SoC) | Synthesis, place & route, timing (Fmax), resource counts (ALMs, registers, DSP, M10K), power | everything under `quartus/` + the `rtl/` sources | **Only** for the FPGA hardware numbers |
| **ModelSim / Questa – Intel FPGA Edition** | Optional alternative RTL simulator with waveform GUI | `tb/modelsim/*.do` | Optional — Icarus already covers simulation |
| **DE1-SoC board** | Running the demo bitstream on real hardware | the bitstream Quartus builds from `rtl/top/de1_soc_demo_top.sv` | Optional, final showcase |
| **Git** | Version control / submitting the work | the repo | Recommended |

What this means in practice:

- **On a plain laptop (macOS/Linux/Windows) with Python + Icarus Verilog you can run ~90% of the project**: all the DSP math, all the experiments, all the plots and CSV tables, and the full proof that the RTL matches the math.
- **You only need Quartus to fill in the FPGA resource/timing/power columns** of the final comparison table. Those cells are currently marked `TBM` ("to be measured"). Nothing else depends on Quartus.

---

## PART 2 — THE BIG PICTURE: HOW THE PIECES CONNECT

```
            PYTHON  (python/)                         DRIVES EVERYTHING
            ─────────────────
  config.py ── one source of truth for Q-formats, widths, seeds, paths, targets
      │
      ▼
  signal_generator.py ─ 64-QAM I/Q test signal
      │
      ▼
  filters/ + cordic/ + scs/ ─ floating-point "golden" DSP chain (the math truth)
      │
      ▼
  fixed_point/ ─ same chain in finite precision (what hardware will actually do)
      │
      ├─► gen_all.py  ──────────────► GENERATED RTL PACKAGES + MEMORY FILES
      │        (coeffs, CORDIC tables, LUT .hex, hybrid points, interp table)
      │                 │
      │                 ▼
      │        rtl/.../ *_pkg.sv, rtl/cordic/mem/*.hex   ← RTL reads these at compile time
      │
      ├─► fixed_point_model.py --all-cases ─► GOLDEN VECTORS
      │        data/python_output/<case>/*.hex  (stimulus + expected per stage)
      │                 │
      │                 ▼
   ICARUS VERILOG (rtl/ + tb/)                     SIMULATES THE HARDWARE
   ──────────────────────────
   tb/*.sv  load stimulus .hex  ─► DUT in rtl/  ─► write data/rtl_output/<case>/*.hex
                 │
                 ▼
  python/verify/compare_rtl.py  ─ RTL output vs Python golden, per-sample error + RMSE  → PASS/FAIL
                 │
                 ▼
   experiments/ ─ sweeps (CORDIC iters, LUT size, precision, interpolation) → results/tables/*.csv + results/plots/*.png
                 │
                 ▼
   QUARTUS (quartus/ + rtl/)                        MEASURES REAL FPGA COST
   ─────────────────────────
   run_synthesis.tcl  synthesizes each wrapper ─► extract_reports.py ─► fills TBM cells in results/tables/
```

The key idea: **Python is upstream of everything.** It generates the constants the RTL compiles in, it generates the stimulus and the expected answers, and it decides (through experiments) what the "best" architecture parameters are. The RTL never guesses a coefficient or a LUT value — it reads them from files Python wrote.

---

## PART 3 — FILE-BY-FILE, IN THE ORDER THEY ARE USED

Below, files are grouped by the stage that runs them. For each file: **what it is**, **why it exists**, **what it reads**, **what it produces**.

### Stage 0 — Setup (one time)

| File | Role |
|---|---|
| `python/requirements.txt` | Pinned numpy/scipy/matplotlib/pandas versions. Consumed by `make venv` / `pip install`. |
| `Makefile` (root) | The command hub. Every stage below has a `make` target. Read its header comment for the full list. |
| `README.md` | Short orientation + quick start. |

### Stage 1 — Python configuration and signal source

| File | What / why | Reads → Produces |
|---|---|---|
| `python/config.py` | **The single source of truth.** Q-formats (Q1.15 input, 7-bit outputs), per-stage word-length defaults, interpolation map (L = 4/8/16/32), RNG seeds, EVM/ACLR targets, and all output directory paths. Every other file imports constants from here so nothing is hard-coded twice. | — → constants used everywhere |
| `python/signal_generator.py` | Builds the 64-QAM baseband test signal and its ideal I/Q samples (RRC-shaped). This is the input to the whole DSP chain and the reference constellation for EVM. | `config.py` → I/Q arrays |

### Stage 2 — Floating-point golden model (the mathematical truth)

| File | What / why |
|---|---|
| `python/filters/design_hbf.py` | **Designs** the three half-band filter coefficient sets (scipy), forcing the half-band zero-tap pattern. Emits coefficients used both by the Python model and (via `gen_all`) by the RTL. Produces `results/tables/hbf_coeffs.csv`. |
| `python/filters/hbf_model.py` | Float model of one half-band interpolate-by-2 filter (uses the coefficients above). |
| `python/filters/cic_model.py` | Float model of the 3rd-order CIC interpolator (integrator/comb, gain normalization). |
| `python/filters/interpolation_model.py` | Wires HBF1→HBF2→HBF3→CIC into the full interpolation chain with the L=4/8/16/32 bypass logic. |
| `python/cordic/cordic_reference.py` | Float vectoring-mode CORDIC → magnitude + phase. The baseline SCS math. |
| `python/cordic/acos_reference.py` | Float double-iteration `acos` used for the outphasing angle θ. |
| `python/cordic/lut_generator.py` | Builds the coarse-angle lookup tables (64/128/256/512/1024 entries) for the hybrid architecture. Produces `rtl/cordic/mem/angle_lut_*.hex`. |
| `python/cordic/hybrid_cordic.py` | Float model of **Contribution 1**: LUT coarse estimate + reduced-iteration CORDIC refinement. Mirrors the RTL exactly. |
| `python/cordic/cordic_error.py` | Angular/amplitude error metrics for CORDIC vs ideal. |
| `python/scs/scs_model.py` | The Signal Component Separator: turns interpolated I/Q into amplitude/phase/outphasing-angle/level for polar, outphasing, and multilevel-outphasing modes. |

### Stage 3 — Fixed-point model (what the hardware will actually compute)

| File | What / why |
|---|---|
| `python/fixed_point/quantizer.py` | The Q-format engine: configurable word length, fraction bits, rounding (truncate / round-half-up / convergent), saturation. This is the primitive every fixed-point stage uses. |
| `python/fixed_point/fixed_point_model.py` | Runs the **entire chain in finite precision** with per-stage widths. This is the bit-accurate reference the RTL must match. `--all-cases` makes it export the golden stimulus/expected `.hex` vectors into `data/python_output/<case>/`. |
| `python/fixed_point/precision_sweep.py` | **Contribution 2** engine: sweeps the word length of each stage, measures EVM/ACLR, and picks the minimum safe widths. Produces `results/tables/precision_sweep.csv` and `precision_selected.json`. |

### Stage 4 — Adaptive interpolation and metrics

| File | What / why |
|---|---|
| `python/adaptive/interpolation_selector.py` | **Contribution 3**: characterizes EVM/ACLR for every (modulation, bandwidth, L) and derives the table that selects the smallest L meeting the targets. Produces `results/tables/interp_table.csv` and the RTL package `rtl/adaptive/interp_table_pkg.sv`. |
| `python/metrics/evm.py` | Error Vector Magnitude (%), with the matched-filter / CIC group-delay alignment handled correctly. |
| `python/metrics/aclr.py` | Adjacent Channel Leakage Ratio (dB) via Welch PSD. |
| `python/metrics/metrics.py` | Convenience wrappers tying EVM/ACLR together for the experiments. |

### Stage 5 — The generator that feeds the RTL

| File | What / why | Produces (consumed by RTL at compile time) |
|---|---|---|
| `python/gen_all.py` | **The bridge from Python to Verilog.** Regenerates every machine-made RTL artifact so the hardware uses exactly the constants Python computed. Run this whenever you change a coefficient, LUT, or table. | `rtl/filters/hbf_coeffs_pkg.sv`, `rtl/cordic/cordic_tables_pkg.sv`, `rtl/cordic/hybrid_points_pkg.sv`, `rtl/cordic/mem/*.hex`, `rtl/adaptive/interp_table_pkg.sv` |

### Stage 6 — RTL (the hardware), under `rtl/`

Datapath and support modules — these are what Quartus will turn into logic:

| File | Hardware block | Mirrors which Python file |
|---|---|---|
| `rtl/common/dsp_common_pkg.sv` | Shared types, rounding/saturation functions, width params | `quantizer.py` |
| `rtl/filters/hbf.sv` | One half-band interpolate-by-2 filter (polyphase, uses `hbf_coeffs_pkg`) | `hbf_model.py` |
| `rtl/filters/cic.sv` | 3rd-order CIC interpolator | `cic_model.py` |
| `rtl/filters/interpolator.sv` | HBF1→HBF2→HBF3→CIC chain with L select muxes | `interpolation_model.py` |
| `rtl/cordic/cordic_baseline.sv` | Pipelined 15-iteration vectoring CORDIC | `cordic_reference.py` |
| `rtl/cordic/angle_lut.sv` | ROM coarse-angle lookup (reads `mem/*.hex`) | `lut_generator.py` |
| `rtl/cordic/hybrid_cordic.sv` | LUT + reduced CORDIC (Contribution 1) | `hybrid_cordic.py` |
| `rtl/cordic/acos_unit.sv` | Double-iteration acos for θ | `acos_reference.py` |
| `rtl/scs/level_select.sv` + `scs_baseline.sv` + `scs_optimized.sv` | Signal Component Separator (baseline and precision-optimized) | `scs_model.py` |
| `rtl/precision/precision_config.sv` | Width-parameter profiles (baseline vs optimized) | `precision_sweep.py` output |
| `rtl/adaptive/interpolation_selector.sv` | Picks interp_sel from config (Contribution 3) | `interpolation_selector.py` |
| `rtl/*_pkg.sv`, `rtl/cordic/mem/*.hex` | **Generated** by `gen_all.py` — do not hand-edit | — |

Top levels (what you point Quartus / the top testbench at), under `rtl/top/`:

| File | What it is |
|---|---|
| `rtl/top/dsp_top.sv` | The one parameterized DSP core all wrappers instantiate. |
| `rtl/top/dsp_top_baseline.sv` | **Baseline** reference: fixed L=16, full 15-iteration CORDIC, 16-bit everywhere. The "paper-inspired" design. |
| `rtl/top/dsp_top_proposed.sv` | **Proposed**: hybrid CORDIC + optimized precision + adaptive selector. The three contributions combined. |
| `rtl/top/dsp_top_exp_*` and `*_rt` | Auto-generated experiment wrappers (one per hybrid LUT/iteration point and per precision point) used so Quartus can measure each design choice separately. Generated by `python/experiments/gen_wrappers.py`. |
| `rtl/top/de1_soc_demo_top.sv` | Board-level wrapper (clocks, pins) for running on the actual DE1-SoC. |
| `rtl/filelist.f`, `rtl/top/generated_wrappers.f` | File lists telling the simulator/synthesizer which sources to compile. |

### Stage 7 — Testbenches, under `tb/`

Each `tb/tb_<module>.sv` loads the Python golden `.hex` stimulus, drives the matching RTL module, and writes the RTL result to `data/rtl_output/<case>/`. `tb/run_iverilog.sh` is the launcher (compiles with `-g2012`, passes run-time plusargs). `tb/tb_util.svh` holds shared helper tasks. `tb/modelsim/*.do` are the equivalent scripts for ModelSim if you use it.

Mapping: `tb_hbf`, `tb_cic`, `tb_interpolator`, `tb_cordic`, `tb_acos`, `tb_hybrid_cordic`, `tb_scs`, `tb_interpolation_selector`, `tb_dsp_common`, and `tb_dsp_top` (whole-chain).

### Stage 8 — Verification and experiments, under `python/verify/` and `python/experiments/`

| File | What / why |
|---|---|
| `python/verify/compare_rtl.py` | Loads `data/python_output/<case>` (expected) and `data/rtl_output/<case>` (actual), computes per-sample error and RMSE, applies the tolerance bounds, prints PASS/FAIL. **This is the "RTL == math" proof.** |
| `python/verify/run_all.py` | Runs the whole simulation regression (every testbench × every case), optionally elaborates all wrappers, writes a summary to `results/reports/`. |
| `python/verify/hexio.py` | Shared hex read/write helpers used by the exporter and comparer. |
| `python/verify/check_docs.py` | Guards the docs: every file appears in `CODE_MAP.md`, every number in `results_summary.md` traces to a CSV, and no FPGA number was invented. |
| `python/experiments/experiment_cordic.py` | Experiment A — CORDIC iterations vs error. |
| `python/experiments/experiment_lut.py` | Experiment B — LUT size vs error. |
| `python/experiments/experiment_precision.py` | Experiment D — bit width vs EVM/ACLR/area. |
| `python/experiments/experiment_interpolation.py` | Experiment E — L vs EVM/ACLR. |
| `python/experiments/experiment_final.py` | Experiments C + F orchestration: hybrid sweep, apply chosen precision, derive selector profiles, build wrappers, assemble the baseline-vs-proposed ladder. |
| `python/experiments/gen_wrappers.py` | Emits the per-design-choice top wrappers + `.qsf` files so Quartus can measure each one. |
| `python/experiments/plot_baseline.py` | Constellation / spectrum / time-domain plots of the baseline. |
| `python/experiments/results_summary.py` | Collects all CSVs into `docs/results_summary.md` (the human-readable results digest). |
| `python/experiments/run_all_experiments.py` | **Runs A → B → final(C,D,E,F) → plots → summary in one shot.** This is the single entry point for all Python results. |

### Stage 9 — Quartus FPGA flow, under `quartus/`

| File | What / why |
|---|---|
| `quartus/de1_soc.qpf` | Quartus project file. Open this in Quartus. |
| `quartus/de1_soc.qsf` + `*.qsf` per wrapper | Settings/pin/sources files. `baseline.qsf` and `proposed.qsf` are the two headline revisions; the `dsp_top_exp_*` ones measure individual design choices. |
| `quartus/de1_soc.sdc`, `quartus/demo.sdc` | Timing constraints (50 MHz input clock; DSP clock constraint). |
| `quartus/run_synthesis.tcl` | Script that compiles a revision end-to-end and dumps resource/timing/power reports into `results/reports/quartus/`. |
| `quartus/extract_reports.py` | Parses those reports and fills the `TBM` cells of `results/tables/*.csv` and `final_comparison.md`. Runs in `--dry-run` until real reports exist. |
| `quartus/README.md`, `quartus/templates/` | Instructions and the measurement-qsf template. |

---

## PART 4 — THE EXACT RUN SEQUENCE

### A. On your laptop (Python + Icarus Verilog) — everything except FPGA numbers

Run from the project root `5G_DSP_FPGA_Optimization/`.

```bash
# 0. One-time: create the virtual environment and install packages
make venv

# 1. Build the Python model + generated RTL packages, and run the unit tests
#    (runs gen_all.py then pytest — proves the math model is self-consistent)
make python-model

# 2. Export the golden stimulus + expected vectors the testbenches need
make goldens

# 3. Run the full RTL simulation regression and prove RTL == Python
#    (compiles every rtl/ module with iverilog -g2012, simulates, compares)
make verify
# ...or, faster subset while iterating:
make verify-quick

# 4. Run all the experiments (A–F) → CSV tables + PNG plots + results summary
make experiments

# 5. (optional) sanity-check the documentation
make check-docs
```

What you get after step 4:
- `results/tables/*.csv` — CORDIC convergence, LUT error, precision sweep + selected widths, interpolation table, final comparison ladder.
- `results/plots/*.png` — constellations, spectra, convergence and sweep curves.
- `docs/results_summary.md` — the human-readable digest of the measured Python-side numbers.

To simulate a single block while debugging (example: the CIC filter):
```bash
make sim-cic          # compiles tb_cic + rtl, simulates, compares to golden
make sim-cordic
make sim-dsp_top      # whole-chain, baseline wrapper
make sim-all          # every module
```

### B. On a machine with Quartus — the FPGA hardware numbers

These are the only steps that need Quartus, and the only way to fill the `TBM` cells.

1. Copy the whole project folder onto the Quartus machine (or install Quartus Prime Lite on this one).
2. Open `quartus/de1_soc.qpf` in Quartus Prime (GUI), **or** run headless:
   ```bash
   quartus_sh -t quartus/run_synthesis.tcl        # add a revision argument per quartus/README.md
   ```
   Do this for at least the `baseline` and `proposed` revisions (and the `dsp_top_exp_*` revisions if you want the per-contribution breakdown in Experiment F).
3. After each compile, Quartus writes resource/timing/power reports. Pull them into the result tables:
   ```bash
   python quartus/extract_reports.py     # or: make fpga-tables
   ```
   This replaces `TBM` in `results/tables/final_comparison.md`, `fpga_resources.csv`, etc. with the real ALM/register/DSP/M10K/Fmax/power numbers.
4. (optional) To run on the physical board, build the bitstream from the `de1_soc_demo_top` revision and program the DE1-SoC from the Quartus Programmer.

### C. ModelSim instead of Icarus (optional)

If your lab requires ModelSim waveforms, each testbench has a `.do` script:
```
# inside ModelSim / Questa, from the project root:
do tb/modelsim/tb_cordic.do
```
These compile the same `rtl/` + `tb/` sources and run the same stimulus. Icarus (`make verify`) and ModelSim should give identical PASS results.

---

## PART 5 — WHY THE ORDER MATTERS (DEPENDENCY RULES)

- **`make python-model` before everything** — `gen_all.py` writes the `*_pkg.sv` and `*.hex` files the RTL compiles in. Skipping it means the RTL compiles against stale constants.
- **`make goldens` before `make verify`** — the testbenches read `data/python_output/<case>/*.hex`. No goldens → nothing to drive or compare against.
- **`make verify` before trusting any experiment that uses RTL cost** — the baseline-vs-proposed ladder is only meaningful once RTL is proven equal to the math.
- **Experiments before Quartus** — the experiments decide *which* parameters (LUT size, iterations, widths, L) are worth synthesizing. Quartus then measures only those chosen designs.
- **Quartus last** — FPGA numbers depend on the final chosen RTL; they are the measurement step, not a design step.

If you change anything in `python/filters`, `python/cordic`, or `config.py`, re-run from `make python-model` so the regenerated packages/goldens stay consistent. The `cfg_hash` stamped into the generated files is the project's guard against running a mismatched mix of old and new artifacts.

---

## PART 6 — QUICK COMMAND SEQUENCE (copy/paste)

```bash
cd 5G_DSP_FPGA_Optimization

# --- laptop: full model + proof + results (needs Python + Icarus Verilog) ---
make venv
make python-model
make goldens
make verify
make experiments
make check-docs

# --- Quartus machine: FPGA numbers (needs Intel Quartus Prime) ---
quartus_sh -t quartus/run_synthesis.tcl   # per revision; see quartus/README.md
python quartus/extract_reports.py          # fills the TBM cells
```

---

## PART 7 — WHAT IS "DONE" VS "PENDING"

| Part | Status | Where to see it |
|---|---|---|
| Python golden + fixed-point model | ✅ runs locally | `make python-model`, `python/tests` |
| RTL == Python proof (bit-exact) | ✅ runs locally with Icarus | `make verify` → `results/reports/` |
| Experiments A–F (EVM/ACLR/error sweeps) | ✅ runs locally | `make experiments` → `results/tables`, `results/plots` |
| Chosen hybrid point, chosen widths, interp table | ✅ measured | `results/tables/precision_selected.json`, `interp_table.csv` |
| FPGA ALM/registers/DSP/M10K/Fmax/power | ⏳ **pending Quartus** (cells = `TBM`) | fill via Part 4-B |

> Reminder for the viva (master spec §46): do **not** claim this FPGA matches the paper's 4-GHz 5-nm ASIC. The comparison is **FPGA baseline vs FPGA proposed**; the paper's ASIC numbers are cited separately as the reference.

For the full narrative of the theory behind each block, see `docs/PROJECT_GUIDE.md`. For a one-line description of every single file, see `docs/CODE_MAP.md`.
