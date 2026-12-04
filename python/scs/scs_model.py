"""Signal Component Separator models (design 5.3, 5.4). ScsFixed mirrors rtl/scs/scs_baseline.sv
(cordic='baseline') and rtl/scs/scs_optimized.sv (cordic='hybrid'); level_select mirrors
rtl/scs/level_select.sv.

level_select: k = floor((A*N + 2^(W-1) - 1) / 2^(W-1)) (N in mode 2 / force_top),
              t = min(2^(W-1), rnd_shr(A * RCP[k], W-1)), RCP[k] = floor((N*2^W + k) / 2k); k = 0 -> t = 2^(W-1)
SCS outputs: amp7 = min(127, rnd_shr(A, W-8)); 7-bit BAM angles phi7 = floor((phi + 2^(ANG_W-8)) / 2^(ANG_W-7)) mod 128;
             phi1 = phi + theta, phi2 = phi - theta (mod 2^ANG_W); mode gating:
             mode 0: everything 0; mode 1: amp/phase only; modes 2/3: all fields.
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
from python.cordic.acos_reference import AcosDoubleIterFixed  # noqa: E402
from python.cordic.cordic_reference import CordicVectoringFixed  # noqa: E402
from python.cordic.hybrid_cordic import HybridCordicFixed  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402

SCS_FIELDS = ("amp7", "phase7", "theta7", "phase1_7", "phase2_7", "level")


def rcp_table(W: int, N: int) -> np.ndarray:
    t = np.zeros(N + 1, dtype=np.int64)
    for k in range(1, N + 1):
        t[k] = Q.rcp(k, W, N)
    return t


def level_select(A, W: int, N: int, force_top) -> tuple[np.ndarray, np.ndarray, int]:
    """Vectorized: returns (k, t, n_sat_lvl). A is UQ1.(W-1) int64 <= 2^(W-1)-1; force_top scalar bool or array."""
    W, N = int(W), int(N)
    A = np.asarray(A, dtype=np.int64)
    one = np.int64(1 << (W - 1))
    k = np.right_shift(A * np.int64(N) + one - 1, W - 1)
    k = np.where(np.asarray(force_top, dtype=bool), np.int64(N), k)
    rcp = rcp_table(W, N)
    t_raw = Q.rnd_shr(A * rcp[k], W - 1)
    t = np.where(k == 0, one, np.minimum(t_raw, one))
    n_sat = int(np.count_nonzero((k != 0) & (t_raw > one)))
    return k, t, n_sat


def level_select_scalar(A: int, W: int, N: int, force_top: bool) -> tuple[int, int]:
    A, W, N = int(A), int(W), int(N)
    one = 1 << (W - 1)
    k = (A * N + one - 1) >> (W - 1)
    if force_top:
        k = N
    if k == 0:
        return 0, one
    t = int(Q.rnd_shr(A * Q.rcp(k, W, N), W - 1))
    return k, min(t, one)


def bam7(phi, ang_w: int):
    """7-bit BAM rounding: floor((phi + 2^(ANG_W-8)) / 2^(ANG_W-7)) mod 128 (ANG_W >= 8)."""
    ang_w = int(ang_w)
    return Q.rnd_shr(np.asarray(phi, dtype=np.int64), ang_w - 7) & np.int64(127)


def amp7(A, W: int):
    W = int(W)
    return np.minimum(Q.rnd_shr(np.asarray(A, dtype=np.int64), W - 8), np.int64(127))


def pack_scs_word(f: dict) -> np.ndarray:
    """44-bit word {amp[6:0], phase[6:0], theta[6:0], phase1[6:0], phase2[6:0], level3[2:0], 6'b0}."""
    w = (np.asarray(f["amp7"], dtype=np.int64) << 37) | (np.asarray(f["phase7"], dtype=np.int64) << 30)
    w |= (np.asarray(f["theta7"], dtype=np.int64) << 23) | (np.asarray(f["phase1_7"], dtype=np.int64) << 16)
    w |= (np.asarray(f["phase2_7"], dtype=np.int64) << 9) | ((np.asarray(f["level"], dtype=np.int64) & 7) << 6)
    return w


class ScsFixed:
    """Integer-exact SCS. cfg keys: cordic (W), ang (ANG_W), iter, hybrid, lut_addr_w, iter_h, mode, n_levels."""

    def __init__(self, cfg: dict, cordic: str | None = None, acos_sched=None):
        self.W, self.ANG_W = int(cfg["cordic"]), int(cfg["ang"])
        self.mode = int(cfg.get("mode", 3))
        if self.mode not in (0, 1, 2, 3):
            raise ValueError(f"mode {self.mode} out of range 0..3")
        self.N = int(cfg.get("n_levels", C.N_LEVELS))
        if not (1 <= self.N <= 7):
            raise ValueError("n_levels must be in 1..7")
        hybrid = (cordic == "hybrid") if cordic is not None else bool(cfg.get("hybrid", False))
        self.cordic_kind = "hybrid" if hybrid else "baseline"
        if hybrid:
            self.cordic = HybridCordicFixed(self.W, self.ANG_W, int(cfg.get("lut_addr_w", 8)),
                                            int(cfg.get("iter_h", 8)))
        else:
            self.cordic = CordicVectoringFixed(self.W, self.ANG_W, int(cfg.get("iter", 15)))
        self.acos = AcosDoubleIterFixed(self.W, self.ANG_W, acos_sched)
        self.lvl_w = int(math.ceil(math.log2(self.N + 1)))
        self.n_sat_mag = 0
        self.n_sat_lvl = 0

    def run(self, i: np.ndarray, q: np.ndarray) -> dict:
        """Returns {"cordic": (mag, phase), "acos": (t, theta) | None, "fields": {...}, "word": 44-bit, "sat": {...}}."""
        W, AW, N = self.W, self.ANG_W, self.N
        i = np.asarray(i, dtype=np.int64)
        q = np.asarray(q, dtype=np.int64)
        n = len(i)
        mag, phase = self.cordic.run(i, q)
        self.n_sat_mag = self.cordic.n_sat
        full = np.int64(1 << AW)
        zeros = np.zeros(n, dtype=np.int64)
        out = {"amp7": zeros, "phase7": zeros, "theta7": zeros, "phase1_7": zeros, "phase2_7": zeros, "level": zeros}
        acos_stage = None
        if self.mode >= 1:
            out["amp7"] = amp7(mag, W)
            out["phase7"] = bam7(phase, AW)
        if self.mode >= 2:
            k, t, n_sat_lvl = level_select(mag, W, N, self.mode == 2)
            self.n_sat_lvl += n_sat_lvl
            theta = self.acos.run(t)
            acos_stage = (t, theta)
            phi1 = (phase + theta) % full
            phi2 = (phase - theta) % full
            out["theta7"] = bam7(theta, AW)
            out["phase1_7"] = bam7(phi1, AW)
            out["phase2_7"] = bam7(phi2, AW)
            out["level"] = k
        return {"cordic": (mag, phase), "acos": acos_stage, "fields": out, "word": pack_scs_word(out),
                "sat": {"mag": self.n_sat_mag, "lvl": self.n_sat_lvl}, "mode": self.mode, "n_levels": N}

    def step(self, i: int, q: int) -> dict:
        W, AW, N = self.W, self.ANG_W, self.N
        mag, phase = self.cordic.step(int(i), int(q))
        full = 1 << AW
        f = {"amp7": 0, "phase7": 0, "theta7": 0, "phase1_7": 0, "phase2_7": 0, "level": 0}
        if self.mode >= 1:
            f["amp7"] = min(int(Q.rnd_shr(mag, W - 8)), 127)
            f["phase7"] = int(Q.rnd_shr(phase, AW - 7)) & 127
        if self.mode >= 2:
            k, t = level_select_scalar(mag, W, N, self.mode == 2)
            theta = self.acos.step(t)
            f["theta7"] = int(Q.rnd_shr(theta, AW - 7)) & 127
            f["phase1_7"] = int(Q.rnd_shr((phase + theta) % full, AW - 7)) & 127
            f["phase2_7"] = int(Q.rnd_shr((phase - theta) % full, AW - 7)) & 127
            f["level"] = k
        return f


class ScsFloat:
    """Floating-point SCS: exact polar / outphasing decomposition, optional 7-bit output quantization."""

    def __init__(self, mode: int = 3, n_levels: int = C.N_LEVELS, quantize7: bool = False):
        if mode not in (0, 1, 2, 3):
            raise ValueError("mode out of range")
        self.mode, self.N, self.quantize7 = int(mode), int(n_levels), bool(quantize7)

    def run(self, x: np.ndarray) -> dict:
        """x complex (|x| <= 1). Returns fields in natural units (A in [0,1], angles rad, level int),
        or 7-bit integers when quantize7 (same keys as ScsFixed fields)."""
        x = np.asarray(x, dtype=np.complex128)
        A = np.abs(x)
        phi = np.mod(np.angle(x), 2 * math.pi)
        n = len(x)
        zeros = np.zeros(n)
        f = {"amp": zeros, "phase": zeros, "theta": zeros, "phase1": zeros, "phase2": zeros,
             "level": np.zeros(n, dtype=np.int64)}
        if self.mode >= 1:
            f["amp"], f["phase"] = A, phi
        if self.mode >= 2:
            k = np.ceil(np.minimum(A, 1.0) * self.N).astype(np.int64)
            if self.mode == 2:
                k = np.full(n, self.N, dtype=np.int64)
            ak = np.where(k == 0, 1.0, k / self.N)
            t = np.where(k == 0, 1.0, np.minimum(1.0, A / ak))
            theta = np.arccos(t)
            f["theta"], f["phase1"], f["phase2"], f["level"] = theta, np.mod(phi + theta, 2 * math.pi), \
                np.mod(phi - theta, 2 * math.pi), k
        if not self.quantize7:
            return f
        def q_ang(a):
            return np.rint(a / (2 * math.pi) * 128).astype(np.int64) & 127
        return {"amp7": np.minimum(np.rint(f["amp"] * 128).astype(np.int64), 127), "phase7": q_ang(f["phase"]),
                "theta7": q_ang(f["theta"]), "phase1_7": q_ang(f["phase1"]), "phase2_7": q_ang(f["phase2"]),
                "level": f["level"]}
