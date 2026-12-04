# tb/modelsim/tb_scs.do -- Questa/ModelSim mirror of
#   `tb/run_iverilog.sh tb_scs - qam64_bw100_L16_base_cordic -DSCS_VARIANT=scs_baseline`
# (change +define+SCS_VARIANT to scs_optimized and the case to qam64_bw100_L16_opt_hybrid for the
# optimized variant; USE_OPT follows the variant unless forced with -GUSE_OPT=0|1).
# UNTESTED HERE: no Questa/ModelSim installation is available on the development machine
# (iverilog is the verified flow); this script is provided for the FPGA lab and may need
# adjustment to the local vsim version.
#
# Run from the project root:   vsim -c -do tb/modelsim/tb_scs.do
# Compile-time control goes through +define+ / vsim -G (the iverilog -D / -P equivalents); run-time
# control is the meta.plusargs line of the case, copied below because a .do script cannot expand
# $(cat ...). Regenerate it if the golden set changes.
# Input read by the testbench: data/python_output/<case>/interp.hex
cd [file normalize [file join [file dirname [info script]] .. ..]]
file mkdir data/rtl_output/qam64_bw100_L16_base_cordic
if {[file exists work]} { vdel -all }
vlib work
vmap work work
vlog -sv -work work +incdir+. +define+SCS_VARIANT=scs_baseline -f rtl/filelist.f tb/tb_scs.sv
vsim -c -voptargs=+acc work.tb_scs \
     +CASE=qam64_bw100_L16_base_cordic +N_IN=4096 +N_OUT=65536 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0
run -all
quit -f
