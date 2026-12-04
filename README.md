# Reconfigurable 5G-Oriented Transmitter DSP on FPGA

M.Tech major project, Communication Engineering and Networks, NITK Surathkal
Avinash Tanti (252CN034), guided by Prof. Prashantha Kumar, November 2026

The full write-up is in [`docs/report/Major_Project_Report_252CN034.pdf`](docs/report/Major_Project_Report_252CN034.pdf). This README is the short, readable version.

## What this project is

A transmitter has to turn a stream of modulated symbols into something a power amplifier can handle. In the digital part of that job, the sample rate is raised (interpolation) and the signal is split into amplitude and phase pieces (the signal component separator, or SCS). I took the reconfigurable DSP architecture from Ghosh et al. (IEEE TVLSI, 2024) as my starting point, built it for a Cyclone V FPGA on the DE1-SoC board, and then tried to make it cheaper without hurting signal quality.

To be clear about scope: this is a prototype of selected baseband blocks. It is not a full 3GPP 5G NR physical layer, there is no RF front end, and nothing here was measured over the air.

## The signal chain

```
I/Q samples -> HBF1 -> HBF2 -> HBF3 -> CIC -> SCS (CORDIC) -> amplitude / phase outputs
                (each x2)               (x2 or x4)
```

- Three half-band filters each double the sample rate. A third-order CIC filter adds another factor of 2 or 4 when needed.
- The total interpolation factor L can be 4, 8, 16 or 32, and the factor decides which stages are active.
- The SCS uses CORDIC (a shift-and-add method) to get amplitude and phase, and then forms the outphasing angles for the polar, outphasing and multilevel-outphasing modes.

## What I changed, and why

**1. Hybrid LUT-CORDIC.** A normal CORDIC needs many iterations to converge. I added a 64-entry lookup table that gives a good first angle, so only 8 residual iterations are needed instead of 15. The settings were picked from a 36-point search over table size and iteration count.

**2. Stage-wise precision.** The baseline used 16-bit words everywhere. I tested how narrow each stage could get before EVM and ACLR got noticeably worse. The result is 11 bits in the three filters and the CIC input, 13 bits in the CORDIC and 14 bits for angles.

**3. Adaptive interpolation.** A higher L gives cleaner output but costs more. For each combination of modulation, bandwidth and quality profile, I measured EVM and ACLR offline in Python and stored the results in a small ROM. At run time the selector picks the smallest L that meets both limits (profiles Q0 to Q2). Profile Q3 always uses L = 32.

## What I found

I would rather be straightforward about the results than oversell them.

- The precision change gave the clearest saving: about 13% fewer ALMs and 15% fewer registers than the baseline, at the cost of two extra DSP blocks.
- The hybrid CORDIC on its own did not shrink the design. It adds a little logic. Its benefit is fewer iterations and three fewer clock cycles of latency (52 instead of 55).
- The adaptive selector adds a useful operating policy, but almost no area difference.
- None of the optimization builds reach the 100 MHz target. Fmax lands between roughly 77.6 and 79 MHz.
- At the common L = 16 point, EVM and ACLR are slightly worse than the baseline, though still inside the Q1 limits.
- Power numbers are Quartus estimates with low confidence, and I do not claim any power improvement.

Detailed resource and timing tables are in [`results/tables/final_comparison.md`](results/tables/final_comparison.md) and in the archived Quartus reports under `results/reports/quartus/`.

## How it was checked

| What | How | Result |
|---|---|---|
| Fixed-point model vs RTL | Icarus Verilog regression against a bit-exact Python model | 62 runs, all pass |
| Hybrid CORDIC | Four configurations, 65,536 words each | Zero mismatches |
| Adaptive selector | All 48 configuration/profile decisions vs Python | Zero mismatches |
| Level selector | Exhaustive comparison (`experiments/level_compare/`) | Zero mismatches |
| Waveforms | ModelSim, L = 16 | 32-clock input spacing, 2-clock output spacing, 52-clock latency |
| Board | DE1-SoC, 23 test cases | All match the expected HEX display |

Zero mismatches only covers the vectors and settings that were tested. It is not a proof for every possible input.

## The board demo

The final demo (`selfcheck_demo/`, Quartus project `quartus/de1_soc_selfcheck_demo.qpf`) runs at 50 MHz and meets timing there. It does four things:

- Switches choose the modulation, bandwidth, quality profile and SCS mode.
- The six seven-segment displays show the status, read left to right: I/Q CRC (P or F), the selected L (two digits), SCS CRC, quality profile, mode. After reset the display reads `P32P33`.
- The output streams are checked against a CRC-32 computed in Python, so a `P` means the digital stream matches the reference.
- The captured I/Q samples are drawn on a VGA monitor (green is I, cyan is Q).

Controls: KEY0 resets, KEY1 applies the switch settings. SW9 picks Normal mode (SW2 chooses Q1 or Q3, SW1:SW0 the mode) or Explore mode (SW8:SW7 bandwidth, SW6:SW5 modulation, SW4:SW3 profile, SW1:SW0 mode).

The VGA picture and the CRC check show that the digital data is flowing correctly. They say nothing about RF quality. The ready-made bitstream is `quartus/bitstream/de1_soc_selfcheck_demo.sof`.

## Folder guide

| Folder | What is in it |
|---|---|
| `python/` | Floating-point and fixed-point models, signal generator, EVM/ACLR metrics, experiments, verification tools, tests |
| `rtl/` | The SystemVerilog design: filters, CORDIC family, SCS, selector, precision profiles, top levels, VGA and capture modules |
| `tb/` | Testbenches and the simulation script |
| `selfcheck_demo/` | The board demo: top level, CRC unit, testbench, simulation scripts |
| `quartus/` | Quartus projects, constraints, synthesis script, report extractor, VGA RAM blocks, bitstream |
| `experiments/level_compare/` | The level-selector comparison |
| `waveforms/` | ModelSim screenshots used in the report and the scripts that make them |
| `results/` | Tables, plots and archived Quartus reports |
| `docs/` | Project guide, architecture notes, equations, code map, and the report PDF |
| `data/` | Generated test vectors (not tracked), apart from the one ROM file the demo needs |

## Running it yourself

You need Python 3.11 or newer, Icarus Verilog 13 and GNU make. Quartus Prime Lite 25.1 and ModelSim Intel FPGA Edition 2020.1 are only needed for the FPGA and waveform parts.

```sh
make venv            # create the Python environment
make python-model    # regenerate tables and run the tests
make experiments     # run experiments A to F
make goldens         # export reference vectors into data/ (large)
make verify          # RTL regression against the Python model
make check-docs      # check that docs and code map match the tree
```

To simulate the board design: `bash selfcheck_demo/sim/run_iverilog.sh 007 Q1_mode3`. To rebuild the FPGA design, open `quartus/de1_soc_selfcheck_demo.qpf` in Quartus and compile. The measurement builds are run with `cd quartus && quartus_sh -t run_synthesis.tcl -ladder`.

## Limitations

- EVM and ACLR are computed offline in Python, not live on the FPGA.
- The Q0 to Q2 limits are my own operating thresholds, not 3GPP values, and they have only been characterized on one set of seeds and conditions.
- The 100 MHz timing target was not closed, and the 50 MHz demo is a separate build.
- The FPGA prototype is not compared against the paper's own implementation platform, because the technologies differ.

## Reference

A. Ghosh et al., "Reconfigurable Signal Processing and DSP Hardware Generator for 5G and Beyond Transmitters," IEEE Trans. VLSI Syst., vol. 32, no. 1, pp. 4-15, Jan. 2024.
