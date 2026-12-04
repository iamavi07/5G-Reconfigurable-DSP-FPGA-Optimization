// rtl/cordic/cordic_baseline.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Baseline vectoring (rectangular -> polar) CORDIC (design 5.1).
//             Stage 0 (quadrant fold): x_in < 0 -> (x, y) <- (-x_in, -y_in), phi0 <- pi
//             (2^(ANG_W-1)); values sign-extended into W+2-bit Q3.(W-1) registers.
//             Stages 1..ITER (one register per micro-rotation i = 0..ITER-1), direction
//             d = -1 if y >= 0 else +1 (MSB test, design 2.4):
//                 x' = x - d*(y >>> i),  y' = y + d*(x >>> i),  z' = z - d*alpha_of(i, ANG_W)
//             z is an ANG_W+1-bit signed accumulator; alpha_i(ANG_W) = rnd_shr(ALPHA16[i], 16-ANG_W)
//             from cordic_tables_pkg (elaboration-time localparam per stage; no module-private table).
//             Stage ITER+1 (gain): mag = sat_u(W-1, rnd_shr(x_ITER * KINV_Q1_15, 15)), sat_flag_mag
//             sticky on clamp. Stage ITER+2 (phase): phase_out = (phi0 + z) mod 2^ANG_W.
//             Zero input: no special case; phase = sum(alpha) mod 2^ANG_W (18182 at 16/16/15), mag 0.
// Parameters: W (CORDIC_W), ANG_W, ITER.
// Ports     : clk, rst_n, in_valid, x_in[W-1:0], y_in[W-1:0] (signed Q1.(W-1)), out_valid,
//             mag_out[W-1:0] (UQ1.(W-1), MSB always 0 -- the port carries sat_u(., W-1)),
//             phase_out[ANG_W-1:0] (BAM), sat_flag_mag (sticky).
// Latency   : ITER + 3 cycles (fold + ITER rotations + gain + phase).
// Mirrors   : python/cordic/cordic_reference.py::CordicVectoringFixed (run() / step()).
// ---------------------------------------------------------------------------------------------
module cordic_baseline #(
  parameter int W = 16,
  parameter int ANG_W = 16,
  parameter int ITER = 15
) (
  input  logic                    clk,
  input  logic                    rst_n,
  input  logic                    in_valid,
  input  logic signed [W-1:0]     x_in,
  input  logic signed [W-1:0]     y_in,
  output logic                    out_valid,
  output logic [W-1:0]            mag_out,
  output logic [ANG_W-1:0]        phase_out,
  output logic                    sat_flag_mag
);
  import dsp_common_pkg::*;

  localparam int XW = W + 2;        // Q3.(W-1)
  localparam int ZW = ANG_W + 1;    // signed BAM accumulator

`ifndef SYNTHESIS
  initial begin
    if (ITER < 1 || ITER > cordic_tables_pkg::ALPHA_N) $fatal(1, "cordic_baseline: ITER %0d outside 1..%0d", ITER, cordic_tables_pkg::ALPHA_N);
    if (ANG_W < 8 || ANG_W > 16) $fatal(1, "cordic_baseline: ANG_W %0d outside 8..16", ANG_W);
  end
`endif

  // pipeline arrays: index 0 = fold stage output, index i+1 = after micro-rotation i
  logic signed [XW-1:0]   x [0:ITER];
  logic signed [XW-1:0]   y [0:ITER];
  logic signed [ZW-1:0]   z [0:ITER];
  logic [ANG_W-1:0]       phi0 [0:ITER];
  logic [ITER:0]          v;

  // ---------------------------------------------------------------- stage 0: quadrant fold
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      x[0] <= '0; y[0] <= '0; z[0] <= '0; phi0[0] <= '0; v[0] <= 1'b0;
    end else begin
      v[0] <= in_valid;
      if (in_valid) begin
        if (x_in[W-1]) begin
          x[0]    <= -(XW'(x_in));
          y[0]    <= -(XW'(y_in));
          phi0[0] <= ANG_W'(1) << (ANG_W - 1);
        end else begin
          x[0]    <= XW'(x_in);
          y[0]    <= XW'(y_in);
          phi0[0] <= '0;
        end
        z[0] <= '0;
      end
    end
  end

  // ---------------------------------------------------------------- stages 1..ITER: micro-rotations
  generate
    genvar i;
  for (i = 0; i < ITER; i = i + 1) begin : g_rot
      localparam logic [15:0]      ALPHA   = cordic_tables_pkg::alpha_of(i, ANG_W);
      localparam logic signed [ZW-1:0] ALPHA_Z = ZW'(ALPHA);
      always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
          x[i+1] <= '0; y[i+1] <= '0; z[i+1] <= '0; phi0[i+1] <= '0; v[i+1] <= 1'b0;
        end else begin
          v[i+1] <= v[i];
          if (v[i]) begin
            phi0[i+1] <= phi0[i];
            if (!y[i][XW-1]) begin            // y >= 0 : d = -1
              x[i+1] <= x[i] + (y[i] >>> i);
              y[i+1] <= y[i] - (x[i] >>> i);
              z[i+1] <= z[i] + ALPHA_Z;
            end else begin                    // y < 0 : d = +1
              x[i+1] <= x[i] - (y[i] >>> i);
              y[i+1] <= y[i] + (x[i] >>> i);
              z[i+1] <= z[i] - ALPHA_Z;
            end
          end
        end
      end
    end
  endgenerate

  // ---------------------------------------------------------------- stage ITER+1: gain compensation
  localparam logic signed [16:0] KINV = $signed({1'b0, cordic_tables_pkg::KINV_Q1_15});
  logic signed [XW+17-1:0] gprod;
  logic signed [63:0]      mag_r, mag_s;
  logic [W-1:0]            mag_g;
  logic signed [ZW-1:0]    z_g;
  logic [ANG_W-1:0]        phi0_g;
  logic                    v_g, sat_g;

  always_comb begin
    gprod = x[ITER] * KINV;
    mag_r = rnd_shr(gprod, 15);
    mag_s = sat_u(W - 1, mag_r);
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      mag_g <= '0; z_g <= '0; phi0_g <= '0; v_g <= 1'b0; sat_g <= 1'b0;
    end else begin
      v_g <= v[ITER];
      if (v[ITER]) begin
        mag_g  <= W'(mag_s);                  // MSB is 0 by construction (ceiling 2^(W-1)-1)
        sat_g  <= (mag_s != mag_r);
        z_g    <= z[ITER];
        phi0_g <= phi0[ITER];
      end
    end
  end

  // ---------------------------------------------------------------- stage ITER+2: phase
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0; mag_out <= '0; phase_out <= '0; sat_flag_mag <= 1'b0;
    end else begin
      out_valid <= v_g;
      if (v_g) begin
        mag_out   <= mag_g;
        phase_out <= phi0_g + z_g[ANG_W-1:0];
        if (sat_g) sat_flag_mag <= 1'b1;
      end
    end
  end
endmodule
