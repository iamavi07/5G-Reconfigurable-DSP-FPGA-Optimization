// tb/tb_acos.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/cordic/acos_unit.sv (design 10.2). Reads the golden acos
//             words data/python_output/<case>/acos.hex ({t[W-1:0], theta[ANG_W-1:0]}), drives t
//             one sample per cycle and records {t, theta_rtl} (output k paired with input k --
//             the unit emits exactly one word per input, in order) into
//             data/rtl_output/<case>/acos.hex, plus latency.txt.
// Parameters: USE_OPT (0|1) selects BASE_* / OPT_* (CORDIC_W, ANG_W) from precision_config_pkg.
// Control   : +CASE, +N_OUT (= acos word count, enforced) from meta.plusargs.
// Mirrors   : AcosDoubleIterFixed via compare_rtl.py --case <case> --stages acos.
// ---------------------------------------------------------------------------------------------
module tb_acos #(
  parameter int USE_OPT = 0
);
  import precision_config_pkg::*;

  `include "tb/tb_util.svh"

  localparam int W     = USE_OPT ? OPT_CORDIC_W : BASE_CORDIC_W;
  localparam int ANG_W = USE_OPT ? OPT_ANG_W    : BASE_ANG_W;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic             in_valid;
  logic [W-1:0]     t_in;
  logic             out_valid;
  logic [ANG_W-1:0] theta_out;

  acos_unit #(.W(W), .ANG_W(ANG_W))
    dut (.clk, .rst_n, .in_valid, .t_in, .out_valid, .theta_out);

  // ---------------------------------------------------------------- recording
  int fd_out;
  int n_out = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1;
  int silent = 0;
  logic [63:0] w_out;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      if (out_valid) begin
        if (t_first_out < 0) t_first_out = cycle;
        if (n_out >= tb_n_in) $fatal(1, "tb_acos: more outputs than inputs");
        w_out = tb_in_mem[n_out];
        $fwrite(fd_out, "%0h\n", {w_out[W+ANG_W-1 -: W], theta_out});
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_acos: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    in_valid = 1'b0;
    t_in = '0;
    tb_get_plusargs();
    in_path = {"data/python_output/", tb_case, "/acos.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_out_plus)
      $fatal(1, "tb_acos: %s has %0d words but +N_OUT=%0d", in_path, tb_n_in, tb_n_out_plus);
    fd_out = tb_open_out({out_dir, "/acos.hex"});
    $display("tb_acos: USE_OPT %0d W %0d ANG_W %0d NSTAGES %0d, %0d input words",
             USE_OPT, W, ANG_W, cordic_tables_pkg::ACOS_NSTAGES, tb_n_in);
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
    repeat (4) @(posedge clk);
    for (int k = 0; k < tb_n_in; k++) begin
      w = tb_in_mem[k];
      t_in <= w[W+ANG_W-1 -: W];
      in_valid <= 1'b1;
      @(posedge clk);
    end
    in_valid <= 1'b0;
    repeat (cordic_tables_pkg::ACOS_NSTAGES + 16) @(posedge clk);
    $fclose(fd_out);
    if (n_out != tb_n_in) $fatal(1, "tb_acos: wrote %0d words, expected %0d", n_out, tb_n_in);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_acos: %0d output words, latency %0d", n_out, t_first_out - t_first_in);
    $finish;
  end
endmodule
