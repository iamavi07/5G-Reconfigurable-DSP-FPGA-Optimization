// rtl/top/dsp_top_baseline_rt.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Baseline FAIRNESS variant (design 8 wrapper table): dsp_top with the plain CORDIC
//             (USE_HYBRID_CORDIC 0, ITER = BASE_ITER), the BASE_* width profile and the
//             interpolation factor taken from the interp_sel_port input (INTERP_SEL_SOURCE 1).
//             Its difference to dsp_top_baseline is the cost of a runtime-selectable chain without
//             any of the three contributions; it is also rung 0 of the Experiment F ladder.
// Parameters: none (configuration fixed by localparams, exposed for tb_dsp_top).
// Ports     : identical to dsp_top.
// Latency   : in_valid -> iq_valid 7 / 10 / 18 / 18 (L 4 / 8 / 16 / 32); out_valid = iq + 37.
// Mirrors   : run_chain on the qam64_*_L{4,8,32}_base_cordic cases (regression group a).
// ---------------------------------------------------------------------------------------------
module dsp_top_baseline_rt (
  input  logic               clk,
  input  logic               rst_n,
  input  logic               in_valid,
  input  logic signed [15:0] i_in,
  input  logic signed [15:0] q_in,
  input  logic [1:0]         mode_sel,
  input  logic [1:0]         mod_sel,
  input  logic [1:0]         bw_sel,
  input  logic [1:0]         quality_profile,
  input  logic [1:0]         interp_sel_port,
  output logic               iq_valid,
  output logic [15:0]        iq_i_out,
  output logic [15:0]        iq_q_out,
  output logic               out_valid,
  output logic [6:0]         amp_out,
  output logic [6:0]         phase_out,
  output logic [6:0]         theta_out,
  output logic [6:0]         phase1_out,
  output logic [6:0]         phase2_out,
  output logic [2:0]         level_out,
  output logic [1:0]         interp_sel_out,
  output logic               sel_fallback,
  output logic [5:0]         sat_flags
);
  import precision_config_pkg::*;

  localparam int USE_HYBRID_CORDIC = 0;
  localparam int INTERP_SEL_SOURCE = 1;
  localparam int FIXED_INTERP_SEL  = 2;   // unused by source 1

  dsp_top #(
    .USE_HYBRID_CORDIC(USE_HYBRID_CORDIC), .INTERP_SEL_SOURCE(INTERP_SEL_SOURCE), .FIXED_INTERP_SEL(FIXED_INTERP_SEL),
    .HBF1_W(BASE_HBF1_W), .HBF2_W(BASE_HBF2_W), .HBF3_W(BASE_HBF3_W), .CIC_IN_W(BASE_CIC_IN_W),
    .CORDIC_W(BASE_CORDIC_W), .ANG_W(BASE_ANG_W), .ITER(BASE_ITER)
  ) u_core (
    .clk, .rst_n, .in_valid, .i_in, .q_in, .mode_sel, .mod_sel, .bw_sel, .quality_profile, .interp_sel_port,
    .iq_valid, .iq_i_out, .iq_q_out, .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
    .level_out, .interp_sel_out, .sel_fallback, .sat_flags
  );
endmodule
