onerror {resume}
quietly set dataset_list [list dsp_top_exp_opt_hybrid_rt sim proposed_dsp]
if {[catch {datasetcheck $dataset_list}]} {abort}
quietly WaveActivateNextPane {} 0
add wave -noupdate -divider {INTERPOLATOR CLOCK AND RESET}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/clk
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/rst_n
add wave -noupdate -divider {INTERPOLATOR INPUT}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/in_valid
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/i_in
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/q_in
add wave -noupdate -divider {INTERPOLATION CONTROL}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/interp_sel
add wave -noupdate -divider {INTERPOLATOR OUTPUT}
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/out_valid
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/i_out
add wave -noupdate dsp_top_exp_opt_hybrid_rt:/tb_dsp_top/dut/u_core/u_interp/q_out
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
WaveRestoreZoom {668 ns} {670 ns}
