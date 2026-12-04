// selfcheck_demo/tb/tb_selfcheck.sv
// Board-level testbench of de1_soc_selfcheck_demo_top. It behaves like a person at the board:
//   press KEY0 (reset), set the switches, press KEY1 (apply), wait for the self-check, read the displays.
// Plusargs: +SW=<hex 10-bit switch value>  +APPLY=<0|1> (press KEY1 after setting SW, default 1)
//           +TAG=<text printed in the result line>
// Prints one RESULT line per run:  mode, quality, L, HEX5 (I/Q check), HEX2 (SCS check), CRC values.
`timescale 1ns/1ps
module tb_selfcheck #(
  parameter ROM_FILE = "data/input/qam64_bw100_L16_base_cordic_iq.hex"
);
  import selfcheck_pkg::*;
  logic CLOCK_50 = 1'b0;
  always #10 CLOCK_50 = ~CLOCK_50;                    // 50 MHz

  logic [3:0] KEY = 4'b1111;
  logic [9:0] SW  = 10'd0;
  wire  [9:0] LEDR;
  wire  [6:0] HEX0, HEX1, HEX2, HEX3, HEX4, HEX5;

  de1_soc_selfcheck_demo_top #(.ROM_FILE(ROM_FILE)) dut (
    .CLOCK_50, .KEY, .LEDR, .SW, .HEX0, .HEX1, .HEX2, .HEX3, .HEX4, .HEX5
  );

  // HEX pins are {g,f,e,d,c,b,a}, active low: decode the lit segments back to a character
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

  int unsigned sw_val, apply, waited;
  string tag;
  localparam int TIMEOUT_CYCLES = 400000;

  initial begin
    if (!$value$plusargs("SW=%h", sw_val)) sw_val = 0;
    if (!$value$plusargs("APPLY=%d", apply)) apply = 1;
    if (!$value$plusargs("TAG=%s", tag)) tag = "run";

    repeat (4) @(posedge CLOCK_50);
    KEY[0] = 1'b0;                                    // reset
    repeat (6) @(posedge CLOCK_50);
    KEY[0] = 1'b1;
    repeat (20) @(posedge CLOCK_50);
    if (apply != 0) begin
      SW = sw_val[9:0];
      repeat (10) @(posedge CLOCK_50);
      KEY[1] = 1'b0;                                  // press apply
      repeat (6) @(posedge CLOCK_50);
      KEY[1] = 1'b1;
    end
    waited = 0;
    while ((dut.iq_state == 2'd0 || dut.scs_state == 2'd0) && waited < TIMEOUT_CYCLES) begin
      @(posedge CLOCK_50);
      waited++;
    end
    repeat (5) @(posedge CLOCK_50);
    $display("RESULT tag=%s sw=%03h mode=%0d quality=%0d mod=%0d bw=%0d L=%s%s HEX5(IQ)=%s HEX2(SCS)=%s crc_iq=%08h crc_scs=%08h exp_iq=%08h exp_scs=%08h fallback=%0b sat=%06b cycles=%0d",
             tag, SW, dut.mode_cfg, dut.quality_cfg, dut.mod_cfg, dut.bw_cfg,
             seg_char(HEX4), seg_char(HEX3), seg_char(HEX5), seg_char(HEX2),
             dut.iq_crc, dut.scs_crc, exp_iq({dut.mode_cfg, dut.interp_sel_out}), exp_scs({dut.mode_cfg, dut.interp_sel_out}),
             LEDR[3], LEDR[9:4], waited);
    $finish;
  end
endmodule
