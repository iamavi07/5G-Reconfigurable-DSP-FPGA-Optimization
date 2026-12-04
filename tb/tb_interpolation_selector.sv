// tb/tb_interpolation_selector.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/adaptive/interpolation_selector.sv (design 7.2, plan D10).
//             Iterates every {mod_sel, bw_sel, quality_profile} in index order
//             (mod 0..3, bw 0..2, qp 0..3 -> 48 entries, index = mod*12 + bw*4 + qp), lets each
//             configuration settle for 2 clocks and writes one 3-bit word
//             {interp_sel[1:0], sel_fallback} per line to data/rtl_output/selector/decisions.hex.
//             sel_valid is checked to be high before the first decision is sampled (D6: the
//             selector's sel_valid is consumed only here).
// Parameters: none (the ROM / target parameters default to interp_table_pkg::*).
// Control   : +CASE (= selector), +N_OUT (= 48, enforced) from meta.plusargs.
// Mirrors   : InterpolationSelector.select() via compare_rtl.py --case selector
//             (data/python_output/selector/decisions.hex, interpolation_selector.py --emit).
// ---------------------------------------------------------------------------------------------
module tb_interpolation_selector;
  `include "tb/tb_util.svh"

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic [1:0] mod_sel, bw_sel, quality_profile, interp_sel;
  logic       sel_valid, sel_fallback;

  interpolation_selector dut (.clk, .rst_n, .mod_sel, .bw_sel, .quality_profile, .interp_sel, .sel_valid, .sel_fallback);

  int fd_out;
  int n_out = 0;

  initial begin
    string out_dir;
    mod_sel = '0; bw_sel = '0; quality_profile = '0;
    tb_get_plusargs();
    if (tb_n_out_plus != 48) $fatal(1, "tb_interpolation_selector: +N_OUT=%0d, expected 48", tb_n_out_plus);
    out_dir = {"data/rtl_output/", tb_case};
    fd_out = tb_open_out({out_dir, "/decisions.hex"});
    $display("tb_interpolation_selector: cfg_hash %s", interp_table_pkg::CFG_HASH);
    repeat (4) @(posedge clk);
    if (sel_valid !== 1'b0) $fatal(1, "tb_interpolation_selector: sel_valid must be low in reset");
    rst_n <= 1'b1;
    @(posedge clk);
    @(posedge clk);
    if (sel_valid !== 1'b1) $fatal(1, "tb_interpolation_selector: sel_valid not high one clock after reset release");
    for (int m = 0; m < 4; m++) begin
      for (int b = 0; b < 3; b++) begin
        for (int q = 0; q < 4; q++) begin
          mod_sel <= m[1:0];
          bw_sel <= b[1:0];
          quality_profile <= q[1:0];
          repeat (2) @(posedge clk);
          #1;
          $fwrite(fd_out, "%0h\n", {interp_sel, sel_fallback});
          n_out++;
        end
      end
    end
    $fclose(fd_out);
    if (n_out != 48) $fatal(1, "tb_interpolation_selector: wrote %0d decisions, expected 48", n_out);
    tb_write_latency({out_dir, "/latency.txt"}, 1);
    $display("tb_interpolation_selector: 48 decisions written to %s/decisions.hex", out_dir);
    $finish;
  end
endmodule
