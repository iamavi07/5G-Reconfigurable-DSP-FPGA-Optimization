# tb/modelsim/tb_hbf.do -- Questa/ModelSim mirror of `tb/run_iverilog.sh tb_hbf - qam64_bw100_L16_base_cordic`.
# UNTESTED HERE: no Questa/ModelSim installation is available on the development machine
# (iverilog is the verified flow); this script is provided for the FPGA lab and may need
# adjustment to the local vsim version.
#
# Run from the project root:   vsim -c -do tb/modelsim/tb_hbf.do
# Compile-time parameters go through vsim -G (the iverilog -P equivalent); run-time control is the
# meta.plusargs line of the case (data/python_output/qam64_bw100_L16_base_cordic/meta.plusargs), copied below
# because a .do script cannot expand $(cat ...). Regenerate it if the golden set changes.
# Input read by the testbench: data/input/<case>_iq.hex (STAGE 1) / data/python_output/<case>/hbf<STAGE-1>.hex
cd [file normalize [file join [file dirname [info script]] .. ..]]
file mkdir data/rtl_output/qam64_bw100_L16_base_cordic
if {[file exists work]} { vdel -all }
vlib work
vmap work work
# Packages first, then modules (rtl/filelist.f), then the testbench. +define+TOP_WRAPPER is unused by
# unit testbenches (tb_dsp_top of FEAT-004 selects the wrapper with it).
vlog -sv -work work +incdir+. -f rtl/filelist.f tb/tb_hbf.sv
vsim -c -voptargs=+acc work.tb_hbf -GSTAGE=1 -GUSE_OPT=0 \
     +CASE=qam64_bw100_L16_base_cordic +N_IN=4096 +N_OUT=65536 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0
run -all
quit -f
