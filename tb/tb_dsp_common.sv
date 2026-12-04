// tb/tb_dsp_common.sv
// ---------------------------------------------------------------------------------------------
// Purpose   : Directed check of dsp_common_pkg (and the shared constant rules alpha_of / rcp_of /
//             level_select arithmetic) against python/fixed_point/quantizer.py --emit-vectors.
//             Reads data/python_output/common/dsp_common_vectors.hex, one 136-bit word per line
//             {op[7:0], a[31:0], b[31:0], c[31:0], exp[31:0]}, evaluates every op in SystemVerilog
//             and writes data/rtl_output/common/dsp_common_vectors.hex with the exp field replaced
//             by the RTL result (compare_rtl.py --case common compares word-exact). $fatal if any
//             result differs from the Python expectation.
// Ops       : 0 rnd_shr(a, s=b)  1 sat_s(W=b, a)  2 sat_u(N=b, a)  3 resize_q(a, b -> c)
//             4 clz(W=b, a)  5 a*b (signed 16x16, D9 negative x negative)
//             6 level_select(A=a, W=b, N=c[7:0], force_top=c[8]) -> {k[7:0], t[23:0]}
//             7 alpha_of(i=a, ang_w=b)  8 rcp_of(k=a, W=b, N=c)
// Parameters: none. Control: +CASE (= common), +N_IN (vector count cross-check) via meta.plusargs.
// Latency   : n/a (purely combinational evaluation in an initial block).
// Mirrors   : quantizer.directed_vectors(); level_select op mirrors scs_model.level_select_scalar.
// ---------------------------------------------------------------------------------------------
module tb_dsp_common;
  import dsp_common_pkg::*;

  `include "tb/tb_util.svh"

  localparam int VEC_W = 136;
  logic [VEC_W-1:0] vec [];
  int n_vec;

  function automatic bit vec_data_line(input string line);
    if (line.len() < 2) return 1'b0;
    if (line.substr(0, 1) == "//") return 1'b0;
    return 1'b1;
  endfunction

  task automatic load_vectors(input string path);
    int fd, n, i;
    string line;
    logic [VEC_W-1:0] v;
    fd = $fopen(path, "r");
    if (fd == 0) $fatal(1, "tb_dsp_common: cannot open %s", path);
    n = 0;
    while ($fgets(line, fd)) if (vec_data_line(line)) n++;
    $fclose(fd);
    vec = new[n];
    fd = $fopen(path, "r");
    i = 0;
    while ($fgets(line, fd)) begin
      if (!vec_data_line(line)) continue;
      if ($sscanf(line, "%h", v) != 1) $fatal(1, "tb_dsp_common: malformed line %0d", i + 1);
      vec[i] = v;
      i++;
    end
    $fclose(fd);
    n_vec = n;
  endtask

  // Mirror of scs_model.level_select_scalar (design 5.3); level_select.sv (FEAT-004) implements
  // the same arithmetic with RCP as a packed localparam built from rcp_of.
  function automatic logic [31:0] level_select_ref(input logic signed [63:0] A, input int W, input int N,
                                                   input bit force_top);
    logic signed [63:0] one, k, t, t_raw;
    one = 64'sd1 <<< (W - 1);
    k = (A * N + one - 64'sd1) >>> (W - 1);
    if (force_top) k = N;
    if (k == 0) t = one;
    else begin
      t_raw = rnd_shr(A * rcp_of(int'(k), W, N), W - 1);
      t = (t_raw > one) ? one : t_raw;
    end
    return {k[7:0], t[23:0]};
  endfunction

  function automatic logic [31:0] eval_op(input logic [7:0] op, input logic signed [31:0] a,
                                          input logic signed [31:0] b, input logic signed [31:0] c);
    logic signed [63:0] r;
    logic signed [31:0] p;
    case (op)
      8'd0: r = rnd_shr(a, int'(b));
      8'd1: r = sat_s(int'(b), a);
      8'd2: r = sat_u(int'(b), a);
      8'd3: r = resize_q(a, int'(b), int'(c));
      8'd4: r = clz(int'(b), {32'd0, a});
      8'd5: begin
        p = $signed(a[15:0]) * $signed(b[15:0]);
        r = p;
      end
      8'd6: r = {32'd0, level_select_ref(a, int'(b), int'(c[7:0]), c[8])};
      8'd7: r = {48'd0, cordic_tables_pkg::alpha_of(int'(a), int'(b))};
      8'd8: r = rcp_of(int'(a), int'(b), int'(c));
      default: $fatal(1, "tb_dsp_common: unknown op %0d", op);
    endcase
    return r[31:0];
  endfunction

  initial begin
    int fd, n_mismatch;
    logic [VEC_W-1:0] w;
    logic [7:0] op;
    logic signed [31:0] a, b, c, e;
    logic [31:0] got;
    string in_path, out_path;
    tb_get_plusargs();
    in_path = {"data/python_output/", tb_case, "/dsp_common_vectors.hex"};
    out_path = {"data/rtl_output/", tb_case, "/dsp_common_vectors.hex"};
    load_vectors(in_path);
    if (n_vec != tb_n_in_plus)
      $fatal(1, "tb_dsp_common: %0d vectors in %s but +N_IN=%0d", n_vec, in_path, tb_n_in_plus);
    fd = tb_open_out(out_path);
    n_mismatch = 0;
    for (int i = 0; i < n_vec; i++) begin
      w = vec[i];                       // iverilog: no part-select on a dynamic-array element
      op = w[135:128];
      a = w[127:96];
      b = w[95:64];
      c = w[63:32];
      e = w[31:0];
      got = eval_op(op, a, b, c);
      $fwrite(fd, "%0h\n", {op, a, b, c, got});
      if (got !== e[31:0]) begin
        n_mismatch++;
        if (n_mismatch <= 20)
          $display("MISMATCH vec %0d: op %0d a=%0d b=%0d c=%0d expected %0d (0x%h) got %0d (0x%h)",
                   i, op, a, b, c, e, e, $signed(got), got);
      end
    end
    $fclose(fd);
    tb_write_latency({"data/rtl_output/", tb_case, "/latency.txt"}, 0);
    if (n_mismatch > 0) $fatal(1, "tb_dsp_common: %0d of %0d vectors mismatch", n_mismatch, n_vec);
    $display("tb_dsp_common: %0d vectors, 0 mismatches", n_vec);
    $finish;
  end
endmodule
