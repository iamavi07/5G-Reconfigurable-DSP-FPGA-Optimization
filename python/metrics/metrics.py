"""Metrics front end (design 9.1, 2.1): reconstruct(), evaluate(), and `--floor`.

reconstruct(outputs, mode) rebuilds the complex output from the quantized SCS
fields with the exact identity of design 5.3:
    mode 0: (I + jQ) / 2^(OUT_W-1)
    mode 1: A7/128 * exp(j 2pi phase7/128)
    mode 2/3: k/(2N) * (exp(j 2pi phi1_7/128) + exp(j 2pi phi2_7/128))

`--floor` writes results/tables/evm_floor.csv: per bw_sel the no-chain floor
(L = 0 row) and, per L, the float HBF/CIC chain -> float SCS (mode 3, no 7-bit
quantization) floor, the same with the fractional delay deliberately ignored
(half-sample guard), d_total/d_frac/delta, and the 7-bit output floors per mode.
"""
from __future__ import annotations

import math
import os
import sys
import time
import warnings

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.metrics.aclr import aclr  # noqa: E402
from python.metrics.evm import evm  # noqa: E402

FLOOR_COLUMNS = ["bw_sel", "L", "floor_nochain_pct", "floor_floatchain_pct", "floor_fracignored_pct",
                 "d_total", "d_frac", "delta", "evm_q7_m1_pct", "evm_q7_m2_pct", "evm_q7_m3_pct", "n_sym", "seed"]


def reconstruct(outputs: dict, mode: int) -> np.ndarray:
    """Quantized fields -> complex output at f_out. Keys per mode (see module docstring)."""
    mode = int(mode)
    if mode == 0:
        w = int(outputs["out_w"])
        i = np.asarray(outputs["i"], dtype=np.float64)
        q = np.asarray(outputs["q"], dtype=np.float64)
        return (i + 1j * q) / float(1 << (w - 1))
    if mode == 1:
        a = np.asarray(outputs["amp7"], dtype=np.float64) / 128.0
        ph = np.asarray(outputs["phase7"], dtype=np.float64) * (2 * math.pi / 128)
        return a * np.exp(1j * ph)
    if mode in (2, 3):
        n = int(outputs.get("n_levels", C.N_LEVELS))
        k = np.asarray(outputs["level"], dtype=np.float64)
        p1 = np.asarray(outputs["phase1_7"], dtype=np.float64) * (2 * math.pi / 128)
        p2 = np.asarray(outputs["phase2_7"], dtype=np.float64) * (2 * math.pi / 128)
        return k / (2 * n) * (np.exp(1j * p1) + np.exp(1j * p2))
    raise ValueError(f"mode {mode} out of range 0..3")


def reconstruct_float(fields: dict, mode: int) -> np.ndarray:
    """Unquantized ScsFloat fields -> complex output (exact identity, used for the float-chain floor)."""
    mode = int(mode)
    if mode == 1:
        return fields["amp"] * np.exp(1j * fields["phase"])
    if mode in (2, 3):
        n = int(fields.get("n_levels", C.N_LEVELS))
        k = np.asarray(fields["level"], dtype=np.float64)
        return k / (2 * n) * (np.exp(1j * fields["phase1"]) + np.exp(1j * fields["phase2"]))
    raise ValueError("reconstruct_float: mode must be 1..3")


def evaluate(x_hat: np.ndarray, symbols: np.ndarray, bw_sel: int, L: int, with_chain: bool = True,
             ignore_frac_delay: bool = False) -> dict:
    """EVM + ACLR of a complex output; keys evm_pct, aclr_db, d_total, d_frac, delta, sps_out, nperseg."""
    e = evm(x_hat, symbols, bw_sel, L, with_chain, ignore_frac_delay)
    a = aclr(x_hat, bw_sel, L, with_chain)
    return {"evm_pct": e["evm_pct"], "aclr_db": a["aclr_db"], "d_total": e["d_chain"], "d_frac": e["d_frac"],
            "delta": e["delta"], "sps_out": e["sps_out"], "nperseg": a["nperseg"], "gain": e["gain"]}


def floor_rows(n_sym: int = C.N_SYM, seed: int = C.SEED, mod_sel: int = 2, verbose: bool = True) -> list[dict]:
    from python.filters.interpolation_model import InterpolatorFloat
    from python.scs.scs_model import ScsFloat
    from python.signal_generator import generate
    rows = []
    for bw in (0, 1, 2):
        g = generate(mod_sel, bw, n_sym, seed)
        bb, syms = g["baseband"], g["symbols"]
        t0 = time.time()
        e0 = evm(bb, syms, bw, 1, with_chain=False)
        q7 = {}
        for mode in (1, 2, 3):
            f = ScsFloat(mode, C.N_LEVELS, quantize7=True).run(bb)
            f["n_levels"] = C.N_LEVELS
            q7[mode] = evm(reconstruct(f, mode), syms, bw, 1, with_chain=False)["evm_pct"]
        rows.append({"bw_sel": bw, "L": 0, "floor_nochain_pct": e0["evm_pct"], "floor_floatchain_pct": e0["evm_pct"],
                     "floor_fracignored_pct": e0["evm_pct"], "d_total": e0["d_chain"], "d_frac": e0["d_frac"],
                     "delta": e0["delta"], "evm_q7_m1_pct": q7[1], "evm_q7_m2_pct": q7[2], "evm_q7_m3_pct": q7[3],
                     "n_sym": n_sym, "seed": seed})
        if verbose:
            print(f"bw_sel {bw}: no-chain floor {e0['evm_pct']:.4f} % (delta {e0['delta']}), "
                  f"q7 floors m1/m2/m3 {q7[1]:.3f}/{q7[2]:.3f}/{q7[3]:.3f} %  [{time.time() - t0:.1f}s]")
        for L in (4, 8, 16, 32):
            t0 = time.time()
            y = InterpolatorFloat(L).run(bb)
            f3 = ScsFloat(3, C.N_LEVELS, quantize7=False).run(y)
            f3["n_levels"] = C.N_LEVELS
            x3 = reconstruct_float(f3, 3)
            e = evm(x3, syms, bw, L)
            if L >= 16:
                with warnings.catch_warnings():       # the delta != 0 warning is the expected demonstration here
                    warnings.simplefilter("ignore")
                    e_ign = evm(x3, syms, bw, L, ignore_frac_delay=True)
            else:
                e_ign = e
            q7 = {}
            for mode in (1, 2, 3):
                f = ScsFloat(mode, C.N_LEVELS, quantize7=True).run(y)
                f["n_levels"] = C.N_LEVELS
                q7[mode] = evm(reconstruct(f, mode), syms, bw, L)["evm_pct"]
            rows.append({"bw_sel": bw, "L": L, "floor_nochain_pct": e0["evm_pct"], "floor_floatchain_pct": e["evm_pct"],
                         "floor_fracignored_pct": e_ign["evm_pct"], "d_total": e["d_chain"], "d_frac": e["d_frac"],
                         "delta": e["delta"], "evm_q7_m1_pct": q7[1], "evm_q7_m2_pct": q7[2], "evm_q7_m3_pct": q7[3],
                         "n_sym": n_sym, "seed": seed})
            if verbose:
                print(f"bw_sel {bw} L {L:2d}: float-chain floor {e['evm_pct']:.4f} % (frac ignored {e_ign['evm_pct']:.4f} %), "
                      f"D={e['d_chain']} frac={e['d_frac']} delta={e['delta']}, q7 m1/m2/m3 "
                      f"{q7[1]:.3f}/{q7[2]:.3f}/{q7[3]:.3f} %  [{time.time() - t0:.1f}s]")
    return rows


def write_floor_csv(rows: list[dict], path: str = C.EVM_FLOOR_CSV) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(f"# generated by python -m python.metrics.metrics --floor; L=0 rows hold the no-chain values\n")
        fh.write(",".join(FLOOR_COLUMNS) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6f}" if isinstance(r[c], float) else str(r[c]) for c in FLOOR_COLUMNS) + "\n")


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="EVM/ACLR metrics")
    ap.add_argument("--floor", action="store_true", help="measure the EVM floors and write evm_floor.csv")
    ap.add_argument("--n-sym", type=int, default=C.N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--csv", default=C.EVM_FLOOR_CSV)
    a = ap.parse_args(argv)
    if a.floor:
        t0 = time.time()
        rows = floor_rows(a.n_sym, a.seed)
        write_floor_csv(rows, a.csv)
        C.reset_evm_floor_cache()
        print(f"wrote {a.csv} ({len(rows)} rows) in {time.time() - t0:.1f}s")
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
