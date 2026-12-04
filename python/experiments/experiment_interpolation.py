"""Experiment E -- interpolation-factor characterization (design 11, 7.1). Wraps interpolation_selector.py.

    python -m python.experiments.experiment_interpolation [--emit] [--reuse] [--derive-profiles] [--n-sym 512]

Runs interpolation_selector.py with the given flags (characterization of mod 0..3 x bw 0..2 x
L {4,8,16,32} in mode 3 at the current OPT profile / hybrid point, modes 1-2 reported; `--emit`
writes interp_table_pkg.sv + decisions.hex; `--derive-profiles` derives the quality-profile
targets and refuses a degenerate selector with exit 1) and then plots from interp_table.csv:
results/plots/interp_evm.png (L -> EVM per (mod, bw), mode 3 solid; modes 1-2 of the reference
configuration dashed) and results/plots/interp_aclr.png (L -> ACLR), with the derived or guard
targets overlaid.
"""
from __future__ import annotations

import os
import sys
import time

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.adaptive import interpolation_selector as IS  # noqa: E402

EVM_PNG = os.path.join(C.PLOTS_DIR, "interp_evm.png")
ACLR_PNG = os.path.join(C.PLOTS_DIR, "interp_aclr.png")


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def plot_table(rows: list[dict], header: dict, evm_png: str, aclr_png: str) -> None:
    plt = _plt()
    Ls = [4, 8, 16, 32]
    src = header.get("profile_source", "guard")
    evm_t = [int(v) / 100.0 for v in header.get("evm_tgt_x100", "").split("/")[:3]] if header.get("evm_tgt_x100") else []
    aclr_t = [int(v) / 10.0 for v in header.get("aclr_tgt_x10", "").split("/")[:3]] if header.get("aclr_tgt_x10") else []
    colors = {0: "tab:blue", 1: "tab:orange", 2: "tab:green", 3: "tab:red"}
    styles = {0: ":", 1: "--", 2: "-"}
    for metric, png, ylabel, tg in (("evm_pct", evm_png, "EVM [%]", evm_t), ("aclr_db", aclr_png, "ACLR [dB]", aclr_t)):
        fig, ax = plt.subplots(figsize=(8.5, 5))
        for mod in range(4):
            for bw in range(3):
                ys = []
                for L in Ls:
                    r = [x for x in rows if int(x["mod_sel"]) == mod and int(x["bw_sel"]) == bw and int(x["L"]) == L and int(x["mode"]) == 3]
                    ys.append(float(r[0][metric]) if r else float("nan"))
                ax.plot(Ls, ys, marker="o", color=colors[mod], ls=styles[bw], lw=1.2,
                        label=f"{C.MOD_MAP[mod]} {C.BW_CLASSES[bw]['label']}" if True else None)
        for mode, mk in ((1, "^"), (2, "v")):
            ys = []
            for L in Ls:
                r = [x for x in rows if int(x["mod_sel"]) == C.REF_MOD_SEL and int(x["bw_sel"]) == C.REF_BW_SEL and int(x["L"]) == L and int(x["mode"]) == mode]
                ys.append(float(r[0][metric]) if r else float("nan"))
            ax.plot(Ls, ys, marker=mk, color="k", ls="-.", lw=0.8, alpha=0.6, label=f"reference (qam64 bw100) mode {mode} (reported only)")
        for p, t in enumerate(tg):
            ax.axhline(t, color="gray", ls=":", lw=0.9)
            ax.text(Ls[-1], t, f" profile {p} target ({src})", fontsize=7, va="bottom", ha="right", color="gray")
        if metric == "evm_pct":
            ax.set_yscale("log")
        ax.set_xscale("log", base=2)
        ax.set_xticks(Ls)
        ax.set_xticklabels([str(L) for L in Ls])
        ax.set_xlabel("interpolation factor L")
        ax.set_ylabel(ylabel)
        ax.set_title(f"Experiment E: L -> {ylabel.split()[0]} per (modulation, bandwidth), mode 3; "
                     f"OPT {header.get('opt_profile', '')}\nhybrid {header.get('hybrid_point', '')}, n_sym {header.get('n_sym', '')}", fontsize=9)
        ax.grid(True, which="both", alpha=0.3)
        ax.legend(fontsize=6.5, ncol=2)
        fig.tight_layout()
        os.makedirs(os.path.dirname(png), exist_ok=True)
        fig.savefig(png, dpi=130)
        plt.close(fig)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Experiment E: interpolation characterization (+ plots)")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--emit", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--derive-profiles", action="store_true")
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    t0 = time.time()
    args = ["--n-sym", str(a.n_sym), "--seed", str(a.seed)]
    if a.emit:
        args.append("--emit")
    if a.reuse:
        args.append("--reuse")
    if a.derive_profiles:
        args.append("--derive-profiles")
    rc = IS._main(args)
    if rc != 0:
        print(f"[E] interpolation_selector exited {rc}")
        return rc
    rows, header = IS.read_table()
    if not a.no_plots:
        plot_table(rows, header, EVM_PNG, ACLR_PNG)
        print(f"[E] wrote {EVM_PNG}, {ACLR_PNG}")
    print(f"[E] wall {time.time() - t0:.1f}s (profile_source={header.get('profile_source')})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
