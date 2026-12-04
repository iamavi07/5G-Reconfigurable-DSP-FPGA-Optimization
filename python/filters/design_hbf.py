"""Half-band filter design (design 4.2) -> rtl/filters/hbf_coeffs_pkg.sv,
results/tables/hbf_coeffs.csv, results/plots/hbf_response.png.

Stage k (k = 1..3) runs at output rate 2^k f_in; its passband edge in
cycles/sample is f_p(k) = (B/f_in) / 2^(k+1) and f_s = 0.5 - f_p (half-band
constraint). The three filters are designed ONCE for the widest class
B/f_in = 0.61 and used for every bw_sel.

Algorithm: remez(N, [0, f_p, f_s, 0.5], [1, 0], fs=1.0); self-check that every
tap at an even offset from the centre is < 1e-3 (hard failure otherwise);
force those taps to exactly 0 and the centre to 0.5; multiply by 2 (centre =
1.0, so the odd output phase is a pure delay); quantize the side taps to
Q1.15 round-half-up; recompute the quantized response and fail (exit 1) if
the stopband attenuation is below the target or the passband ripple exceeds
0.1 dB.

`design_all()` is the single in-memory source of the coefficients; the
package file is its serialization (hbf_model.py calls design_all()).
"""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field

import numpy as np
from scipy.signal import freqz, remez

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

DEFAULT_TARGETS_DB = (60.0, 60.0, 50.0)
RIPPLE_MAX_DB = 0.1
EVEN_RESIDUAL_MAX = 1e-3


@dataclass
class HbfDesign:
    stage: int
    ntaps: int
    k: int
    f_p: float
    f_s: float
    h_float: np.ndarray          # full prototype x2 (centre 1.0, zeros forced), float
    h_q: np.ndarray              # full quantized taps as Q1.15 integers (centre = 32768)
    unique_q: list[int]          # h[0], h[2], ..., h[2(K-1)]  (outermost first)
    even_residual: float
    stopband_db: float           # quantized min attenuation in the stopband (positive dB)
    ripple_db: float             # quantized peak-to-peak passband ripple
    target_db: float
    extras: dict = field(default_factory=dict)

    @property
    def h_even_q(self) -> np.ndarray:
        """The 2K even-index taps h[0], h[2], ..., h[4K-2] as Q1.15 ints (even output phase)."""
        return self.h_q[0::2]

    @property
    def h_float_q(self) -> np.ndarray:
        """Quantized taps as floats (centre exactly 1.0)."""
        return self.h_q.astype(np.float64) / float(1 << (C.COEF_W - 1))


def design_one(stage: int, ntaps: int, bw_over_fin: float, target_db: float) -> HbfDesign:
    if ntaps % 4 != 3:
        raise ValueError(f"HBF{stage}: ntaps={ntaps} must be of the form 4K-1")
    K = (ntaps + 1) // 4
    c = 2 * K - 1
    f_p = bw_over_fin / (2.0 ** (stage + 1))
    f_s = 0.5 - f_p
    h = remez(ntaps, [0.0, f_p, f_s, 0.5], [1.0, 0.0], fs=1.0)
    even_off = [c + d for d in range(-(2 * K - 2), 2 * K - 1, 2) if d != 0]
    residual = float(np.max(np.abs(h[even_off]))) if even_off else 0.0
    if residual >= EVEN_RESIDUAL_MAX:
        raise RuntimeError(f"HBF{stage}: even-offset residual {residual:.2e} >= {EVEN_RESIDUAL_MAX}: "
                           "mis-specified band edges")
    h = h.copy()
    h[even_off] = 0.0
    h[c] = 0.5
    h2 = 2.0 * h
    scale = 1 << (C.COEF_W - 1)
    hq = np.floor(h2 * scale + 0.5).astype(np.int64)          # round-half-up
    hq[c] = scale                                             # centre 1.0 (never multiplied in RTL)
    hq[even_off] = 0
    side = np.abs(hq[0::2])
    if np.max(side) > scale - 1:
        raise RuntimeError(f"HBF{stage}: side tap {np.max(side)} does not fit Q1.15")
    # Quantized response (centre tap evaluated exactly, 1.0)
    hf = hq.astype(np.float64) / scale
    w, H = freqz(hf, worN=1 << 14, fs=1.0)
    mag_db = 20 * np.log10(np.maximum(np.abs(H), 1e-12))
    pb = w <= f_p
    sb = w >= f_s
    stop_db = float(-np.max(mag_db[sb]))
    ripple = float(np.max(mag_db[pb]) - np.min(mag_db[pb]))
    unique = [int(hq[2 * j]) for j in range(K)]
    return HbfDesign(stage, ntaps, K, f_p, f_s, h2, hq, unique, residual, stop_db, ripple, target_db,
                     extras={"w": w, "mag_db": mag_db, "max_side": float(np.max(np.abs(h2[0::2])))})


_CACHE: dict[tuple, list[HbfDesign]] = {}


def design_all(bw_over_fin: float = C.HBF_DESIGN_BW_OVER_FIN, ntaps=C.HBF_NTAPS,
               targets_db=DEFAULT_TARGETS_DB) -> list[HbfDesign]:
    key = (float(bw_over_fin), tuple(ntaps), tuple(targets_db))
    if key not in _CACHE:
        _CACHE[key] = [design_one(k + 1, ntaps[k], bw_over_fin, targets_db[k]) for k in range(3)]
    return _CACHE[key]


def check_designs(designs: list[HbfDesign]) -> list[str]:
    errs = []
    for d in designs:
        if d.stopband_db < d.target_db:
            errs.append(f"HBF{d.stage}: quantized stopband {d.stopband_db:.2f} dB < target {d.target_db:.0f} dB")
        if d.ripple_db > RIPPLE_MAX_DB:
            errs.append(f"HBF{d.stage}: passband ripple {d.ripple_db:.4f} dB > {RIPPLE_MAX_DB} dB")
    return errs


def hbf_gen_hash(bw_over_fin: float, ntaps, targets_db) -> str:
    return C.gen_hash({"generator": "design_hbf", "bw_over_fin": float(bw_over_fin), "ntaps": list(ntaps),
                       "targets_db": list(targets_db), "coef_w": C.COEF_W, "ripple_max_db": RIPPLE_MAX_DB})


def render_pkg(designs: list[HbfDesign], ghash: str, bw_over_fin: float) -> str:
    cw = C.COEF_W
    lines = [
        "// rtl/filters/hbf_coeffs_pkg.sv -- GENERATED by python/filters/design_hbf.py; do not edit.",
        f"// gen_hash = {ghash}",
        f"// bw_over_fin = {bw_over_fin}",
        f"// Half-band prototypes x2 (centre tap = 1.0, even-offset taps = 0), side taps Q1.{cw - 1}.",
        "// HBFk_COEFFS holds the K unique non-zero taps h[0], h[2], ..., h[2(K-1)] (outermost first),",
        f"// accessed as $signed(HBFk_COEFFS[j*{cw} +: {cw}]) (D9).",
        "package hbf_coeffs_pkg;",
        f"  localparam int COEF_W = {cw};",
    ]
    for d in designs:
        packed = 0
        for j, v in enumerate(d.unique_q):
            packed |= (int(v) & ((1 << cw) - 1)) << (j * cw)
        lines += [
            f"  // HBF{d.stage}: N={d.ntaps}, K={d.k}, f_p={d.f_p:.6f}, quantized stopband {d.stopband_db:.2f} dB, "
            f"ripple {d.ripple_db:.4f} dB; taps {d.unique_q}",
            f"  localparam int HBF{d.stage}_NTAPS = {d.ntaps};",
            f"  localparam int HBF{d.stage}_K = {d.k};",
            f"  localparam logic signed [HBF{d.stage}_K*COEF_W-1:0] HBF{d.stage}_COEFFS = "
            f"{d.k * cw}'h{packed:0{(d.k * cw + 3) // 4}x};",
        ]
    lines += ["endpackage", "", "`ifndef SYNTHESIS",
              "// Simulation-only self-check (also provides a root module for a standalone compile).",
              "module hbf_coeffs_pkg_check;",
              "  import hbf_coeffs_pkg::*;",
              "  initial begin"]
    for d in designs:
        lines.append(f"    if ($signed(HBF{d.stage}_COEFFS[0 +: COEF_W]) != {d.unique_q[0]}) "
                     f"$fatal(1, \"hbf_coeffs_pkg: HBF{d.stage} tap 0 mismatch\");")
    lines += ["  end", "endmodule", "`endif", ""]
    return "\n".join(lines)


def write_outputs(designs: list[HbfDesign], bw_over_fin: float, targets_db, pkg_path: str,
                  csv_path: str, png_path: str) -> str:
    ghash = hbf_gen_hash(bw_over_fin, [d.ntaps for d in designs], targets_db)
    os.makedirs(os.path.dirname(pkg_path), exist_ok=True)
    with open(pkg_path, "w") as fh:
        fh.write(render_pkg(designs, ghash, bw_over_fin))
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    with open(csv_path, "w") as fh:
        fh.write(f"# bw_over_fin={bw_over_fin}\n# gen_hash={ghash}\n")
        fh.write("stage,ntaps,k,f_p,two_fp,f_s,target_db,stopband_db,ripple_db,even_residual,max_side,coeff_index,coeff_q15,coeff_float\n")
        for d in designs:
            for j, v in enumerate(d.unique_q):
                fh.write(f"{d.stage},{d.ntaps},{d.k},{d.f_p:.6f},{2 * d.f_p:.6f},{d.f_s:.6f},{d.target_db:.1f},"
                         f"{d.stopband_db:.3f},{d.ripple_db:.5f},{d.even_residual:.3e},{d.extras['max_side']:.4f},"
                         f"{2 * j},{v},{v / (1 << (C.COEF_W - 1)):.8f}\n")
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(8, 4.5))
        for d in designs:
            ax.plot(d.extras["w"], d.extras["mag_db"],
                    label=f"HBF{d.stage} N={d.ntaps} (stopband {d.stopband_db:.1f} dB)")
            ax.axvline(d.f_p, ls=":", lw=0.7, color="gray")
            ax.axvline(d.f_s, ls=":", lw=0.7, color="gray")
        ax.set_ylim(-120, 5)
        ax.set_xlabel("frequency (cycles/sample at the stage output rate)")
        ax.set_ylabel("|H| (dB), quantized Q1.15 taps")
        ax.set_title(f"Half-band filters, B/f_in = {bw_over_fin}")
        ax.grid(True, alpha=0.3)
        ax.legend()
        os.makedirs(os.path.dirname(png_path), exist_ok=True)
        fig.tight_layout()
        fig.savefig(png_path, dpi=110)
        plt.close(fig)
    except Exception as exc:  # plotting must never hide a design result
        print(f"warning: plot failed: {exc}", file=sys.stderr)
    return ghash


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="half-band filter designer")
    ap.add_argument("--bw-over-fin", type=float, default=C.HBF_DESIGN_BW_OVER_FIN)
    ap.add_argument("--ntaps", type=int, nargs=3, default=list(C.HBF_NTAPS))
    ap.add_argument("--targets-db", type=float, nargs=3, default=list(DEFAULT_TARGETS_DB))
    ap.add_argument("--pkg", default=C.HBF_COEFFS_PKG_SV)
    ap.add_argument("--csv", default=os.path.join(C.TABLES_DIR, "hbf_coeffs.csv"))
    ap.add_argument("--png", default=os.path.join(C.PLOTS_DIR, "hbf_response.png"))
    a = ap.parse_args(argv)
    try:
        designs = design_all(a.bw_over_fin, tuple(a.ntaps), tuple(a.targets_db))
    except RuntimeError as exc:
        print(f"FAIL: {exc}")
        return 1
    for d in designs:
        print(f"HBF{d.stage}: N={d.ntaps} K={d.k} f_p={d.f_p:.5f} even_residual={d.even_residual:.2e} "
              f"quantized stopband={d.stopband_db:.2f} dB (target {d.target_db:.0f}) ripple={d.ripple_db:.5f} dB "
              f"taps={d.unique_q}")
    errs = check_designs(designs)
    if errs:
        for e in errs:
            print("FAIL:", e)
        return 1
    ghash = write_outputs(designs, a.bw_over_fin, tuple(a.targets_db), a.pkg, a.csv, a.png)
    print(f"wrote {a.pkg}, {a.csv}, {a.png} (gen_hash {ghash})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
