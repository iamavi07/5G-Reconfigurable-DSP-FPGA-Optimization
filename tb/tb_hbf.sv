// tb/tb_hbf.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/filters/hbf.sv covering all three chain positions (design
//             10.2). STAGE selects (W_IN, W_OUT, NTAPS, K, COEFFS, HALF_PERIOD) from
//             precision_config_pkg (BASE_* or OPT_* per USE_OPT) and hbf_coeffs_pkg; two instances
//             (I and Q) are driven from the previous stage's golden words.
//             Input : STAGE 1 data/input/<case>_iq.hex ({I16,Q16}), otherwise
//                     data/python_output/<case>/hbf<STAGE-1>.hex ({I,Q} at W_IN each)
//             Output: data/rtl_output/<case>/hbf<STAGE>.hex ({I,Q} at W_OUT each, one word per
//                     out_valid) and latency.txt ("out_valid=<n>", first in_valid -> first out_valid)
// Parameters: STAGE (1|2|3), USE_OPT (0|1), IN_PERIOD (0 = nominal 2*HALF_PERIOD = 32/16/8; a
//             smaller value is the ad-hoc way to trigger the module's cadence $fatal)
// Control   : +CASE, +N_IN (cross-check of the input word count for STAGE 1) from meta.plusargs.
// Finish    : after 2 * (input words) outputs (exact count enforced) plus a flush margin;
//             watchdog $fatal if out_valid is silent for 10 000 cycles.
// Mirrors   : HbfFixed via compare_rtl.py --case <case> --stages hbf<STAGE>.
// ---------------------------------------------------------------------------------------------
module tb_hbf #(
  parameter int STAGE = 1,
  parameter int USE_OPT = 0,
  parameter int IN_PERIOD = 0
);
  import precision_config_pkg::*;
  import hbf_coeffs_pkg::*;

  `include "tb/tb_util.svh"

  localparam int HBF1_W = USE_OPT ? OPT_HBF1_W : BASE_HBF1_W;
  localparam int HBF2_W = USE_OPT ? OPT_HBF2_W : BASE_HBF2_W;
  localparam int HBF3_W = USE_OPT ? OPT_HBF3_W : BASE_HBF3_W;
  localparam int W_IN   = (STAGE == 1) ? 16 : (STAGE == 2) ? HBF1_W : HBF2_W;
  localparam int W_OUT  = (STAGE == 1) ? HBF1_W : (STAGE == 2) ? HBF2_W : HBF3_W;
  localparam int HP     = (STAGE == 1) ? 16 : (STAGE == 2) ? 8 : 4;
  localparam int PERIOD = (IN_PERIOD > 0) ? IN_PERIOD : 2 * HP;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic                    in_valid;
  logic signed [W_IN-1:0]  din_i, din_q;
  logic                    ov_i, ov_q;
  logic signed [W_OUT-1:0] dout_i, dout_q;
  logic                    sf_i, sf_q;

  generate
    if (STAGE == 1) begin : g_s1
      hbf #(.W_IN(16), .W_OUT(HBF1_W), .COEF_W(COEF_W), .NTAPS(HBF1_NTAPS), .K(HBF1_K),
            .COEFFS(HBF1_COEFFS), .HALF_PERIOD(16))
        u_i (.clk, .rst_n, .in_valid, .din(din_i), .out_valid(ov_i), .dout(dout_i), .sat_flag(sf_i));
      hbf #(.W_IN(16), .W_OUT(HBF1_W), .COEF_W(COEF_W), .NTAPS(HBF1_NTAPS), .K(HBF1_K),
            .COEFFS(HBF1_COEFFS), .HALF_PERIOD(16))
        u_q (.clk, .rst_n, .in_valid, .din(din_q), .out_valid(ov_q), .dout(dout_q), .sat_flag(sf_q));
    end else if (STAGE == 2) begin : g_s2
      hbf #(.W_IN(HBF1_W), .W_OUT(HBF2_W), .COEF_W(COEF_W), .NTAPS(HBF2_NTAPS), .K(HBF2_K),
            .COEFFS(HBF2_COEFFS), .HALF_PERIOD(8))
        u_i (.clk, .rst_n, .in_valid, .din(din_i), .out_valid(ov_i), .dout(dout_i), .sat_flag(sf_i));
      hbf #(.W_IN(HBF1_W), .W_OUT(HBF2_W), .COEF_W(COEF_W), .NTAPS(HBF2_NTAPS), .K(HBF2_K),
            .COEFFS(HBF2_COEFFS), .HALF_PERIOD(8))
        u_q (.clk, .rst_n, .in_valid, .din(din_q), .out_valid(ov_q), .dout(dout_q), .sat_flag(sf_q));
    end else begin : g_s3
      hbf #(.W_IN(HBF2_W), .W_OUT(HBF3_W), .COEF_W(COEF_W), .NTAPS(HBF3_NTAPS), .K(HBF3_K),
            .COEFFS(HBF3_COEFFS), .HALF_PERIOD(4))
        u_i (.clk, .rst_n, .in_valid, .din(din_i), .out_valid(ov_i), .dout(dout_i), .sat_flag(sf_i));
      hbf #(.W_IN(HBF2_W), .W_OUT(HBF3_W), .COEF_W(COEF_W), .NTAPS(HBF3_NTAPS), .K(HBF3_K),
            .COEFFS(HBF3_COEFFS), .HALF_PERIOD(4))
        u_q (.clk, .rst_n, .in_valid, .din(din_q), .out_valid(ov_q), .dout(dout_q), .sat_flag(sf_q));
    end
  endgenerate

  // ---------------------------------------------------------------- recording
  int fd_out;
  int n_out = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1;
  int silent = 0;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      if (ov_i !== ov_q) $fatal(1, "tb_hbf: I and Q out_valid differ at cycle %0d", cycle);
      if (ov_i) begin
        if (t_first_out < 0) t_first_out = cycle;
        $fwrite(fd_out, "%0h\n", {dout_i, dout_q});
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_hbf: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    int n_exp;
    in_valid = 1'b0;
    din_i = '0;
    din_q = '0;
    tb_get_plusargs();
    if (STAGE == 1) in_path = {"data/input/", tb_case, "_iq.hex"};
    else in_path = $sformatf("data/python_output/%s/hbf%0d.hex", tb_case, STAGE - 1);
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (STAGE == 1 && tb_n_in != tb_n_in_plus)
      $fatal(1, "tb_hbf: %s has %0d words but +N_IN=%0d", in_path, tb_n_in, tb_n_in_plus);
    n_exp = 2 * tb_n_in;
    fd_out = tb_open_out($sformatf("%s/hbf%0d.hex", out_dir, STAGE));
    $display("tb_hbf: STAGE %0d USE_OPT %0d W_IN %0d W_OUT %0d period %0d, %0d input words from %s",
             STAGE, USE_OPT, W_IN, W_OUT, PERIOD, tb_n_in, in_path);
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
    repeat (4) @(posedge clk);
    for (int k = 0; k < tb_n_in; k++) begin
      w = tb_in_mem[k];
      din_i <= w[2*W_IN-1 -: W_IN];
      din_q <= w[W_IN-1:0];
      in_valid <= 1'b1;
      @(posedge clk);
      in_valid <= 1'b0;
      repeat (PERIOD - 1) @(posedge clk);
    end
    repeat (4 * PERIOD + 16) @(posedge clk);
    $fclose(fd_out);
    if (n_out != n_exp) $fatal(1, "tb_hbf: wrote %0d words, expected %0d", n_out, n_exp);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_hbf: %0d output words, latency %0d, sat_flag I/Q %0b/%0b",
             n_out, t_first_out - t_first_in, sf_i, sf_q);
    $finish;
  end
endmodule
