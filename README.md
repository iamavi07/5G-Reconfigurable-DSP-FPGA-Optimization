# FPGA Optimization of a Reconfigurable 5G DSP Transmitter — Hybrid LUT-CORDIC, Optimized Precision, Adaptive Interpolation

We started from the reconfigurable DSP transmitter architecture of Ghosh et al. ("Reconfigurable Signal
Processing and DSP Hardware Generator for 5G and Beyond Transmitters", IEEE TVLSI 2024): an I/Q
baseband interpolation chain (three half-band filters and a third-order CIC) followed by a CORDIC-based
Signal Component Separator (SCS) that produces polar, outphasing and multilevel-outphasing signals. We
first built a Python floating-point golden model and an integer-exact fixed-point model, then a
paper-inspired baseline in SystemVerilog for the Cyclone V DE1-SoC. Analysing that baseline exposed
three optimization opportunities: the cost of the 15-iteration CORDIC inside the SCS, the conservative
16-bit precision of every stage, and the fixed interpolation factor. We therefore (1) replaced the
CORDIC with a hybrid LUT + reduced-iteration CORDIC (a 64-entry coarse-angle table followed by 8
residual micro-rotations, chosen by measurement over a 36-point grid), (2) measured the minimum word
length of each stage under an EVM/ACLR acceptance rule and applied the result (11/11/11/11/13/14 bits
instead of 16 everywhere), and (3) added a configuration-aware selector that picks the smallest
interpolation factor meeting a quality profile from a measured table. Baseline and proposed designs are
compared with EVM, ACLR, latency and throughput (measured in Python and in bit-exact RTL simulation) and
with FPGA resources, Fmax and power — which are **to be measured (TBM)** with Quartus and are never
estimated in this repository.

## Quick start

```sh
cd 5G_DSP_FPGA_Optimization
make venv            # .venv with numpy/scipy/matplotlib/pandas/pytest (python/requirements.txt)
make python-model    # regenerate every generated package and table, then run the 206 pytest tests
make experiments     # experiments A-F on the Python side (about 1 minute), docs/results_summary.md
make goldens         # export the 45 golden vector sets + directed sets (data/, gitignored, ~450 MB)
make verify          # 45 top-level + 17 unit iverilog runs, Tier 1 bit-exact (~10 min at -j 4), then results_summary refresh
make check-docs      # documentation consistency checks
```

Everything is run from the project root. Python tools are invoked as
`.venv/bin/python -m python.<package>.<module>`; simulations go through `tb/run_iverilog.sh`.
Requirements: Python 3.14 (any 3.11+ should work), Icarus Verilog 13 (`iverilog`, `vvp`), GNU make.
Quartus Prime is only needed for the FPGA numbers (see `quartus/README.md`).

Note on `make python-model`: `gen_all` re-characterizes the interpolation selector table at the current
precision profile. When the existing table is already the measured, derived-target table at the same
`cfg_hash` (the committed state), the derived targets are re-derived and the package, CSV and
`decisions.hex` come out byte-identical, so the tree stays clean and `make verify` can follow directly.
Only a changed profile (a new `--apply`) falls back to the D1 guard targets until `experiment_final.py`
derives new ones; `--guard-targets` forces the guard table explicitly.

## Directory map

| Directory | Contents |
|---|---|
| `python/` | Golden model, fixed-point model, generators, metrics, experiments, verification tools, 206 pytest tests (`docs/CODE_MAP.md` lists every file) |
| `rtl/` | SystemVerilog-2012: `common/` fixed-point package, `filters/` HBF + CIC + interpolator, `cordic/` plain CORDIC, acos unit, angle LUT, hybrid CORDIC and generated tables, `scs/` level select and the two SCS variants, `adaptive/` selector, `precision/` width profiles, `top/` the core, the hand-written wrappers, the DE1-SoC demo top and 65 generated experiment wrappers |
| `tb/` | 10 iverilog testbenches, the shared `tb_util.svh`, `run_iverilog.sh`, ModelSim `.do` mirrors |
| `quartus/` | Project, demo and measurement revisions, SDC files, `run_synthesis.tcl`, `extract_reports.py` (all FPGA numbers TBM) |
| `data/` | Input hex, Python golden outputs, RTL outputs — generated, gitignored |
| `results/` | `tables/*.csv` (measured), `plots/*.png`, `reports/*.md` (regression and elaboration summaries) |
| `docs/` | `PROJECT_GUIDE.md` (the end-to-end guide), `CODE_MAP.md`, `architecture.md`, `equations.md`, `results_summary.md`, `project_notes.md` |

## Status

| Layer | Status | Evidence |
|---|---|---|
| Python golden + fixed-point model, experiments A–F | measured | `results/tables/*.csv`, `docs/results_summary.md`, 206 pytest tests pass |
| RTL (11 modules, 4 hand-written + 65 generated tops) | Tier 1 bit-exact vs Python on all 62 regression runs (45 top-level + 17 unit); 70/70 wrappers elaborate warning-free | `results/reports/run_all_summary.md`, `results/reports/elab_wrappers_summary.md` |
| Latency / throughput | measured in RTL simulation: 55 cycles baseline vs 52 cycles proposed at L = 16; L/32 samples per clock | `docs/results_summary.md` section 9.1 |
| FPGA resources, Fmax, power (Cyclone V 5CSEMA5F31C6) | **TBM** — Quartus is not installed here; the flow is scaffolded in `quartus/` | `results/tables/final_comparison.csv` (every FPGA cell is `TBM`) |

Headline Python-model numbers at the reference configuration (64-QAM, 100 MHz class, L = 16, mode 3,
2048 symbols): baseline EVM 0.2664 % and ACLR −51.51 dB; proposed (hybrid + optimized precision)
EVM 0.2713 % and ACLR −51.30 dB, i.e. the quality is held within the acceptance margins while the SCS
runs 8 instead of 15 CORDIC iterations and the chain carries 11–14 instead of 16 bits.

## Documentation

- `docs/PROJECT_GUIDE.md` — the long didactic guide: origin, signal and multirate basics, SCS theory,
  fixed point, the three contributions, the Python model file by file, the RTL module by module, the
  verification flow, every experiment and how to read its CSV/PNG, the Quartus flow, how to defend the work.
- `docs/CODE_MAP.md` — one row per file under `python/`, `rtl/`, `tb/`, `quartus/`.
- `docs/architecture.md` — block diagram, clocking, widths, latencies, wrapper table, verification tiers, future work.
- `docs/equations.md` — every equation of the design with a one-sentence explanation.
- `docs/results_summary.md` — generated from the CSVs; every number is a measurement or `TBM`.
- `docs/project_notes.md` — decisions D1–D16, deviations, what is not claimed, verification logs A–E.
- `quartus/README.md` — how to run the FPGA flow and what it will measure.

## What is not claimed (spec section 46)

- No FPGA resource, Fmax or power number exists yet; every such cell is `TBM`. Nothing in this
  repository estimates them by hand.
- The FPGA implementation does not reach the reference paper's 4 GHz sample rate and is not meant to;
  it is a scaled, FPGA-compatible implementation of the paper's algorithmic architecture.
- The paper's 5-nm ASIC results (area, power, clock) are not compared with Cyclone V numbers. The only
  comparison made is FPGA baseline versus FPGA proposed.
- The quality-profile guarantees of the adaptive selector apply to multilevel outphasing (mode 3), the
  mode the table was characterized in; polar and plain outphasing are reported, not guaranteed.
- "Adaptive precision" means experimentally determined static word lengths, not run-time variable widths;
  "adaptive interpolation" means table-driven, open-loop configuration-aware selection, not closed-loop
  EVM feedback.
