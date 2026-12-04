"""Phase-1 plots (design 11, spec 34): time domain, constellation, spectrum for one case.

    python -m python.experiments.plot_baseline [<case>] [--model float|fixed] [--n-sym 2048]

Default: both models on qam64_bw100_L16_base_cordic. Writes
results/plots/baseline_time_<case>_<model>.png      I/Q and A/phi of the chain output at f_out,
                                                    a 4-symbol window after the chain delay
results/plots/baseline_constellation_<case>_<model>.png  after the 9.2 matched filter and symbol
                                                    sampling (ideal points overlaid, EVM printed)
results/plots/baseline_spectrum_<case>_<model>.png  Welch PSD (9.3 segment rule) with the in-channel
                                                    and adjacent-channel bands shaded, ACLR printed
`float` = InterpolatorFloat -> ScsFloat (no 7-bit quantization); `fixed` = run_chain (integer-exact).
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

DEFAULT_CASE = "qam64_bw100_L16_base_cordic"


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def model_output(case: str, model: str, n_sym: int, seed: int) -> dict:
    """x (complex at f_out), A, phi (natural units), symbols, L, bw_sel, mode, label."""
    from python.fixed_point.fixed_point_model import case_cfg, float_reference, normalize_cfg, run_chain
    from python.signal_generator import generate
    pc = C.parse_case(case)
    cfg = case_cfg(pc)
    g = generate(pc["mod_sel"], pc["bw_sel"], n_sym, seed)
    c = normalize_cfg(cfg)
    if model == "fixed":
        r = run_chain(c, g["baseband"], with_float_ref=False)
        x = r["x_hat"]
        f = r["scs_fields"]
        if c["mode"] >= 1:
            A = f["amp7"].astype(np.float64) / 128.0
            phi = f["phase7"].astype(np.float64) * 2 * math.pi / 128.0
        else:
            A, phi = np.abs(x), np.mod(np.angle(x), 2 * math.pi)
        label = f"fixed-point model ({pc['profile'].upper()} widths, {r['cordic_kind']} CORDIC)"
    else:
        ref = float_reference(c, g["baseband"])
        x = ref["x_float"]
        A, phi = np.abs(x), np.mod(np.angle(x), 2 * math.pi)
        label = "floating-point golden model"
    return {"x": np.asarray(x, dtype=np.complex128), "A": A, "phi": phi, "symbols": g["symbols"], "L": c["L"],
            "bw_sel": pc["bw_sel"], "mod_sel": pc["mod_sel"], "mode": c["mode"], "sps_out": g["sps"] * c["L"], "label": label}


def plot_time(o: dict, path: str, case: str, model: str, n_symbols: int = 4) -> None:
    from python.metrics.evm import chain_delay
    plt = _plt()
    d, _, _ = chain_delay(o["bw_sel"], o["L"])
    sps = o["sps_out"]
    start = int(d) + 32 * sps                       # skip the RRC transient (span/2 symbols) plus the chain delay
    n = n_symbols * sps
    t = np.arange(n) / sps                          # symbol periods
    sl = slice(start, start + n)
    fig, ax = plt.subplots(2, 1, figsize=(9, 5.5), sharex=True)
    ax[0].plot(t, o["x"].real[sl], label="I")
    ax[0].plot(t, o["x"].imag[sl], label="Q")
    ax[0].set_ylabel("I / Q (full scale 1)")
    ax[0].legend(fontsize=8)
    ax[0].grid(True, alpha=0.3)
    ax[1].plot(t, o["A"][sl], color="tab:red", label="A")
    ax[1].set_ylabel("A (full scale 1)", color="tab:red")
    ax2 = ax[1].twinx()
    ax2.plot(t, o["phi"][sl], color="tab:purple", lw=0.8, label="phi")
    ax2.set_ylabel("phi [rad]", color="tab:purple")
    ax2.set_ylim(0, 2 * math.pi)
    ax[1].set_xlabel(f"time [symbol periods], {n_symbols} symbols at f_out = {sps} x symbol rate (L = {o['L']})")
    ax[1].grid(True, alpha=0.3)
    fig.suptitle(f"{case}: {o['label']}, mode {o['mode']}", fontsize=10)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def plot_constellation(o: dict, path: str, case: str, model: str) -> dict:
    from python.metrics.evm import evm
    from python.signal_generator import qam_constellation
    plt = _plt()
    e = evm(o["x"], o["symbols"], o["bw_sel"], o["L"])
    const = qam_constellation(o["mod_sel"])
    fig, ax = plt.subplots(figsize=(5.6, 5.6))
    ax.plot(e["s_hat"].real, e["s_hat"].imag, ".", ms=2, alpha=0.5, label="received (matched filter, symbol instants)")
    ax.plot(const.real, const.imag, "r+", ms=9, mew=1.5, label="ideal constellation")
    ax.set_aspect("equal")
    ax.grid(True, alpha=0.3)
    ax.set_xlabel("I")
    ax.set_ylabel("Q")
    ax.set_title(f"{case}\n{o['label']}: EVM = {e['evm_pct']:.3f} % (delta {e['delta']}, D_chain {e['d_chain']})", fontsize=9)
    ax.legend(fontsize=7, loc="upper right")
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return e


def plot_spectrum(o: dict, path: str, case: str, model: str) -> dict:
    from scipy.signal import welch
    from python.metrics.aclr import B_SYM, aclr, nperseg_rule
    plt = _plt()
    a = aclr(o["x"], o["bw_sel"], o["L"])
    fs = float(o["sps_out"])
    nps = nperseg_rule(len(o["x"]), o["sps_out"])
    f, p = welch(o["x"], fs=fs, window="hann", nperseg=nps, noverlap=nps // 2, return_onesided=False, detrend=False, scaling="density")
    order = np.argsort(f)
    f, p = f[order], p[order]
    pdb = 10 * np.log10(np.maximum(p, 1e-30) / np.max(p))
    fig, ax = plt.subplots(figsize=(9, 4.6))
    ax.plot(f, pdb, lw=0.8)
    ax.axvspan(-B_SYM / 2, B_SYM / 2, color="tab:green", alpha=0.15, label="in-channel band (B = 1.22 symbol rates)")
    ax.axvspan(B_SYM / 2, 1.5 * B_SYM, color="tab:red", alpha=0.15, label="adjacent channels")
    ax.axvspan(-1.5 * B_SYM, -B_SYM / 2, color="tab:red", alpha=0.15)
    ax.set_xlim(-fs / 2, fs / 2)
    ax.set_ylim(max(np.min(pdb), -140), 5)
    ax.set_xlabel(f"frequency [symbol rates], f_out = {fs:g} (nperseg {nps}, Hann, 50 %)")
    ax.set_ylabel("PSD [dB rel. peak]")
    ax.set_title(f"{case}: {o['label']}\nACLR = {a['aclr_db']:.2f} dB (upper {a['aclr_up_db']:.2f}, lower {a['aclr_lo_db']:.2f})", fontsize=9)
    ax.grid(True, alpha=0.3)
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)
    return a


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Phase-1 plots for one case")
    ap.add_argument("case", nargs="?", default=DEFAULT_CASE)
    ap.add_argument("--model", choices=("float", "fixed", "both"), default="both")
    ap.add_argument("--n-sym", type=int, default=C.N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    a = ap.parse_args(argv)
    C.parse_case_or_exit(a.case)
    os.makedirs(C.PLOTS_DIR, exist_ok=True)
    t0 = time.time()
    for model in (("float", "fixed") if a.model == "both" else (a.model,)):
        o = model_output(a.case, model, a.n_sym, a.seed)
        paths = {k: os.path.join(C.PLOTS_DIR, f"baseline_{k}_{a.case}_{model}.png") for k in ("time", "constellation", "spectrum")}
        plot_time(o, paths["time"], a.case, model)
        e = plot_constellation(o, paths["constellation"], a.case, model)
        s = plot_spectrum(o, paths["spectrum"], a.case, model)
        print(f"[plot_baseline] {a.case} {model}: EVM {e['evm_pct']:.4f} % ACLR {s['aclr_db']:.2f} dB -> "
              f"{', '.join(os.path.relpath(p, C.PROJECT_ROOT) for p in paths.values())}")
    print(f"[plot_baseline] wall {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
