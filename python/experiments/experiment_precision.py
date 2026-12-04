"""Experiment D -- stage-wise precision (design 11, 6.3; plan D4, D5). Wraps precision_sweep.py.

1. Sweep (RTL rounding rule round_half_up): one-at-a-time 16 -> 8 per key on SWEEP_SET at the
   current OPT hybrid point vs BASE + same hybrid point, refusals (ACOS_GATE_OK, ang cap) and the
   deterministic joint back-off -> results/tables/precision_sweep.csv, precision_selected.json
   (precision_sweep.write_outputs); `--apply` writes the joint result (config.write_opt_block).
   Plots: results/plots/precision_evm.png, precision_aclr.png (bitwidth -> worst EVM / ACLR per key).
2. Rounding axis `--rounding {truncate,round_half_up,convergent}` (default: all three): the four
   interpolation-chain widths hbf1/hbf2/hbf3/cic_in are set jointly to w = 16..8 (cordic/ang stay
   at BASE, so no gate/cap refusal interferes) under each rule -> results/tables/precision_rounding.csv
   (area column literally TBM), results/plots/precision_rounding.png.
"""
from __future__ import annotations

import json
import os
import sys
import time

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.fixed_point import precision_sweep as PS  # noqa: E402

ROUNDING_CSV = os.path.join(C.TABLES_DIR, "precision_rounding.csv")
EVM_PNG = os.path.join(C.PLOTS_DIR, "precision_evm.png")
ACLR_PNG = os.path.join(C.PLOTS_DIR, "precision_aclr.png")
ROUNDING_PNG = os.path.join(C.PLOTS_DIR, "precision_rounding.png")
CHAIN_KEYS = ("hbf1", "hbf2", "hbf3", "cic_in")


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def run_sweep(n_sym: int, seed: int, apply: bool, plots: bool = True) -> dict:
    from python.cordic.acos_reference import acos_constants
    from python.cordic.hybrid_cordic import hybrid_point
    t0 = time.time()
    opt = C.current_opt()
    hp = {"lut_addr_w": opt["lut_addr_w"], "iter_h": opt["iter_h"]}
    i0, _ = hybrid_point(hp["lut_addr_w"], hp["iter_h"])
    acos = acos_constants()
    base_widths = {k: C.BASE_PROFILE[k] for k in C.SWEEP_KEYS}
    refusals = PS.Refusals(acos["gate_ok"], i0, hp["iter_h"], base_widths)
    params = {"sweep_set": ";".join(f"mod{m}_bw{b}_L{L}_m{md}" for m, b, L, md in C.SWEEP_SET), "m_evm": C.M_EVM,
              "m_aclr": C.M_ACLR, "n_sym": n_sym, "seed": seed, "hybrid_point": f"lut_addr_w={hp['lut_addr_w']}/iter_h={hp['iter_h']}",
              "i0": i0, "ang_admissible": f"{refusals.ang_min}..16", "rounding": C.RTL_ROUNDING,
              "guard_profile1": f"evm<={C.EVM_GUARD_PCT[1]}%/aclr<={C.ACLR_GUARD_DB[1]}dB", "cfg_hash": C.cfg_hash(),
              "area_alm": "TBM"}
    print(f"[D] precision sweep at hybrid point {params['hybrid_point']} (I0 {i0}, ang admissible {params['ang_admissible']})")
    ev = PS.make_evaluator(n_sym, seed, hp, C.RTL_ROUNDING)
    result = PS.sweep(ev, refusals, base_widths)
    PS.write_outputs(result, refusals, params)
    print(f"[D] one-at-a-time minima: {result['selected']}")
    print(f"[D] joint result: {result['joint']} after {len(result['trail'])} back-off evaluation(s)")
    for k, w, r in refusals.log:
        print(f"[D]   refused {k}={w}: {r}")
    if plots:
        plot_sweep(result, EVM_PNG, ACLR_PNG)
    if apply:
        opt = C.write_opt_block({k: result["joint"][k] for k in C.SWEEP_KEYS})
        print(f"[D] applied joint widths -> {C.PRECISION_CONFIG_SV} (cfg_hash {C.cfg_hash(opt)})")
    print(f"[D] sweep wall {time.time() - t0:.1f}s; wrote {PS.SWEEP_CSV}, {PS.SELECTED_JSON}")
    return result


def plot_sweep(result: dict, evm_png: str, aclr_png: str) -> None:
    plt = _plt()
    rows = result["rows"]
    base_evm = max(r["evm_pct"] for r in rows if r["key"] == "base")
    base_aclr = max(r["aclr_db"] for r in rows if r["key"] == "base")
    for metric, png, base, ylabel in (("evm_pct", evm_png, base_evm, "worst EVM over SWEEP_SET [%]"),
                                      ("aclr_db", aclr_png, base_aclr, "worst ACLR over SWEEP_SET [dB]")):
        fig, ax = plt.subplots(figsize=(7.5, 4.4))
        for key in C.SWEEP_KEYS:
            ws = sorted({r["width"] for r in rows if r["key"] == key})
            if not ws:
                continue
            ys = [max(r[metric] for r in rows if r["key"] == key and r["width"] == w) for w in ws]
            acc = [all(r["accepted"] for r in rows if r["key"] == key and r["width"] == w) for w in ws]
            ax.plot(ws, ys, "o-", label=key)
            ax.plot([w for w, a in zip(ws, acc) if not a], [y for y, a in zip(ys, acc) if not a], "rx", ms=9, mew=1.5)
        ax.axhline(base, color="gray", ls="-.", label="BASE (16 bit everywhere)")
        if metric == "evm_pct":
            ax.axhline(base * (1 + C.M_EVM), color="r", ls=":", label=f"accept bound (+{C.M_EVM:.0%})")
            ax.set_yscale("log")
        else:
            ax.axhline(base + C.M_ACLR, color="r", ls=":", label=f"accept bound (+{C.M_ACLR} dB)")
        ax.set_xlabel("width of the swept key [bit] (others at BASE)")
        ax.set_ylabel(ylabel)
        ax.set_title("Experiment D: one-at-a-time precision sweep (red x = rejected); area = TBM")
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(fontsize=8)
        fig.tight_layout()
        os.makedirs(os.path.dirname(png), exist_ok=True)
        fig.savefig(png, dpi=130)
        plt.close(fig)


def run_rounding(n_sym: int, seed: int, rules: list[str], plots: bool = True) -> list[dict]:
    from python.fixed_point.fixed_point_model import run_chain
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate
    t0 = time.time()
    opt = C.current_opt()
    hp = {"lut_addr_w": opt["lut_addr_w"], "iter_h": opt["iter_h"]}
    stim = {(m, b): generate(m, b, n_sym, seed) for (m, b, _, _) in C.SWEEP_SET}
    rows = []
    for rule in rules:
        for w in range(C.W_MAX, C.W_MIN - 1, -1):
            widths = dict(C.BASE_PROFILE)
            for k in CHAIN_KEYS:
                widths[k] = w
            for (mod, bw, L, mode) in C.SWEEP_SET:
                cfg = dict(widths, hybrid=True, lut_addr_w=hp["lut_addr_w"], iter_h=hp["iter_h"], L=L, mode=mode,
                           n_levels=C.N_LEVELS, rounding=rule)
                g = stim[(mod, bw)]
                r = run_chain(cfg, g["baseband"], with_float_ref=False)
                m = evaluate(r["x_hat"], g["symbols"], bw, L)
                rows.append({"rounding": rule, "width": w, "mod_sel": mod, "bw_sel": bw, "L": L, "mode": mode,
                             "evm_pct": m["evm_pct"], "aclr_db": m["aclr_db"], "sat_hbf": r["sat"]["hbf1"] + r["sat"]["hbf2"] + r["sat"]["hbf3"],
                             "sat_cic": r["sat"]["cic"], "area_alm": "TBM"})
            worst = max(r["evm_pct"] for r in rows if r["rounding"] == rule and r["width"] == w)
            print(f"[D] rounding {rule:14s} chain width {w:2d}: worst EVM {worst:.3f} %")
    cols = ["rounding", "width", "mod_sel", "bw_sel", "L", "mode", "evm_pct", "aclr_db", "sat_hbf", "sat_cic", "area_alm"]
    os.makedirs(os.path.dirname(ROUNDING_CSV), exist_ok=True)
    with open(ROUNDING_CSV, "w") as fh:
        fh.write(f"# experiment=D rounding axis; keys {'/'.join(CHAIN_KEYS)} set jointly to `width`, cordic/ang at BASE\n")
        fh.write(f"# n_sym={n_sym} seed={seed} hybrid_point=lut_addr_w={hp['lut_addr_w']}/iter_h={hp['iter_h']} cfg_hash={C.cfg_hash()}\n")
        fh.write("# area_alm=TBM (Quartus not run; the rounding rule of the RTL is round_half_up)\n")
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6f}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")
    if plots:
        plot_rounding(rows, rules, ROUNDING_PNG)
    print(f"[D] rounding axis wall {time.time() - t0:.1f}s; wrote {ROUNDING_CSV}, {ROUNDING_PNG}")
    return rows


def plot_rounding(rows: list[dict], rules: list[str], png: str) -> None:
    plt = _plt()
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    for rule in rules:
        ws = sorted({r["width"] for r in rows if r["rounding"] == rule})
        ax[0].semilogy(ws, [max(r["evm_pct"] for r in rows if r["rounding"] == rule and r["width"] == w) for w in ws], "o-", label=rule)
        ax[1].plot(ws, [max(r["aclr_db"] for r in rows if r["rounding"] == rule and r["width"] == w) for w in ws], "o-", label=rule)
    ax[0].set_ylabel("worst EVM over SWEEP_SET [%]")
    ax[1].set_ylabel("worst ACLR over SWEEP_SET [dB]")
    for a in ax:
        a.set_xlabel("hbf1/hbf2/hbf3/cic_in width [bit]")
        a.grid(True, which="both", alpha=0.3)
        a.legend(fontsize=8)
    ax[0].set_title("Experiment D: rounding rule vs chain width (RTL rule = round_half_up)")
    fig.tight_layout()
    os.makedirs(os.path.dirname(png), exist_ok=True)
    fig.savefig(png, dpi=130)
    plt.close(fig)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Experiment D: precision sweep (+ rounding axis)")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--apply", action="store_true", help="write the joint result into precision_config.sv")
    ap.add_argument("--rounding", nargs="*", default=None, choices=C.ROUNDING_MODES,
                    help="rounding rules for the rounding axis (default all three; `--rounding` alone = none)")
    ap.add_argument("--skip-sweep", action="store_true", help="only run the rounding axis")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    rules = list(C.ROUNDING_MODES) if a.rounding is None else a.rounding
    t0 = time.time()
    if not a.skip_sweep:
        run_sweep(a.n_sym, a.seed, a.apply, plots=not a.no_plots)
    if rules:
        run_rounding(a.n_sym, a.seed, rules, plots=not a.no_plots)
    print(f"[D] total wall {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
