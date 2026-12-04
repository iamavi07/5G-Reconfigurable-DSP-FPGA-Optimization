// rtl/cordic/acos_unit.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : theta = acos(t) for t in UQ1.(W-1) (1.0 = 2^(W-1)) by the double-iteration CORDIC
//             scheme (Mazenc-Merrheim-Muller) over the GENERATED schedule ACOS_SCHED with repeats
//             (design 5.2). Per scheduled stage s with index i = SCHED[s*5 +: 5]:
//                 d = (x >= t) ? +1 : -1                      (signed compare on ACOS_W bits)
//                 (x, y) <- (x - d*(y >>> i), y + d*(x >>> i))  applied TWICE (two cascaded levels)
//                 z <- z + 2*d*alpha_of(i, ANG_W)             (signed ANG_W+2 accumulator)
//                 t <- t + (t >>> 2i)                         (norm growth 1 + 2^-2i, exact)
//             x0 = 2^(W-1), y0 = 0, z0 = 0. Output theta = sat_u(ANG_W-2, z) zero-extended to
//             ANG_W bits, i.e. theta in [0, 2^(ANG_W-2) - 1] (<= pi/2 minus one LSB).
// Parameters: W, ANG_W, ACOS_INT_BITS (x, y, t width ACOS_W = W + ACOS_INT_BITS), NSTAGES,
//             SCHED (packed 5-bit indices) -- all defaults from cordic_tables_pkg (explicit scope).
// Ports     : clk, rst_n, in_valid, t_in[W-1:0] (UQ1.(W-1)), out_valid, theta_out[ANG_W-1:0] (BAM).
// Latency   : NSTAGES + 2 cycles (input register + NSTAGES stage registers + output clamp register).
// Mirrors   : python/cordic/acos_reference.py::AcosDoubleIterFixed (run() / step()).
// ---------------------------------------------------------------------------------------------
module acos_unit #(
  parameter int W = 16,
  parameter int ANG_W = 16,
  parameter int ACOS_INT_BITS = cordic_tables_pkg::ACOS_INT_BITS,
  parameter int NSTAGES = cordic_tables_pkg::ACOS_NSTAGES,
  parameter logic [NSTAGES*5-1:0] SCHED = cordic_tables_pkg::ACOS_SCHED
) (
  input  logic             clk,
  input  logic             rst_n,
  input  logic             in_valid,
  input  logic [W-1:0]     t_in,
  output logic             out_valid,
  output logic [ANG_W-1:0] theta_out
);
  import dsp_common_pkg::*;

  localparam int AW = W + ACOS_INT_BITS;   // Q(1+ACOS_INT_BITS).(W-1)
  localparam int ZW = ANG_W + 2;           // signed BAM accumulator

  // pipeline arrays: index 0 = input register, index s+1 = after scheduled stage s
  logic signed [AW-1:0] x [0:NSTAGES];
  logic signed [AW-1:0] y [0:NSTAGES];
  logic signed [AW-1:0] t [0:NSTAGES];
  logic signed [ZW-1:0] z [0:NSTAGES];
  logic [NSTAGES:0]     v;

  // ---------------------------------------------------------------- stage 0: input register
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      x[0] <= '0; y[0] <= '0; t[0] <= '0; z[0] <= '0; v[0] <= 1'b0;
    end else begin
      v[0] <= in_valid;
      if (in_valid) begin
        x[0] <= AW'(1) <<< (W - 1);
        y[0] <= '0;
        z[0] <= '0;
        t[0] <= $signed({{(AW-W){1'b0}}, t_in});
      end
    end
  end

  // ---------------------------------------------------------------- scheduled double-iteration stages
  generate
    genvar s;
  for (s = 0; s < NSTAGES; s = s + 1) begin : g_st
      localparam int                   I     = int'(SCHED[s*5 +: 5]);
      localparam logic [15:0]          ALPHA = cordic_tables_pkg::alpha_of(I, ANG_W);
      localparam logic signed [ZW-1:0] ALPHA2 = ZW'(ALPHA) <<< 1;     // 2*alpha
      logic signed [AW-1:0] x1, y1, x2, y2;
      logic                 d_pos;
      always_comb begin
        d_pos = (x[s] >= t[s]);
        if (d_pos) begin
          x1 = x[s] - (y[s] >>> I);
          y1 = y[s] + (x[s] >>> I);
          x2 = x1 - (y1 >>> I);
          y2 = y1 + (x1 >>> I);
        end else begin
          x1 = x[s] + (y[s] >>> I);
          y1 = y[s] - (x[s] >>> I);
          x2 = x1 + (y1 >>> I);
          y2 = y1 - (x1 >>> I);
        end
      end
      always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
          x[s+1] <= '0; y[s+1] <= '0; t[s+1] <= '0; z[s+1] <= '0; v[s+1] <= 1'b0;
        end else begin
          v[s+1] <= v[s];
          if (v[s]) begin
            x[s+1] <= x2;
            y[s+1] <= y2;
            z[s+1] <= d_pos ? (z[s] + ALPHA2) : (z[s] - ALPHA2);
            t[s+1] <= t[s] + (t[s] >>> (2 * I));
          end
        end
      end
    end
  endgenerate

  // ---------------------------------------------------------------- output clamp register
  logic signed [63:0] th_s;
  assign th_s = sat_u(ANG_W - 2, z[NSTAGES]);

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0;
      theta_out <= '0;
    end else begin
      out_valid <= v[NSTAGES];
      if (v[NSTAGES]) theta_out <= ANG_W'(th_s);
    end
  end
endmodule
