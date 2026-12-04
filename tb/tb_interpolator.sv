// tb/tb_interpolator.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/filters/interpolator.sv (design 10.2). Reads
//             data/input/<case>_iq.hex ({I16, Q16}), drives in_valid every 32 cycles with
//             interp_sel = +INTERP_SEL, records every out_valid as {I, Q} at OUT_W each into
//             data/rtl_output/<case>/interp.hex and writes latency.txt.
// Parameters: USE_OPT (0|1) selects BASE_* / OPT_* widths from precision_config_pkg.
// Control   : +CASE, +N_IN (input word count cross-check), +N_OUT (= N_IN * L, enforced),
//             +INTERP_SEL from meta.plusargs.
// Finish    : after N_OUT outputs (exact) plus a flush margin; watchdog after 10 000 silent cycles.
// Mirrors   : InterpolatorFixed via compare_rtl.py --case <case> --stages interp.
// ---------------------------------------------------------------------------------------------
module tb_interpolator #(
  parameter int USE_OPT = 0
);
  import precision_config_pkg::*;

  `include "tb/tb_util.svh"

  localparam int HBF1_W   = USE_OPT ? OPT_HBF1_W   : BASE_HBF1_W;
  localparam int HBF2_W   = USE_OPT ? OPT_HBF2_W   : BASE_HBF2_W;
  localparam int HBF3_W   = USE_OPT ? OPT_HBF3_W   : BASE_HBF3_W;
  localparam int CIC_IN_W = USE_OPT ? OPT_CIC_IN_W : BASE_CIC_IN_W;
  localparam int OUT_W    = USE_OPT ? OPT_CORDIC_W : BASE_CORDIC_W;
  localparam int P_IN = 32;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic [1:0]              interp_sel;
  logic                    in_valid;
  logic signed [15:0]      i_in, q_in;
  logic                    out_valid;
  logic signed [OUT_W-1:0] i_out, q_out;
  logic [3:0]              sat_flags;

  interpolator #(.HBF1_W(HBF1_W), .HBF2_W(HBF2_W), .HBF3_W(HBF3_W), .CIC_IN_W(CIC_IN_W), .OUT_W(OUT_W), .P_IN(P_IN))
    dut (.clk, .rst_n, .interp_sel, .in_valid, .i_in, .q_in, .out_valid, .i_out, .q_out, .sat_flags);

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
        $fwrite(fd_out, "%0h\n", {i_out, q_out});
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_interpolator: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    int L;
    in_valid = 1'b0;
    i_in = '0;
    q_in = '0;
    interp_sel = 2'd2;
    tb_get_plusargs();
    in_path = {"data/input/", tb_case, "_iq.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_in_plus)
      $fatal(1, "tb_interpolator: %s has %0d words but +N_IN=%0d", in_path, tb_n_in, tb_n_in_plus);
    interp_sel = tb_interp_sel[1:0];
    L = 4 << tb_interp_sel[1:0];
    if (tb_n_out_plus != L * tb_n_in)
      $fatal(1, "tb_interpolator: +N_OUT=%0d but L * N_IN = %0d", tb_n_out_plus, L * tb_n_in);
    fd_out = tb_open_out({out_dir, "/interp.hex"});
    $display("tb_interpolator: USE_OPT %0d widths %0d/%0d/%0d/%0d/%0d interp_sel %0d (L = %0d), %0d input words",
             USE_OPT, HBF1_W, HBF2_W, HBF3_W, CIC_IN_W, OUT_W, interp_sel, L, tb_n_in);
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
    repeat (4) @(posedge clk);
    for (int k = 0; k < tb_n_in; k++) begin
      w = tb_in_mem[k];
      i_in <= w[31:16];
      q_in <= w[15:0];
      in_valid <= 1'b1;
      @(posedge clk);
      in_valid <= 1'b0;
      repeat (P_IN - 1) @(posedge clk);
    end
    repeat (4 * P_IN + 32) @(posedge clk);
    $fclose(fd_out);
    if (n_out != tb_n_out_plus) $fatal(1, "tb_interpolator: wrote %0d words, expected %0d", n_out, tb_n_out_plus);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_interpolator: %0d output words, latency %0d, sat_flags %b", n_out, t_first_out - t_first_in, sat_flags);
    $finish;
  end
endmodule
