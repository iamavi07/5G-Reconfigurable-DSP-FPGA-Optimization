// rtl/top/dsp_top_baseline.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Paper-inspired BASELINE top (design 8 wrapper table; Quartus revision of the same
//             name): dsp_top with the plain CORDIC (USE_HYBRID_CORDIC 0, ITER = BASE_ITER), the
//             BASE_* width profile and a constant interpolation factor (INTERP_SEL_SOURCE 0,
//             FIXED_INTERP_SEL 2 = L 16). mod_sel / bw_sel / quality_profile / interp_sel_port
//             are accepted for port compatibility and ignored. The configuration localparams are
//             exposed so tb_dsp_top can assert FIXED_INTERP_SEL against the case's +INTERP_SEL.
// Parameters: none (the configuration is fixed by localparams).
// Ports     : identical to dsp_top (clk, rst_n, in_valid, i_in, q_in, mode_sel, mod_sel, bw_sel,
//             quality_profile, interp_sel_port, iq_valid, iq_i_out, iq_q_out, out_valid, amp_out,
//             phase_out, theta_out, phase1_out, phase2_out, level_out, interp_sel_out,
//             sel_fallback, sat_flags).
// Latency   : in_valid -> iq_valid 18, in_valid -> out_valid 18 + 37 = 55 (L 16, design 3.3).
// Mirrors   : run_chain on the qam64_*_L*_base_cordic[_m<mode>] cases (regression groups a, d1).
// ---------------------------------------------------------------------------------------------
module dsp_top_baseline (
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
  localparam int INTERP_SEL_SOURCE = 0;
  localparam int FIXED_INTERP_SEL  = 2;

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
