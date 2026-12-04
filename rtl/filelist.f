# rtl/filelist.f -- compile order for iverilog / Questa (paths relative to the project root).
# Packages first (dsp_common, then the generated packages), then modules in dependency order,
# then the SCS, the selector, the dsp_top core, the hand-written wrappers, the demo top and the
# generated wrapper family (rtl/top/generated_wrappers.f, written by gen_wrappers.py; iverilog
# resolves a nested -f relative to THIS file's directory, the entries inside it relative to cwd).
# Compile with -s <root> (tb/run_iverilog.sh and run_all.py --elab-wrappers do) so only the
# requested testbench / wrapper is elaborated.
rtl/common/dsp_common_pkg.sv
rtl/filters/hbf_coeffs_pkg.sv
rtl/cordic/cordic_tables_pkg.sv
rtl/cordic/hybrid_points_pkg.sv
rtl/precision/precision_config.sv
rtl/adaptive/interp_table_pkg.sv
rtl/filters/hbf.sv
rtl/filters/cic.sv
rtl/filters/interpolator.sv
rtl/cordic/cordic_baseline.sv
rtl/cordic/acos_unit.sv
rtl/cordic/angle_lut.sv
rtl/cordic/hybrid_cordic.sv
rtl/scs/level_select.sv
rtl/scs/scs_baseline.sv
rtl/scs/scs_optimized.sv
rtl/adaptive/interpolation_selector.sv
rtl/top/dsp_top.sv
rtl/top/dsp_top_baseline.sv
rtl/top/dsp_top_baseline_rt.sv
rtl/top/dsp_top_exp_opt_hybrid_rt.sv
rtl/top/dsp_top_proposed.sv
rtl/top/de1_soc_demo_top.sv
-f top/generated_wrappers.f
