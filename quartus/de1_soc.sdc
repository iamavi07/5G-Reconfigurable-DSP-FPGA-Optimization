# quartus/de1_soc.sdc -- timing constraints of the MEASUREMENT revisions (every dsp_top wrapper:
# dsp_top_baseline, dsp_top_proposed, the `baseline` / `proposed` aliases and all generated
# dsp_top_exp_* revisions). Design 8 / plan D11.
#
# Clock decision (D11): the core's `clk` port is constrained DIRECTLY at 100 MHz (period 10.000 ns).
# There is no PLL in this project: the measurement tops have no board pins (every port but clk/rst_n
# is a VIRTUAL_PIN), so a PLL would add nothing to the comparison and would make the reported Fmax
# depend on the PLL settings instead of the datapath. 100 MHz is the STARTING TARGET, not a result:
# the achieved Fmax is read from the Timing Analyzer report (slow 1100 mV 85 C model) by
# quartus/extract_reports.py and is TBM until Quartus has run. If the fitter cannot close timing at
# 10 ns the constraint is relaxed (never the design) and the achieved value is what the report shows.
# The demo revision (de1_soc.qsf) uses demo.sdc instead (CLOCK_50, 20 ns, no PLL either).
#
# Fixed-clock convention (design 3.1): the same f_clk is used for every interpolation factor; the
# input sample rate is f_clk / 32 and the output rate f_clk * L / 32, so a single clock constraint
# covers every L and the Power Analyzer comparison between L values is like-for-like.

create_clock -name clk -period 10.000 [get_ports clk]

# clock uncertainty from the device model (jitter / skew defaults of the Timing Analyzer)
derive_clock_uncertainty

# rst_n is an asynchronous active-low reset released synchronously by the testbench / board logic;
# it is not timed as a data path.
set_false_path -from [get_ports rst_n]

# Every other port is a VIRTUAL_PIN (no I/O timing exists for them); the register-to-register
# datapath is the only timing that is measured.
