# quartus/ — Quartus Prime projects, constraints and report-extraction flow

This directory holds the Quartus Prime Lite 25.1 projects for the Cyclone V `5CSEMA5F31C6` (Terasic DE1-SoC):

- **`de1_soc_selfcheck_demo.qpf` / `.qsf`** — the final integrated board demonstration (switch control, HEX/LED status,
  CRC-32 self-check, VGA I/Q capture and display). 50 MHz constraint in `selfcheck_demo.sdc`. The programming file of the
  recorded build is `bitstream/de1_soc_selfcheck_demo.sof`. Demo sources: `../selfcheck_demo/rtl/`, `../rtl/top/iq_dac_capture_replay.sv`,
  `../rtl/top/vga_waveform_display.sv`, `vga_i_ram.*` / `vga_q_ram.*`; the stimulus ROM is `../data/input/qam64_bw100_L16_base_cordic_iq.hex`.
- **`de1_soc.qpf` + `<wrapper>.qsf`** — measurement revisions (baseline, hybrid, hybrid + precision, proposed, experiments) with the
  100 MHz starting constraint in `de1_soc.sdc`. Their reports are archived under `../results/reports/quartus/`.

The 100 MHz optimization-revision timing and the 50 MHz demo-build timing are separate measurements and must not be combined
(see `docs/report/Major_Project_Report_252CN034.pdf`, Chapter 7 and 8). Quartus-generated databases and output folders
are not stored in the repository (regenerate them with the flow below).

> Historical note: the scaffolding text below was written before the Quartus runs. The measured FPGA numbers are those in the
> report and in `results/reports/quartus/`; any cell still shown as `TBM` in `results/tables/` belongs to a revision that was not synthesized.

## Files

| File | Purpose |
|---|---|
| `de1_soc.qpf` | The one Quartus project. Lists every revision: `de1_soc` (board demo), `baseline` and `proposed` (design-8 short names, aliases of the two headline wrappers), and one revision per `dsp_top` wrapper named after the wrapper (`dsp_top_baseline`, `dsp_top_baseline_rt`, `dsp_top_exp_opt_hybrid_rt`, `dsp_top_proposed`, 38 `dsp_top_exp_hybrid_<aw>_<ih>[_rt]`, 27 `dsp_top_exp_prec_<key>_<w>_rt` / `_joint_rt`). Written by `python/experiments/gen_wrappers.py`. |
| `de1_soc.qsf` | Hand-written demo revision: top `rtl/top/de1_soc_demo_top.sv`, real board pins (table below), `demo.sdc`, 3.3-V LVTTL I/O. |
| `<wrapper>.qsf`, `baseline.qsf`, `proposed.qsf` | Generated measurement revisions (`templates/measurement.qsf.tmpl`): device 5CSEMA5F31C6, `TOP_LEVEL_ENTITY <wrapper>`, `VIRTUAL_PIN ON` on every port except `clk`/`rst_n`, `SEARCH_PATH ..`, `VERILOG_MACRO SYNTHESIS=1`, `SDC_FILE de1_soc.sdc`, Power Analyzer input = the RTL VCD of the wrapper's headline case, `PROJECT_OUTPUT_DIRECTORY output_files/<revision>`, the full source list in `rtl/filelist.f` order. |
| `templates/measurement.qsf.tmpl` | The template behind every generated `.qsf` (placeholders `{top}`, `{revision}`, `{files}`, `{virtual_pins}`, `{power}`, `{note}`). |
| `de1_soc.sdc` | Timing constraints of the measurement revisions: `create_clock -name clk -period 10.000 [get_ports clk]` (100 MHz starting target, direct constraint, no PLL), `derive_clock_uncertainty`, `rst_n` false path. |
| `demo.sdc` | Timing constraints of the demo: `create_clock -name CLOCK_50 -period 20.000 [get_ports CLOCK_50]`, false paths on `KEY`/`LEDR`. |
| `run_synthesis.tcl` | `quartus_sh -t` script: for each revision open, `execute_flow -compile`, timing report, `quartus_pow` vectorless and once per available VCD, copy the reports to `results/reports/quartus/<revision>/`. Supersedes the design document's illustrative name `run_all.tcl`. |
| `extract_reports.py` | Parses `*.fit.summary`, `*.sta.rpt`, `*.pow.rpt` into `results/tables/fpga_<revision>.csv` / `fpga_resources.csv` and assembles `final_comparison.csv` (ladder + reference + runtime-selectable-chain delta row), `hybrid_grid_fpga.csv`, `precision_fpga.csv`, `latency_measured.csv`. `--dry-run` writes every FPGA cell as `TBM`. |

## Prerequisites

1. Quartus Prime Lite or Standard, version 20.1 or newer, with Cyclone V device support
   (device `5CSEMA5F31C6`). The scripts use only `quartus_sh`, `quartus_map`, `quartus_fit`,
   `quartus_asm`, `quartus_sta`, `quartus_pow`; no GUI is needed.
2. The repository generated and verified: from the project root
   `make venv python-model` (packages, tables), `make goldens` (the input hex files; the demo revision
   reads `data/input/qam64_bw100_L16_base_cordic_iq.hex` with `$readmemh`, and the file is gitignored).
3. Optional, for the Power Analyzer: the RTL VCDs,
   `.venv/bin/python -m python.verify.run_all --vcd --groups a,b,c` (12 files, 74–280 MB each, gitignored).
   Without them `quartus_pow` runs vectorless with the default 12.5 % toggle rates and the report's
   confidence section says so.

## How to run

```sh
cd /path/to/5G_DSP_FPGA_Optimization/quartus
quartus_sh -t run_synthesis.tcl -ladder        # the five Experiment F revisions (recommended first)
quartus_sh -t run_synthesis.tcl                # every revision in de1_soc.qpf (71 measurement + demo; hours)
quartus_sh -t run_synthesis.tcl dsp_top_exp_hybrid_6_8_rt dsp_top_exp_prec_cordic_12_rt   # any subset
cd ..
.venv/bin/python quartus/extract_reports.py    # fills the FPGA columns from results/reports/quartus/
.venv/bin/python -m python.experiments.results_summary   # regenerates docs/results_summary.md
```

`run_synthesis.tcl` must be started from `quartus/` (the `.qpf` lives there and the `.qsf` files use
`SEARCH_PATH ..` and `../data/...` paths); `extract_reports.py` and `results_summary.py` are run from
the project root like every other Python tool.

Reports kept per revision in `results/reports/quartus/<revision>/`:
`<rev>.fit.summary` (ALMs, registers, DSP blocks, block memory bits, RAM blocks), `<rev>.sta.rpt`
(Fmax summary and setup slack, slow 1100 mV 85 °C model), `<rev>.map.rpt`, `<rev>.fit.rpt`,
`<rev>.pow.rpt` (vectorless) and `<rev>.pow.<case>.rpt` (one per VCD).

## The clock decision: direct 100 MHz constraint, no PLL (plan D11)

The measurement revisions constrain the core clock port `clk` directly at 10 ns. A PLL is not used
because these tops have no physical pins (every port but `clk`/`rst_n` is a `VIRTUAL_PIN`), so a PLL
would add nothing to the comparison and would make the reported Fmax depend on PLL settings rather
than on the datapath under test. 100 MHz is a starting *target* chosen as a round number comfortably
above what the fixed-clock convention needs (one input sample every 32 cycles, one output sample every
32/L cycles); the *achieved* Fmax is whatever `quartus_sta` reports and is `TBM`. If the fitter cannot
close timing at 10 ns, the constraint is relaxed, never the design, and the achieved value is reported.

The demo revision runs the proposed core directly from the board's 50 MHz oscillator (`CLOCK_50`,
20 ns) without a PLL either; the demo is a functional "alive" check (XOR-folded outputs on the LEDs),
not a measurement. A PLL to drive the demo at the measurement clock is recorded as future work in
`docs/architecture.md`.

## Power Analyzer with RTL VCDs and its accuracy caveat

The design's power methodology (design 8, 3.1) is: every revision and every interpolation factor is
simulated and analysed at the *same* `f_clk` and the same input period `P_IN = 32`, so dynamic-power
differences reflect switching activity, not clock frequency. The activity source is the VCD written by
`tb_dsp_top +VCD=<path>` (`$dumpvars(0, dut)`, full hierarchy) for the 12 cases of design 10.2:
`qam64_bw100_L{4,8,16,32}_base_cordic` on the baseline wrappers, `qam64_bw100_L{4,8,16,32}_opt_hybrid`
on `dsp_top_exp_opt_hybrid_rt`, `qam64_bw100_Q{0,1,2,3}_opt_hybrid` on `dsp_top_proposed`.
Each generated `.qsf` names the wrapper's headline VCD (`POWER_INPUT_FILE_NAME` /
`POWER_READ_INPUT_FILE`); `run_synthesis.tcl` additionally runs `quartus_pow --input_vcd=<file>` once
per VCD it finds for that top and keeps one report per case, which is what the contribution-3
power-versus-L plot needs.

Caveat: the VCDs are RTL-level (iverilog, pre-synthesis names). `quartus_pow` matches them onto the
post-fit netlist by signal name; registers usually match, synthesized combinational nodes and
retimed/duplicated logic do not, and unmatched nodes fall back to the default toggle rate. The share of
nodes that actually received a simulated toggle rate is printed in the report's confidence section and
is carried into the tables as `power_coverage_pct`. A dynamic-power figure must always be read together
with that percentage; whether the coverage is acceptable for this design is itself `TBM`.

## Pin table of the demo revision (DE1-SoC User Manual, Terasic)

| Signal | Pin | Manual table | Note |
|---|---|---|---|
| `CLOCK_50` | PIN_AF14 | 3-5 (clock inputs) | 50 MHz oscillator, direct core clock of the demo |
| `KEY[0]` | PIN_AA14 | 3-6 (push-buttons) | active-low; `rst_n` |
| `KEY[1]`, `KEY[2]` | PIN_AA15, PIN_W15 | 3-6 | `mode_sel[1:0]` (both released = 3 = multilevel outphasing) |
| `KEY[3]` | PIN_Y16 | 3-6 | `quality_profile` = 1 while pressed, 3 released |
| `LEDR[0..9]` | PIN_V16, W16, V17, V18, W17, W19, Y19, W20, W21, Y21 | 3-8 (LEDs) | XOR-folded outputs ("alive" pattern) |

All I/O standards are 3.3-V LVTTL as on the board. The pins were cross-checked against the DE1-SoC
user manual revision F; if a different board revision is used, re-check the table before programming.

## What the flow will measure, and what it will not claim

Measured per revision (spec section 26): ALMs, registers, DSP blocks, M10K bits/blocks, Fmax and
setup slack at the 100 MHz constraint, static/dynamic/total power with the coverage percentage, and —
from the iverilog regression, not from Quartus — latency in cycles (55 baseline vs 52 proposed at
L = 16, already measured) and throughput (L/32 samples per clock by construction). The comparison is
always FPGA baseline versus FPGA proposed (spec section 25/46); the reference paper's 5-nm ASIC figures
(4 GHz, 0.01 mm², 37.2 mW) are not comparable with Cyclone V numbers and are never placed in the same
table. No claim is made about area, Fmax or power until the columns stop saying `TBM`.
