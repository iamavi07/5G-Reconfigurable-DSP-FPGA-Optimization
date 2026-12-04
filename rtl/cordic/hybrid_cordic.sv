// rtl/cordic/hybrid_cordic.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Hybrid LUT + reduced-iteration vectoring CORDIC (design 5.5). Six-step pipeline:
//             1. octant fold (1 clk): sx = x < 0, sy = y < 0, x1 = |x|, y1 = |y| (W-bit unsigned),
//                sw = y1 > x1, (x2, y2) = sw ? (y1, x1) : (x1, y1)  ->  0 <= y2 <= x2.
//             2. normalize (1 clk): lz = clz(W, x2) (lz == W <=> zero input special case: mag 0,
//                phase 0), xn = x2 << lz, yn = y2 << lz (W-bit unsigned, xn MSB = 1).
//             3. LUT read (1 clk, angle_lut): addr = {xn[W-2 -: B_X], yn[W-1 -: B_Y]} ->
//                phi_c (ANG_W, narrowed by rnd_shr), cos_c, sin_c (Q1.15).
//             4. pre-rotate by -phi_c (2 clk: four (W+1)x16 multipliers, then round):
//                x' = rnd_shr(xn*cos + yn*sin, 15), y' = rnd_shr(yn*cos - xn*sin, 15) in W+2-bit Q3.(W-1).
//             5. residual CORDIC (ITER_H clk): micro-rotations i = I0 .. I0+ITER_H-1, same d rule
//                and alpha_of(i, ANG_W) as cordic_baseline; z is ANG_W+1-bit signed.
//             6. gain + unfold (2 clk): mag_n = rnd_shr(x_end * KINV_H, 15); mag = sat_u(W-1,
//                rnd_shr(mag_n, lz)) zero-extended (sat_flag_mag on clamp); phi_oct = phi_c + z,
//                un-swap (sw ? pi/2 - phi : phi), un-sign-x (sx ? pi - phi : phi), un-sign-y
//                (sy ? -phi : phi), all mod 2^ANG_W.
//             Elaboration checks (`ifndef SYNTHESIS): I0 >= 1 and I0 + ITER_H <= ANG_W - 1 (cap).
// Parameters: W (CORDIC_W), ANG_W, LUT_ADDR_W, ITER_H, I0, KINV_H (Q1.15 1/K_H from
//             hybrid_points_pkg::kinv_h_of), LUT_FILE ("auto" = angle_lut picks the hex from
//             LUT_ADDR_W; an explicit project-root-relative path overrides). No package
//             dependency for the point itself.
// Ports     : clk, rst_n, in_valid, x_in[W-1:0], y_in[W-1:0] (signed), out_valid, sat_flag_mag,
//             mag_out[W-1:0] (UQ1.(W-1), MSB 0), phase_out[ANG_W-1:0] (BAM).
// Latency   : ITER_H + 7 cycles.
// Mirrors   : python/cordic/hybrid_cordic.py::HybridCordicFixed (run() / step()).
// ---------------------------------------------------------------------------------------------
module hybrid_cordic #(
  parameter int W = 16,
  parameter int ANG_W = 16,
  parameter int LUT_ADDR_W = 8,
  parameter int ITER_H = 8,
  parameter int I0 = 5,
  parameter logic [15:0] KINV_H = 16'd32747,
  parameter LUT_FILE = "auto"   // untyped on purpose: iverilog 13 cannot pass a `parameter string` through two hierarchy levels
) (
  input  logic                clk,
  input  logic                rst_n,
  input  logic                in_valid,
  input  logic signed [W-1:0] x_in,
  input  logic signed [W-1:0] y_in,
  output logic                out_valid,
  output logic                sat_flag_mag,
  output logic [W-1:0]        mag_out,
  output logic [ANG_W-1:0]    phase_out
);
  import dsp_common_pkg::*;

  localparam int B_X  = (LUT_ADDR_W - 1) / 2;
  localparam int B_Y  = LUT_ADDR_W - B_X;
  localparam int XW   = W + 2;                 // Q3.(W-1) residual datapath
  localparam int ZW   = ANG_W + 1;             // signed BAM accumulator
  localparam int LZW  = $clog2(W + 1);         // leading-zero count 0..W
  localparam int PW   = (W + 1) + 16;          // (W+1)-bit signed xn/yn x 16-bit signed cos/sin

`ifndef SYNTHESIS
  initial begin
    if (I0 < 1) $fatal(1, "hybrid_cordic: I0 = %0d < 1 (residual CORDIC would need i = 0; LUT too small)", I0);
    if (I0 + ITER_H > ANG_W - 1)
      $fatal(1, "hybrid_cordic: useful-iteration cap violated: I0 + ITER_H = %0d > ANG_W - 1 = %0d", I0 + ITER_H, ANG_W - 1);
    if (LUT_ADDR_W < 6 || LUT_ADDR_W > 10) $fatal(1, "hybrid_cordic: LUT_ADDR_W %0d outside 6..10", LUT_ADDR_W);
    if (B_X > W - 1 || B_Y > W) $fatal(1, "hybrid_cordic: LUT split (%0d, %0d) too wide for W = %0d", B_X, B_Y, W);
  end
`endif

  // ---------------------------------------------------------------- stage 1: octant fold
  logic [W-1:0] x1, y1, x2_c, y2_c;
  logic         sw_c;
  logic [W-1:0] s1_x2, s1_y2;
  logic         s1_sx, s1_sy, s1_sw, s1_v;

  assign x1   = x_in[W-1] ? W'(-x_in) : W'(x_in);  // |x| fits W unsigned bits (2^(W-1) representable)
  assign y1   = y_in[W-1] ? W'(-y_in) : W'(y_in);
  assign sw_c = (y1 > x1);
  assign x2_c = sw_c ? y1 : x1;
  assign y2_c = sw_c ? x1 : y1;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s1_x2 <= '0; s1_y2 <= '0; s1_sx <= 1'b0; s1_sy <= 1'b0; s1_sw <= 1'b0; s1_v <= 1'b0;
    end else begin
      s1_v <= in_valid;
      if (in_valid) begin
        s1_x2 <= x2_c;
        s1_y2 <= y2_c;
        s1_sx <= x_in[W-1];
        s1_sy <= y_in[W-1];
        s1_sw <= sw_c;
      end
    end
  end

  // ---------------------------------------------------------------- stage 2: normalize
  int           lz_c;
  logic [W-1:0] s2_xn, s2_yn;
  logic [LZW-1:0] s2_lz;
  logic         s2_zero, s2_sx, s2_sy, s2_sw, s2_v;

  always_comb lz_c = clz(W, {{(64-W){1'b0}}, s1_x2});

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s2_xn <= '0; s2_yn <= '0; s2_lz <= '0; s2_zero <= 1'b0;
      s2_sx <= 1'b0; s2_sy <= 1'b0; s2_sw <= 1'b0; s2_v <= 1'b0;
    end else begin
      s2_v <= s1_v;
      if (s1_v) begin
        s2_zero <= (s1_x2 == '0);
        s2_lz   <= LZW'(lz_c);
        s2_xn   <= s1_x2 << lz_c;
        s2_yn   <= s1_y2 << lz_c;
        s2_sx   <= s1_sx;
        s2_sy   <= s1_sy;
        s2_sw   <= s1_sw;
      end
    end
  end

  // ---------------------------------------------------------------- stage 3: LUT read
  logic [LUT_ADDR_W-1:0] addr;
  logic [ANG_W-1:0]      s3_phi_c;
  logic signed [15:0]    s3_cos, s3_sin;
  logic [W-1:0]          s3_xn, s3_yn;
  logic [LZW-1:0]        s3_lz;
  logic                  s3_zero, s3_sx, s3_sy, s3_sw, s3_v;

  assign addr = {s2_xn[W-2 -: B_X], s2_yn[W-1 -: B_Y]};

  angle_lut #(.LUT_ADDR_W(LUT_ADDR_W), .ANG_W(ANG_W), .LUT_FILE(LUT_FILE))
    u_lut (.clk, .addr, .phi_c(s3_phi_c), .cos_c(s3_cos), .sin_c(s3_sin));

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s3_xn <= '0; s3_yn <= '0; s3_lz <= '0; s3_zero <= 1'b0;
      s3_sx <= 1'b0; s3_sy <= 1'b0; s3_sw <= 1'b0; s3_v <= 1'b0;
    end else begin
      s3_v <= s2_v;
      if (s2_v) begin
        s3_xn <= s2_xn; s3_yn <= s2_yn; s3_lz <= s2_lz; s3_zero <= s2_zero;
        s3_sx <= s2_sx; s3_sy <= s2_sy; s3_sw <= s2_sw;
      end
    end
  end

  // ---------------------------------------------------------------- stage 4: four multipliers
  logic signed [W:0]    xn_s, yn_s;
  logic signed [PW-1:0] s4_xc, s4_ys, s4_yc, s4_xs;
  logic [ANG_W-1:0]     s4_phi_c;
  logic [LZW-1:0]       s4_lz;
  logic                 s4_zero, s4_sx, s4_sy, s4_sw, s4_v;

  assign xn_s = $signed({1'b0, s3_xn});
  assign yn_s = $signed({1'b0, s3_yn});

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      s4_xc <= '0; s4_ys <= '0; s4_yc <= '0; s4_xs <= '0; s4_phi_c <= '0; s4_lz <= '0;
      s4_zero <= 1'b0; s4_sx <= 1'b0; s4_sy <= 1'b0; s4_sw <= 1'b0; s4_v <= 1'b0;
    end else begin
      s4_v <= s3_v;
      if (s3_v) begin
        s4_xc <= xn_s * s3_cos;
        s4_ys <= yn_s * s3_sin;
        s4_yc <= yn_s * s3_cos;
        s4_xs <= xn_s * s3_sin;
        s4_phi_c <= s3_phi_c; s4_lz <= s3_lz; s4_zero <= s3_zero;
        s4_sx <= s3_sx; s4_sy <= s3_sy; s4_sw <= s3_sw;
      end
    end
  end

  // ---------------------------------------------------------------- stage 5: round into Q3.(W-1)
  logic signed [PW:0]   sum_x, sum_y;
  logic signed [63:0]   xr_c, yr_c;

  // residual pipeline arrays: index 0 = pre-rotated, index k+1 = after micro-rotation I0+k
  logic signed [XW-1:0] x [0:ITER_H];
  logic signed [XW-1:0] y [0:ITER_H];
  logic signed [ZW-1:0] z [0:ITER_H];
  logic [ANG_W-1:0]     phi_c [0:ITER_H];
  logic [LZW-1:0]       lz [0:ITER_H];
  logic                 zero [0:ITER_H];
  logic                 sx [0:ITER_H];
  logic                 sy [0:ITER_H];
  logic                 sw [0:ITER_H];
  logic [ITER_H:0]      v;

  always_comb begin
    sum_x = s4_xc + s4_ys;
    sum_y = s4_yc - s4_xs;
    xr_c  = rnd_shr(sum_x, 15);
    yr_c  = rnd_shr(sum_y, 15);
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      x[0] <= '0; y[0] <= '0; z[0] <= '0; phi_c[0] <= '0; lz[0] <= '0;
      zero[0] <= 1'b0; sx[0] <= 1'b0; sy[0] <= 1'b0; sw[0] <= 1'b0; v[0] <= 1'b0;
    end else begin
      v[0] <= s4_v;
      if (s4_v) begin
        x[0] <= xr_c[XW-1:0];
        y[0] <= yr_c[XW-1:0];
        z[0] <= '0;
        phi_c[0] <= s4_phi_c; lz[0] <= s4_lz; zero[0] <= s4_zero;
        sx[0] <= s4_sx; sy[0] <= s4_sy; sw[0] <= s4_sw;
      end
    end
  end

  // ---------------------------------------------------------------- stage 6..: residual micro-rotations
  generate
    genvar k;
  for (k = 0; k < ITER_H; k = k + 1) begin : g_rot
      localparam int                   I       = I0 + k;
      localparam logic [15:0]          ALPHA   = cordic_tables_pkg::alpha_of(I, ANG_W);
      localparam logic signed [ZW-1:0] ALPHA_Z = ZW'(ALPHA);
      always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n) begin
          x[k+1] <= '0; y[k+1] <= '0; z[k+1] <= '0; phi_c[k+1] <= '0; lz[k+1] <= '0;
          zero[k+1] <= 1'b0; sx[k+1] <= 1'b0; sy[k+1] <= 1'b0; sw[k+1] <= 1'b0; v[k+1] <= 1'b0;
        end else begin
          v[k+1] <= v[k];
          if (v[k]) begin
            if (!y[k][XW-1]) begin             // y >= 0 : d = -1
              x[k+1] <= x[k] + (y[k] >>> I);
              y[k+1] <= y[k] - (x[k] >>> I);
              z[k+1] <= z[k] + ALPHA_Z;
            end else begin                     // y < 0 : d = +1
              x[k+1] <= x[k] - (y[k] >>> I);
              y[k+1] <= y[k] + (x[k] >>> I);
              z[k+1] <= z[k] - ALPHA_Z;
            end
            phi_c[k+1] <= phi_c[k]; lz[k+1] <= lz[k]; zero[k+1] <= zero[k];
            sx[k+1] <= sx[k]; sy[k+1] <= sy[k]; sw[k+1] <= sw[k];
          end
        end
      end
    end
  endgenerate

  // ---------------------------------------------------------------- gain stage
  localparam logic signed [16:0] KINV_S = $signed({1'b0, KINV_H});
  logic signed [XW+17-1:0] gprod;
  logic signed [63:0]      mag_n_c;
  logic signed [XW-1:0]    g_mag_n;
  logic [ANG_W-1:0]        g_phi_oct;
  logic [LZW-1:0]          g_lz;
  logic                    g_zero, g_sx, g_sy, g_sw, g_v;

  always_comb begin
    gprod   = x[ITER_H] * KINV_S;
    mag_n_c = rnd_shr(gprod, 15);
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      g_mag_n <= '0; g_phi_oct <= '0; g_lz <= '0; g_zero <= 1'b0;
      g_sx <= 1'b0; g_sy <= 1'b0; g_sw <= 1'b0; g_v <= 1'b0;
    end else begin
      g_v <= v[ITER_H];
      if (v[ITER_H]) begin
        g_mag_n   <= mag_n_c[XW-1:0];
        g_phi_oct <= phi_c[ITER_H] + z[ITER_H][ANG_W-1:0];
        g_lz <= lz[ITER_H]; g_zero <= zero[ITER_H];
        g_sx <= sx[ITER_H]; g_sy <= sy[ITER_H]; g_sw <= sw[ITER_H];
      end
    end
  end

  // ---------------------------------------------------------------- un-normalize + unfold
  localparam logic [ANG_W-1:0] QUARTER = ANG_W'(1) << (ANG_W - 2);
  localparam logic [ANG_W-1:0] HALF    = ANG_W'(1) << (ANG_W - 1);
  logic signed [63:0] m_r, m_s;
  logic [ANG_W-1:0]   ph1, ph2, ph3;

  always_comb begin
    m_r = rnd_shr(g_mag_n, int'(g_lz));
    m_s = sat_u(W - 1, m_r);
    ph1 = g_sw ? (QUARTER - g_phi_oct) : g_phi_oct;
    ph2 = g_sx ? (HALF - ph1) : ph1;
    ph3 = g_sy ? (ANG_W'(0) - ph2) : ph2;
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0; mag_out <= '0; phase_out <= '0; sat_flag_mag <= 1'b0;
    end else begin
      out_valid <= g_v;
      if (g_v) begin
        mag_out   <= g_zero ? '0 : W'(m_s);
        phase_out <= g_zero ? '0 : ph3;
        if (!g_zero && (m_s != m_r)) sat_flag_mag <= 1'b1;
      end
    end
  end
endmodule
