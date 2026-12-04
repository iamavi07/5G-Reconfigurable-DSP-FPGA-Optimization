"""Angle LUT generator for the hybrid LUT-CORDIC (design 5.5).

For LUT_ADDR_W in 6..10: B_X = (LUT_ADDR_W-1)//2, B_Y = LUT_ADDR_W - B_X (rule
checked against the brute-force best split within 1 %), cell-centre angle
phi_c, corner-exact Delta_max (reachable region y <= x of the normalized octant,
x MSB = 1), I0 = max{i0 >= 1 : sum_{i=i0}^{i0+ITER_H-1} atan 2^-i + atan 2^-(i0+ITER_H-1) >= Delta_max(16)}
with a >= 20 % coverage margin asserted for every W in 8..16 (exit 1 otherwise),
KINV_H(I0, ITER_H) Q1.15.

Outputs (--all): rtl/cordic/mem/angle_lut_{64..1024}.hex (48-bit words
{phi_c16[15:0], cos_q15[15:0], sin_q15[15:0]}, cos/sin from the BAM16 phi_c16,
address {a_x[B_X-1:0], a_y[B_Y-1:0]}) and rtl/cordic/hybrid_points_pkg.sv
(I0_TBL, KINV_H_TBL, DMAX_BAM_TBL, hp_idx()); results/tables/lut_geometry.csv.
Nothing here depends on ANG_W (the useful-iteration cap lives elsewhere).
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402

COVERAGE_MARGIN = 0.20
SPLIT_TOL = 0.01
LUT_DATA_W = 48


def split_rule(lut_addr_w: int) -> tuple[int, int]:
    b_x = (lut_addr_w - 1) // 2
    return b_x, lut_addr_w - b_x


def cell_centres(b_x: int, b_y: int, W: int = 16) -> np.ndarray:
    """phi_c[a_x, a_y] (rad) at the cell centre, shape (2^B_X, 2^B_Y)."""
    ax = np.arange(1 << b_x, dtype=np.float64)[:, None]
    ay = np.arange(1 << b_y, dtype=np.float64)[None, :]
    xc = (1 << (W - 1)) + (ax + 0.5) * (1 << (W - 1 - b_x))
    yc = (ay + 0.5) * (1 << (W - b_y))
    return np.arctan2(yc, xc)


def delta_max(b_x: int, b_y: int, W: int, phi_c: np.ndarray | None = None) -> float:
    """Corner-exact max |atan(y/x) - phi_c| over the reachable (y <= x) part of every cell at width W."""
    if phi_c is None:
        phi_c = cell_centres(b_x, b_y, 16)      # phi_c is defined on the 16-bit grid (the stored value)
    ax = np.arange(1 << b_x, dtype=np.int64)[:, None]
    ay = np.arange(1 << b_y, dtype=np.int64)[None, :]
    x_lo = (1 << (W - 1)) + ax * (1 << (W - 1 - b_x))
    x_hi = x_lo + (1 << (W - 1 - b_x)) - 1
    y_lo = ay * (1 << (W - b_y))
    y_hi = y_lo + (1 << (W - b_y)) - 1
    reachable = y_lo <= x_hi                     # the cell contains at least one point with y <= x
    d = np.zeros(phi_c.shape)
    for xs in (x_lo, x_hi):
        for ys in (y_lo, y_hi):
            ok = ys <= xs
            ang = np.arctan2(ys.astype(np.float64), xs.astype(np.float64))
            d = np.maximum(d, np.where(ok, np.abs(ang - phi_c), 0.0))
    # cells crossed by the diagonal reach pi/4 exactly
    crossed = (y_hi >= x_lo) & (y_lo <= x_hi)
    d = np.maximum(d, np.where(crossed & reachable, np.abs(math.pi / 4 - phi_c), 0.0))
    return float(np.max(np.where(reachable, d, 0.0)))


def best_split(lut_addr_w: int, W: int = 16) -> tuple[tuple[int, int], float, dict]:
    res = {}
    for b_x in range(1, lut_addr_w):
        b_y = lut_addr_w - b_x
        res[(b_x, b_y)] = delta_max(b_x, b_y, W, cell_centres(b_x, b_y, 16))
    best = min(res, key=res.get)
    return best, res[best], res


def coverage(i0: int, iter_h: int) -> float:
    return sum(math.atan(2.0 ** -i) for i in range(i0, i0 + iter_h)) + math.atan(2.0 ** -(i0 + iter_h - 1))


def choose_i0(dmax16: float, iter_h: int) -> int:
    """max{i0 >= 1 : coverage(i0, iter_h) >= dmax16}; raises if the set is empty (needs i = 0)."""
    cands = [i0 for i0 in range(1, 32) if coverage(i0, iter_h) >= dmax16]
    if not cands:
        raise RuntimeError("LUT too small for ITER_H: residual CORDIC would need i = 0")
    return max(cands)


def build_lut(lut_addr_w: int) -> np.ndarray:
    """Rows indexed by {a_x, a_y}: columns (phi_c16, cos_q15, sin_q15) int64. Unreachable cells = diagonal."""
    b_x, b_y = split_rule(lut_addr_w)
    phi = cell_centres(b_x, b_y, 16)
    ax = np.arange(1 << b_x, dtype=np.int64)[:, None]
    ay = np.arange(1 << b_y, dtype=np.int64)[None, :]
    W = 16
    x_hi = (1 << (W - 1)) + (ax + 1) * (1 << (W - 1 - b_x)) - 1
    y_lo = ay * (1 << (W - b_y))
    reachable = y_lo <= x_hi
    phi = np.where(reachable, phi, math.pi / 4)
    phi16 = Q.to_bam(phi, 16)
    ang = Q.from_bam(phi16, 16)
    cos_q = Q.sat_s(np.rint(np.cos(ang) * (1 << 15)).astype(np.int64), 16)
    sin_q = Q.sat_s(np.rint(np.sin(ang) * (1 << 15)).astype(np.int64), 16)
    return np.stack([phi16.reshape(-1), cos_q.reshape(-1), sin_q.reshape(-1)], axis=1)


def load_lut_hex(path: str) -> np.ndarray:
    rows = []
    with open(path) as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s or s.startswith("//"):
                continue
            w = int(s, 16)
            phi = (w >> 32) & 0xFFFF
            c = (w >> 16) & 0xFFFF
            sn = w & 0xFFFF
            rows.append((phi, c - 65536 if c & 0x8000 else c, sn - 65536 if sn & 0x8000 else sn))
    return np.array(rows, dtype=np.int64)


def write_lut_hex(lut: np.ndarray, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for phi, c, s in lut:
            w = (int(phi) << 32) | ((int(c) & 0xFFFF) << 16) | (int(s) & 0xFFFF)
            fh.write(f"{w:012x}\n")


def hp_idx(aw: int, ih: int) -> int:
    return (aw - C.HP_AW_MIN) * (C.HP_IH_MAX - C.HP_IH_MIN + 1) + (ih - C.HP_IH_MIN)


def analyze_all() -> dict:
    """Geometry, I0 and KINV_H for every (LUT_ADDR_W, ITER_H) point. Raises RuntimeError on a failed check."""
    out: dict = {"points": {}, "sizes": {}}
    for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1):
        b_x, b_y = split_rule(aw)
        best, dbest, allres = best_split(aw, 16)
        phi = cell_centres(b_x, b_y, 16)
        d16 = delta_max(b_x, b_y, 16, phi)
        if d16 > dbest * (1 + SPLIT_TOL):
            raise RuntimeError(f"LUT_ADDR_W={aw}: split rule ({b_x},{b_y}) Delta_max {d16:.4f} is more than "
                               f"{SPLIT_TOL:.0%} worse than the best split {best} ({dbest:.4f})")
        d_by_w = {W: delta_max(b_x, b_y, W, phi) for W in range(C.W_MIN, C.W_MAX + 1)}
        out["sizes"][aw] = {"b_x": b_x, "b_y": b_y, "dmax16": d16, "dmax_bam16": int(Q.to_bam(d16, 16)),
                            "best_split": best, "best_dmax": dbest, "dmax_by_w": d_by_w, "splits": allres}
        for ih in range(C.HP_IH_MIN, C.HP_IH_MAX + 1):
            i0 = choose_i0(d16, ih)
            cov = coverage(i0, ih)
            worst_margin = min(cov / d_by_w[W] - 1.0 for W in d_by_w)
            if worst_margin < COVERAGE_MARGIN:
                raise RuntimeError(f"LUT_ADDR_W={aw} ITER_H={ih}: coverage margin {worst_margin:.1%} < "
                                   f"{COVERAGE_MARGIN:.0%}")
            out["points"][(aw, ih)] = {"i0": i0, "kinv_h": Q.kinv_q15(i0, ih), "coverage": cov,
                                       "margin": worst_margin}
    return out


def hybrid_points_gen_hash(an: dict) -> str:
    return C.gen_hash({"generator": "lut_generator", "aw_range": [C.HP_AW_MIN, C.HP_AW_MAX],
                       "ih_range": [C.HP_IH_MIN, C.HP_IH_MAX], "coverage_margin": COVERAGE_MARGIN,
                       "split_tol": SPLIT_TOL, "lut_data_w": LUT_DATA_W,
                       "i0": {f"{k[0]}_{k[1]}": v["i0"] for k, v in an["points"].items()},
                       "kinv_h": {f"{k[0]}_{k[1]}": v["kinv_h"] for k, v in an["points"].items()},
                       "dmax_bam16": {aw: s["dmax_bam16"] for aw, s in an["sizes"].items()}})


def render_pkg(an: dict) -> str:
    n_ih = C.HP_IH_MAX - C.HP_IH_MIN + 1
    n_aw = C.HP_AW_MAX - C.HP_AW_MIN + 1
    i0p = 0
    kp = 0
    for (aw, ih), p in an["points"].items():
        idx = hp_idx(aw, ih)
        i0p |= (p["i0"] & 0x1F) << (5 * idx)
        kp |= (p["kinv_h"] & 0xFFFF) << (16 * idx)
    dp = 0
    for aw, s in an["sizes"].items():
        dp |= (s["dmax_bam16"] & 0xFFFF) << (16 * (aw - C.HP_AW_MIN))
    gh = hybrid_points_gen_hash(an)
    i0_summary = ", ".join(f"AW{aw}: I0={an['points'][(aw, C.HP_IH_MIN)]['i0']}" for aw in an["sizes"])
    lines = [
        "// rtl/cordic/hybrid_points_pkg.sv -- GENERATED by python/cordic/lut_generator.py --all; do not edit.",
        f"// gen_hash = {gh}",
        f"// {n_aw} LUT sizes x {n_ih} ITER_H values, all populated, independent of ANG_W (the cap",
        "// I0 + ITER_H <= ANG_W - 1 is checked in hybrid_cordic.sv / precision_sweep.py / experiment_lut.py).",
        f"// {i0_summary} (I0 is ITER_H-independent for every size here).",
        "// Split rule: B_X = (LUT_ADDR_W-1)/2, B_Y = LUT_ADDR_W - B_X; LUT word = {phi_c16, cos_q15, sin_q15}.",
        "package hybrid_points_pkg;",
        f"  localparam int HP_AW_MIN = {C.HP_AW_MIN}, HP_AW_MAX = {C.HP_AW_MAX}, HP_IH_MIN = {C.HP_IH_MIN}, HP_IH_MAX = {C.HP_IH_MAX};",
        f"  localparam int LUT_DATA_W = {LUT_DATA_W};",
        "  function automatic int hp_idx(input int aw, input int ih);",
        "    return (aw - HP_AW_MIN) * (HP_IH_MAX - HP_IH_MIN + 1) + (ih - HP_IH_MIN);",
        "  endfunction",
        "  function automatic int lut_bx(input int aw); return (aw - 1) / 2; endfunction",
        "  function automatic int lut_by(input int aw); return aw - (aw - 1) / 2; endfunction",
        f"  localparam logic [{n_aw}*{n_ih}*5-1:0]  I0_TBL     = {n_aw * n_ih * 5}'h{i0p:0{(n_aw * n_ih * 5 + 3) // 4}x};",
        f"  localparam logic [{n_aw}*{n_ih}*16-1:0] KINV_H_TBL = {n_aw * n_ih * 16}'h{kp:0{n_aw * n_ih * 4}x};",
        f"  localparam logic [{n_aw}*16-1:0]    DMAX_BAM_TBL = {n_aw * 16}'h{dp:0{n_aw * 4}x};",
        "  function automatic int i0_of(input int aw, input int ih);",
        "    return int'(I0_TBL[hp_idx(aw, ih)*5 +: 5]);",
        "  endfunction",
        "  function automatic logic [15:0] kinv_h_of(input int aw, input int ih);",
        "    return KINV_H_TBL[hp_idx(aw, ih)*16 +: 16];",
        "  endfunction",
        "endpackage",
        "",
        "`ifndef SYNTHESIS",
        "// Simulation-only self-check (also provides a root module for a standalone compile).",
        "module hybrid_points_pkg_check;",
        "  import hybrid_points_pkg::*;",
        "  initial begin",
        f"    if (i0_of(8, 8) != {an['points'][(8, 8)]['i0']}) $fatal(1, \"hybrid_points_pkg: I0(8,8)\");",
        f"    if (kinv_h_of(8, 8) != 16'd{an['points'][(8, 8)]['kinv_h']}) $fatal(1, \"hybrid_points_pkg: KINV_H(8,8)\");",
        "  end",
        "endmodule",
        "`endif",
        "",
    ]
    return "\n".join(lines)


def write_geometry_csv(an: dict, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(f"# gen_hash={hybrid_points_gen_hash(an)}\n")
        fh.write("lut_addr_w,b_x,b_y,dmax16_rad,dmax_bam16,best_split,best_dmax_rad,dmax8_rad,iter_h,i0,kinv_h,coverage_rad,worst_margin\n")
        for (aw, ih), p in an["points"].items():
            s = an["sizes"][aw]
            fh.write(f"{aw},{s['b_x']},{s['b_y']},{s['dmax16']:.6f},{s['dmax_bam16']},{s['best_split'][0]}-{s['best_split'][1]},"
                     f"{s['best_dmax']:.6f},{s['dmax_by_w'][8]:.6f},{ih},{p['i0']},{p['kinv_h']},{p['coverage']:.6f},{p['margin']:.4f}\n")


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="hybrid LUT generator")
    ap.add_argument("--all", action="store_true", help="emit all hex files and hybrid_points_pkg.sv")
    ap.add_argument("--pkg", default=C.HYBRID_POINTS_PKG_SV)
    ap.add_argument("--mem-dir", default=C.LUT_MEM_DIR)
    ap.add_argument("--csv", default=os.path.join(C.TABLES_DIR, "lut_geometry.csv"))
    a = ap.parse_args(argv)
    try:
        an = analyze_all()
    except RuntimeError as exc:
        print(f"FAIL: {exc}")
        return 1
    for aw, s in an["sizes"].items():
        i0s = sorted({an["points"][(aw, ih)]["i0"] for ih in range(C.HP_IH_MIN, C.HP_IH_MAX + 1)})
        print(f"LUT_ADDR_W={aw}: split ({s['b_x']},{s['b_y']}) Delta_max={s['dmax16']:.4f} rad "
              f"(best {s['best_split']} {s['best_dmax']:.4f}; W=8: {s['dmax_by_w'][8]:.4f}), I0={i0s}, "
              f"tightest margin {min(an['points'][(aw, ih)]['margin'] for ih in range(C.HP_IH_MIN, C.HP_IH_MAX + 1)):.1%}")
    print(f"KINV_H(5,8) = {Q.kinv_q15(5, 8)}")
    if a.all:
        for aw in an["sizes"]:
            write_lut_hex(build_lut(aw), os.path.join(a.mem_dir, f"angle_lut_{1 << aw}.hex"))
        os.makedirs(os.path.dirname(a.pkg), exist_ok=True)
        with open(a.pkg, "w") as fh:
            fh.write(render_pkg(an))
        write_geometry_csv(an, a.csv)
        print(f"wrote {a.mem_dir}/angle_lut_{{64..1024}}.hex, {a.pkg}, {a.csv} (gen_hash {hybrid_points_gen_hash(an)})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
