"""Experiment A -- CORDIC convergence and the acos schedule gate (design 11, 5.1, 5.2).

Plain vectoring CORDIC, ITER 4..15 at W = ANG_W = 16: measured max / rms angle error
(BAM16 LSB) and magnitude error (LSB) on the 20 000-vector set of cordic_error.py,
with the design 5.1 bound (evaluated at |v| = 0.25, its worst point) overlaid.
acos schedule variants (plain 0..14, [0,0,1,1,2..13], default, default minus the
last stage) through the 81-pair (W, ANG_W) gate of acos_reference.py.

Outputs: results/tables/cordic_error.csv (via cordic_error.write_csv), acos_error.csv,
acos_gate.csv (via acos_reference.write_tables), results/plots/cordic_convergence.png,
results/plots/acos_schedules.png.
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
from python.cordic import acos_reference as AR  # noqa: E402

CORDIC_CSV = os.path.join(C.TABLES_DIR, "cordic_error.csv")
ACOS_ERR_CSV = os.path.join(C.TABLES_DIR, "acos_error.csv")
ACOS_GATE_CSV = os.path.join(C.TABLES_DIR, "acos_gate.csv")
CONV_PNG = os.path.join(C.PLOTS_DIR, "cordic_convergence.png")
SCHED_PNG = os.path.join(C.PLOTS_DIR, "acos_schedules.png")


def _plt():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    return plt


def plot_convergence(rows: list[dict], W: int, path: str) -> None:
    plt = _plt()
    it = np.array([r["ITER"] for r in rows])
    lsb16 = (1 << 16) / (2 * math.pi)
    bound = CE.angle_bound_rad(it.astype(np.float64), W, np.full(len(it), CE.MAG_MIN)) * lsb16
    fig, ax = plt.subplots(1, 2, figsize=(11, 4.2))
    ax[0].semilogy(it, [r["ang_max_lsb16"] for r in rows], "o-", label="measured max |angle error|")
    ax[0].semilogy(it, [r["ang_rms_lsb16"] for r in rows], "s--", label="measured rms angle error")
    ax[0].semilogy(it, bound, "k:", label=f"design 5.1 bound at |v| = {CE.MAG_MIN}")
    ax[0].axhline(512, color="gray", lw=0.8, ls="-.", label="7-bit output LSB (512 LSB16)")
    ax[0].set_xlabel("ITER (micro-rotations)")
    ax[0].set_ylabel("angle error [BAM16 LSB]")
    ax[0].set_title(f"Plain vectoring CORDIC, W = ANG_W = {W}, {rows[0]['n']} vectors")
    ax[0].grid(True, which="both", alpha=0.3)
    ax[0].legend(fontsize=8)
    ax[1].plot(it, [r["mag_max_lsb"] for r in rows], "o-", label="max |magnitude error|")
    ax[1].plot(it, [r["mag_rms_lsb"] for r in rows], "s--", label="rms magnitude error")
    ax[1].axhline(8, color="k", ls=":", label="design 5.1 magnitude bound (8 LSB)")
    ax[1].set_xlabel("ITER")
    ax[1].set_ylabel(f"magnitude error [LSB of {W}-bit]")
    ax[1].grid(True, alpha=0.3)
    ax[1].legend(fontsize=8)
    fig.tight_layout()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fig.savefig(path, dpi=130)
    plt.close(fig)


def schedule_curves(W: int = 16, ANG_W: int = 16) -> dict:
    """|theta(t) - acos t| (rad) over all t for every schedule in acos_reference.SCHEDULES (fixed point)."""
    t = np.arange(0, (1 << (W - 1)) + 1, dtype=np.int64)
    ref = np.arccos(np.clip(t.astype(np.float64) / (1 << (W - 1)), -1.0, 1.0))
    out = {}
    for name, s in AR.SCHEDULES.items():
        m = AR.AcosDoubleIterFixed(W, ANG_W, s)
        th = m.run(t).astype(np.float64) * (2 * math.pi) / (1 << ANG_W)
        out[name] = (t.astype(np.float64) / (1 << (W - 1)), np.abs(th - ref), len(s))
    return out


def plot_schedules(curves: dict, gate_counts: dict, path: str) -> None:
    plt = _plt()
    fig, ax = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [2, 1]})
    for name, (tt, err, n) in curves.items():
        ax[0].semilogy(tt, np.maximum(err, 1e-7), lw=0.9, label=f"{name} ({n} stages)")
    ax[0].axhline(C.ACOS_GATE_RAD, color="k", ls=":", label="gate pi/128 rad")
    ax[0].set_xlabel("t (UQ1.15)")
    ax[0].set_ylabel("|theta(t) - acos t| [rad], fixed point (16, 16)")
    ax[0].set_title("acos double-iteration CORDIC: schedule variants")
    ax[0].grid(True, which="both", alpha=0.3)
    ax[0].legend(fontsize=7)
    names = list(gate_counts)
    ax[1].barh(range(len(names)), [gate_counts[n] for n in names], color=["tab:green" if gate_counts[n] else "tab:red" for n in names])
    ax[1].set_yticks(range(len(names)))
    ax[1].set_yticklabels(names, fontsize=8)
    ax[1].set_xlim(0, 81)
    ax[1].set_xlabel("(W, ANG_W) pairs passing the gate (of 81)")
    ax[1].grid(True, axis="x", alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=130)
    plt.close(fig)


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Experiment A: CORDIC convergence and acos schedule gate")
    ap.add_argument("--W", type=int, default=16)
    ap.add_argument("--ang-w", type=int, default=16)
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    t0 = time.time()
    rows = CE.run_sweep(a.W, a.ang_w)
    CE.write_csv(rows, CORDIC_CSV)
    for r in rows:
        print(f"[A] ITER {r['ITER']:2d}: angle max {r['ang_max_lsb16']:6.1f} LSB16 rms {r['ang_rms_lsb16']:5.2f}  "
              f"mag max {r['mag_max_lsb']:4.1f} LSB  bound violations {r['bound_violations']}")
    t1 = time.time()
    acos = AR.acos_constants()
    AR.write_tables(acos, ACOS_ERR_CSV, ACOS_GATE_CSV)
    gate_counts = {}
    for name, s in AR.SCHEDULES.items():
        bits, _ = AR.gate_map(s)
        g16 = AR.gate_fixed(16, 16, s)
        gate_counts[name] = bin(bits).count("1")
        print(f"[A] acos schedule {name:20s} ({len(s):2d} stages): fixed(16,16) max err {g16['max_err_rad']:.3e} rad "
              f"= {g16['max_err_half_lsb']:.3f} half-LSB, ok={g16['ok']}, gate pass {gate_counts[name]}/81")
    t2 = time.time()
    if not a.no_plots:
        plot_convergence(rows, a.W, CONV_PNG)
        plot_schedules(schedule_curves(16, 16), gate_counts, SCHED_PNG)
    print(f"[A] wrote {CORDIC_CSV}, {ACOS_ERR_CSV}, {ACOS_GATE_CSV}, {CONV_PNG}, {SCHED_PNG}")
    print(f"[A] wall: cordic sweep {t1 - t0:.1f}s, acos gates {t2 - t1:.1f}s, total {time.time() - t0:.1f}s")
    if not acos["default_ok_16_16"]:
        print("FAIL: default acos schedule fails the gate at (16,16)")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
