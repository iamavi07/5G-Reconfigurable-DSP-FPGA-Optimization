// tb/tb_cic.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/filters/cic.sv (design 10.2). Two instances (I, Q) read the
//             golden pre-CIC stream data/python_output/<case>/cic_in.hex ({I,Q} at W_IN each),
//             drive in_valid every 4 cycles with r_sel = +INTERP_SEL[0] (D6: 0 -> R = 2 for L = 16,
//             1 -> R = 4 for L = 32) and write data/rtl_output/<case>/cic.hex ({I,Q} at W_OUT
//             each) and latency.txt.
//             The directed negative-shift run is `tb/run_iverilog.sh tb_cic - cic_directed/w10_w16_r2
//             -P tb_cic.W_IN=10 -P tb_cic.W_OUT=16` (s = -4 left-shift arm, design 2.3).
// Parameters: W_IN, W_OUT (defaults from precision_config_pkg via USE_OPT: CIC_IN_W -> CORDIC_W;
//             a -P override wins because it replaces the default expression), USE_OPT (0|1),
//             IN_PERIOD (4 nominal; smaller triggers the module's cadence $fatal).
// Control   : +CASE, +INTERP_SEL (r_sel) from meta.plusargs.
// Finish    : after R * (input words) outputs (exact count enforced) plus a flush margin;
//             watchdog $fatal after 10 000 silent cycles.
// Mirrors   : CicFixed via compare_rtl.py --case <case> --stages cic.
// ---------------------------------------------------------------------------------------------
module tb_cic #(
  parameter int USE_OPT = 0,
  parameter int W_IN  = USE_OPT ? precision_config_pkg::OPT_CIC_IN_W : precision_config_pkg::BASE_CIC_IN_W,
  parameter int W_OUT = USE_OPT ? precision_config_pkg::OPT_CORDIC_W : precision_config_pkg::BASE_CORDIC_W,
  parameter int IN_PERIOD = 4
);
  `include "tb/tb_util.svh"

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic                    r_sel;
  logic                    in_valid;
  logic signed [W_IN-1:0]  din_i, din_q;
  logic                    ov_i, ov_q;
  logic signed [W_OUT-1:0] dout_i, dout_q;
  logic                    sf_i, sf_q;

  cic #(.W_IN(W_IN), .W_OUT(W_OUT), .IN_PERIOD(4))
    u_i (.clk, .rst_n, .r_sel, .in_valid, .din(din_i), .out_valid(ov_i), .dout(dout_i), .sat_flag(sf_i));
  cic #(.W_IN(W_IN), .W_OUT(W_OUT), .IN_PERIOD(4))
    u_q (.clk, .rst_n, .r_sel, .in_valid, .din(din_q), .out_valid(ov_q), .dout(dout_q), .sat_flag(sf_q));

  // ---------------------------------------------------------------- recording
  int fd_out;
  int n_out = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1;
  int silent = 0;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      if (ov_i !== ov_q) $fatal(1, "tb_cic: I and Q out_valid differ at cycle %0d", cycle);
      if (ov_i) begin
        if (t_first_out < 0) t_first_out = cycle;
        $fwrite(fd_out, "%0h\n", {dout_i, dout_q});
        n_out++;
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_cic: watchdog -- out_valid silent for 10000 cycles");
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    int n_exp, R;
    in_valid = 1'b0;
    din_i = '0;
    din_q = '0;
    r_sel = 1'b0;
    tb_get_plusargs();
    in_path = {"data/python_output/", tb_case, "/cic_in.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    r_sel = tb_interp_sel[0];
    R = r_sel ? 4 : 2;
    n_exp = R * tb_n_in;
    fd_out = tb_open_out({out_dir, "/cic.hex"});
    $display("tb_cic: W_IN %0d W_OUT %0d R %0d period %0d, %0d input words from %s",
             W_IN, W_OUT, R, IN_PERIOD, tb_n_in, in_path);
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
      repeat (IN_PERIOD - 1) @(posedge clk);
    end
    repeat (4 * IN_PERIOD + 16) @(posedge clk);
    $fclose(fd_out);
    if (n_out != n_exp) $fatal(1, "tb_cic: wrote %0d words, expected %0d", n_out, n_exp);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_cic: %0d output words, latency %0d, sat_flag I/Q %0b/%0b",
             n_out, t_first_out - t_first_in, sf_i, sf_q);
    $finish;
  end
endmodule
