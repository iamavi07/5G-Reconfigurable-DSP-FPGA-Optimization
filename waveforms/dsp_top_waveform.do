onerror {resume}
quietly set dataset_list [list dsp_top_exp_opt_hybrid_rt sim proposed_dsp]
if {[catch {datasetcheck $dataset_list}]} {abort}
quietly WaveActivateNextPane {} 0
add wave -noupdate -divider {CLOCK AND RESET}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/clk
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/rst_n
add wave -noupdate -divider {INPUT DATA}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/in_valid
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/i_in
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/q_in
add wave -noupdate -divider {INTERPOLATOR OUTPUT}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/iq_valid
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/iq_i_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/iq_q_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/interp_sel_out
add wave -noupdate -divider {FINAL DSP OUTPUT}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/out_valid
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/amp_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/phase_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/level_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/sat_flags
TreeUpdate [SetDefaultTree]
WaveRestoreCursors {{Cursor 1} {0 ps} 0}
quietly wave cursor active 0
configure wave -namecolwidth 300
configure wave -valuecolwidth 120
configure wave -justifyvalue left
configure wave -signalnamewidth 0
configure wave -snapdistance 10
configure wave -datasetprefix 0
configure wave -rowmargin 4
configure wave -childrowmargin 2
configure wave -gridoffset 0
configure wave -gridperiod 1
configure wave -griddelta 40
configure wave -timeline 0
configure wave -timelineunits ps
update
WaveRestoreZoom {660 ns} {680 ns}
