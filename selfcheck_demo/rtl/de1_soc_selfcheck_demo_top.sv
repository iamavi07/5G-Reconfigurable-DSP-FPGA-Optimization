
// selfcheck_demo/rtl/de1_soc_selfcheck_demo_top.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Original verified DE1-SoC selfcheck demo with integrated VGA I/Q waveform display.
//
// Preserved functionality:
//   - Original DSP processing using dsp_top_proposed
//   - Original ROM stimulus and cadence
//   - Original switch configuration and apply logic
//   - Original DAC capture and slow replay
//   - Original golden-signature self-check
//   - Original HEX and LED status indicators
//
// Added functionality:
//   - VGA 640x480 waveform display of captured I and Q samples
//   - I waveform: green
//   - Q waveform: cyan
//   - I/Q overlap: white
//
// Final target: de1_soc_selfcheck_demo
// ---------------------------------------------------------------------------------------------

module de1_soc_selfcheck_demo_top #(
  parameter int N_IN = 4096,
  parameter ROM_FILE = "data/input/qam64_bw100_L16_base_cordic_iq.hex",
  parameter int P_IN = 32
) (
  input  logic       CLOCK_50,
  input  logic [3:0] KEY,
  output logic [9:0] LEDR,
  input  logic [9:0] SW,
  output logic [6:0] HEX0, HEX1, HEX2, HEX3, HEX4, HEX5,
  output logic [7:0] DAC_GPIO,

  // VGA display outputs
  output logic       VGA_CLK,
  output logic       VGA_HS,
  output logic       VGA_VS,
  output logic       VGA_BLANK_N,
  output logic       VGA_SYNC_N,
  output logic [7:0] VGA_R,
  output logic [7:0] VGA_G,
  output logic [7:0] VGA_B
);

  localparam int ADDR_W = $clog2(N_IN);
  localparam int CNT_W  = $clog2(P_IN);

  logic clk, rst_n;
  logic [9:0] sw_meta, sw_sync;
  logic key1_meta, key1_sync, key1_prev;
  logic [1:0] mode_cfg, quality_cfg, mod_cfg, bw_cfg;
  logic core_rst_n;

  logic [3:0] apply_count;
  logic apply_busy;
  logic apply_seen;
  logic [2:0] startup_count;
  logic samples_enabled;

  assign clk   = CLOCK_50;
  assign rst_n = KEY[0];

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      sw_meta <= '0;
      sw_sync <= '0;
      key1_meta <= 1'b1;
      key1_sync <= 1'b1;
      key1_prev <= 1'b1;
    end else begin
      sw_meta <= SW;
      sw_sync <= sw_meta;
      key1_meta <= KEY[1];
      key1_sync <= key1_meta;
      key1_prev <= key1_sync;
    end
  end

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      mode_cfg <= 2'd3;
      quality_cfg <= 2'd3;
      mod_cfg <= 2'd2;
      bw_cfg <= 2'd2;
      apply_count <= 4'd0;
      apply_busy <= 1'b0;
      apply_seen <= 1'b0;
    end else begin
      if (key1_prev && !key1_sync && !apply_busy) begin
        mode_cfg <= sw_sync[1:0];

        if (sw_sync[9]) begin
          // Explore: full selector configuration from the switches.
          quality_cfg <= sw_sync[4:3];
          mod_cfg     <= sw_sync[6:5];
          bw_cfg      <= sw_sync[8:7];
        end else begin
          // Normal: original research-demo configuration.
          quality_cfg <= sw_sync[2] ? 2'd1 : 2'd3;
          mod_cfg     <= 2'd2;
          bw_cfg      <= 2'd2;
        end

        apply_count <= 4'd8;
        apply_busy <= 1'b1;
        apply_seen <= 1'b1;

      end else if (apply_busy) begin
        if (apply_count == 4'd1) begin
          apply_count <= 4'd0;
          apply_busy <= 1'b0;
        end else begin
          apply_count <= apply_count - 1'b1;
        end
      end
    end
  end

  assign core_rst_n = rst_n && !apply_busy;

  always_ff @(posedge clk or negedge core_rst_n) begin
    if (!core_rst_n) begin
      startup_count <= 3'd0;
      samples_enabled <= 1'b0;
    end else if (!samples_enabled) begin
      if (startup_count == 3'd4)
        samples_enabled <= 1'b1;
      else
        startup_count <= startup_count + 1'b1;
    end
  end

  // ----------------------------------------------------------------
  // Stimulus ROM and cadence
  // ----------------------------------------------------------------

  logic [31:0] rom [0:N_IN-1];
  initial $readmemh(ROM_FILE, rom);

  logic [CNT_W-1:0] slot;
  logic [ADDR_W-1:0] addr;
  logic in_valid;
  logic [31:0] word;
  logic signed [15:0] i_in, q_in;

  always_ff @(posedge clk or negedge core_rst_n) begin
    if (!core_rst_n) begin
      slot <= '0;
      addr <= '0;
      in_valid <= 1'b0;
      word <= '0;
    end else if (!samples_enabled) begin
      slot <= '0;
      addr <= '0;
      in_valid <= 1'b0;
      word <= '0;
    end else begin
      slot <= slot + 1'b1;
      in_valid <= (slot == '0);

      if (slot == '0) begin
        word <= rom[addr];
        addr <= (addr == ADDR_W'(N_IN - 1)) ? '0 : addr + 1'b1;
      end
    end
  end

  assign i_in = word[31:16];
  assign q_in = word[15:0];

  // ----------------------------------------------------------------
  // DSP core
  // ----------------------------------------------------------------

  logic        iq_valid, out_valid, sel_fallback;
  logic [15:0] iq_i_out, iq_q_out;
  logic [6:0]  amp_out, phase_out, theta_out, phase1_out, phase2_out;
  logic [2:0]  level_out;
  logic [1:0]  interp_sel_out;
  logic [5:0]  sat_flags;
  logic [1:0]  mode_sel, quality_profile;

  assign mode_sel        = mode_cfg;
  assign quality_profile = quality_cfg;

  dsp_top_proposed u_top (
    .clk,
    .rst_n(core_rst_n),
    .in_valid,
    .i_in,
    .q_in,
    .mode_sel,
    .mod_sel(mod_cfg),
    .bw_sel(bw_cfg),
    .quality_profile,
    .interp_sel_port(2'd2),
    .iq_valid,
    .iq_i_out,
    .iq_q_out,
    .out_valid,
    .amp_out,
    .phase_out,
    .theta_out,
    .phase1_out,
    .phase2_out,
    .level_out,
    .interp_sel_out,
    .sel_fallback,
    .sat_flags
  );

  // ----------------------------------------------------------------
  // I/Q sample capture, DAC replay and VGA memory read interface
  // ----------------------------------------------------------------

  logic [3:0] dac_i, dac_q;
  logic capture_done;

  logic [9:0] vga_sample_addr;
  logic       vga_sample_rd_en;
  logic signed [12:0] vga_sample_i;
  logic signed [12:0] vga_sample_q;

  iq_dac_capture_replay #(
    .DEPTH(1024),
    .REPLAY_DIV(500)
  ) u_dac_replay (
    .clk(CLOCK_50),
    .rst_n(core_rst_n),
    .iq_valid(iq_valid),
    .iq_i_out(iq_i_out),
    .iq_q_out(iq_q_out),

    .dac_i(dac_i),
    .dac_q(dac_q),
    .capture_done(capture_done),

    // VGA sample memory read interface
    .sample_addr(vga_sample_addr),
    .sample_rd_en(vga_sample_rd_en),
    .sample_i(vga_sample_i),
    .sample_q(vga_sample_q)
  );

  assign DAC_GPIO[3:0] = dac_i;
  assign DAC_GPIO[7:4] = dac_q;

  // ----------------------------------------------------------------
  // VGA waveform display
  // ----------------------------------------------------------------

  vga_waveform_display u_vga_display (
    .clk_50(CLOCK_50),
    .rst_n(core_rst_n),

    .capture_done(capture_done),

    .sample_i(vga_sample_i),
    .sample_q(vga_sample_q),

    .sample_addr(vga_sample_addr),
    .sample_rd_en(vga_sample_rd_en),

    .VGA_CLK(VGA_CLK),
    .VGA_HS(VGA_HS),
    .VGA_VS(VGA_VS),
    .VGA_BLANK_N(VGA_BLANK_N),
    .VGA_SYNC_N(VGA_SYNC_N),

    .VGA_R(VGA_R),
    .VGA_G(VGA_G),
    .VGA_B(VGA_B)
  );

  // ----------------------------------------------------------------
  // B2: On-board golden-signature check
  // ----------------------------------------------------------------

  logic [1:0] iq_state, scs_state;
  logic [31:0] iq_crc, scs_crc;

  selfcheck_unit u_chk (
    .clk,
    .rst_n(core_rst_n),
    .mode(mode_cfg),
    .sel(interp_sel_out),
    .iq_valid,
    .iq_word({iq_i_out, iq_q_out}),
    .out_valid,
    .out_word({
      amp_out,
      phase_out,
      theta_out,
      phase1_out,
      phase2_out,
      level_out,
      6'b000000
    }),
    .iq_state,
    .scs_state,
    .iq_crc,
    .scs_crc
  );

  // ----------------------------------------------------------------
  // Seven-segment display decoder
  // ----------------------------------------------------------------

  function automatic logic [6:0] seg7(input logic [4:0] value);
    case (value)
      5'd0:  seg7 = 7'b0000001;
      5'd1:  seg7 = 7'b1001111;
      5'd2:  seg7 = 7'b0010010;
      5'd3:  seg7 = 7'b0000110;
      5'd4:  seg7 = 7'b1001100;
      5'd5:  seg7 = 7'b0100100;
      5'd6:  seg7 = 7'b0100000;
      5'd7:  seg7 = 7'b0001111;
      5'd8:  seg7 = 7'b0000000;
      5'd9:  seg7 = 7'b0000100;
      5'd10: seg7 = 7'b0001000;
      5'd11: seg7 = 7'b1100000;
      5'd12: seg7 = 7'b0110001;
      5'd13: seg7 = 7'b1000010;
      5'd14: seg7 = 7'b0110000;
      5'd15: seg7 = 7'b0111000;
      5'd16: seg7 = 7'b1111111;
      5'd17: seg7 = 7'b1110001;
      5'd18: seg7 = 7'b0011000;
      5'd19: seg7 = 7'b1111110;
      default: seg7 = 7'b1111111;
    endcase
  endfunction

  function automatic logic [6:0] seg7_de1(input logic [4:0] value);
    logic [6:0] conventional;
    begin
      conventional = seg7(value);
      seg7_de1 = {
        conventional[0],
        conventional[1],
        conventional[2],
        conventional[3],
        conventional[4],
        conventional[5],
        conventional[6]
      };
    end
  endfunction

  function automatic logic [4:0] chk_code(input logic [1:0] st);
    case (st)
      2'd1:    chk_code = 5'd18;
      2'd2:    chk_code = 5'd15;
      default: chk_code = 5'd19;
    endcase
  endfunction

  // ----------------------------------------------------------------
  // LED activity indicators
  // ----------------------------------------------------------------

  logic [22:0] input_led_count, iq_led_count, output_led_count;

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      input_led_count <= '0;
      iq_led_count <= '0;
      output_led_count <= '0;
    end else begin
      if (in_valid)
        input_led_count <= 23'd5000000;
      else if (input_led_count != 0)
        input_led_count <= input_led_count - 1'b1;

      if (iq_valid)
        iq_led_count <= 23'd5000000;
      else if (iq_led_count != 0)
        iq_led_count <= iq_led_count - 1'b1;

      if (out_valid)
        output_led_count <= 23'd5000000;
      else if (output_led_count != 0)
        output_led_count <= output_led_count - 1'b1;
    end
  end

  // ----------------------------------------------------------------
  // Original HEX and LED assignments
  // ----------------------------------------------------------------

  assign HEX5 = seg7_de1(chk_code(iq_state));
  assign HEX4 = seg7_de1(
    (interp_sel_out == 2'd2) ? 5'd1 :
    (interp_sel_out == 2'd3) ? 5'd3 : 5'd16
  );
  assign HEX3 = seg7_de1(
    (interp_sel_out == 2'd0) ? 5'd4 :
    (interp_sel_out == 2'd1) ? 5'd8 :
    (interp_sel_out == 2'd2) ? 5'd6 : 5'd2
  );
  assign HEX2 = seg7_de1(chk_code(scs_state));
  assign HEX1 = seg7_de1({3'b000, quality_cfg});
  assign HEX0 = seg7_de1({3'b000, mode_cfg});

  assign LEDR[9:4] = sat_flags;
  assign LEDR[3] = sw_sync[2];
  assign LEDR[0] = (input_led_count != 0);
  assign LEDR[1] = (iq_led_count != 0);
  assign LEDR[2] = apply_seen;

endmodule
