// rtl/top/dsp_top_exp_hbf_balanced_lvlopt_rt.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : "Hybrid + precision" rung of the Experiment F ladder and the like-for-like Tier 1 /
//             Tier 2 partner of the baseline on the 12 L* cases (design 8 wrapper table): dsp_top
//             with the hybrid LUT-CORDIC at the OPT point (OPT_LUT_ADDR_W, OPT_ITER_H; I0 and
//             KINV_H from hybrid_points_pkg at that point; LUT hex chosen by angle_lut from
//             LUT_ADDR_W), the OPT_* width profile and the interpolation factor from
//             interp_sel_port (INTERP_SEL_SOURCE 1).
// Parameters: none (configuration fixed by localparams, exposed for tb_dsp_top).
// Ports     : identical to dsp_top.
// Latency   : in_valid -> iq_valid 7 / 10 / 18 / 18 (L 4 / 8 / 16 / 32); out_valid = iq + ITER_H + 26.
// Mirrors   : run_chain on the qam64_*_L*_opt_hybrid[_m<mode>] cases (regression groups b, d2).
// ---------------------------------------------------------------------------------------------
module dsp_top_exp_hbf_balanced_lvlopt_rt (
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

  localparam int USE_HYBRID_CORDIC = 1;
  localparam int INTERP_SEL_SOURCE = 1;
  localparam int FIXED_INTERP_SEL  = 2;   // unused by source 1
  localparam int LUT_ADDR_W = OPT_LUT_ADDR_W;
  localparam int ITER_H     = OPT_ITER_H;
  localparam int I0         = hybrid_points_pkg::i0_of(LUT_ADDR_W, ITER_H);
  localparam logic [15:0] KINV_H = hybrid_points_pkg::kinv_h_of(LUT_ADDR_W, ITER_H);

  dsp_top #(
    .USE_HYBRID_CORDIC(USE_HYBRID_CORDIC), .INTERP_SEL_SOURCE(INTERP_SEL_SOURCE), .FIXED_INTERP_SEL(FIXED_INTERP_SEL),
    .HBF1_W(OPT_HBF1_W), .HBF2_W(OPT_HBF2_W), .HBF3_W(OPT_HBF3_W), .CIC_IN_W(OPT_CIC_IN_W),
    .CORDIC_W(OPT_CORDIC_W), .ANG_W(OPT_ANG_W),
    .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H)
  ) u_core (
    .clk, .rst_n, .in_valid, .i_in, .q_in, .mode_sel, .mod_sel, .bw_sel, .quality_profile, .interp_sel_port,
    .iq_valid, .iq_i_out, .iq_q_out, .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
    .level_out, .interp_sel_out, .sel_fallback, .sat_flags
  );
endmodule

