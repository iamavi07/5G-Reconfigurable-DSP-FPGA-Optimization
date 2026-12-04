// tb/tb_cordic.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/cordic/cordic_baseline.sv (design 10.2). Reads the golden
//             interpolator output data/python_output/<case>/interp.hex ({I, Q} at W = CORDIC_W
//             each), drives one sample per cycle (the CORDIC is cadence-agnostic), records every
//             out_valid as {mag[W-1:0], phase[ANG_W-1:0]} into data/rtl_output/<case>/cordic.hex and
//             writes latency.txt.
// Parameters: USE_OPT (0|1) selects BASE_* / OPT_* (CORDIC_W, ANG_W, ITER) from precision_config_pkg.
// Control   : +CASE, +N_OUT (= interp word count, enforced) from meta.plusargs.
// Mirrors   : CordicVectoringFixed via compare_rtl.py --case <case> --stages cordic.
// ---------------------------------------------------------------------------------------------
module tb_cordic #(
  parameter int USE_OPT = 0
);
  import precision_config_pkg::*;

  `include "tb/tb_util.svh"

  localparam int W     = USE_OPT ? OPT_CORDIC_W : BASE_CORDIC_W;
  localparam int ANG_W = USE_OPT ? OPT_ANG_W    : BASE_ANG_W;
  localparam int ITER  = BASE_ITER;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic                in_valid;
  logic signed [W-1:0] x_in, y_in;
  logic                out_valid;
  logic [W-1:0]        mag_out;
  logic [ANG_W-1:0]    phase_out;
  logic                sat_flag_mag;

  cordic_baseline #(.W(W), .ANG_W(ANG_W), .ITER(ITER))
    dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .mag_out, .phase_out, .sat_flag_mag);

  // ---------------------------------------------------------------- recording
  int fd_out;
  int n_out = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1;
  int silent = 0;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      if (out_valid) begin
        if (t_first_out < 0) t_first_out = cycle;
        $fwrite(fd_out, "%0h\n", {mag_out, phase_out});
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_cordic: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    in_valid = 1'b0;
    x_in = '0;
    y_in = '0;
    tb_get_plusargs();
    in_path = {"data/python_output/", tb_case, "/interp.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_out_plus)
      $fatal(1, "tb_cordic: %s has %0d words but +N_OUT=%0d", in_path, tb_n_in, tb_n_out_plus);
    fd_out = tb_open_out({out_dir, "/cordic.hex"});
    $display("tb_cordic: USE_OPT %0d W %0d ANG_W %0d ITER %0d, %0d input words", USE_OPT, W, ANG_W, ITER, tb_n_in);
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
    repeat (4) @(posedge clk);
    for (int k = 0; k < tb_n_in; k++) begin
      w = tb_in_mem[k];
      x_in <= w[2*W-1 -: W];
      y_in <= w[W-1:0];
      in_valid <= 1'b1;
      @(posedge clk);
    end
    in_valid <= 1'b0;
    repeat (ITER + 16) @(posedge clk);
    $fclose(fd_out);
    if (n_out != tb_n_in) $fatal(1, "tb_cordic: wrote %0d words, expected %0d", n_out, tb_n_in);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_cordic: %0d output words, latency %0d, sat_flag_mag %0b", n_out, t_first_out - t_first_in, sat_flag_mag);
    $finish;
  end
endmodule
