// selfcheck_demo/rtl/selfcheck_unit.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : On-board "golden signature" check. In plain words: a signature (here a CRC-32) is one
//             32-bit number that summarises a long stream of data. If even one bit of one word differs,
//             the signature differs. This unit watches the two output streams of the DSP core
//               - the interpolated I/Q words   {iq_i_out, iq_q_out}                          (32 bits)
//               - the SCS words {amp, phase, theta, phase1, phase2, level, 6'b0}              (44 bits)
//             computes a CRC-32 over the FIRST pass of the stimulus ROM (N_IN * L words per stream) and
//             compares it with the constant that the Python model produced for the same mode and L.
//             Result per stream: 0 = still checking, 1 = PASS, 2 = FAIL (latched until the next reset).
// Parameters: N_IN = ROM depth (4096).
// Ports     : clk; rst_n (the CORE reset, so the check restarts together with the core); mode, sel
//             (applied SCS mode and interp_sel_out, 0..3 = L 4, 8, 16, 32); iq_valid/iq_word;
//             out_valid/out_word; iq_state, scs_state; iq_crc, scs_crc (final CRC-32, valid once the
//             state is non-zero; for simulation and SignalTap).
// CRC       : standard reflected CRC-32 (init 0xFFFFFFFF, final XOR 0xFFFFFFFF) = Python zlib.crc32 over
//             the words written little-endian (see selfcheck_pkg.sv).
// Latency   : none (combinational CRC update, one word per clock at most).
// ---------------------------------------------------------------------------------------------
module selfcheck_unit
  import selfcheck_pkg::*;
#(
  parameter int N_IN = selfcheck_pkg::N_IN
) (
  input  logic        clk,
  input  logic        rst_n,
  input  logic [1:0]  mode,
  input  logic [1:0]  sel,
  input  logic        iq_valid,
  input  logic [31:0] iq_word,
  input  logic        out_valid,
  input  logic [43:0] out_word,
  output logic [1:0]  iq_state,
  output logic [1:0]  scs_state,
  output logic [31:0] iq_crc,
  output logic [31:0] scs_crc
);
  localparam logic [31:0] POLY = 32'hEDB88320;

  // bit-serial reflected CRC-32 unrolled over the data bits of one word (pure XOR network in hardware)
  function automatic logic [31:0] crc32_32(input logic [31:0] crc, input logic [31:0] d);
    logic [31:0] c;
    logic        fb;
    c = crc;
    for (int i = 0; i < 32; i++) begin
      fb = c[0] ^ d[i];
      c  = (c >> 1) ^ (fb ? POLY : 32'h0);
    end
    crc32_32 = c;
  endfunction

  function automatic logic [31:0] crc32_48(input logic [31:0] crc, input logic [47:0] d);
    logic [31:0] c;
    logic        fb;
    c = crc;
    for (int i = 0; i < 48; i++) begin
      fb = c[0] ^ d[i];
      c  = (c >> 1) ^ (fb ? POLY : 32'h0);
    end
    crc32_48 = c;
  endfunction

  logic [17:0] cnt_i, cnt_s, target;
  logic [31:0] crc_i, crc_s, next_i, next_s;
  logic        done_i, done_s;
  logic [3:0]  idx;
  logic [2:0]  shamt;

  assign idx    = {mode, sel};
  assign shamt  = {1'b0, sel} + 3'd2;            // 3 bits wide on purpose: sel = 3 needs a shift of 5
  assign target = 18'(N_IN) << shamt;            // N_IN * L words per stream = N_IN * (4 << sel)
  assign next_i = crc32_32(crc_i, iq_word);
  assign next_s = crc32_48(crc_s, {4'b0000, out_word});

  always_ff @(posedge clk or negedge rst_n) begin
    if (!rst_n) begin
      crc_i <= 32'hFFFFFFFF; crc_s <= 32'hFFFFFFFF;
      cnt_i <= '0;           cnt_s <= '0;
      done_i <= 1'b0;        done_s <= 1'b0;
      iq_state <= 2'd0;      scs_state <= 2'd0;
      iq_crc <= '0;          scs_crc <= '0;
    end else begin
      if (iq_valid && !done_i) begin
        crc_i <= next_i;
        cnt_i <= cnt_i + 1'b1;
        if (cnt_i + 1'b1 == target) begin
          done_i   <= 1'b1;
          iq_crc   <= ~next_i;
          iq_state <= ((~next_i) == exp_iq(idx)) ? 2'd1 : 2'd2;
        end
      end
      if (out_valid && !done_s) begin
        crc_s <= next_s;
        cnt_s <= cnt_s + 1'b1;
        if (cnt_s + 1'b1 == target) begin
          done_s    <= 1'b1;
          scs_crc   <= ~next_s;
          scs_state <= ((~next_s) == exp_scs(idx)) ? 2'd1 : 2'd2;
        end
      end
    end
  end
endmodule
