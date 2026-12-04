// tb/tb_util.svh -- shared, simulation-only helpers included INSIDE every unit testbench module.
// Provides:
//   tb_in_mem[] / tb_n_in           dynamic array of <= 64-bit hex words loaded by tb_load_hex()
//   tb_load_hex(path)               reads one word per line ($fwrite "%0h" format; '//' comment and
//                                   empty lines ignored), $fatal with the path when it cannot be opened
//   tb_get_plusargs()               fills tb_case / tb_n_in_plus / tb_n_out_plus / tb_mode / tb_interp_sel
//                                   from the meta.plusargs line passed to vvp (plan D2; the only control path)
//   tb_open_out(path)               $fopen for writing, $fatal with the path on failure
//   tb_write_latency(path, n)       writes "out_valid=<n>" (design 10.1)
//   tb_watchdog(...)                see below (declared as a task; the testbench instantiates the check)
// iverilog has no `ref` ports, so the loaded array is a module-scope variable rather than an argument.
logic [63:0] tb_in_mem [];
int          tb_n_in;
string       tb_case;
int          tb_n_in_plus, tb_n_out_plus, tb_mode, tb_interp_sel;

function automatic bit tb_is_data_line(input string line);
  if (line.len() < 2) return 1'b0;                 // "\n" alone or empty
  if (line.substr(0, 1) == "//") return 1'b0;
  return 1'b1;
endfunction

task automatic tb_load_hex(input string path);
  int fd, n, i;
  string line;
  logic [63:0] v;
  fd = $fopen(path, "r");
  if (fd == 0) $fatal(1, "tb_load_hex: cannot open %s", path);
  n = 0;
  while ($fgets(line, fd)) if (tb_is_data_line(line)) n++;
  $fclose(fd);
  if (n == 0) $fatal(1, "tb_load_hex: %s holds no data words", path);
  tb_in_mem = new[n];
  fd = $fopen(path, "r");
  i = 0;
  while ($fgets(line, fd)) begin
    if (!tb_is_data_line(line)) continue;
    if ($sscanf(line, "%h", v) != 1) $fatal(1, "tb_load_hex: %s line %0d: malformed hex '%s'", path, i + 1, line);
    tb_in_mem[i] = v;
    i++;
  end
  $fclose(fd);
  tb_n_in = n;
endtask

task automatic tb_get_plusargs();
  if (!$value$plusargs("CASE=%s", tb_case)) $fatal(1, "+CASE=<case> plusarg missing (pass meta.plusargs to vvp)");
  if (!$value$plusargs("N_IN=%d", tb_n_in_plus)) $fatal(1, "+N_IN plusarg missing");
  if (!$value$plusargs("N_OUT=%d", tb_n_out_plus)) $fatal(1, "+N_OUT plusarg missing");
  if (!$value$plusargs("MODE=%d", tb_mode)) $fatal(1, "+MODE plusarg missing");
  if (!$value$plusargs("INTERP_SEL=%d", tb_interp_sel)) $fatal(1, "+INTERP_SEL plusarg missing");
endtask

function automatic int tb_open_out(input string path);
  int fd;
  fd = $fopen(path, "w");
  if (fd == 0) $fatal(1, "tb_open_out: cannot open %s for writing", path);
  return fd;
endfunction

task automatic tb_write_latency(input string path, input int latency);
  int fd;
  fd = tb_open_out(path);
  $fwrite(fd, "out_valid=%0d\n", latency);
  $fclose(fd);
endtask
