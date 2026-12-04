# ModelSim script (NOT tested by the author): run from the project root with
#   vsim -c -do selfcheck_demo/sim/run_modelsim.do
# Change +SW=... below (3 hex digits, e.g. 007 = SW2 on + mode 3).
vlib work_selfcheck
vmap work work_selfcheck
vlog -sv -f selfcheck_demo/sim/files.f selfcheck_demo/tb/tb_selfcheck.sv
vsim -c work.tb_selfcheck +SW=007 +TAG=Q1_mode3
run -all
quit -f
