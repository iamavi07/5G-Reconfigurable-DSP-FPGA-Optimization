// rtl/scs/scs_baseline.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Baseline Signal Component Separator (design 5.3, 5.4): plain vectoring CORDIC
//             (cordic_baseline, ITER iterations) -> level_select -> acos_unit -> phase combine and
//             7-bit quantizers, with a localparam delay line (depth ALIGN = 1 + (ACOS_NSTAGES + 2))
//             aligning the polar outputs (A, phi) with the longer outphasing path.
//             Mode gating (mode_sel: 0 Cartesian, 1 polar, 2 outphasing, 3 multilevel):
//               - in_valid reaches level_select / acos_unit only in modes 2-3; force_top = (mode == 2);
//               - output register on every out_valid: amp_out/phase_out = computed in modes 1-3,
//                 0 in mode 0; theta/phase1/phase2/level = computed in modes 2-3, 0 in modes 0-1;
//               - out_valid and the latency are identical in every mode.
//             Quantizers: amp7 = min(127, rnd_shr(A, W-8)); 7-bit BAM angle
//             phi7 = floor((phi + 2^(ANG_W-8)) / 2^(ANG_W-7)) mod 128 for phi, theta,
//             phi1 = phi + theta and phi2 = phi - theta (mod 2^ANG_W).
// Parameters: W (CORDIC_W), ANG_W, ITER (CORDIC iterations), N_LEVELS (1..7), LVL_W.
// Ports     : clk, rst_n, mode_sel[1:0], in_valid, i_in[W-1:0], q_in[W-1:0] (signed Q1.(W-1)),
//             out_valid, amp_out[6:0], phase_out[6:0], theta_out[6:0], phase1_out[6:0],
//             phase2_out[6:0], level_out[LVL_W-1:0], sat_flag_mag, sat_flag_lvl (sticky).
// Latency   : (ITER + 3) + ALIGN + 1 = ITER + 22 cycles (37 at ITER = 15; design 3.3:
//             cordic 18 + level_select 1 + acos 17 + combine 1).
// Mirrors   : python/scs/scs_model.py::ScsFixed(cordic='baseline') (run() / step(); scs.hex word).
// ---------------------------------------------------------------------------------------------
module scs_baseline #(
  parameter int W = 16,
  parameter int ANG_W = 16,
  parameter int ITER = 15,
  parameter int N_LEVELS = 4,
  parameter int LVL_W = $clog2(N_LEVELS + 1)
) (
  input  logic                clk,
  input  logic                rst_n,
  input  logic [1:0]          mode_sel,
  input  logic                in_valid,
  input  logic signed [W-1:0] i_in,
  input  logic signed [W-1:0] q_in,
  output logic                out_valid,
  output logic [6:0]          amp_out,
  output logic [6:0]          phase_out,
  output logic [6:0]          theta_out,
  output logic [6:0]          phase1_out,
  output logic [6:0]          phase2_out,
  output logic [LVL_W-1:0]    level_out,
  output logic                sat_flag_mag,
  output logic                sat_flag_lvl
);
  import dsp_common_pkg::*;

  localparam int ACOS_LAT = cordic_tables_pkg::ACOS_NSTAGES + 2;   // acos_unit latency
  localparam int ALIGN    = 1 + ACOS_LAT;                          // level_select + acos_unit

  // ---------------------------------------------------------------- vectoring CORDIC
  logic             c_valid;
  logic [W-1:0]     c_mag;
  logic [ANG_W-1:0] c_phase;

  cordic_baseline #(.W(W), .ANG_W(ANG_W), .ITER(ITER))
    u_cordic (.clk, .rst_n, .in_valid(in_valid), .x_in(i_in), .y_in(q_in),
              .out_valid(c_valid), .mag_out(c_mag), .phase_out(c_phase), .sat_flag_mag(sat_flag_mag));

  // ---------------------------------------------------------------- level select (modes 2-3)
  logic             l_in_valid, force_top, l_valid;
  logic [LVL_W-1:0] l_level;
  logic [W-1:0]     l_t;

  assign l_in_valid = c_valid & mode_sel[1];
  assign force_top  = (mode_sel == 2'd2);

  level_select #(.W(W), .N_LEVELS(N_LEVELS), .LVL_W(LVL_W))
    u_lvl (.clk, .rst_n, .in_valid(l_in_valid), .force_top(force_top), .mag_in(c_mag),
           .out_valid(l_valid), .sat_flag_lvl(sat_flag_lvl), .level_out(l_level), .t_out(l_t));

  // ---------------------------------------------------------------- acos
  logic             a_valid;
  logic [ANG_W-1:0] a_theta;

  acos_unit #(.W(W), .ANG_W(ANG_W))
    u_acos (.clk, .rst_n, .in_valid(l_valid), .t_in(l_t), .out_valid(a_valid), .theta_out(a_theta));

  // ---------------------------------------------------------------- alignment delay lines
  // polar path: ALIGN deep; level: ACOS_LAT deep (level_select output -> acos output)
  logic             d_valid [0:ALIGN-1];
  logic [W-1:0]     d_mag   [0:ALIGN-1];
  logic [ANG_W-1:0] d_phase [0:ALIGN-1];
  logic [LVL_W-1:0] d_level [0:ACOS_LAT-1];

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      for (int n = 0; n < ALIGN; n++) begin
        d_valid[n] <= 1'b0; d_mag[n] <= '0; d_phase[n] <= '0;
      end
      for (int n = 0; n < ACOS_LAT; n++) d_level[n] <= '0;
    end else begin
      d_valid[0] <= c_valid;
      d_mag[0]   <= c_mag;
      d_phase[0] <= c_phase;
      for (int n = 1; n < ALIGN; n++) begin
        d_valid[n] <= d_valid[n-1]; d_mag[n] <= d_mag[n-1]; d_phase[n] <= d_phase[n-1];
      end
      d_level[0] <= l_level;
      for (int n = 1; n < ACOS_LAT; n++) d_level[n] <= d_level[n-1];
    end
  end

  // ---------------------------------------------------------------- quantizers + combine
  logic [W-1:0]       p_mag;
  logic [ANG_W-1:0]   p_phase, phi1, phi2;
  logic [LVL_W-1:0]   p_level;
  logic               p_valid;
  logic signed [63:0] amp_r;
  logic [6:0]         amp7, phase7, theta7, phase1_7, phase2_7;

  function automatic logic [6:0] bam7(input logic [ANG_W-1:0] phi);
    logic signed [63:0] r;
    r = rnd_shr($signed({{(64-ANG_W){1'b0}}, phi}), ANG_W - 7);
    return 7'(r);
  endfunction

  assign p_valid = d_valid[ALIGN-1];
  assign p_mag   = d_mag[ALIGN-1];
  assign p_phase = d_phase[ALIGN-1];
  assign p_level = d_level[ACOS_LAT-1];

  always_comb begin
    amp_r    = rnd_shr($signed({{(64-W){1'b0}}, p_mag}), W - 8);
    amp7     = (amp_r > 64'sd127) ? 7'd127 : 7'(amp_r);
    phase7   = bam7(p_phase);
    phi1     = p_phase + a_theta;
    phi2     = p_phase - a_theta;
    theta7   = bam7(a_theta);
    phase1_7 = bam7(phi1);
    phase2_7 = bam7(phi2);
  end

  // ---------------------------------------------------------------- output register (mode gating)
  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      out_valid <= 1'b0;
      amp_out <= '0; phase_out <= '0; theta_out <= '0; phase1_out <= '0; phase2_out <= '0; level_out <= '0;
    end else begin
      out_valid <= p_valid;
      if (p_valid) begin
        amp_out    <= (mode_sel != 2'd0) ? amp7   : 7'd0;
        phase_out  <= (mode_sel != 2'd0) ? phase7 : 7'd0;
        theta_out  <= mode_sel[1] ? theta7   : 7'd0;
        phase1_out <= mode_sel[1] ? phase1_7 : 7'd0;
        phase2_out <= mode_sel[1] ? phase2_7 : 7'd0;
        level_out  <= mode_sel[1] ? p_level  : '0;
      end
    end
  end

`ifndef SYNTHESIS
  // the acos output must coincide with the delayed polar sample in modes 2-3 (alignment check)
  always @(posedge clk) begin
    if (rst_n && mode_sel[1] && (a_valid !== p_valid))
      $fatal(1, "scs_baseline: acos out_valid (%b) and aligned polar valid (%b) differ", a_valid, p_valid);
  end
`endif
endmodule
