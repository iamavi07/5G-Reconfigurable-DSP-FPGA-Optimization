// rtl/common/dsp_common_pkg.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : The ONE fixed-point contract of the design (design 2.4, 5.3, D9). Every width
//             reduction in the RTL goes through these functions: round-half-up (rnd_shr) then
//             saturate (sat_s / sat_u). resize_q chooses the exact left-shift arm or the
//             rnd_shr + sat_s arm on the sign of its (elaboration-constant) width difference, so
//             rnd_shr never receives a negative count. clz feeds the hybrid CORDIC normalizer and
//             rcp_of is the integer reciprocal constant of level_select (design 5.3).
// Parameters: none (package). All functions work on 64-bit signed values so one definition
//             serves every width 8..16 of the precision sweep; callers narrow the result with a
//             size cast (W'(...)) after saturating, which is lossless by construction.
// Ports     : none (package).
// Latency   : combinational functions.
// Mirrors   : python/fixed_point/quantizer.py (rnd_shr, sat_s, sat_u, resize_q, clz, rcp) —
//             bit-exact; directed vectors tb/tb_dsp_common.sv <-> quantizer --emit-vectors.
// ---------------------------------------------------------------------------------------------
package dsp_common_pkg;

  // Round-half-up arithmetic right shift: floor((x + 2^(s-1)) / 2^s) for s >= 1, x for s == 0.
  // s < 0 is a usage error (simulation-only $fatal); every left-shift site chooses its arm
  // explicitly on an elaboration constant.
  function automatic logic signed [63:0] rnd_shr(input logic signed [63:0] x, input int s);
`ifndef SYNTHESIS
    if (s < 0) $fatal(1, "dsp_common_pkg::rnd_shr: negative shift count %0d", s);
`endif
    if (s == 0) return x;
    return (x + (64'sd1 <<< (s - 1))) >>> s;
  endfunction

  // Signed saturation to a W-bit two's-complement range [-2^(W-1), 2^(W-1)-1].
  function automatic logic signed [63:0] sat_s(input int W, input logic signed [63:0] v);
    logic signed [63:0] hi, lo;
    hi = (64'sd1 <<< (W - 1)) - 64'sd1;
    lo = -(64'sd1 <<< (W - 1));
    if (v > hi) return hi;
    if (v < lo) return lo;
    return v;
  endfunction

  // Unsigned saturation to the N-bit CEILING [0, 2^N - 1] (N = bits of the ceiling, not of
  // the port: the magnitude uses sat_u(W-1, .) into a W-bit port, design 2.4).
  function automatic logic signed [63:0] sat_u(input int N, input logic signed [63:0] v);
    logic signed [63:0] hi;
    hi = (64'sd1 <<< N) - 64'sd1;
    if (v < 64'sd0) return 64'sd0;
    if (v > hi) return hi;
    return v;
  endfunction

  // Q1.(W_in-1) -> Q1.(W_out-1): exact left shift when widening, rnd_shr + sat_s when narrowing.
  function automatic logic signed [63:0] resize_q(input logic signed [63:0] x, input int W_in,
                                                  input int W_out);
    if (W_out >= W_in) return x <<< (W_out - W_in);
    return sat_s(W_out, rnd_shr(x, W_in - W_out));
  endfunction

  // True when resize_q(x, W_in, W_out) would saturate (never when widening).
  function automatic logic resize_q_sat(input logic signed [63:0] x, input int W_in, input int W_out);
    logic signed [63:0] r;
    if (W_out >= W_in) return 1'b0;
    r = rnd_shr(x, W_in - W_out);
    return (sat_s(W_out, r) != r);
  endfunction

  // Count leading zeros of the low W bits of x (returns W for x == 0).
  function automatic int clz(input int W, input logic [63:0] x);
    int n;
    n = W;
    for (int b = 0; b < W; b++) begin
      if (x[b]) n = W - 1 - b;
    end
    return n;
  endfunction

  // Integer reciprocal constant of level_select (design 5.3):
  // RCP[k] = floor((N * 2^W + k) / (2k)) == round(N * 2^(W-1) / k), k >= 1.
  function automatic logic signed [63:0] rcp_of(input int k, input int W, input int N);
    logic signed [63:0] num;
    num = (64'sd1 <<< W) * N + k;
    return num / (2 * k);
  endfunction

endpackage
