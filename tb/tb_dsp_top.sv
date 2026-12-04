// tb/tb_dsp_top.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : System testbench for every dsp_top wrapper (design 10.1, 10.2; plan D2, D6, item 31).
//             The wrapper is selected at compile time with -DTOP_WRAPPER=<wrapper> (default
//             dsp_top_baseline) and instantiated as `dut`. Sequence: rst_n low for 4 cycles, >= 4
//             idle cycles, then in_valid exactly once every P_IN = 32 cycles with the +N_IN words
//             of data/input/<case>_iq.hex ({I[15:0], Q[15:0]}). Static inputs from the plusargs:
//             mode_sel = +MODE, mod_sel = +MOD_SEL, bw_sel = +BW_SEL, quality_profile = +QP,
//             interp_sel_port = +INTERP_SEL. Source-0 wrappers must have FIXED_INTERP_SEL ==
//             +INTERP_SEL ($fatal otherwise); L* cases are refused on source-2 wrappers and Q*
//             cases on source-0/1 wrappers (design 13).
//             Records, with two independent counters that must both reach +N_OUT:
//               data/rtl_output/<case>/top.hex     44-bit {amp, phase, theta, phase1, phase2,
//                                                   level3, 6'b0} on every out_valid
//               data/rtl_output/<case>/top_iq.hex  {iq_i_out, iq_q_out} on every iq_valid
//               data/rtl_output/<case>/top_sel.txt {interp_sel_out, sel_fallback} at the first out_valid
//               data/rtl_output/<case>/latency.txt "out_valid=<n>" and "iq_valid=<n>"
//             and, through hierarchical probes into the core (simulation only, so Tier 1 covers
//             every stage of the chain and not just the top ports): hbf1/hbf2/hbf3 (hbf3 only
//             when L >= 8), cic_in/cic (L >= 16), interp, cordic|hybrid, acos (modes 2-3, t paired
//             with its own theta through a queue) and scs. A shortfall or excess on either top
//             stream is a $fatal naming the stream; a watchdog $fatals after 10 000 cycles without
//             out_valid. Optional +VCD=<path>: $dumpfile/$dumpvars(0, dut) after reset release and
//             $dumpoff at the end (the Power Analyzer toggle source, design 10.2).
// Parameters: P_IN (32), FLUSH (extra cycles after both streams are complete, to catch excess words).
// Control   : +CASE +N_IN +N_OUT +MODE +MOD_SEL +BW_SEL +QP +INTERP_SEL +EXP_SEL +EXP_FB
//             (meta.plusargs, D2) and the optional +VCD.
// Mirrors   : run_chain (fixed_point_model.py) via compare_rtl.py --case <case> (all stages).
// ---------------------------------------------------------------------------------------------
`ifndef TOP_WRAPPER
  `define TOP_WRAPPER dsp_top_baseline
`endif
`define TB_STRINGIFY(x) `"x`"

`timescale 1ns/1ps

module tb_dsp_top #(
  parameter int P_IN  = 32,
  parameter int FLUSH = 256
);
  `include "tb/tb_util.svh"

  localparam WRAPPER = `TB_STRINGIFY(`TOP_WRAPPER);

  logic clk = 1'b0;
  logic rst_n = 1'b0;
  always #5 clk = ~clk;

  logic               in_valid;
  logic signed [15:0] i_in, q_in;
  logic [1:0]         mode_sel, mod_sel, bw_sel, quality_profile, interp_sel_port;
  logic               iq_valid, out_valid, sel_fallback;
  logic [15:0]        iq_i_out, iq_q_out;
  logic [6:0]         amp_out, phase_out, theta_out, phase1_out, phase2_out;
  logic [2:0]         level_out;
  logic [1:0]         interp_sel_out;
  logic [5:0]         sat_flags;

  `TOP_WRAPPER dut (
    .clk, .rst_n, .in_valid, .i_in, .q_in, .mode_sel, .mod_sel, .bw_sel, .quality_profile, .interp_sel_port,
    .iq_valid, .iq_i_out, .iq_q_out, .out_valid, .amp_out, .phase_out, .theta_out, .phase1_out, .phase2_out,
    .level_out, .interp_sel_out, .sel_fallback, .sat_flags
  );

  // ---------------------------------------------------------------- plusargs beyond tb_util
  int tb_mod_sel, tb_bw_sel, tb_qp, tb_exp_sel, tb_exp_fb;
  string vcd_path;
  bit    vcd_on;

  function automatic bit has_q_field(input string s);
    // true when the case name carries a "_Q<q>_" selector field (design 10.1 grammar)
    string d;
    for (int i = 0; i + 3 < s.len(); i++) begin
      d = s.substr(i + 2, i + 2);
      if (s.substr(i, i + 1) == "_Q" && (d == "0" || d == "1" || d == "2" || d == "3") && s.substr(i + 3, i + 3) == "_")
        return 1'b1;
    end
    return 1'b0;
  endfunction

  // ---------------------------------------------------------------- recording state
  int fd_top, fd_iq, fd_hbf1, fd_hbf2, fd_hbf3, fd_cic_in, fd_cic, fd_interp, fd_cordic, fd_acos, fd_scs;
  int n_top = 0, n_iq = 0;
  int cycle = 0;
  int t_first_in = -1, t_first_out = -1, t_first_iq = -1;
  int silent = 0;
  bit sel_sampled = 1'b0;
  logic [2:0]  sel_word;
  logic [43:0] top_word, scs_word;
  bit probe_hbf3, probe_cic, probe_acos;
  logic [63:0] t_q [$];
  logic [63:0] t_pop;
  int ang_bits;

  always @(posedge clk) begin
    if (rst_n) begin
      if (in_valid && t_first_in < 0) t_first_in = cycle;
      // ---- top stream (44-bit SCS word on out_valid)
      if (out_valid) begin
        if (t_first_out < 0) t_first_out = cycle;
        top_word = {amp_out, phase_out, theta_out, phase1_out, phase2_out, level_out, 6'b0};
        $fwrite(fd_top, "%0h\n", top_word);
        n_top++;
        if (!sel_sampled) begin
          sel_word = {interp_sel_out, sel_fallback};
          sel_sampled = 1'b1;
        end
        silent = 0;
      end else begin
        silent++;
        if (silent > 10000) $fatal(1, "tb_dsp_top: watchdog -- out_valid silent for 10000 cycles (top %0d/%0d, top_iq %0d/%0d words)",
                                   n_top, tb_n_out_plus, n_iq, tb_n_out_plus);
      end
      // ---- top_iq stream (left-aligned interpolator output on iq_valid)
      if (iq_valid) begin
        if (t_first_iq < 0) t_first_iq = cycle;
        $fwrite(fd_iq, "%0h\n", {iq_i_out, iq_q_out});
        n_iq++;
      end
      // ---- per-stage probes into the core (simulation-only hierarchical references)
      if (dut.u_core.u_interp.hbf1_ov[0])
        $fwrite(fd_hbf1, "%0h\n", {dut.u_core.u_interp.hbf1_d[0], dut.u_core.u_interp.hbf1_d[1]});
      if (dut.u_core.u_interp.hbf2_ov[0])
        $fwrite(fd_hbf2, "%0h\n", {dut.u_core.u_interp.hbf2_d[0], dut.u_core.u_interp.hbf2_d[1]});
      if (probe_hbf3 && dut.u_core.u_interp.hbf3_ov[0]) begin
        $fwrite(fd_hbf3, "%0h\n", {dut.u_core.u_interp.hbf3_d[0], dut.u_core.u_interp.hbf3_d[1]});
        if (probe_cic)
          $fwrite(fd_cic_in, "%0h\n", {dut.u_core.u_interp.cic_in_d[0], dut.u_core.u_interp.cic_in_d[1]});
      end
      if (probe_cic && dut.u_core.u_interp.cic_ov[0])
        $fwrite(fd_cic, "%0h\n", {dut.u_core.u_interp.cic_d[0], dut.u_core.u_interp.cic_d[1]});
      if (dut.u_core.ip_valid)
        $fwrite(fd_interp, "%0h\n", {dut.u_core.ip_i, dut.u_core.ip_q});
      if (dut.u_core.g_scs.u_scs.c_valid)
        $fwrite(fd_cordic, "%0h\n", {dut.u_core.g_scs.u_scs.c_mag, dut.u_core.g_scs.u_scs.c_phase});
      if (probe_acos) begin
        if (dut.u_core.g_scs.u_scs.l_valid) t_q.push_back(64'(dut.u_core.g_scs.u_scs.l_t));
        if (dut.u_core.g_scs.u_scs.a_valid) begin
          if (t_q.size() == 0) $fatal(1, "tb_dsp_top: acos output without a pending level_select word");
          t_pop = t_q.pop_front();
          $fwrite(fd_acos, "%0h\n", (t_pop << ang_bits) | 64'(dut.u_core.g_scs.u_scs.a_theta));
        end
      end
      if (dut.u_core.g_scs.u_scs.out_valid) begin
        scs_word = {dut.u_core.g_scs.u_scs.amp_out, dut.u_core.g_scs.u_scs.phase_out, dut.u_core.g_scs.u_scs.theta_out,
                    dut.u_core.g_scs.u_scs.phase1_out, dut.u_core.g_scs.u_scs.phase2_out,
                    3'(dut.u_core.g_scs.u_scs.level_out), 6'b0};
        $fwrite(fd_scs, "%0h\n", scs_word);
      end
    end
    cycle = cycle + 1;
  end

  // ---------------------------------------------------------------- stimulus
  initial begin
    string in_path, out_dir;
    logic [63:0] w;
    int fd, waited;
    in_valid = 1'b0; i_in = '0; q_in = '0;
    mode_sel = 2'd3; mod_sel = '0; bw_sel = '0; quality_profile = '0; interp_sel_port = 2'd2;
    tb_get_plusargs();
    if (!$value$plusargs("MOD_SEL=%d", tb_mod_sel)) $fatal(1, "+MOD_SEL plusarg missing");
    if (!$value$plusargs("BW_SEL=%d", tb_bw_sel))   $fatal(1, "+BW_SEL plusarg missing");
    if (!$value$plusargs("QP=%d", tb_qp))           $fatal(1, "+QP plusarg missing");
    if (!$value$plusargs("EXP_SEL=%d", tb_exp_sel)) $fatal(1, "+EXP_SEL plusarg missing");
    if (!$value$plusargs("EXP_FB=%d", tb_exp_fb))   $fatal(1, "+EXP_FB plusarg missing");
    vcd_on = $value$plusargs("VCD=%s", vcd_path);
    if (tb_mode < 0 || tb_mode > 3 || tb_mod_sel < 0 || tb_mod_sel > 3 || tb_bw_sel < 0 || tb_bw_sel > 2 ||
        tb_qp < 0 || tb_qp > 3 || tb_interp_sel < 0 || tb_interp_sel > 3)
      $fatal(1, "tb_dsp_top: plusarg out of range (MODE %0d MOD_SEL %0d BW_SEL %0d QP %0d INTERP_SEL %0d)",
             tb_mode, tb_mod_sel, tb_bw_sel, tb_qp, tb_interp_sel);

    // wrapper / case compatibility (design 13) and the source-0 constant check
    if (dut.INTERP_SEL_SOURCE == 2 && !has_q_field(tb_case))
      $fatal(1, "tb_dsp_top: %s is a selector-driven (source 2) top but case %s is a fixed-L case", WRAPPER, tb_case);
    if (dut.INTERP_SEL_SOURCE != 2 && has_q_field(tb_case))
      $fatal(1, "tb_dsp_top: %s is a fixed-L / port-driven top but case %s is a Q* case", WRAPPER, tb_case);
    if (dut.INTERP_SEL_SOURCE == 0 && dut.FIXED_INTERP_SEL != tb_interp_sel)
      $fatal(1, "tb_dsp_top: %s has FIXED_INTERP_SEL = %0d but case %s needs interp_sel %0d",
             WRAPPER, dut.FIXED_INTERP_SEL, tb_case, tb_interp_sel);

    mode_sel = tb_mode[1:0];
    mod_sel = tb_mod_sel[1:0];
    bw_sel = tb_bw_sel[1:0];
    quality_profile = tb_qp[1:0];
    interp_sel_port = tb_interp_sel[1:0];
    probe_hbf3 = (tb_interp_sel != 0);
    probe_cic  = (tb_interp_sel >= 2);
    probe_acos = (tb_mode >= 2);
    ang_bits   = $bits(dut.u_core.g_scs.u_scs.a_theta);

    in_path = {"data/input/", tb_case, "_iq.hex"};
    out_dir = {"data/rtl_output/", tb_case};
    tb_load_hex(in_path);
    if (tb_n_in != tb_n_in_plus)
      $fatal(1, "tb_dsp_top: %s has %0d words but +N_IN=%0d", in_path, tb_n_in, tb_n_in_plus);
    fd_top    = tb_open_out({out_dir, "/top.hex"});
    fd_iq     = tb_open_out({out_dir, "/top_iq.hex"});
    fd_hbf1   = tb_open_out({out_dir, "/hbf1.hex"});
    fd_hbf2   = tb_open_out({out_dir, "/hbf2.hex"});
    fd_interp = tb_open_out({out_dir, "/interp.hex"});
    fd_cordic = tb_open_out({out_dir, (dut.USE_HYBRID_CORDIC ? "/hybrid.hex" : "/cordic.hex")});
    fd_scs    = tb_open_out({out_dir, "/scs.hex"});
    fd_hbf3   = probe_hbf3 ? tb_open_out({out_dir, "/hbf3.hex"}) : 0;
    fd_cic_in = probe_cic  ? tb_open_out({out_dir, "/cic_in.hex"}) : 0;
    fd_cic    = probe_cic  ? tb_open_out({out_dir, "/cic.hex"}) : 0;
    fd_acos   = probe_acos ? tb_open_out({out_dir, "/acos.hex"}) : 0;
    $display("tb_dsp_top: %s (hybrid %0d, source %0d, fixed %0d) case %s mode %0d mod %0d bw %0d qp %0d interp_sel %0d expected {%0d,%0d}; cfg_hash %s",
             WRAPPER, dut.USE_HYBRID_CORDIC, dut.INTERP_SEL_SOURCE, dut.FIXED_INTERP_SEL, tb_case, tb_mode, tb_mod_sel,
             tb_bw_sel, tb_qp, tb_interp_sel, tb_exp_sel, tb_exp_fb, precision_config_pkg::CFG_HASH);
    $display("tb_dsp_top: %0d input words, expecting %0d words on each of top / top_iq", tb_n_in, tb_n_out_plus);

    // reset 4 cycles, then >= 4 idle cycles (D6)
    repeat (4) @(posedge clk);
    rst_n <= 1'b1;
`ifndef SYNTHESIS
    if (vcd_on) begin
      $dumpfile(vcd_path);
      $dumpvars(0, dut);
      $display("tb_dsp_top: VCD -> %s", vcd_path);
    end
`endif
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
    // drain: wait until both streams are complete (the watchdog covers a stalled DUT)
    waited = 0;
    while ((n_top < tb_n_out_plus || n_iq < tb_n_out_plus) && waited < 20000) begin
      @(posedge clk);
      waited++;
    end
    repeat (FLUSH) @(posedge clk);
`ifndef SYNTHESIS
    if (vcd_on) $dumpoff;
`endif
    $fclose(fd_top); $fclose(fd_iq); $fclose(fd_hbf1); $fclose(fd_hbf2); $fclose(fd_interp); $fclose(fd_cordic); $fclose(fd_scs);
    if (probe_hbf3) $fclose(fd_hbf3);
    if (probe_cic) begin $fclose(fd_cic_in); $fclose(fd_cic); end
    if (probe_acos) $fclose(fd_acos);
    if (n_top != tb_n_out_plus)
      $fatal(1, "tb_dsp_top: top stream has %0d words, expected %0d (%s)", n_top, tb_n_out_plus, n_top < tb_n_out_plus ? "shortfall" : "excess");
    if (n_iq != tb_n_out_plus)
      $fatal(1, "tb_dsp_top: top_iq stream has %0d words, expected %0d (%s)", n_iq, tb_n_out_plus, n_iq < tb_n_out_plus ? "shortfall" : "excess");
    if (probe_acos && t_q.size() != 0)
      $fatal(1, "tb_dsp_top: %0d level_select words never reached the acos output", t_q.size());
    fd = tb_open_out({out_dir, "/top_sel.txt"});
    $fwrite(fd, "%0h\n", sel_word);
    $fclose(fd);
    fd = tb_open_out({out_dir, "/latency.txt"});
    $fwrite(fd, "out_valid=%0d\niq_valid=%0d\n", t_first_out - t_first_in, t_first_iq - t_first_in);
    $fclose(fd);
    $display("tb_dsp_top: %0d top words, %0d top_iq words, latency out_valid=%0d iq_valid=%0d, top_sel %0h (interp_sel %0d fallback %0d), sat_flags %06b",
             n_top, n_iq, t_first_out - t_first_in, t_first_iq - t_first_in, sel_word, interp_sel_out, sel_fallback, sat_flags);
    $finish;
  end
endmodule
