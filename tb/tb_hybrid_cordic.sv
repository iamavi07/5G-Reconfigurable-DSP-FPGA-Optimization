// tb/tb_hybrid_cordic.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Unit testbench for rtl/cordic/hybrid_cordic.sv (+ angle_lut.sv), design 10.2.
//             Reads the golden interpolator stream ({I, Q} at W = CORDIC_W each), drives one sample
//             per cycle, records {mag[W-1:0], phase[ANG_W-1:0]} into
//             data/rtl_output/<case>/hybrid.hex and writes latency.txt.
//             Before stimulus the LUT hex is read into a shadow array and compared word by word
//             with the DUT ROM (dut.u_lut.mem); any mismatch is a $fatal (design 13).
//             Input file: data/python_output/<case>/interp.hex, except for the hybrid-grid
//             directories hybrid_grid/h<aw>_<ih> which reuse GRID_SRC_CASE's interp.hex (meta
//             input_hex of the grid goldens); IN_HEX overrides both when non-empty.
// Parameters: USE_OPT (0|1: BASE_* / OPT_* CORDIC_W and ANG_W), LUT_ADDR_W and ITER_H (defaults
//             precision_config_pkg::OPT_LUT_ADDR_W / OPT_ITER_H; override with -P for grid points),
//             I0 / KINV_H derived via hybrid_points_pkg::i0_of / kinv_h_of, LUT_FILE from LUT_ADDR_W.
//             Compiling with -P tb_hybrid_cordic.LUT_ADDR_W=10 -P tb_hybrid_cordic.ITER_H=12 at
//             ANG_W 16 (I0 6 + 12 > 15) triggers the module's elaboration cap $fatal.
// Control   : +CASE, +N_OUT (= interp word count, enforced) from meta.plusargs.
// Mirrors   : HybridCordicFixed via compare_rtl.py --case <case> --stages hybrid.
// ---------------------------------------------------------------------------------------------
module tb_hybrid_cordic #(
  parameter int USE_OPT = 0,
  parameter int LUT_ADDR_W = precision_config_pkg::OPT_LUT_ADDR_W,
  parameter int ITER_H = precision_config_pkg::OPT_ITER_H,
  parameter string IN_HEX = "",
  parameter string GRID_SRC_CASE = "qam64_bw100_L16_base_cordic"
);
  import precision_config_pkg::*;
  import hybrid_points_pkg::*;

  `include "tb/tb_util.svh"

  localparam int W     = USE_OPT ? OPT_CORDIC_W : BASE_CORDIC_W;
  localparam int ANG_W = USE_OPT ? OPT_ANG_W    : BASE_ANG_W;
  localparam int I0    = i0_of(LUT_ADDR_W, ITER_H);
  localparam logic [15:0] KINV_H = kinv_h_of(LUT_ADDR_W, ITER_H);
  // iverilog cannot build a string localparam from a ternary or a constant function, so the
  // LUT file name is selected by a generate case (all branches share the block name g_dut).
  localparam int LUT_SIZE = 1 << LUT_ADDR_W;

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic                in_valid;
  logic signed [W-1:0] x_in, y_in;
  logic                out_valid, sat_flag_mag;
  logic [W-1:0]        mag_out;
  logic [ANG_W-1:0]    phase_out;

  string lut_file;
  generate
    case (LUT_ADDR_W)
      6: begin : g_dut
        initial lut_file = "rtl/cordic/mem/angle_lut_64.hex";
        hybrid_cordic #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H), .LUT_FILE("rtl/cordic/mem/angle_lut_64.hex"))
          dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .sat_flag_mag, .mag_out, .phase_out);
      end
      7: begin : g_dut
        initial lut_file = "rtl/cordic/mem/angle_lut_128.hex";
        hybrid_cordic #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H), .LUT_FILE("rtl/cordic/mem/angle_lut_128.hex"))
          dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .sat_flag_mag, .mag_out, .phase_out);
      end
      8: begin : g_dut
        initial lut_file = "rtl/cordic/mem/angle_lut_256.hex";
        hybrid_cordic #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H), .LUT_FILE("rtl/cordic/mem/angle_lut_256.hex"))
          dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .sat_flag_mag, .mag_out, .phase_out);
      end
      9: begin : g_dut
        initial lut_file = "rtl/cordic/mem/angle_lut_512.hex";
        hybrid_cordic #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H), .LUT_FILE("rtl/cordic/mem/angle_lut_512.hex"))
          dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .sat_flag_mag, .mag_out, .phase_out);
      end
      default: begin : g_dut
        initial lut_file = "rtl/cordic/mem/angle_lut_1024.hex";
        hybrid_cordic #(.W(W), .ANG_W(ANG_W), .LUT_ADDR_W(LUT_ADDR_W), .ITER_H(ITER_H), .I0(I0), .KINV_H(KINV_H), .LUT_FILE("rtl/cordic/mem/angle_lut_1024.hex"))
          dut (.clk, .rst_n, .in_valid, .x_in, .y_in, .out_valid, .sat_flag_mag, .mag_out, .phase_out);
      end
    endcase
  endgenerate

  // ---------------------------------------------------------------- ROM shadow check
  logic [47:0] shadow [0:LUT_SIZE-1];

  task automatic check_rom();
    int n_bad = 0;
    $readmemh(lut_file, shadow);
    for (int i = 0; i < LUT_SIZE; i++) begin
      if (shadow[i] !== g_dut.dut.u_lut.mem[i]) begin
        n_bad++;
        if (n_bad <= 5) $display("ROM mismatch at %0d: file %h dut %h", i, shadow[i], g_dut.dut.u_lut.mem[i]);
      end
      if (^shadow[i] === 1'bx) $fatal(1, "tb_hybrid_cordic: LUT word %0d of %s is X (file short or malformed)", i, lut_file);
    end
    if (n_bad != 0) $fatal(1, "tb_hybrid_cordic: %0d ROM words differ from %s", n_bad, lut_file);
  endtask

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
        if (silent > 10000) $fatal(1, "tb_hybrid_cordic: watchdog -- out_valid silent for 10000 cycles");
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
    if (IN_HEX != "") in_path = IN_HEX;
    else if (tb_case.len() > 12 && tb_case.substr(0, 11) == "hybrid_grid/")
      in_path = {"data/python_output/", GRID_SRC_CASE, "/interp.hex"};
    else in_path = {"data/python_output/", tb_case, "/interp.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_out_plus)
      $fatal(1, "tb_hybrid_cordic: %s has %0d words but +N_OUT=%0d", in_path, tb_n_in, tb_n_out_plus);
    fd_out = tb_open_out({out_dir, "/hybrid.hex"});
    $display("tb_hybrid_cordic: USE_OPT %0d W %0d ANG_W %0d LUT_ADDR_W %0d ITER_H %0d I0 %0d KINV_H %0d %s, %0d input words",
             USE_OPT, W, ANG_W, LUT_ADDR_W, ITER_H, I0, KINV_H, lut_file, tb_n_in);
    #1;
    check_rom();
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
    repeat (ITER_H + 16) @(posedge clk);
    $fclose(fd_out);
    if (n_out != tb_n_in) $fatal(1, "tb_hybrid_cordic: wrote %0d words, expected %0d", n_out, tb_n_in);
    tb_write_latency({out_dir, "/latency.txt"}, t_first_out - t_first_in);
    $display("tb_hybrid_cordic: %0d output words, latency %0d, sat_flag_mag %0b", n_out, t_first_out - t_first_in, sat_flag_mag);
    $finish;
  end
endmodule
