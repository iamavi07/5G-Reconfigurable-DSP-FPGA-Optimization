"""Experiments B (LUT size) and C (hybrid grid, `--hybrid`) -- design 11, 5.5.

B: LUT_ADDR_W 6..10 -> Delta_max, I0, two curves on the 20 000-vector set of cordic_error.py
   (W = ANG_W = 16): (i) LUT-only (coarse angle phi_c, no residual CORDIC; magnitude from the
   pre-rotated x'), (ii) hybrid with ITER_H = 8. Primary metric: max/rms angle error (BAM16 LSB)
   and magnitude error (LSB); secondary: end-to-end EVM/ACLR on qam64_bw100_L16 at --n-sym 512.
   -> results/tables/lut_error.csv, results/plots/lut_size_error.png
C: grid LUT_ADDR_W 6..10 x ITER_H 4..15 filtered by I0 + ITER_H <= ANG_W - 1 for the profile's
   ANG_W (BASE 16); skipped points logged. Per point: angle/magnitude error on the vector set,
   EVM/ACLR on the SWEEP_SET stimulus ({mod 2,3} x {bw 0,1,2}, L 16, mode 3) at --n-sym 512
   (worst case over the set and the (qam64, bw100) reference). Control point: plain CORDIC with
   ITER = I0 + ITER_H and no LUT. Pareto choice: smallest cost proxy
   LUT_SIZE * 48 + ITER_H * STAGE_COST_BITS meeting ang_max <= plain-15 ang_max + 2 LSB16.
   -> results/tables/hybrid_grid.csv, results/plots/hybrid_iterations_error.png,
      hybrid_iterations_evm.png; `--apply` writes OPT_LUT_ADDR_W / OPT_ITER_H (config.write_opt_block).
FPGA resources of every point are TBM (Quartus); the cost proxy is a declared stand-in only.
"""
from __future__ import annotations

import math
import os
import sys
import time

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.cordic import cordic_error as CE  # noqa: E402
from python.cordic.cordic_reference import CordicVectoringFixed  # noqa: E402
from python.cordic.hybrid_cordic import HybridCordicFixed, hybrid_point, rnd_shr_vec  # noqa: E402
from python.cordic.lut_generator import LUT_DATA_W, analyze_all  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402

LUT_CSV = os.path.join(C.TABLES_DIR, "lut_error.csv")
LUT_PNG = os.path.join(C.PLOTS_DIR, "lut_size_error.png")
GRID_CSV = os.path.join(C.TABLES_DIR, "hybrid_grid.csv")
GRID_ERR_PNG = os.path.join(C.PLOTS_DIR, "hybrid_iterations_error.png")
GRID_EVM_PNG = os.path.join(C.PLOTS_DIR, "hybrid_iterations_evm.png")
ITER_H_B = 8                       # curve (ii) of Experiment B (the 6.1 placeholder point)
ERR_MARGIN_LSB16 = 2.0             # Pareto threshold: plain-15 max angle error + 2 LSB16
REF_CASE = (2, 2, 16, 3)           # (mod_sel, bw_sel, L, mode) reference stimulus


def stage_cost_bits(W: int) -> int:
    """Cost proxy of one micro-rotation stage: 3 adders + 3 registers of W+2 bits (bit-equivalents)."""
    return 6 * (W + 2)


class LutOnlyCordic:
    """Curve (i): fold + normalize + LUT read, no residual CORDIC. phase = unfold(phi_c), mag from x'."""

    def __init__(self, W: int, ANG_W: int, lut_addr_w: int):
        self.h = HybridCordicFixed(W, ANG_W, lut_addr_w, C.HP_IH_MIN)   # ITER_H irrelevant here
        self.W, self.ANG_W = W, ANG_W
        self.n_sat = 0

    def run(self, x, y):
        h, W, AW = self.h, self.W, self.ANG_W
        full = np.int64(1 << AW)
        x = np.asarray(x, dtype=np.int64)
        y = np.asarray(y, dtype=np.int64)
        sx, sy = x < 0, y < 0
        x1, y1 = np.abs(x), np.abs(y)
        sw = y1 > x1
        x2, y2 = np.where(sw, y1, x1), np.where(sw, x1, y1)
        zero = x2 == 0
        lz = np.where(zero, 0, Q.clz(x2, W))
        xn = np.left_shift(x2, lz) & np.int64((1 << W) - 1)
        yn = np.left_shift(y2, lz) & np.int64((1 << W) - 1)
        a = h.addr(xn, yn)
        phi_c, cs, sn = h.phi_c[a], h.cos_c[a], h.sin_c[a]
        xr = Q.wrap_s(Q.rnd_shr(xn * cs + yn * sn, 15), W + 2)
        m = rnd_shr_vec(xr, lz)
        self.n_sat += int(np.count_nonzero(~zero & (m > (1 << (W - 1)) - 1)))
        mag = np.where(zero, np.int64(0), Q.sat_u(m, W - 1))
        ph = np.where(sw, (full // 4 - phi_c) % full, phi_c)
        ph = np.where(sx, (full // 2 - ph) % full, ph)
        ph = np.where(sy, (-ph) % full, ph)
        return mag, np.where(zero, np.int64(0), ph)


def vector_errors(cordic, x, y, W, ANG_W) -> dict:
    mag, ph = cordic.run(x, y)
    e = CE.evaluate(mag, ph, x, y, W, ANG_W)
    return {k: e[k] for k in ("ang_max_lsb16", "ang_rms_lsb16", "mag_max_lsb", "mag_rms_lsb", "ang_max_rad")}


class ChainEvaluator:
    """EVM/ACLR of the full chain with a given CORDIC object substituted into the SCS (BASE widths)."""

    def __init__(self, n_sym: int, seed: int, cases=((2, 2, 16, 3),)):
        from python.signal_generator import generate
        self.cases = list(cases)
        self.stim = {(m, b): generate(m, b, n_sym, seed) for (m, b, _, _) in self.cases}
        self._interp_cache: dict = {}

    def _interp(self, mod, bw, L):
        from python.filters.interpolation_model import InterpolatorFixed
        from python.signal_generator import to_iq_int
        key = (mod, bw, L)
        if key not in self._interp_cache:
            cfg = dict(C.BASE_PROFILE, L=L)
            i, q = to_iq_int(self.stim[(mod, bw)]["baseband"])
            r = InterpolatorFixed(cfg).run(i, q)
            self._interp_cache[key] = r["stages"]["interp"]
        return self._interp_cache[key]

    def evaluate(self, make_cordic) -> list[dict]:
        """make_cordic(W, ANG_W) -> object with run(x, y) and n_sat; returns one dict per case."""
        from python.metrics.metrics import evaluate, reconstruct
        from python.scs.scs_model import ScsFixed
        out = []
        for (mod, bw, L, mode) in self.cases:
            i_o, q_o = self._interp(mod, bw, L)
            cfg = dict(C.BASE_PROFILE, L=L, mode=mode, n_levels=C.N_LEVELS)
            scs = ScsFixed(cfg)
            scs.cordic = make_cordic(16, 16)
            sr = scs.run(i_o, q_o)
            fields = dict(sr["fields"])
            fields.update({"i": i_o, "q": q_o, "out_w": 16, "n_levels": C.N_LEVELS})
            m = evaluate(reconstruct(fields, mode), self.stim[(mod, bw)]["symbols"], bw, L)
            out.append({"mod_sel": mod, "bw_sel": bw, "L": L, "mode": mode, "evm_pct": m["evm_pct"], "aclr_db": m["aclr_db"],
                        "n_sat_mag": scs.cordic.n_sat})
        return out


def summarize(res: list[dict]) -> dict:
    ref = [r for r in res if (r["mod_sel"], r["bw_sel"], r["L"], r["mode"]) == REF_CASE]
    return {"evm_worst_pct": max(r["evm_pct"] for r in res), "aclr_worst_db": max(r["aclr_db"] for r in res),
            "evm_ref_pct": ref[0]["evm_pct"] if ref else float("nan"), "aclr_ref_db": ref[0]["aclr_db"] if ref else float("nan")}


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def _write_csv(path: str, header: list[str], cols: list[str], rows: list[dict]) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for h in header:
            fh.write(f"# {h}\n")
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6g}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")


# --------------------------------------------------------------------------
# Experiment B
# --------------------------------------------------------------------------
def experiment_b(n_sym: int, seed: int, W: int = 16, ANG_W: int = 16, plots: bool = True) -> list[dict]:
    t0 = time.time()
    an = analyze_all()
    x, y = CE.random_vectors(W)
    ev = ChainEvaluator(n_sym, seed, [REF_CASE])
    rows = []
    plain = CordicVectoringFixed(W, ANG_W, 15)
    pe = vector_errors(plain, x, y, W, ANG_W)
    ps = summarize(ev.evaluate(lambda w, aw: CordicVectoringFixed(w, aw, 15)))
    rows.append({"lut_addr_w": 0, "lut_size": 0, "b_x": 0, "b_y": 0, "dmax_rad": 0.0, "dmax_bam16": 0, "i0": 0,
                 "curve": "plain_iter15", "iter_h": 15, "lut_bits": 0, **pe, **ps})
    for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1):
        s = an["sizes"][aw]
        i0 = an["points"][(aw, ITER_H_B)]["i0"]
        base = {"lut_addr_w": aw, "lut_size": 1 << aw, "b_x": s["b_x"], "b_y": s["b_y"], "dmax_rad": s["dmax16"],
                "dmax_bam16": s["dmax_bam16"], "i0": i0, "lut_bits": (1 << aw) * LUT_DATA_W}
        e1 = vector_errors(LutOnlyCordic(W, ANG_W, aw), x, y, W, ANG_W)
        s1 = summarize(ev.evaluate(lambda w, a, aw=aw: LutOnlyCordic(w, a, aw)))
        rows.append({**base, "curve": "lut_only", "iter_h": 0, **e1, **s1})
        e2 = vector_errors(HybridCordicFixed(W, ANG_W, aw, ITER_H_B), x, y, W, ANG_W)
        s2 = summarize(ev.evaluate(lambda w, a, aw=aw: HybridCordicFixed(w, a, aw, ITER_H_B)))
        rows.append({**base, "curve": f"hybrid_iter_h{ITER_H_B}", "iter_h": ITER_H_B, **e2, **s2})
        print(f"[B] LUT_ADDR_W {aw:2d} ({1 << aw:4d} x 48 b) Dmax {s['dmax16']:.4f} rad I0 {i0}: LUT-only ang max {e1['ang_max_lsb16']:7.1f} "
              f"LSB16 mag max {e1['mag_max_lsb']:6.1f} EVM {s1['evm_ref_pct']:.3f} %  |  hybrid ITER_H={ITER_H_B} ang max "
              f"{e2['ang_max_lsb16']:5.1f} LSB16 mag max {e2['mag_max_lsb']:4.1f} EVM {s2['evm_ref_pct']:.3f} % ACLR {s2['aclr_ref_db']:.2f} dB")
    print(f"[B] plain CORDIC ITER 15: ang max {pe['ang_max_lsb16']:.1f} LSB16 mag max {pe['mag_max_lsb']:.1f} "
          f"EVM {ps['evm_ref_pct']:.3f} % ACLR {ps['aclr_ref_db']:.2f} dB")
    cols = ["lut_addr_w", "lut_size", "b_x", "b_y", "dmax_rad", "dmax_bam16", "i0", "curve", "iter_h", "lut_bits",
            "ang_max_lsb16", "ang_rms_lsb16", "mag_max_lsb", "mag_rms_lsb", "ang_max_rad",
            "evm_worst_pct", "aclr_worst_db", "evm_ref_pct", "aclr_ref_db"]
    hdr = [f"experiment=B W={W} ANG_W={ANG_W} n_vectors={CE.N_VECTORS} vec_seed={CE.VEC_SEED} mag_min={CE.MAG_MIN}",
           f"evm_aclr_stimulus=qam64_bw100_L16_mode3 n_sym={n_sym} seed={seed} widths=BASE",
           "curves: lut_only (phi_c only, magnitude from pre-rotated x'), hybrid_iter_h8, plain_iter15 reference",
           "fpga_alm=TBM fpga_m10k=TBM (Quartus not run)"]
    _write_csv(LUT_CSV, hdr, cols, rows)
    if plots:
        plot_b(rows, LUT_PNG, pe)
    print(f"[B] wrote {LUT_CSV}, {LUT_PNG}; wall {time.time() - t0:.1f}s")
    return rows


def plot_b(rows: list[dict], path: str, plain: dict) -> None:
    plt = _plt()
    fig, ax = plt.subplots(1, 3, figsize=(14, 4.2))
    for curve, mk, lbl in (("lut_only", "s--", "LUT only (no residual CORDIC)"), (f"hybrid_iter_h{ITER_H_B}", "o-", f"hybrid, ITER_H = {ITER_H_B}")):
        rr = [r for r in rows if r["curve"] == curve]
        sz = [r["lut_size"] for r in rr]
        ax[0].semilogy(sz, [r["ang_max_lsb16"] for r in rr], mk, label=f"{lbl}: max")
        ax[0].semilogy(sz, [r["ang_rms_lsb16"] for r in rr], mk, alpha=0.5, label=f"{lbl}: rms")
        ax[1].semilogy(sz, [r["mag_max_lsb"] for r in rr], mk, label=lbl)
        ax[2].plot(sz, [r["evm_ref_pct"] for r in rr], mk, label=lbl)
    rr = [r for r in rows if r["curve"] == "lut_only"]
    ax[0].semilogy([r["lut_size"] for r in rr], [r["dmax_bam16"] for r in rr], "k:", label="Delta_max (geometry)")
    ax[0].axhline(plain["ang_max_lsb16"], color="gray", ls="-.", label="plain CORDIC ITER 15")
    ax[1].axhline(plain["mag_max_lsb"], color="gray", ls="-.", label="plain CORDIC ITER 15")
    ax[2].axhline([r for r in rows if r["curve"] == "plain_iter15"][0]["evm_ref_pct"], color="gray", ls="-.", label="plain CORDIC ITER 15")
    for a in ax:
        a.set_xscale("log", base=2)
        a.set_xlabel("LUT entries (x 48 bit)")
        a.grid(True, which="both", alpha=0.3)
        a.legend(fontsize=7)
    ax[0].set_ylabel("angle error [BAM16 LSB]")
    ax[1].set_ylabel("max magnitude error [LSB16]")
    ax[2].set_ylabel("EVM [%] (qam64 bw100 L16 mode 3)")
    ax[0].set_title("Experiment B: LUT size vs angular error")
    fig.tight_layout()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, dpi=130)
    plt.close(fig)


# --------------------------------------------------------------------------
# Experiment C
# --------------------------------------------------------------------------
def experiment_c(n_sym: int, seed: int, W: int = 16, ang_w: int | None = None, plots: bool = True) -> dict:
    t0 = time.time()
    prof = C.read_profiles()
    ANG_W = int(ang_w if ang_w is not None else prof["BASE"]["ang"])
    x, y = CE.random_vectors(W)
    ev = ChainEvaluator(n_sym, seed, C.SWEEP_SET)
    stage_cost = stage_cost_bits(W)
    plain15 = CordicVectoringFixed(W, ANG_W, 15)
    p15 = vector_errors(plain15, x, y, W, ANG_W)
    p15s = summarize(ev.evaluate(lambda w, a: CordicVectoringFixed(w, a, 15)))
    threshold = p15["ang_max_lsb16"] + ERR_MARGIN_LSB16
    rows, skipped = [], []
    control_cache: dict[int, dict] = {}
    for aw in range(C.HP_AW_MIN, C.HP_AW_MAX + 1):
        for ih in range(C.HP_IH_MIN, C.HP_IH_MAX + 1):
            i0, kinv = hybrid_point(aw, ih)
            total = i0 + ih
            if total > ANG_W - 1:
                skipped.append((aw, ih, i0, f"I0+ITER_H={total} > ANG_W-1={ANG_W - 1}"))
                continue
            h = HybridCordicFixed(W, ANG_W, aw, ih)
            e = vector_errors(h, x, y, W, ANG_W)
            s = summarize(ev.evaluate(lambda w, a, aw=aw, ih=ih: HybridCordicFixed(w, a, aw, ih)))
            cost = (1 << aw) * LUT_DATA_W + ih * stage_cost
            rows.append({"kind": "hybrid", "lut_addr_w": aw, "lut_size": 1 << aw, "iter_h": ih, "i0": i0, "kinv_h": kinv,
                         "total_iter": total, "cost_proxy": cost, **e, **s,
                         "meets_threshold": int(e["ang_max_lsb16"] <= threshold), "chosen": 0, "fpga_alm": "TBM"})
            if total not in control_cache:
                pc = CordicVectoringFixed(W, ANG_W, total)
                ce = vector_errors(pc, x, y, W, ANG_W)
                cs = summarize(ev.evaluate(lambda w, a, t=total: CordicVectoringFixed(w, a, t)))
                control_cache[total] = {"kind": "plain_control", "lut_addr_w": 0, "lut_size": 0, "iter_h": total, "i0": 0,
                                        "kinv_h": C.KINV_Q1_15, "total_iter": total, "cost_proxy": total * stage_cost, **ce, **cs,
                                        "meets_threshold": int(ce["ang_max_lsb16"] <= threshold), "chosen": 0, "fpga_alm": "TBM"}
            print(f"[C] aw {aw:2d} ih {ih:2d} (I0 {i0}, i {i0}..{total - 1}): ang max {e['ang_max_lsb16']:5.1f} LSB16 rms {e['ang_rms_lsb16']:4.2f} "
                  f"mag max {e['mag_max_lsb']:4.1f} | worst EVM {s['evm_worst_pct']:.3f} % ACLR {s['aclr_worst_db']:.2f} dB | "
                  f"plain ITER {total}: ang max {control_cache[total]['ang_max_lsb16']:5.1f} | cost {rows[-1]['cost_proxy']} "
                  f"{'ok' if rows[-1]['meets_threshold'] else '--'}")
    controls = [control_cache[t] for t in sorted(control_cache)]
    for aw, ih, i0, reason in skipped:
        print(f"[C] skipped aw {aw} ih {ih} (I0 {i0}): {reason}")
    cands = [r for r in rows if r["meets_threshold"]]
    if not cands:
        print(f"FAIL: no legal hybrid point meets ang_max <= {threshold:.1f} LSB16 (plain-15 {p15['ang_max_lsb16']:.1f} + {ERR_MARGIN_LSB16})")
        chosen = None
    else:
        chosen = min(cands, key=lambda r: (r["cost_proxy"], r["iter_h"], r["lut_addr_w"]))
        chosen["chosen"] = 1
        print(f"[C] Pareto choice: LUT_ADDR_W={chosen['lut_addr_w']} ITER_H={chosen['iter_h']} (I0 {chosen['i0']}, cost {chosen['cost_proxy']}, "
              f"ang max {chosen['ang_max_lsb16']:.1f} LSB16 vs threshold {threshold:.1f}; worst EVM {chosen['evm_worst_pct']:.3f} % vs plain-15 "
              f"{p15s['evm_worst_pct']:.3f} %; worst ACLR {chosen['aclr_worst_db']:.2f} vs {p15s['aclr_worst_db']:.2f} dB)")
    plain15_row = {"kind": "plain_iter15", "lut_addr_w": 0, "lut_size": 0, "iter_h": 15, "i0": 0, "kinv_h": C.KINV_Q1_15, "total_iter": 15,
                   "cost_proxy": 15 * stage_cost, **p15, **p15s, "meets_threshold": 1, "chosen": 0, "fpga_alm": "TBM"}
    all_rows = rows + controls + [plain15_row]
    cols = ["kind", "lut_addr_w", "lut_size", "iter_h", "i0", "kinv_h", "total_iter", "cost_proxy", "ang_max_lsb16", "ang_rms_lsb16",
            "mag_max_lsb", "mag_rms_lsb", "ang_max_rad", "evm_worst_pct", "aclr_worst_db", "evm_ref_pct", "aclr_ref_db",
            "meets_threshold", "chosen", "fpga_alm"]
    hdr = [f"experiment=C W={W} ANG_W={ANG_W} cap=I0+ITER_H<={ANG_W - 1} n_vectors={CE.N_VECTORS} vec_seed={CE.VEC_SEED} mag_min={CE.MAG_MIN}",
           f"evm_aclr_stimulus=SWEEP_SET({';'.join(f'mod{m}_bw{b}_L{L}_m{md}' for m, b, L, md in C.SWEEP_SET)}) n_sym={n_sym} seed={seed} widths=BASE",
           f"plain15_ang_max_lsb16={p15['ang_max_lsb16']:.4f} plain15_mag_max_lsb={p15['mag_max_lsb']:.4f} "
           f"plain15_evm_worst_pct={p15s['evm_worst_pct']:.6f} plain15_aclr_worst_db={p15s['aclr_worst_db']:.4f}",
           f"threshold_ang_max_lsb16={threshold:.4f} (plain15 + {ERR_MARGIN_LSB16})",
           f"cost_proxy=LUT_SIZE*{LUT_DATA_W}+ITER_H*{stage_cost} (stage = 3 adders + 3 registers of W+2 bits; FPGA ALM/M10K are TBM)",
           f"legal_points={len(rows)} skipped_points={len(skipped)}"]
    hdr += [f"skipped aw={aw} ih={ih} i0={i0} reason={r}" for aw, ih, i0, r in skipped]
    if chosen:
        hdr.append(f"chosen lut_addr_w={chosen['lut_addr_w']} iter_h={chosen['iter_h']} i0={chosen['i0']} cost_proxy={chosen['cost_proxy']}")
    _write_csv(GRID_CSV, hdr, cols, all_rows)
    if plots:
        plot_c(rows, controls, p15, p15s, threshold, GRID_ERR_PNG, GRID_EVM_PNG, chosen)
    print(f"[C] wrote {GRID_CSV}, {GRID_ERR_PNG}, {GRID_EVM_PNG}; wall {time.time() - t0:.1f}s")
    return {"rows": rows, "controls": controls, "plain15": {**p15, **p15s}, "threshold": threshold, "chosen": chosen,
            "skipped": skipped, "ang_w": ANG_W}


def plot_c(rows, controls, p15, p15s, threshold, err_png, evm_png, chosen) -> None:
    plt = _plt()
    aws = sorted({r["lut_addr_w"] for r in rows})
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.4))
    for aw in aws:
        rr = sorted([r for r in rows if r["lut_addr_w"] == aw], key=lambda r: r["iter_h"])
        ax[0].semilogy([r["iter_h"] for r in rr], [r["ang_max_lsb16"] for r in rr], "o-", label=f"LUT {1 << aw} (I0 {rr[0]['i0']})")
        ax[1].semilogy([r["total_iter"] for r in rr], [r["ang_max_lsb16"] for r in rr], "o-", label=f"hybrid LUT {1 << aw}")
    ax[1].semilogy([c["total_iter"] for c in controls], [c["ang_max_lsb16"] for c in controls], "k^--", label="plain CORDIC, ITER = I0+ITER_H (control)")
    for a in ax:
        a.axhline(p15["ang_max_lsb16"], color="gray", ls="-.", label="plain CORDIC ITER 15")
        a.axhline(threshold, color="r", ls=":", label=f"threshold (+{ERR_MARGIN_LSB16:.0f} LSB16)")
        a.grid(True, which="both", alpha=0.3)
        a.set_ylabel("max angle error [BAM16 LSB]")
        a.legend(fontsize=7)
    if chosen:
        ax[0].plot([chosen["iter_h"]], [chosen["ang_max_lsb16"]], "r*", ms=14, label="Pareto choice")
    ax[0].set_xlabel("ITER_H (residual micro-rotations)")
    ax[0].set_title("Experiment C: hybrid grid, angular error")
    ax[1].set_xlabel("highest micro-rotation index + 1 (I0 + ITER_H; ITER for plain)")
    ax[1].set_title("LUT benefit vs the plain-CORDIC control")
    fig.tight_layout()
    os.makedirs(os.path.dirname(err_png), exist_ok=True)
    fig.savefig(err_png, dpi=130)
    plt.close(fig)
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.4))
    for aw in aws:
        rr = sorted([r for r in rows if r["lut_addr_w"] == aw], key=lambda r: r["iter_h"])
        ax[0].plot([r["iter_h"] for r in rr], [r["evm_worst_pct"] for r in rr], "o-", label=f"LUT {1 << aw}")
        ax[1].plot([r["iter_h"] for r in rr], [r["aclr_worst_db"] for r in rr], "o-", label=f"LUT {1 << aw}")
    ax[0].plot([c["total_iter"] for c in controls], [c["evm_worst_pct"] for c in controls], "k^--", label="plain CORDIC (x = ITER)")
    ax[1].plot([c["total_iter"] for c in controls], [c["aclr_worst_db"] for c in controls], "k^--", label="plain CORDIC (x = ITER)")
    ax[0].axhline(p15s["evm_worst_pct"], color="gray", ls="-.", label="plain ITER 15")
    ax[1].axhline(p15s["aclr_worst_db"], color="gray", ls="-.", label="plain ITER 15")
    ax[0].set_ylabel("worst EVM over SWEEP_SET [%]")
    ax[1].set_ylabel("worst ACLR over SWEEP_SET [dB]")
    for a in ax:
        a.set_xlabel("ITER_H")
        a.grid(True, alpha=0.3)
        a.legend(fontsize=7)
    ax[0].set_title("Experiment C: hybrid grid, EVM (secondary metric)")
    fig.tight_layout()
    fig.savefig(evm_png, dpi=130)
    plt.close(fig)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Experiments B (LUT size) and C (--hybrid grid)")
    ap.add_argument("--hybrid", action="store_true", help="Experiment C instead of B")
    ap.add_argument("--apply", action="store_true", help="(C) write OPT_LUT_ADDR_W / OPT_ITER_H into precision_config.sv")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--ang-w", type=int, default=None, help="(C) ANG_W for the cap (default BASE_ANG_W)")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    if not a.hybrid:
        experiment_b(a.n_sym, a.seed, plots=not a.no_plots)
        return 0
    res = experiment_c(a.n_sym, a.seed, ang_w=a.ang_w, plots=not a.no_plots)
    if res["chosen"] is None:
        return 1
    if a.apply:
        ch = res["chosen"]
        opt = C.write_opt_block({"lut_addr_w": ch["lut_addr_w"], "iter_h": ch["iter_h"]})
        print(f"[C] applied hybrid point lut_addr_w={ch['lut_addr_w']} iter_h={ch['iter_h']} -> {C.PRECISION_CONFIG_SV} "
              f"(cfg_hash {C.cfg_hash(opt)})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
