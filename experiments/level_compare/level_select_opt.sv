// rtl/scs/level_select.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Multilevel-outphasing level selection (design 5.3). For the magnitude A (UQ1.(W-1))
//                 k = floor((A*N_LEVELS + 2^(W-1) - 1) / 2^(W-1))      (= ceil(A*N), 0 iff A = 0)
//                 k = N_LEVELS when force_top (mode 2, plain outphasing)
//                 t = min(2^(W-1), rnd_shr(A * RCP[k], W-1))           (UQ1.(W-1), 1.0 = 2^(W-1))
//                 RCP[k] = floor((N_LEVELS*2^W + k) / (2k)) == round(N_LEVELS*2^(W-1)/k)
//             computed as a constant multiply from the packed localparam RCP (entries of
//             RCP_W = W + clog2(N_LEVELS) bits built by dsp_common_pkg::rcp_of, RCP[0] unused).
//             k = 0 forces t = 2^(W-1) (theta ~ 0). The min clamp fires only when rounding pushes
//             A*N/k above 1.0 and is reported on the sticky sat_flag_lvl.
//             Precondition (owner: the CORDIC magnitude stage, sat_u(., W-1)): mag_in <= 2^(W-1)-1,
//             which guarantees k <= N_LEVELS and therefore no LVL_W wrap; no second clamp here.
// Parameters: W (CORDIC_W), N_LEVELS (1..7), LVL_W = clog2(N_LEVELS+1).
// Ports     : clk, rst_n, in_valid, force_top, mag_in[W-1:0] (UQ1.(W-1), MSB 0), out_valid,
//             sat_flag_lvl (sticky), level_out[LVL_W-1:0], t_out[W-1:0] (UQ1.(W-1)).
// Latency   : 1 cycle (single output register).
// Mirrors   : python/scs/scs_model.py::level_select / level_select_scalar (also op 6 of
//             tb_dsp_common / quantizer --emit-vectors).
// ---------------------------------------------------------------------------------------------
module level_select_opt #(
  parameter int W = 16,
  parameter int N_LEVELS = 4,
  parameter int LVL_W = $clog2(N_LEVELS + 1)
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             in_valid,
  input  logic             force_top,
  input  logic [W-1:0]     mag_in,
  output logic             out_valid,
  output logic             sat_flag_lvl,
  output logic [LVL_W-1:0] level_out,
  output logic [W-1:0]     t_out
);
  import dsp_common_pkg::*;

  localparam int RCP_W = W + $clog2(N_LEVELS);          // RCP[1] = N*2^(W-1) is the widest entry

`ifndef SYNTHESIS
  initial begin
    if (N_LEVELS < 1 || N_LEVELS > 7) $fatal(1, "level_select: N_LEVELS %0d outside 1..7", N_LEVELS);
    if (W < 8 || W > 16) $fatal(1, "level_select: W %0d outside 8..16", W);
  end
`endif

  // packed reciprocal table, entry k at [k*RCP_W +: RCP_W]; built by a constant function
  function automatic logic [(N_LEVELS+1)*RCP_W-1:0] build_rcp();
    logic [(N_LEVELS+1)*RCP_W-1:0] t;
    t = '0;
    for (int k = 1; k <= N_LEVELS; k++) t[k*RCP_W +: RCP_W] = RCP_W'(rcp_of(k, W, N_LEVELS));
    return t;
  endfunction
  localparam logic [(N_LEVELS+1)*RCP_W-1:0] RCP = build_rcp();

  localparam logic signed [63:0] ONE = 64'sd1 <<< (W - 1);

  // ---------------------------------------------------------------- combinational level + t
  logic signed [63:0] a_s, k_num, k_s, t_c;
  logic [32:0] prod_u; logic signed [63:0] prod, t_raw;
  logic [LVL_W-1:0]   k_c;
  logic [RCP_W-1:0]   rcp_k;
  logic               sat_c;

  always_comb begin
    a_s   = $signed({{(64-W){1'b0}}, mag_in});
    k_num = a_s * N_LEVELS + ONE - 64'sd1;
    k_s   = force_top ? 64'(N_LEVELS) : (k_num >>> (W - 1));
    k_c   = LVL_W'(k_s);
    rcp_k = RCP[k_c*RCP_W +: RCP_W];
    prod_u = {17'b0,mag_in} * {15'b0,rcp_k};
    prod = $signed({31'b0,prod_u});
    t_raw = rnd_shr(prod, W - 1);
    if (k_c == '0) begin
      t_c   = ONE;
      sat_c = 1'b0;
    end else begin
      t_c   = (t_raw > ONE) ? ONE : t_raw;
      sat_c = (t_raw > ONE);
    end
  end

  // ---------------------------------------------------------------- output register
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid    <= 1'b0;
      sat_flag_lvl <= 1'b0;
      level_out    <= '0;
      t_out        <= '0;
    end else begin
      out_valid <= in_valid;
      if (in_valid) begin
        level_out <= k_c;
        t_out     <= t_c[W-1:0];
        if (sat_c) sat_flag_lvl <= 1'b1;
      end
    end
  end
endmodule



