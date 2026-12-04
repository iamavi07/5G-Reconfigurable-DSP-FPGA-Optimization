// rtl/precision/precision_config.sv
// Precision profiles for the baseline (BASE_*) and proposed (OPT_*) tops (design 6.1).
// The block between BEGIN/END GENERATED is written ONLY by python/config.py::write_opt_block
// (called by precision_sweep.py --apply and experiment_lut.py --apply). Do not edit by hand.
// Width range for every profile width: 8..16. Derived: CIC_W = CIC_IN_W + N*log2(R_MAX) = CIC_IN_W + 6.
// ACOS_W = CORDIC_W + cordic_tables_pkg::ACOS_INT_BITS is derived by the modules that need it
// (this package stays free of other package imports so it compiles standalone).
package precision_config_pkg;
  localparam int BASE_HBF1_W   = 16;
  localparam int BASE_HBF2_W   = 16;
  localparam int BASE_HBF3_W   = 16;
  localparam int BASE_CIC_IN_W = 16;
  localparam int BASE_CORDIC_W = 16;
  localparam int BASE_ANG_W    = 16;
  localparam int BASE_ITER     = 15;
  // BEGIN GENERATED (precision_sweep.py)
  localparam int OPT_HBF1_W = 11;
  localparam int OPT_HBF2_W = 11;
  localparam int OPT_HBF3_W = 11;
  localparam int OPT_CIC_IN_W = 11;
  localparam int OPT_CORDIC_W = 13;
  localparam int OPT_ANG_W = 14;
  localparam int OPT_LUT_ADDR_W = 6;
  localparam int OPT_ITER_H = 8;
  localparam string CFG_HASH = "53c2ac036aba4e9883d020326866d5ef3d6ebfed";
  // END GENERATED
  // Derived widths
  localparam int CIC_EXTRA_BITS = 6;
  localparam int BASE_CIC_W = BASE_CIC_IN_W + CIC_EXTRA_BITS;
  localparam int OPT_CIC_W  = OPT_CIC_IN_W + CIC_EXTRA_BITS;
  function automatic int cic_w_of(input int cic_in_w);
    return cic_in_w + CIC_EXTRA_BITS;
  endfunction
  localparam int W_MIN = 8;
  localparam int W_MAX = 16;
endpackage

`ifndef SYNTHESIS
// Simulation-only elaboration self-check. It also gives iverilog a top-level module when the
// package is compiled on its own (iverilog refuses a compilation unit without any root module).
module precision_config_pkg_check;
  import precision_config_pkg::*;
  initial begin
    if (OPT_HBF1_W < W_MIN || OPT_HBF1_W > W_MAX || OPT_HBF2_W < W_MIN || OPT_HBF2_W > W_MAX ||
        OPT_HBF3_W < W_MIN || OPT_HBF3_W > W_MAX || OPT_CIC_IN_W < W_MIN || OPT_CIC_IN_W > W_MAX ||
        OPT_CORDIC_W < W_MIN || OPT_CORDIC_W > W_MAX || OPT_ANG_W < W_MIN || OPT_ANG_W > W_MAX)
      $fatal(1, "precision_config_pkg: an OPT_* width is outside %0d..%0d", W_MIN, W_MAX);
    if (CFG_HASH.len() != 40)
      $fatal(1, "precision_config_pkg: CFG_HASH must be a 40-character sha1");
  end
endmodule
`endif
