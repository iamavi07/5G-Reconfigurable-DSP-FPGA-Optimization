from pathlib import Path

p = Path("../rtl/filters/hbf_balanced_experiment.sv")
s = p.read_text()

start_marker = "  // ---------------------------------------------------------------- stage B: products + balanced sum tree"
end_marker = "  // ---------------------------------------------------------------- stage C + odd phase"

start = s.index(start_marker)
end = s.index(end_marker)

new_block = """  // ---------------------------------------------------------------- stage B: products + balanced sum tree
  localparam int TREE_LEVELS = (K > 1) ? $clog2(K) : 0;
  logic signed [ACC_W-1:0] acc_c, acc;
  logic signed [PROD_W-1:0] prod [0:K-1];
  logic signed [ACC_W-1:0] tree [0:TREE_LEVELS][0:K-1];

  always_comb begin
    for (int j = 0; j < K; j++) begin
      prod[j] = pre[j] * $signed(COEFFS[j*COEF_W +: COEF_W]);
      tree[0][j] = ACC_W'(prod[j]);
    end

    for (int level = 0; level < TREE_LEVELS; level++) begin
      for (int j = 0; j < K; j++) begin
        if ((2*j + 1) < K)
          tree[level+1][j] = ACC_W'(tree[level][2*j] + tree[level][2*j+1]);
        else if ((2*j) < K)
          tree[level+1][j] = tree[level][2*j];
        else
          tree[level+1][j] = '0;
      end
    end

    acc_c = tree[TREE_LEVELS][0];
  end

"""

s = s[:start] + new_block + s[end:]
p.write_text(s, newline="\n")

print("Corrected level-by-level tree written to experimental file.")
print("Original hbf.sv was not modified.")