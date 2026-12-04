// rtl/filters/hbf.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Half-band interpolate-by-2 FIR (design 4.2, 4.3). For every input sample x[n] it
//             emits the pair (even, odd):
//               y[2n]   = sum_{j=0}^{2K-1} h[2j] x[n-j]   (K constant multipliers via symmetric
//                                                           pre-adds, full-width accumulator, ONE
//                                                           rnd_shr + sat_s at the output)
//               y[2n+1] = resize_q(x[n-(K-1)], W_IN, W_OUT) (centre tap 1.0: pure delay)
//             The odd phase is emitted exactly HALF_PERIOD cycles after the even phase, so with
//             in_valid every 2*HALF_PERIOD cycles the output cadence is uniform.
// Parameters: W_IN, W_OUT      Q1.(W-1) input / output widths
//             COEF_W           coefficient width (16, Q1.15)
//             NTAPS, K         4K-1 taps, K unique non-zero side taps
//             COEFFS           packed K x COEF_W unique taps h[0], h[2], ..., h[2(K-1)] (outermost
//                              first), read as $signed(COEFFS[j*COEF_W +: COEF_W]) (D9)
//             HALF_PERIOD      cycles between even and odd output (16 / 8 / 4 for HBF1/2/3)
// Ports     : clk, rst_n (async low), in_valid, din[W_IN-1:0] (signed), out_valid,
//             dout[W_OUT-1:0] (signed), sat_flag (sticky; even-phase sat_s or odd-phase resize_q)
// Latency   : 3 cycles in_valid -> even-phase out_valid; odd phase HALF_PERIOD cycles later.
// Cadence   : in_valid period must be >= 2*HALF_PERIOD (design 3.1); checked here under
//             `ifndef SYNTHESIS with $fatal (single owner of the check, design 14).
// Mirrors   : python/filters/hbf_model.py::HbfFixed (run() vectorized, step() scalar).
// ---------------------------------------------------------------------------------------------
module hbf #(
  parameter int W_IN = 16,
  parameter int W_OUT = 16,
  parameter int COEF_W = 16,
  parameter int NTAPS = 19,
  parameter int K = 5,
  parameter logic signed [K*COEF_W-1:0] COEFFS = '0,
  parameter int HALF_PERIOD = 16
) (
  input  logic                    clk,
  input  logic                    rst_n,
  input  logic                    in_valid,
  input  logic signed [W_IN-1:0]  din,
  output logic                    out_valid,
  output logic signed [W_OUT-1:0] dout,
  output logic                    sat_flag
);
  import dsp_common_pkg::*;

  localparam int PRE_W  = W_IN + 1;                              // symmetric pre-add
  localparam int PROD_W = PRE_W + COEF_W;                        // pre-add x coefficient
  localparam int ACC_W  = PROD_W + ((K > 1) ? $clog2(K) : 0);   // adder tree growth
  localparam int SHIFT  = (COEF_W - 1) + (W_IN - 1) - (W_OUT - 1);
  localparam int CNT_W  = $clog2(HALF_PERIOD + 3);

`ifndef SYNTHESIS
  initial begin
    if (NTAPS != 4 * K - 1) $fatal(1, "hbf: NTAPS (%0d) must equal 4*K-1 (K=%0d)", NTAPS, K);
    if (SHIFT < 0) $fatal(1, "hbf: W_OUT > W_IN + COEF_W - 1 is not supported (shift %0d)", SHIFT);
    if (HALF_PERIOD < 2) $fatal(1, "hbf: HALF_PERIOD must be >= 2");
  end
`endif

  // ---------------------------------------------------------------- delay line + stage A
  logic signed [W_IN-1:0]  line [0:2*K-1];
  logic signed [W_IN-1:0]  line_next [0:2*K-1];
  logic signed [PRE_W-1:0] pre [0:K-1];
  logic                    va, vb;

  always_comb begin
    line_next[0] = din;
    for (int i = 1; i < 2 * K; i++) line_next[i] = line[i-1];
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < 2 * K; i++) line[i] <= '0;
      for (int j = 0; j < K; j++) pre[j] <= '0;
      va <= 1'b0;
    end else begin
      va <= in_valid;
      if (in_valid) begin
        for (int i = 0; i < 2 * K; i++) line[i] <= line_next[i];
        for (int j = 0; j < K; j++) pre[j] <= line_next[j] + line_next[2*K-1-j];
      end
    end
  end

  
  // ---------------------------------------------------------------- stage B: products + pairwise sum
  logic signed [ACC_W-1:0] acc_c, acc;
  logic signed [PROD_W-1:0] prod [0:K-1];
  logic signed [ACC_W-1:0] sum01, sum23, sum4;

  always_comb begin
    for (int j = 0; j < K; j++)
      prod[j] = pre[j] * $signed(COEFFS[j*COEF_W +: COEF_W]);

    sum01 = '0;
    sum23 = '0;
    sum4  = '0;

    if (K > 0) sum01 = ACC_W'(prod[0]);
    if (K > 1) sum01 = ACC_W'(prod[0]) + ACC_W'(prod[1]);
    if (K > 2) sum23 = ACC_W'(prod[2]);
    if (K > 3) sum23 = ACC_W'(prod[2]) + ACC_W'(prod[3]);
    if (K > 4) sum4  = ACC_W'(prod[4]);

    acc_c = sum01 + sum23 + sum4;
  end


  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      acc <= '0;
      vb  <= 1'b0;
    end else begin
      vb <= va;
      if (va) acc <= acc_c;
    end
  end

  // ---------------------------------------------------------------- stage C + odd phase
  logic signed [63:0] even_r, even_s, odd_s;
  logic [CNT_W-1:0]   odd_cnt;
  logic               odd_fire;

  always_comb begin
    even_r = rnd_shr(acc, SHIFT);
    even_s = sat_s(W_OUT, even_r);
    odd_s  = resize_q(line[K-1], W_IN, W_OUT);
    odd_fire = (odd_cnt == CNT_W'(1));
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0;
      dout      <= '0;
      sat_flag  <= 1'b0;
      odd_cnt   <= '0;
    end else begin
      out_valid <= 1'b0;
      if (in_valid) odd_cnt <= CNT_W'(HALF_PERIOD + 2);
      else if (odd_cnt != '0) odd_cnt <= odd_cnt - 1'b1;
      if (vb) begin
        out_valid <= 1'b1;
        dout      <= W_OUT'(even_s);
        if (even_s != even_r) sat_flag <= 1'b1;
      end else if (odd_fire) begin
        out_valid <= 1'b1;
        dout      <= W_OUT'(odd_s);
        if (resize_q_sat(line[K-1], W_IN, W_OUT)) sat_flag <= 1'b1;
      end
    end
  end

`ifndef SYNTHESIS
  // ---------------------------------------------------------------- cadence checker (design 3.1)
  int gap;
  logic seen;
  always @(posedge clk or negedge rst_n) begin   // plain always: simulation-only block with $fatal
    if (!rst_n) begin
      gap  <= 0;
      seen <= 1'b0;
    end else begin
      gap <= gap + 1;
      if (in_valid) begin
        if (seen && gap < 2 * HALF_PERIOD)
          $fatal(1, "hbf: in_valid period %0d < 2*HALF_PERIOD = %0d", gap, 2 * HALF_PERIOD);
        seen <= 1'b1;
        gap  <= 1;
      end
    end
  end
`endif
endmodule
