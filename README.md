# 5G-Oriented Reconfigurable Transmitter DSP Architecture on FPGA

**Hybrid LUT–CORDIC, stage-wise precision optimization and adaptive interpolation — Intel Cyclone V (DE1-SoC)**

M.Tech Major Project, Communication Engineering and Networks — Department of Electronics and Communication Engineering,
National Institute of Technology Karnataka (NITK), Surathkal.
Author: **Avinash Tanti** (252CN034) · Guide: **Prof. Prashantha Kumar** · November 2026.
Full report: [`docs/report/Major_Project_Report_252CN034.pdf`](docs/report/Major_Project_Report_252CN034.pdf)

The work is inspired by the reconfigurable transmitter DSP architecture of A. Ghosh et al. (IEEE TVLSI, vol. 32, no. 1, 2024):
an I/Q interpolation chain (three half-band filters and a third-order CIC) followed by a CORDIC-based Signal Component
Separator (SCS). It is a **research prototype of selected baseband functions** — not a complete 3GPP 5G NR PHY and not an
over-the-air transmitter.

## Contributions

1. **Hybrid LUT–CORDIC** — a 64-entry coarse-angle LUT plus 8 residual iterations replaces the 15-iteration CORDIC.
2. **Stage-wise precision** — widths 11/11/11/11/13/14 bits (HBF1/HBF2/HBF3/CIC input/CORDIC/angle) instead of 16 bits everywhere.
3. **Adaptive interpolation** — a ROM-driven selector picks the smallest L ∈ {4, 8, 16, 32} that meets the EVM and ACLR limits of a quality profile (Q0–Q2); Q3 forces L = 32.
4. **DE1-SoC demonstration** — switch control, HEX/LED status, CRC-32 stream self-check and VGA rendering of captured digital I/Q samples.

## Headline results (all details and caveats are in the report)

Per-revision resource, Fmax and slack figures (reference, hybrid only, hybrid + precision, full proposed) are in
[`results/tables/final_comparison.md`](results/tables/final_comparison.md), the archived Quartus reports under
`results/reports/quartus/`, and Chapters 4–7 of the report. In short:

- Hybrid + precision: about 13.4 % fewer ALMs and 15.1 % fewer registers than the fixed-interpolation reference, with two extra DSP blocks. The **100 MHz target is not met** by any optimization revision (Fmax about 77.6–79.0 MHz, negative slow-corner setup slack).
- The hybrid block alone does not reduce area, and the selector adds almost no area difference.
- Selector: all 48 decisions match the Python reference. RTL regression: 62 runs, 62 pass. 70/70 wrappers elaborate cleanly.
- Integrated DE1-SoC self-check build closes timing at 50 MHz (separate build from the 100 MHz measurements); 23/23 recorded board cases match the expected HEX displays.
- Power values are low-confidence Quartus estimates (mostly vectorless); no power improvement is claimed.

## Repository layout

| Path | Contents |
|---|---|
| `python/` | Float golden model, bit-exact fixed-point model, generators, EVM/ACLR metrics, experiments, verification tools, pytest suite |
| `rtl/` | SystemVerilog: `common/`, `filters/` (HBF, CIC, interpolator), `cordic/`, `scs/`, `adaptive/`, `precision/`, `top/` (core, wrappers, VGA + capture) |
| `tb/` | Icarus Verilog testbenches, `run_iverilog.sh`, ModelSim `.do` mirrors |
| `selfcheck_demo/` | Final DE1-SoC demo: top level, CRC-32 self-check unit, package, testbench and simulation scripts |
| `quartus/` | Projects (`de1_soc_selfcheck_demo`, measurement revisions), SDC files, synthesis script, report extractor, VGA RAM IP, demo `.sof` in `bitstream/` |
| `experiments/level_compare/` | Exhaustive ModelSim comparison of the optimized level selector (W = 16 and W = 13) |
| `waveforms/` | ModelSim waveform views used in the report and the `.do` scripts that create them |
| `results/` | `tables/` (CSV), `plots/` (PNG), `reports/` (regression, elaboration, archived Quartus fit/STA/power reports) |
| `docs/` | Project guide, architecture, equations, code map, results summary, run workflow, project notes, and the final report PDF |
| `data/` | Generated vectors (git-ignored). Only the demo stimulus ROM `data/input/qam64_bw100_L16_base_cordic_iq.hex` is tracked |

## Reproduce

Requirements: Python 3.11+, Icarus Verilog 13, GNU make; Quartus Prime Lite 25.1 and ModelSim Intel FPGA Edition 2020.1 for the FPGA/board parts.

```sh
make venv            # create .venv and install python/requirements.txt
make python-model    # regenerate packages/tables and run the pytest suite
make experiments     # experiments A–F (Python side)
make goldens         # export golden vector sets into data/ (large, git-ignored)
make verify          # RTL regression against the Python model (Icarus Verilog)
make check-docs      # documentation/code-map consistency check
```

Self-check demo simulation: `bash selfcheck_demo/sim/run_iverilog.sh 007 Q1_mode3` (from anywhere; SW as three hex digits).

FPGA: open `quartus/de1_soc_selfcheck_demo.qpf` in Quartus Prime Lite 25.1 and compile, or program
`quartus/bitstream/de1_soc_selfcheck_demo.sof` directly. Measurement revisions: `cd quartus && quartus_sh -t run_synthesis.tcl -ladder`,
then `python quartus/extract_reports.py`.

## DE1-SoC controls

`KEY0` reset · `KEY1` apply switches · `SW9` 0 = Normal, 1 = Explore.
Normal: `SW2` Q1 (up) / Q3 (down), `SW1:SW0` mode 0–3.
Explore: `SW8:SW7` bandwidth, `SW6:SW5` modulation, `SW4:SW3` profile Q0–Q3, `SW1:SW0` mode.
HEX5…HEX0 = I/Q CRC (P/F), L (two digits), SCS CRC (P/F), profile, mode. Reset default: `P32P33`.

## What is not claimed

- No complete 3GPP 5G NR PHY, no RF front end, no over-the-air result; the VGA display is a digital-sample visualization, not an RF measurement.
- EVM and ACLR are computed offline in Python, not live in the FPGA; the Q0–Q2 limits are project-defined, not 3GPP values.
- The 100 MHz timing target is not met by the optimization revisions; the 50 MHz demo timing is a separate build.
- No claim that the FPGA prototype outperforms the source paper's implementation platform.
- Zero-mismatch results hold for the enumerated vectors and tested configurations only.

## Reference

A. Ghosh et al., "Reconfigurable Signal Processing and DSP Hardware Generator for 5G and Beyond Transmitters,"
*IEEE Trans. VLSI Syst.*, vol. 32, no. 1, pp. 4–15, Jan. 2024.
