// rtl/top/de1_soc_demo_top.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : DE1-SoC hardware demo top (design 8, plan D11). Runs dsp_top_proposed directly from
//             CLOCK_50 (no PLL in v1; a PLL is listed as future work), rst_n = KEY[0] (active-low
//             push button), feeds the core from an on-chip stimulus ROM ($readmemh of the
//             qam64_bw100_L16_base_cordic input hex, N_IN words, wrapping) at exactly one sample
//             per P_IN = 32 cycles, and XOR-reduces every output onto LEDR[9:0] so that nothing is
//             pruned by synthesis:
//               - the 44-bit SCS field set {amp, phase, theta, phase1, phase2, level3, 6'b0} on out_valid,
//               - {iq_i_out, iq_q_out} on iq_valid,
//               - interp_sel_out, sel_fallback and sat_flags every cycle.
//             Static configuration: mode_sel = KEY[2:1] (3 = multilevel outphasing when released),
//             mod_sel = 2 (64-QAM), bw_sel = 2 (100 MHz) -- the stimulus ROM's configuration --
//             quality_profile = KEY[3] ? 1 : 3, interp_sel_port = 2 (ignored by source 2).
//             The LEDR pattern is a functional "alive" indicator only; the measurement revisions
//             (VIRTUAL_PIN tops) are the ones compared in the report. The ROM hex is gitignored
//             (regenerate with fixed_point_model --case qam64_bw100_L16_base_cordic).
// Parameters: N_IN (stimulus ROM depth, 4096 = N_in of the 2048-symbol case), ROM_FILE, P_IN (32).
// Ports     : CLOCK_50, KEY[3:0] (active-low), LEDR[9:0].
// Latency   : as dsp_top_proposed; irrelevant for the demo.
// Mirrors   : nothing (board demo; the regression uses tb_dsp_top on the same core).
// ---------------------------------------------------------------------------------------------
module de1_soc_demo_top #(
  parameter int N_IN = 4096,
  parameter ROM_FILE = "data/input/qam64_bw100_L16_base_cordic_iq.hex",
  parameter int P_IN = 32
) (
  input  logic       CLOCK_50,
  input  logic [3:0] KEY,
  output logic [9:0] LEDR
);
  localparam int ADDR_W = $clog2(N_IN);
  localparam int CNT_W  = $clog2(P_IN);

  logic clk, rst_n;
  assign clk   = CLOCK_50;
  assign rst_n = KEY[0];

  // ---------------------------------------------------------------- stimulus ROM + cadence
  logic [31:0]       rom [0:N_IN-1];
  initial $readmemh(ROM_FILE, rom);

  logic [CNT_W-1:0]  slot;
  logic [ADDR_W-1:0] addr;
  logic              in_valid;
  logic [31:0]       word;
  logic signed [15:0] i_in, q_in;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      slot <= '0; addr <= '0; in_valid <= 1'b0; word <= '0;
    end else begin
      slot     <= slot + 1'b1;
      in_valid <= (slot == '0);
      if (slot == '0) begin
        word <= rom[addr];
        addr <= (addr == ADDR_W'(N_IN - 1)) ? '0 : addr + 1'b1;
      end
    end
  end
  assign i_in = word[31:16];
  assign q_in = word[15:0];

  // ---------------------------------------------------------------- core
  logic        iq_valid, out_valid, sel_fallback;
  logic [15:0] iq_i_out, iq_q_out;
  logic [6:0]  amp_out, phase_out, theta_out, phase1_out, phase2_out;
  logic [2:0]  level_out;
  logic [1:0]  interp_sel_out;
  logic [5:0]  sat_flags;
  logic [1:0]  mode_sel, quality_profile;

  assign mode_sel        = KEY[2:1];
  assign quality_profile = KEY[3] ? 2'd1 : 2'd3;

  dsp_top_proposed u_top (
    .clk, .rst_n, .in_valid, .i_in, .q_in, .mode_sel, .mod_sel(2'd2), .bw_sel(2'd2), .quality_profile,
    .interp_sel_port(2'd2), .iq_valid, .iq_i_out, .iq_q_out, .out_valid, .amp_out, .phase_out, .theta_out,
    .phase1_out, .phase2_out, .level_out, .interp_sel_out, .sel_fallback, .sat_flags
  );

  // ---------------------------------------------------------------- XOR reduction onto LEDR
  logic [43:0] scs_word;
  logic [49:0] scs_pad;    // 44 -> 50 bits = 5 x 10
  logic [31:0] iq_word;
  logic [39:0] iq_pad;     // 32 -> 40 bits = 4 x 10
  logic [9:0]  fold_scs, fold_iq, fold_ctl, led_q;

  assign scs_word = {amp_out, phase_out, theta_out, phase1_out, phase2_out, level_out, 6'b0};
  assign scs_pad  = {6'b0, scs_word};
  assign iq_word  = {iq_i_out, iq_q_out};
  assign iq_pad   = {8'b0, iq_word};
  assign fold_scs = scs_pad[9:0] ^ scs_pad[19:10] ^ scs_pad[29:20] ^ scs_pad[39:30] ^ scs_pad[49:40];
  assign fold_iq  = iq_pad[9:0] ^ iq_pad[19:10] ^ iq_pad[29:20] ^ iq_pad[39:30];
  assign fold_ctl = {1'b0, interp_sel_out, sel_fallback, sat_flags};

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) led_q <= '0;
    else        led_q <= led_q ^ (out_valid ? fold_scs : 10'd0) ^ (iq_valid ? fold_iq : 10'd0) ^ fold_ctl;
  end
  assign LEDR = led_q;
endmodule
