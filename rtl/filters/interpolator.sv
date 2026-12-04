// rtl/filters/interpolator.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Reconfigurable interpolation chain (design 4.1, 4.5; D6, D8). Two identical
//             channels (I, Q): HBF1 (x2) -> HBF2 (x2) -> HBF3 (x2) -> ONE standalone
//             resize_q(HBF3_W -> CIC_IN_W) -> CIC (xR). The width-conversion placement is pinned:
//               i_in (16) -> hbf.W_IN 16 / W_OUT HBF1_W      (1 rounding, inside HBF1)
//               HBF1_W -> hbf.W_IN HBF1_W / W_OUT HBF2_W      (1 rounding, inside HBF2)
//               HBF2_W -> hbf.W_IN HBF2_W / W_OUT HBF3_W      (1 rounding, inside HBF3)
//               HBF3_W -> CIC_IN_W  standalone resize_q       (1 rounding when narrowing)
//               cic.W_IN CIC_IN_W / cic.W_OUT OUT_W           (normalizer: 1 rounding when s >= 0)
//             Output mux (registered, 1 clk): interp_sel 0 (L = 4)  resize_q(HBF2 tap, HBF2_W -> OUT_W)
//                                             interp_sel 1 (L = 8)  resize_q(HBF3 tap, HBF3_W -> OUT_W)
//                                             interp_sel 2/3 (L = 16/32) CIC tap unchanged.
//             Bypassed stages have in_valid gated to 0: HBF3 by interp_sel != 0, CIC by interp_sel[1].
//             cic.r_sel = interp_sel[0] (D6; meaningful only when interp_sel[1]).
// Parameters: HBF1_W, HBF2_W, HBF3_W, CIC_IN_W, OUT_W (= CORDIC_W), COEF_W, P_IN (32: input period
//             in clocks; HBF HALF_PERIODs are P_IN/2, P_IN/4, P_IN/8 and the CIC IN_PERIOD is P_IN/8).
// Ports     : clk, rst_n, interp_sel[1:0], in_valid, i_in[15:0], q_in[15:0], out_valid,
//             i_out[OUT_W-1:0], q_out[OUT_W-1:0], sat_flags[3:0] sticky, I|Q ORed:
//             [0] HBF1, [1] HBF2, [2] HBF3, [3] CIC | pre-CIC resize_q (only when interp_sel[1]
//             & hbf3_out_valid, D8) | output-mux resize_q (L = 4/8 taps only).
// Latency   : first in_valid -> first out_valid: L = 4: 3+3+1 = 7; L = 8: 3+3+3+1 = 10;
//             L = 16/32: 3+3+3+8+1 = 18 (design 3.3). Output cadence 32/L cycles.
// Mirrors   : python/filters/interpolation_model.py::InterpolatorFixed (stage files hbf1, hbf2,
//             hbf3, cic_in, cic, interp are recorded at exactly these widths).
// ---------------------------------------------------------------------------------------------
module interpolator #(
  parameter int HBF1_W = 16,
  parameter int HBF2_W = 16,
  parameter int HBF3_W = 16,
  parameter int CIC_IN_W = 16,
  parameter int OUT_W = 16,
  parameter int COEF_W = hbf_coeffs_pkg::COEF_W,
  parameter int P_IN = 32
) (
  input  logic                    clk,
  input  logic                    rst_n,
  input  logic [1:0]              interp_sel,
  input  logic                    in_valid,
  input  logic signed [15:0]      i_in,
  input  logic signed [15:0]      q_in,
  output logic                    out_valid,
  output logic signed [OUT_W-1:0] i_out,
  output logic signed [OUT_W-1:0] q_out,
  output logic [3:0]              sat_flags
);
  import dsp_common_pkg::*;
  import hbf_coeffs_pkg::*;

  localparam int HP1 = P_IN / 2, HP2 = P_IN / 4, HP3 = P_IN / 8;
  localparam int CIC_PERIOD = P_IN / 8;

`ifndef SYNTHESIS
  initial begin
    if (P_IN % 32 != 0) $fatal(1, "interpolator: P_IN (%0d) must be a multiple of 32", P_IN);
  end
`endif

  // ---------------------------------------------------------------- HBF chain (I and Q)
  logic                     hbf1_ov [0:1], hbf2_ov [0:1], hbf3_ov [0:1], cic_ov [0:1];
  logic signed [HBF1_W-1:0] hbf1_d [0:1];
  logic signed [HBF2_W-1:0] hbf2_d [0:1];
  logic signed [HBF3_W-1:0] hbf3_d [0:1];
  logic signed [CIC_IN_W-1:0] cic_in_d [0:1];
  logic signed [OUT_W-1:0]  cic_d [0:1];
  logic                     hbf1_sf [0:1], hbf2_sf [0:1], hbf3_sf [0:1], cic_sf [0:1];
  logic                     pre_sat [0:1];
  logic signed [15:0]       din [0:1];
  logic                     hbf3_in_valid, cic_in_valid;

  assign din[0] = i_in;
  assign din[1] = q_in;
  assign hbf3_in_valid = hbf2_ov[0] && (interp_sel != 2'd0);
  assign cic_in_valid  = hbf3_ov[0] && interp_sel[1];

  generate
    genvar ch;
  for (ch = 0; ch < 2; ch = ch + 1) begin : g_ch
      hbf #(.W_IN(16), .W_OUT(HBF1_W), .COEF_W(COEF_W), .NTAPS(HBF1_NTAPS), .K(HBF1_K),
            .COEFFS(HBF1_COEFFS), .HALF_PERIOD(HP1))
        u_hbf1 (.clk, .rst_n, .in_valid(in_valid), .din(din[ch]),
                .out_valid(hbf1_ov[ch]), .dout(hbf1_d[ch]), .sat_flag(hbf1_sf[ch]));
      hbf #(.W_IN(HBF1_W), .W_OUT(HBF2_W), .COEF_W(COEF_W), .NTAPS(HBF2_NTAPS), .K(HBF2_K),
            .COEFFS(HBF2_COEFFS), .HALF_PERIOD(HP2))
        u_hbf2 (.clk, .rst_n, .in_valid(hbf1_ov[ch]), .din(hbf1_d[ch]),
                .out_valid(hbf2_ov[ch]), .dout(hbf2_d[ch]), .sat_flag(hbf2_sf[ch]));
      hbf #(.W_IN(HBF2_W), .W_OUT(HBF3_W), .COEF_W(COEF_W), .NTAPS(HBF3_NTAPS), .K(HBF3_K),
            .COEFFS(HBF3_COEFFS), .HALF_PERIOD(HP3))
        u_hbf3 (.clk, .rst_n, .in_valid(hbf3_in_valid), .din(hbf2_d[ch]),
                .out_valid(hbf3_ov[ch]), .dout(hbf3_d[ch]), .sat_flag(hbf3_sf[ch]));

      // the one standalone pre-CIC resize (combinational, 0 clk)
      assign cic_in_d[ch] = CIC_IN_W'(resize_q(hbf3_d[ch], HBF3_W, CIC_IN_W));
      assign pre_sat[ch]  = resize_q_sat(hbf3_d[ch], HBF3_W, CIC_IN_W);

      cic #(.W_IN(CIC_IN_W), .W_OUT(OUT_W), .IN_PERIOD(CIC_PERIOD))
        u_cic (.clk, .rst_n, .r_sel(interp_sel[0]), .in_valid(cic_in_valid), .din(cic_in_d[ch]),
               .out_valid(cic_ov[ch]), .dout(cic_d[ch]), .sat_flag(cic_sf[ch]));
    end
  endgenerate

  // ---------------------------------------------------------------- registered output mux
  logic signed [63:0] mux_i, mux_q;
  logic               mux_valid, mux_sat;

  always_comb begin
    mux_valid = 1'b0;
    mux_i = '0;
    mux_q = '0;
    mux_sat = 1'b0;
    case (interp_sel)
      2'd0: begin
        mux_valid = hbf2_ov[0];
        mux_i = resize_q(hbf2_d[0], HBF2_W, OUT_W);
        mux_q = resize_q(hbf2_d[1], HBF2_W, OUT_W);
        mux_sat = hbf2_ov[0] && (resize_q_sat(hbf2_d[0], HBF2_W, OUT_W) || resize_q_sat(hbf2_d[1], HBF2_W, OUT_W));
      end
      2'd1: begin
        mux_valid = hbf3_ov[0];
        mux_i = resize_q(hbf3_d[0], HBF3_W, OUT_W);
        mux_q = resize_q(hbf3_d[1], HBF3_W, OUT_W);
        mux_sat = hbf3_ov[0] && (resize_q_sat(hbf3_d[0], HBF3_W, OUT_W) || resize_q_sat(hbf3_d[1], HBF3_W, OUT_W));
      end
      default: begin
        mux_valid = cic_ov[0];
        mux_i = cic_d[0];
        mux_q = cic_d[1];
      end
    endcase
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0;
      i_out     <= '0;
      q_out     <= '0;
      sat_flags <= '0;
    end else begin
      out_valid <= mux_valid;
      if (mux_valid) begin
        i_out <= OUT_W'(mux_i);
        q_out <= OUT_W'(mux_q);
      end
      sat_flags[0] <= sat_flags[0] | hbf1_sf[0] | hbf1_sf[1];
      sat_flags[1] <= sat_flags[1] | hbf2_sf[0] | hbf2_sf[1];
      sat_flags[2] <= sat_flags[2] | hbf3_sf[0] | hbf3_sf[1];
      sat_flags[3] <= sat_flags[3] | cic_sf[0] | cic_sf[1] | mux_sat |
                      (interp_sel[1] && hbf3_ov[0] && (pre_sat[0] || pre_sat[1]));   // D8
    end
  end
endmodule
