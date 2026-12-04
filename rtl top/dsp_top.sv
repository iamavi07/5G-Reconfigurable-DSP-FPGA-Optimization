// rtl/top/dsp_top.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : The ONE parameterized core of the reconfigurable 5G DSP transmitter front end
//             (design 8, 3.1, 3.2). interpolator (HBF1 -> HBF2 -> HBF3 -> resize -> CIC, L in
//             {4, 8, 16, 32}) -> SCS (scs_baseline with a plain CORDIC or scs_optimized with the
//             hybrid LUT-CORDIC) with the interpolation factor taken from one of three sources:
//               INTERP_SEL_SOURCE 0  constant FIXED_INTERP_SEL      (dsp_top_baseline, fixed-L tops)
//               INTERP_SEL_SOURCE 1  interp_sel_port                (_rt wrappers)
//               INTERP_SEL_SOURCE 2  interpolation_selector         (dsp_top_proposed)
//             interp_sel_q is registered every clock (reset value 2'd2 = L 16, D6) with no flush
//             detection: changing the selection while samples are in flight produces a transient
//             of at most the pipeline latency and is NOT supported (the testbench resets between
//             cases). interp_sel_out is the registered value actually driving the interpolator;
//             sel_fallback is 0 for sources 0 and 1.
//             INTERFACE REQUIREMENT: in_valid is asserted exactly once every P_IN = 32 cycles for
//             every L (checked inside hbf.sv / cic.sv under `ifndef SYNTHESIS). Output cadence
//             is one sample every 32/L cycles.
//             Two output strobes, no alignment delay line: iq_valid is the interpolator's
//             out_valid and iq_i_out/iq_q_out are its OUT_W-bit output left-aligned to 16 bits
//             (<< (16 - OUT_W)); out_valid and the 44-bit SCS field set follow SCS_LATENCY cycles
//             later (37 baseline, ITER_H + 26 optimized).
//             sat_flags (sticky, cleared by reset): [0] HBF1, [1] HBF2, [2] HBF3, [3] CIC |
//             interpolator resize saturation, [4] sat_flag_mag, [5] sat_flag_lvl.
//             Elaboration checks (`ifndef SYNTHESIS): OUT_W <= 16, N_LEVELS <= 7 (fixed 3-bit
//             level_out), ACOS_GATE_OK[acos_gate_idx(CORDIC_W, ANG_W)] == 1 (acos accuracy gate).
// Parameters: USE_HYBRID_CORDIC (0/1), INTERP_SEL_SOURCE (0/1/2), FIXED_INTERP_SEL (2),
//             HBF1_W, HBF2_W, HBF3_W, CIC_IN_W, CORDIC_W (= interpolator OUT_W), ANG_W, ITER
//             (plain CORDIC), LUT_ADDR_W, ITER_H, I0, KINV_H, LUT_FILE (hybrid point), N_LEVELS,
//             P_IN (32).
// Ports     : clk, rst_n, in_valid, i_in[15:0], q_in[15:0] (Q1.15), mode_sel[1:0], mod_sel[1:0],
//             bw_sel[1:0], quality_profile[1:0], interp_sel_port[1:0], iq_valid, iq_i_out[15:0],
//             iq_q_out[15:0], out_valid, amp_out[6:0], phase_out[6:0], theta_out[6:0],
//             phase1_out[6:0], phase2_out[6:0], level_out[2:0] (LVL_W-bit level zero-extended),
//             interp_sel_out[1:0], sel_fallback, sat_flags[5:0].
// Latency   : in_valid -> iq_valid: interpolator latency (7 / 10 / 18 / 18 for L 4 / 8 / 16 / 32);
//             in_valid -> out_valid: + SCS latency (L 16: 55 baseline, ITER_H + 44 optimized).
// Mirrors   : python/fixed_point/fixed_point_model.py::run_chain (stages top, top_iq, top_sel).
// ---------------------------------------------------------------------------------------------
module dsp_top #(
  parameter int USE_HYBRID_CORDIC = 0,
  parameter int INTERP_SEL_SOURCE = 0,
  parameter int FIXED_INTERP_SEL  = 2,
  parameter int HBF1_W   = 16,
  parameter int HBF2_W   = 16,
  parameter int HBF3_W   = 16,
  parameter int CIC_IN_W = 16,
  parameter int CORDIC_W = 16,
  parameter int ANG_W    = 16,
  parameter int ITER     = 15,
  parameter int LUT_ADDR_W = 8,
  parameter int ITER_H   = 8,
  parameter int I0       = 5,
  parameter logic [15:0] KINV_H = 16'd32747,
  parameter LUT_FILE = "auto",   // untyped: see hybrid_cordic.sv
  parameter int N_LEVELS = 4,
  parameter int P_IN     = 32
) (
  input  logic              clk,
  input  logic              rst_n,
  input  logic              in_valid,
  input  logic signed [15:0] i_in,
  input  logic signed [15:0] q_in,
  input  logic [1:0]        mode_sel,
  input  logic [1:0]        mod_sel,
  input  logic [1:0]        bw_sel,
  input  logic [1:0]        quality_profile,
  input  logic [1:0]        interp_sel_port,
  output logic              iq_valid,
  output logic [15:0]       iq_i_out,
  output logic [15:0]       iq_q_out,
  output logic              out_valid,
  output logic [6:0]        amp_out,
  output logic [6:0]        phase_out,
  output logic [6:0]        theta_out,
  output logic [6:0]        phase1_out,
  output logic [6:0]        phase2_out,
  output logic [2:0]        level_out,
  output logic [1:0]        interp_sel_out,
  output logic              sel_fallback,
  output logic [5:0]        sat_flags
);
  localparam int OUT_W = CORDIC_W;
  localparam int LVL_W = $clog2(N_LEVELS + 1);

`ifndef SYNTHESIS
  initial begin
    if (OUT_W > 16) $fatal(1, "dsp_top: OUT_W = CORDIC_W = %0d > 16 (iq_*_out are 16-bit ports)", OUT_W);
    if (N_LEVELS > 7 || N_LEVELS < 1) $fatal(1, "dsp_top: N_LEVELS = %0d outside 1..7 (level_out is 3 bits)", N_LEVELS);
    if (INTERP_SEL_SOURCE < 0 || INTERP_SEL_SOURCE > 2) $fatal(1, "dsp_top: INTERP_SEL_SOURCE = %0d outside 0..2", INTERP_SEL_SOURCE);
    if (cordic_tables_pkg::ACOS_GATE_OK[cordic_tables_pkg::acos_gate_idx(CORDIC_W, ANG_W)] == 1'b0)
      $fatal(1, "dsp_top: acos gate fails at (CORDIC_W, ANG_W) = (%0d, %0d): pi/128 accuracy not met", CORDIC_W, ANG_W);
  end
`endif

  // ---------------------------------------------------------------- interpolation factor source
  logic [1:0] interp_sel_src, interp_sel_q;
  logic       fb_src, fb_q;

  generate
    if (INTERP_SEL_SOURCE == 2) begin : g_sel
      logic sel_valid_unused;
      interpolation_selector u_sel (.clk, .rst_n, .mod_sel, .bw_sel, .quality_profile,
                                    .interp_sel(interp_sel_src), .sel_valid(sel_valid_unused),
                                    .sel_fallback(fb_src));
    end else if (INTERP_SEL_SOURCE == 1) begin : g_sel
      assign interp_sel_src = interp_sel_port;
      assign fb_src = 1'b0;
    end else begin : g_sel
      assign interp_sel_src = 2'(FIXED_INTERP_SEL);
      assign fb_src = 1'b0;
    end
  endgenerate

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      interp_sel_q <= 2'd2;          // D6: L = 16 after reset
      fb_q         <= 1'b0;
    end else begin
      interp_sel_q <= interp_sel_src;
      fb_q         <= fb_src;
    end
  end

  assign interp_sel_out = interp_sel_q;
  assign sel_fallback   = fb_q;

  // ---------------------------------------------------------------- interpolator
  logic                    ip_valid;
  logic signed [OUT_W-1:0] ip_i, ip_q;
  logic [3:0]              ip_sat;

  interpolator #(.HBF1_W(HBF1_W), .HBF2_W(HBF2_W), .HBF3_W(HBF3_W), .CIC_IN_W(CIC_IN_W),
                 .OUT_W(OUT_W), .P_IN(P_IN))
    u_interp (.clk, .rst_n, .interp_sel(interp_sel_q), .in_valid, .i_in, .q_in,
              .out_valid(ip_valid), .i_out(ip_i), .q_out(ip_q), .sat_flags(ip_sat));

  // wire-level test hook: left-aligned interpolator output, strobed by its own out_valid
  assign iq_valid = ip_valid;
  assign iq_i_out = 16'(ip_i) << (16 - OUT_W);
  assign iq_q_out = 16'(ip_q) << (16 - OUT_W);

  // ---------------------------------------------------------------- SCS
  logic [LVL_W-1:0] scs_level;
  logic             sat_mag, sat_lvl;

  generate
    if (USE_HYBRID_CORDIC) begin : g_scs
      scs_optimized #(.W(CORDIC_W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0),
                      .KINV_H(KINV_H), .LUT_FILE(LUT_FILE), .N_LEVELS(N_LEVELS), .LVL_W(LVL_W))
        u_scs (.clk, .rst_n, .mode_sel, .in_valid(ip_valid), .i_in(ip_i), .q_in(ip_q),
               .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
               .level_out(scs_level), .sat_flag_mag(sat_mag), .sat_flag_lvl(sat_lvl));
    end else begin : g_scs
      scs_baseline #(.W(CORDIC_W), .ANG_W(ANG_W), .ITER(ITER), .N_LEVELS(N_LEVELS), .LVL_W(LVL_W))
        u_scs (.clk, .rst_n, .mode_sel, .in_valid(ip_valid), .i_in(ip_i), .q_in(ip_q),
               .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
               .level_out(scs_level), .sat_flag_mag(sat_mag), .sat_flag_lvl(sat_lvl));
    end
  endgenerate

  assign level_out = 3'(scs_level);
  assign sat_flags = {sat_lvl, sat_mag, ip_sat};
endmodule
