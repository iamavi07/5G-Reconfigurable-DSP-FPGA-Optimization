# tb/modelsim/tb_interpolation_selector.do -- Questa/ModelSim mirror of
#   `tb/run_iverilog.sh tb_interpolation_selector - selector`
# UNTESTED HERE: no Questa/ModelSim installation is available on the development machine
# (iverilog is the verified flow); this script is provided for the FPGA lab and may need
# adjustment to the local vsim version.
#
# Run from the project root:   vsim -c -do tb/modelsim/tb_interpolation_selector.do
# Run-time control is the meta.plusargs line of data/python_output/selector (copied below).
# Output: data/rtl_output/selector/decisions.hex (48 lines {interp_sel, sel_fallback}), compared
# with `python -m python.verify.compare_rtl --case selector`.
cd [file normalize [file join [file dirname [info script]] .. ..]]
file mkdir data/rtl_output/selector
if {[file exists work]} { vdel -all }
vlib work
vmap work work
vlog -sv -work work +incdir+. -f rtl/filelist.f tb/tb_interpolation_selector.sv
vsim -c -voptargs=+acc work.tb_interpolation_selector \
     +CASE=selector +N_IN=48 +N_OUT=48 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0
run -all
quit -f
