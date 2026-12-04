// rtl/filters/cic.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : 3rd-order interpolating CIC with R in {2, 4} (design 2.3, 4.4). Combs first at the
//             low rate, zero-stuffing, integrators at the high rate, then ONE two-direction
//             constant normalizing shift s(R) = (N-1)*log2(R) - (W_OUT - W_IN) followed by one
//             sat_s to W_OUT (rounding only on the s >= 0 arm; the s < 0 arm is an exact left
//             shift chosen at elaboration, so rnd_shr never sees a negative count).
//             Integrators are CIC_W-bit modular accumulators (no saturation): two's-complement
//             wrap-around is harmless because the output bound fits the register width
//             (Hogenauer; design 2.3).
// Parameters: W_IN  (= CIC_IN_W), W_OUT (= interpolator OUT_W = CORDIC_W), N (3), R_MAX (4),
//             CIC_W = W_IN + N*clog2(R_MAX), IN_PERIOD (input sample period in clocks; the
//             high-rate slot period is IN_PERIOD / R).
// Ports     : clk, rst_n, r_sel (0 -> R = 2, 1 -> R = 4; a change synchronously clears all
//             state), in_valid, din[W_IN-1:0] (signed), out_valid, dout[W_OUT-1:0] (signed),
//             sat_flag (sticky, normalizer saturation).
// Latency   : 8 cycles first in_valid -> first out_valid for both R: 3 comb + 1 zero-stuff load
//             + 3 integrator + 1 normalize. comb_valid (= in_valid delayed by the 3 comb stages)
//             loads the zero-stuff register and clears the slot counter; the integrators are a
//             per-clock pipeline enabled by the slot strobe delayed one stage at a time, so the
//             latency does not depend on R. Exactly R outputs per input (the slot counter stops
//             after IN_PERIOD slots, so an idle input produces no output).
// Cadence   : in_valid period must be >= IN_PERIOD; checked under `ifndef SYNTHESIS ($fatal).
// Mirrors   : python/filters/cic_model.py::CicFixed (run() vectorized, step() scalar).
// ---------------------------------------------------------------------------------------------
module cic #(
  parameter int W_IN = 16,
  parameter int W_OUT = 16,
  parameter int N = 3,
  parameter int R_MAX = 4,
  parameter int CIC_W = W_IN + N * $clog2(R_MAX),
  parameter int IN_PERIOD = 4
) (
  input  logic                    clk,
  input  logic                    rst_n,
  input  logic                    r_sel,
  input  logic                    in_valid,
  input  logic signed [W_IN-1:0]  din,
  output logic                    out_valid,
  output logic signed [W_OUT-1:0] dout,
  output logic                    sat_flag
);
  import dsp_common_pkg::*;

  localparam int S_R2   = (N - 1) * 1 - (W_OUT - W_IN);   // signed net right-shift count, R = 2
  localparam int S_R4   = (N - 1) * 2 - (W_OUT - W_IN);   // R = 4
  localparam int NORM_W = CIC_W + 6;                      // sign-extended intermediate (left arm grows <= 6 bits)
  localparam int P_R2   = IN_PERIOD / 2;                  // slot period for R = 2
  localparam int P_R4   = IN_PERIOD / 4;                  // slot period for R = 4
  localparam int SLOT_W = $clog2(IN_PERIOD + 1);          // holds the idle value IN_PERIOD

`ifndef SYNTHESIS
  initial begin
    if (IN_PERIOD % 4 != 0 || IN_PERIOD < 4) $fatal(1, "cic: IN_PERIOD (%0d) must be a multiple of 4", IN_PERIOD);
    if (N != 3) $fatal(1, "cic: only N = 3 is supported by the normalizer constants");
    if (S_R2 < -6 || S_R4 < -6) $fatal(1, "cic: left-shift arm exceeds the 6-bit margin (S_R2 %0d, S_R4 %0d)", S_R2, S_R4);
  end
`endif

  // ---------------------------------------------------------------- r_sel change detection
  logic r_sel_q, clr;
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) r_sel_q <= 1'b0;
    else        r_sel_q <= r_sel;
  end
  assign clr = (r_sel != r_sel_q);

  // ---------------------------------------------------------------- comb section (low rate)
  logic signed [CIC_W-1:0] c [0:N-1];       // comb outputs (pipeline registers)
  logic signed [CIC_W-1:0] p [0:N-1];       // comb delay elements
  logic [N-1:0]            cv_r;            // cv_r[i] = in_valid delayed i+1 cycles
  logic [N:0]              cv;              // cv[0] = in_valid, cv[N] = comb_valid
  logic signed [CIC_W-1:0] din_ext;

  assign din_ext = CIC_W'(din);
  assign cv      = {cv_r, in_valid};

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < N; i++) begin c[i] <= '0; p[i] <= '0; end
      cv_r <= '0;
    end else if (clr) begin
      for (int i = 0; i < N; i++) begin c[i] <= '0; p[i] <= '0; end
      cv_r <= '0;
    end else begin
      cv_r <= cv[N-1:0];
      for (int i = 0; i < N; i++) begin
        if (cv[i]) begin
          if (i == 0) begin c[0] <= din_ext - p[0]; p[0] <= din_ext; end
          else        begin c[i] <= c[i-1] - p[i];  p[i] <= c[i-1];  end
        end
      end
    end
  end

  // ---------------------------------------------------------------- zero-stuff + slot strobe
  logic signed [CIC_W-1:0] zs;
  logic [SLOT_W-1:0]       slot;
  logic                    active, strobe;
  logic signed [CIC_W-1:0] u;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      zs   <= '0;
      slot <= SLOT_W'(IN_PERIOD);
    end else if (clr) begin
      zs   <= '0;
      slot <= SLOT_W'(IN_PERIOD);
    end else if (cv[N]) begin
      zs   <= c[N-1];
      slot <= '0;
    end else if (slot != SLOT_W'(IN_PERIOD)) begin
      slot <= slot + 1'b1;
    end
  end

  assign active = (slot != SLOT_W'(IN_PERIOD));
  assign strobe = active && (r_sel ? ((int'(slot) % P_R4) == 0) : ((int'(slot) % P_R2) == 0));
  assign u      = (slot == '0) ? zs : '0;

  // ---------------------------------------------------------------- integrators (high rate)
  logic signed [CIC_W-1:0] acc [0:N-1];
  logic [N-1:0]            sv_r;            // sv_r[k] = strobe delayed k+1 cycles
  logic [N:0]              sv;              // sv[0] = strobe

  assign sv = {sv_r, strobe};

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int i = 0; i < N; i++) acc[i] <= '0;
      sv_r <= '0;
    end else if (clr) begin
      for (int i = 0; i < N; i++) acc[i] <= '0;
      sv_r <= '0;
    end else begin
      sv_r <= sv[N-1:0];
      for (int i = 0; i < N; i++) begin
        if (sv[i]) begin
          if (i == 0) acc[0] <= acc[0] + u;
          else        acc[i] <= acc[i] + acc[i-1];
        end
      end
    end
  end

  // ---------------------------------------------------------------- normalizer (two-direction constant shift)
  logic signed [NORM_W-1:0] acc_ext, norm_r2, norm_r4, norm_sel;
  logic signed [63:0]       dout_s;

  assign acc_ext = NORM_W'(acc[N-1]);

  generate
    if (S_R2 >= 0) begin : g_r2_right
      assign norm_r2 = NORM_W'(rnd_shr(acc_ext, S_R2));
    end else begin : g_r2_left
      assign norm_r2 = acc_ext <<< (-S_R2);
    end
    if (S_R4 >= 0) begin : g_r4_right
      assign norm_r4 = NORM_W'(rnd_shr(acc_ext, S_R4));
    end else begin : g_r4_left
      assign norm_r4 = acc_ext <<< (-S_R4);
    end
  endgenerate

  assign norm_sel = r_sel ? norm_r4 : norm_r2;
  assign dout_s   = sat_s(W_OUT, norm_sel);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0;
      dout      <= '0;
      sat_flag  <= 1'b0;
    end else if (clr) begin
      out_valid <= 1'b0;
      sat_flag  <= 1'b0;
    end else begin
      out_valid <= sv[N];
      if (sv[N]) begin
        dout <= W_OUT'(dout_s);
        if (dout_s != norm_sel) sat_flag <= 1'b1;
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
        if (seen && gap < IN_PERIOD)
          $fatal(1, "cic: in_valid period %0d < IN_PERIOD = %0d", gap, IN_PERIOD);
        seen <= 1'b1;
        gap  <= 1;
      end
    end
  end
`endif
endmodule
