`timescale 1ns/1ps

module tb_selfcheck_vga #(
  parameter ROM_FILE = "../data/input/qam64_bw100_L16_base_cordic_iq.hex"
);
  import selfcheck_pkg::*;

  logic CLOCK_50 = 1'b0;
  always #10 CLOCK_50 = ~CLOCK_50;

  logic [3:0] KEY = 4'b1111;
  logic [9:0] SW = 10'd0;

  wire [9:0] LEDR;
  wire [6:0] HEX0, HEX1, HEX2, HEX3, HEX4, HEX5;
  wire [7:0] DAC_GPIO;

  wire VGA_CLK, VGA_HS, VGA_VS, VGA_BLANK_N, VGA_SYNC_N;
  wire [7:0] VGA_R, VGA_G, VGA_B;

  de1_soc_selfcheck_demo_top #(.ROM_FILE(ROM_FILE)) dut (
    .CLOCK_50(CLOCK_50),
    .KEY(KEY),
    .LEDR(LEDR),
    .SW(SW),
    .HEX0(HEX0), .HEX1(HEX1), .HEX2(HEX2),
    .HEX3(HEX3), .HEX4(HEX4), .HEX5(HEX5),
    .DAC_GPIO(DAC_GPIO),
    .VGA_CLK(VGA_CLK),
    .VGA_HS(VGA_HS),
    .VGA_VS(VGA_VS),
    .VGA_BLANK_N(VGA_BLANK_N),
    .VGA_SYNC_N(VGA_SYNC_N),
    .VGA_R(VGA_R), .VGA_G(VGA_G), .VGA_B(VGA_B)
  );

  function automatic string seg_char(input logic [6:0] h);
    logic [6:0] lit;
    lit = ~h;
    case (lit)
      7'b0111111: seg_char = "0";
      7'b0000110: seg_char = "1";
      7'b1011011: seg_char = "2";
      7'b1001111: seg_char = "3";
      7'b1100110: seg_char = "4";
      7'b1101101: seg_char = "5";
      7'b1111101: seg_char = "6";
      7'b0000111: seg_char = "7";
      7'b1111111: seg_char = "8";
      7'b1101111: seg_char = "9";
      7'b1110011: seg_char = "P";
      7'b1110001: seg_char = "F";
      7'b1000000: seg_char = "-";
      7'b0000000: seg_char = " ";
      default:    seg_char = "?";
    endcase
  endfunction

  integer unsigned dsp_valid_count = 0;
  integer signed dsp_i_min = 32767;
  integer signed dsp_i_max = -32768;
  integer signed dsp_q_min = 32767;
  integer signed dsp_q_max = -32768;

  integer green_pixels = 0;
  integer cyan_pixels = 0;
  integer white_pixels = 0;
  integer active_pixels = 0;
  integer hs_edges = 0;
  integer vs_edges = 0;

  integer timeout_cycles = 0;
  integer unsigned waited = 0;
  integer unsigned sw_val = 0;
  integer unsigned apply = 1;
  string tag = "integrated_vga";

  always @(posedge CLOCK_50) begin
    if (dut.core_rst_n && dut.iq_valid === 1'b1) begin
      dsp_valid_count <= dsp_valid_count + 1;
      if ($signed(dut.iq_i_out) < dsp_i_min) dsp_i_min <= $signed(dut.iq_i_out);
      if ($signed(dut.iq_i_out) > dsp_i_max) dsp_i_max <= $signed(dut.iq_i_out);
      if ($signed(dut.iq_q_out) < dsp_q_min) dsp_q_min <= $signed(dut.iq_q_out);
      if ($signed(dut.iq_q_out) > dsp_q_max) dsp_q_max <= $signed(dut.iq_q_out);
    end
  end

  always @(posedge VGA_HS) hs_edges = hs_edges + 1;
  always @(negedge VGA_HS) hs_edges = hs_edges + 1;
  always @(posedge VGA_VS) vs_edges = vs_edges + 1;
  always @(negedge VGA_VS) vs_edges = vs_edges + 1;

  initial begin : run_test
    if (!$value$plusargs("SW=%h", sw_val)) sw_val = 0;
    if (!$value$plusargs("APPLY=%d", apply)) apply = 1;
    if (!$value$plusargs("TAG=%s", tag)) tag = "integrated_vga";

    $display("Starting integrated DSP + capture RAM + VGA test.");
    $display("ROM_FILE=%s", ROM_FILE);

    repeat (4) @(posedge CLOCK_50);
    KEY[0] = 1'b0;
    repeat (6) @(posedge CLOCK_50);
    KEY[0] = 1'b1;
    repeat (20) @(posedge CLOCK_50);

    if (apply != 0) begin
      SW = sw_val[9:0];
      repeat (10) @(posedge CLOCK_50);
      KEY[1] = 1'b0;
      repeat (6) @(posedge CLOCK_50);
      KEY[1] = 1'b1;
    end

    // Wait for the full 1024-sample capture, with a bounded timeout.
    waited = 0;
    while (dut.capture_done !== 1'b1 && waited < 1000000) begin
      @(posedge CLOCK_50);
      waited = waited + 1;
    end

    if (dut.capture_done !== 1'b1) begin
      $display("FAIL: capture_done did not assert within 1,000,000 clock cycles.");
      $display("DSP valid samples observed=%0d", dsp_valid_count);
      $fatal(1);
    end

    $display("PASS: capture_done asserted after %0d clock cycles.", waited);
    $display("DSP valid count=%0d I range=[%0d,%0d] Q range=[%0d,%0d]",
             dsp_valid_count, dsp_i_min, dsp_i_max, dsp_q_min, dsp_q_max);

    if (dsp_valid_count < 1024)
      $display("WARNING: fewer than 1024 DSP valid samples were observed by the monitor.");

    if (dsp_i_min == dsp_i_max && dsp_q_min == dsp_q_max)
      $display("WARNING: DSP output values did not vary during capture.");

    // Wait for a complete VGA frame boundary, then inspect one full frame.
    timeout_cycles = 0;
    while (VGA_VS !== 1'b0 && timeout_cycles < 1000000) begin
      @(posedge CLOCK_50);
      timeout_cycles = timeout_cycles + 1;
    end
    if (VGA_VS !== 1'b0) begin
      $display("FAIL: VGA_VS never entered its active-low sync pulse.");
      $fatal(1);
    end

    @(posedge VGA_VS);
    @(negedge VGA_VS);

    green_pixels = 0;
    cyan_pixels = 0;
    white_pixels = 0;
    active_pixels = 0;

    // 800 horizontal clocks x 525 lines = 420,000 VGA pixel clocks/frame.
    repeat (420000) begin
      @(posedge VGA_CLK);
      #1;
      if (VGA_BLANK_N === 1'b1) begin
        active_pixels = active_pixels + 1;
        if (VGA_G > 8'd200 && VGA_R < 8'd20 && VGA_B < 8'd20)
          green_pixels = green_pixels + 1;
        else if (VGA_G > 8'd200 && VGA_B > 8'd200 && VGA_R < 8'd20)
          cyan_pixels = cyan_pixels + 1;
        else if (VGA_R > 8'd200 && VGA_G > 8'd200 && VGA_B > 8'd200)
          white_pixels = white_pixels + 1;
      end
    end

    $display("VGA frame results: active=%0d green=%0d cyan=%0d white=%0d",
             active_pixels, green_pixels, cyan_pixels, white_pixels);
    $display("VGA sync transitions: HS=%0d VS=%0d", hs_edges, vs_edges);

    if (active_pixels == 640*480)
      $display("PASS: VGA active-video pixel count is 640x480.");
    else
      $display("WARNING: active-video pixel count was %0d, expected 307200.", active_pixels);

    if (green_pixels > 0)
      $display("PASS: green I waveform pixels detected.");
    else
      $display("FAIL: no green I waveform pixels detected.");

    if (cyan_pixels > 0)
      $display("PASS: cyan Q waveform pixels detected.");
    else
      $display("FAIL: no cyan Q waveform pixels detected.");

    if (hs_edges > 0 && vs_edges > 0)
      $display("PASS: horizontal and vertical sync transitions detected.");
    else
      $display("FAIL: VGA sync transitions missing.");

    $display("FINAL tag=%s capture_done=%0b dsp_valid=%0d I=[%0d,%0d] Q=[%0d,%0d] active=%0d green=%0d cyan=%0d white=%0d",
             tag, dut.capture_done, dsp_valid_count, dsp_i_min, dsp_i_max,
             dsp_q_min, dsp_q_max, active_pixels, green_pixels, cyan_pixels, white_pixels);

    if (green_pixels == 0 || cyan_pixels == 0 || hs_edges == 0 || vs_edges == 0)
      $fatal(1, "Integrated VGA test failed. See diagnostics above.");

    $display("PASS: integrated DSP-to-VGA test completed.");
    $finish;
  end

  initial begin
    #500000000;
    $fatal(1, "Global simulation timeout.");
  end
endmodule
