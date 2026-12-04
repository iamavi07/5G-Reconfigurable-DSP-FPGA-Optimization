// tb/tb_scs.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/scs/scs_baseline.sv and rtl/scs/scs_optimized.sv (design 10.2,
//             plan item 28). Reads the golden interpolator stream data/python_output/<case>/
//             interp.hex ({I, Q} at W = CORDIC_W each), drives one sample per cycle with mode_sel
//             from +MODE, and records the 44-bit SCS word
//                 {amp[6:0], phase[6:0], theta[6:0], phase1[6:0], phase2[6:0], level3[2:0], 6'b0}
//             on every out_valid into data/rtl_output/<case>/scs.hex, plus latency.txt.
// Variant   : -DSCS_VARIANT=scs_baseline (default) | scs_optimized selects the DUT. The optimized
//             variant uses the OPT hybrid point (precision_config_pkg::OPT_LUT_ADDR_W / OPT_ITER_H,
//             I0 / KINV_H from hybrid_points_pkg; LUT hex chosen by angle_lut).
// Parameters: USE_OPT (-1 = follow the variant: optimized -> OPT_* widths, baseline -> BASE_*;
//             0 / 1 force BASE_* / OPT_* CORDIC_W and ANG_W).
// Control   : +CASE, +N_OUT (= interp word count, enforced), +MODE from meta.plusargs.
// Mirrors   : ScsFixed via compare_rtl.py --case <case> --stages scs.
// ---------------------------------------------------------------------------------------------
`ifndef SCS_VARIANT
  `define SCS_VARIANT scs_baseline
`endif
`define TB_STRINGIFY(x) `"x`"

module tb_scs #(
  parameter int USE_OPT = -1
);
  import precision_config_pkg::*;
  import hybrid_points_pkg::*;

  `include "tb/tb_util.svh"

  localparam VARIANT   = `TB_STRINGIFY(`SCS_VARIANT);
  localparam int IS_OPT_VARIANT = (VARIANT == "scs_optimized") ? 1 : 0;
  localparam int OPT   = (USE_OPT < 0) ? IS_OPT_VARIANT : USE_OPT;
  localparam int W     = OPT ? OPT_CORDIC_W : BASE_CORDIC_W;
  localparam int ANG_W = OPT ? OPT_ANG_W    : BASE_ANG_W;
  localparam int N_LEVELS = 4;                     // design default (config.N_LEVELS)
  localparam int LVL_W = $clog2(N_LEVELS + 1);

`ifndef SYNTHESIS
  initial begin
    if (VARIANT != "scs_baseline" && VARIANT != "scs_optimized")
      $fatal(1, "tb_scs: SCS_VARIANT must be scs_baseline or scs_optimized");
  end
`endif

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic [1:0]          mode_sel;
  logic                in_valid;
  logic signed [W-1:0] i_in, q_in;
  logic                out_valid, sat_flag_mag, sat_flag_lvl;
  logic [6:0]          amp_out, phase_out, theta_out, phase1_out, phase2_out;
  logic [LVL_W-1:0]    level_out;

  generate
    if (IS_OPT_VARIANT) begin : g_dut
      localparam int I0 = i0_of(OPT_LUT_ADDR_W, OPT_ITER_H);
      localparam logic [15:0] KINV_H = kinv_h_of(OPT_LUT_ADDR_W, OPT_ITER_H);
      scs_optimized #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(OPT_LUT_ADDR_W), .ITER_H(OPT_ITER_H), .I0(I0),
                      .KINV_H(KINV_H), .N_LEVELS(N_LEVELS), .LVL_W(LVL_W))
        dut (.clk, .rst_n, .mode_sel, .in_valid, .i_in, .q_in, .out_valid, .amp_out, .phase_out,
             .theta_out, .phase1_out, .phase2_out, .level_out, .sat_flag_mag, .sat_flag_lvl);
    end else begin : g_dut
      scs_baseline #(.W(W), .ANG_W(ANG_W), .ITER(BASE_ITER), .N_LEVELS(N_LEVELS), .LVL_W(LVL_W))
        dut (.clk, .rst_n, .mode_sel, .in_valid, .i_in, .q_in, .out_valid, .amp_out, .phase_out,
             .theta_out, .phase1_out, .phase2_out, .level_out, .sat_flag_mag, .sat_flag_lvl);
    end
  endgenerate

  // ---------------------------------------------------------------- recording
  int fd_out;
  int n_out = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1;
  int silent = 0;
  logic [43:0] word;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      if (out_valid) begin
        if (t_first_out < 0) t_first_out = cycle;
        word = {amp_out, phase_out, theta_out, phase1_out, phase2_out, 3'(level_out), 6'b0};
        $fwrite(fd_out, "%0h\n", word);
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_scs: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    in_valid = 1'b0;
    i_in = '0;
    q_in = '0;
    mode_sel = 2'd3;
    tb_get_plusargs();
    if (tb_mode < 0 || tb_mode > 3) $fatal(1, "tb_scs: +MODE=%0d outside 0..3", tb_mode);
    mode_sel = tb_mode[1:0];
    in_path = {"data/python_output/", tb_case, "/interp.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_out_plus)
      $fatal(1, "tb_scs: %s has %0d words but +N_OUT=%0d", in_path, tb_n_in, tb_n_out_plus);
    fd_out = tb_open_out({out_dir, "/scs.hex"});
    $display("tb_scs: variant %s USE_OPT %0d W %0d ANG_W %0d mode %0d, %0d input words", VARIANT, OPT, W, ANG_W, tb_mode, tb_n_in);
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
    repeat (4) @(posedge clk);
    for (int k = 0; k < tb_n_in; k++) begin
      w = tb_in_mem[k];
      i_in <= w[2*W-1 -: W];
      q_in <= w[W-1:0];
      in_valid <= 1'b1;
      @(posedge clk);
    end
    in_valid <= 1'b0;
    repeat (BASE_ITER + 60) @(posedge clk);
    $fclose(fd_out);
    if (n_out != tb_n_in) $fatal(1, "tb_scs: wrote %0d words, expected %0d", n_out, tb_n_in);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_scs: %0d output words, latency %0d, sat_flag_mag %0b sat_flag_lvl %0b",
             n_out, t_first_out - t_first_in, sat_flag_mag, sat_flag_lvl);
    $finish;
  end
endmodule
