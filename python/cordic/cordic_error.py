"""CORDIC error statistics (design 5.1, 9.4): max/rms angle error in BAM16 LSB and
magnitude error in W-bit LSB on 20 000 random vectors |v| in [0.25, 1), fixed seed,
for ITER 4..15 -> results/tables/cordic_error.csv. The accepted per-sample bound is
    |phi_hat - phi| <= 2^-(ITER-1) + 2 * ITER * 2^-(W-1) / |v|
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
from python.cordic.cordic_reference import CordicVectoringFixed, cordic_float  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402

N_VECTORS = 20000
VEC_SEED = 0xC0DE
MAG_MIN = 0.25
BOUND_C = 2.0


def random_vectors(W: int = 16, n: int = N_VECTORS, seed: int = VEC_SEED, mag_min: float = MAG_MIN):
    """(x, y) int64 Q1.(W-1) vectors with |v| uniform in [mag_min, 1) and uniform angle."""
    rng = np.random.default_rng(seed)
    mag = rng.uniform(mag_min, 1.0 - 2.0 ** -(W - 1), size=n)
    ang = rng.uniform(0.0, 2 * math.pi, size=n)
    x = Q.to_q(mag * np.cos(ang), W)
    y = Q.to_q(mag * np.sin(ang), W)
    return x, y


def angle_bound_rad(iter_n: int, W: int, mag: np.ndarray) -> np.ndarray:
    return 2.0 ** -(iter_n - 1) + BOUND_C * iter_n * 2.0 ** -(W - 1) / mag


def evaluate(mag: np.ndarray, phase: np.ndarray, x: np.ndarray, y: np.ndarray, W: int, ANG_W: int) -> dict:
    """Error statistics of an integer (mag, phase) result against the float reference."""
    m_ref, p_ref = cordic_float(x.astype(np.float64) / (1 << (W - 1)), y.astype(np.float64) / (1 << (W - 1)))
    p_hat = phase.astype(np.float64) * 2 * math.pi / (1 << ANG_W)
    err = np.angle(np.exp(1j * (p_hat - p_ref)))                # shortest arc, rad
    err_lsb16 = err * (1 << 16) / (2 * math.pi)
    mag_err = mag.astype(np.float64) - m_ref * (1 << (W - 1))   # W-bit LSB
    return {"ang_max_rad": float(np.max(np.abs(err))), "ang_rms_rad": float(np.sqrt(np.mean(err ** 2))),
            "ang_max_lsb16": float(np.max(np.abs(err_lsb16))), "ang_rms_lsb16": float(np.sqrt(np.mean(err_lsb16 ** 2))),
            "mag_max_lsb": float(np.max(np.abs(mag_err))), "mag_rms_lsb": float(np.sqrt(np.mean(mag_err ** 2))),
            "err_rad": err, "mag_ref": m_ref}


def run_sweep(W: int = 16, ANG_W: int = 16, iters=range(4, 16)) -> list[dict]:
    x, y = random_vectors(W)
    rows = []
    for it in iters:
        c = CordicVectoringFixed(W, ANG_W, it)
        mag, phase = c.run(x, y)
        e = evaluate(mag, phase, x, y, W, ANG_W)
        bound = angle_bound_rad(it, W, e["mag_ref"])
        viol = int(np.count_nonzero(np.abs(e["err_rad"]) > bound))
        rows.append({"ITER": it, "W": W, "ANG_W": ANG_W, "n": len(x),
                     "ang_max_rad": e["ang_max_rad"], "ang_rms_rad": e["ang_rms_rad"],
                     "ang_max_lsb16": e["ang_max_lsb16"], "ang_rms_lsb16": e["ang_rms_lsb16"],
                     "mag_max_lsb": e["mag_max_lsb"], "mag_rms_lsb": e["mag_rms_lsb"],
                     "bound_min_rad": float(np.min(bound)), "bound_violations": viol, "n_sat": c.n_sat})
    return rows


def write_csv(rows: list[dict], path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cols = ["ITER", "W", "ANG_W", "n", "ang_max_rad", "ang_rms_rad", "ang_max_lsb16", "ang_rms_lsb16",
            "mag_max_lsb", "mag_rms_lsb", "bound_min_rad", "bound_violations", "n_sat"]
    with open(path, "w") as fh:
        fh.write(f"# n_vectors={N_VECTORS} seed={VEC_SEED} mag_min={MAG_MIN} bound=2^-(ITER-1)+{BOUND_C}*ITER*2^-(W-1)/|v|\n")
        fh.write(",".join(cols) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6e}" if isinstance(r[c], float) else str(r[c]) for c in cols) + "\n")


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="CORDIC error statistics vs ITER")
    ap.add_argument("--W", type=int, default=16)
    ap.add_argument("--ang-w", type=int, default=16)
    ap.add_argument("--csv", default=os.path.join(C.TABLES_DIR, "cordic_error.csv"))
    a = ap.parse_args(argv)
    rows = run_sweep(a.W, a.ang_w)
    for r in rows:
        print(f"ITER {r['ITER']:2d}: angle max {r['ang_max_rad']:.3e} rad ({r['ang_max_lsb16']:.1f} LSB16), "
              f"rms {r['ang_rms_lsb16']:.2f} LSB16, mag max {r['mag_max_lsb']:.1f} LSB, "
              f"bound violations {r['bound_violations']}")
    write_csv(rows, a.csv)
    print(f"wrote {a.csv}")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
