# tb/modelsim/tb_dsp_top.do -- Questa/ModelSim mirror of
#   `tb/run_iverilog.sh tb_dsp_top dsp_top_baseline qam64_bw100_L16_base_cordic`
# (+define+TOP_WRAPPER selects the wrapper exactly like iverilog -DTOP_WRAPPER; the 45 regression
# (wrapper, case) pairs are listed by `python -m python.verify.run_all --list`; add +VCD=<path> to
# the vsim line for a Power Analyzer trace).
# UNTESTED HERE: no Questa/ModelSim installation is available on the development machine
# (iverilog is the verified flow); this script is provided for the FPGA lab and may need
# adjustment to the local vsim version.
#
# Run from the project root:   vsim -c -do tb/modelsim/tb_dsp_top.do
# Run-time control is the meta.plusargs line of the case (copied below; regenerate it if the golden
# set changes). Input: data/input/<case>_iq.hex. Outputs: data/rtl_output/<case>/{top,top_iq,...}.hex,
# top_sel.txt, latency.txt, compared with `python -m python.verify.compare_rtl --case <case>`.
cd [file normalize [file join [file dirname [info script]] .. ..]]
file mkdir data/rtl_output/qam64_bw100_L16_base_cordic
if {[file exists work]} { vdel -all }
vlib work
vmap work work
vlog -sv -work work +incdir+. +define+TOP_WRAPPER=dsp_top_baseline -f rtl/filelist.f tb/tb_dsp_top.sv
vsim -c -voptargs=+acc work.tb_dsp_top \
     +CASE=qam64_bw100_L16_base_cordic +N_IN=4096 +N_OUT=65536 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0
run -all
quit -f
