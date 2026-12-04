"""Hybrid LUT + reduced-iteration vectoring CORDIC (design 5.5).
HybridCordicFixed mirrors rtl/cordic/hybrid_cordic.sv (+ angle_lut.sv).

Pipeline per sample (W = CORDIC_W):
 1. octant fold: sx, sy, |x|, |y|, swap so 0 <= y2 <= x2
 2. normalize: lz = clz(x2); xn = x2 << lz, yn = y2 << lz (zero input -> mag 0, phase 0)
 3. LUT: addr = {xn[W-2 -: B_X], yn[W-1 -: B_Y]} -> phi_c16, cos, sin; phi_c = rnd_shr(phi_c16, 16-ANG_W)
 4. pre-rotate by -phi_c: x' = rnd_shr(xn cos + yn sin, 15), y' = rnd_shr(yn cos - xn sin, 15)
 5. residual CORDIC i = I0 .. I0+ITER_H-1 (same d rule and alpha(i, ANG_W) as the baseline)
 6. mag = sat_u(rnd_shr(rnd_shr(x_end * KINV_H, 15), lz), W-1); phase = unfold(phi_c + z)
"""
from __future__ import annotations

import os
import sys

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402
from python.cordic.lut_generator import build_lut, hp_idx, split_rule  # noqa: E402
from python.fixed_point import quantizer as Q  # noqa: E402


def rnd_shr_vec(v: np.ndarray, s: np.ndarray) -> np.ndarray:
    """Element-wise round-half-up right shift with a per-element count s >= 0."""
    v = np.asarray(v, dtype=np.int64)
    s = np.asarray(s, dtype=np.int64)
    if np.any(s < 0):
        raise ValueError("rnd_shr_vec: negative shift count")
    half = np.where(s > 0, np.left_shift(np.int64(1), np.maximum(s - 1, 0)), np.int64(0))
    return np.right_shift(v + half, s)


_POINT_CACHE: dict | None = None


def hybrid_point(lut_addr_w: int, iter_h: int) -> tuple[int, int]:
    """(I0, KINV_H) for a grid point from lut_generator.analyze_all() (cached)."""
    global _POINT_CACHE
    if _POINT_CACHE is None:
        from python.cordic.lut_generator import analyze_all
        _POINT_CACHE = analyze_all()["points"]
    p = _POINT_CACHE[(int(lut_addr_w), int(iter_h))]
    return p["i0"], p["kinv_h"]


class HybridCordicFixed:
    def __init__(self, W: int = 16, ANG_W: int = 16, LUT_ADDR_W: int = 8, ITER_H: int = 8,
                 I0: int | None = None, KINV_H: int | None = None, lut: np.ndarray | None = None):
        self.W, self.ANG_W = int(W), int(ANG_W)
        self.LUT_ADDR_W, self.ITER_H = int(LUT_ADDR_W), int(ITER_H)
        if not (C.W_MIN <= self.W <= C.W_MAX and C.W_MIN <= self.ANG_W <= C.ANG_W_MAX):
            raise ValueError(f"hybrid widths W={W} ANG_W={ANG_W} outside {C.W_MIN}..{C.W_MAX}")
        if not (C.HP_AW_MIN <= self.LUT_ADDR_W <= C.HP_AW_MAX and C.HP_IH_MIN <= self.ITER_H <= C.HP_IH_MAX):
            raise ValueError(f"hybrid point ({LUT_ADDR_W}, {ITER_H}) outside the grid")
        if I0 is None or KINV_H is None:
            i0, kinv = hybrid_point(self.LUT_ADDR_W, self.ITER_H)
            I0 = i0 if I0 is None else I0
            KINV_H = kinv if KINV_H is None else KINV_H
        self.I0, self.KINV_H = int(I0), int(KINV_H)
        if self.I0 < 1:
            raise ValueError("I0 must be >= 1")
        self.b_x, self.b_y = split_rule(self.LUT_ADDR_W)
        self.lut = np.asarray(lut if lut is not None else build_lut(self.LUT_ADDR_W), dtype=np.int64)
        if self.lut.shape != (1 << self.LUT_ADDR_W, 3):
            raise ValueError("lut must have 2^LUT_ADDR_W rows of (phi_c16, cos, sin)")
        self.phi_c = Q.rnd_shr(self.lut[:, 0], C.ANG_W_MAX - self.ANG_W)
        self.cos_c = self.lut[:, 1]
        self.sin_c = self.lut[:, 2]
        self.alphas = [int(Q.alpha(i, self.ANG_W)) for i in range(self.I0, self.I0 + self.ITER_H)]
        self.n_sat = 0

    @property
    def cap_ok(self) -> bool:
        return self.I0 + self.ITER_H <= self.ANG_W - 1

    def addr(self, xn, yn):
        W = self.W
        ax = np.right_shift(xn, W - 1 - self.b_x) & ((1 << self.b_x) - 1)
        ay = np.right_shift(yn, W - self.b_y)
        return (ax << self.b_y) | ay

    def run(self, x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        W, AW = self.W, self.ANG_W
        full = np.int64(1 << AW)
        x = np.asarray(x, dtype=np.int64)
        y = np.asarray(y, dtype=np.int64)
        sx, sy = x < 0, y < 0
        x1, y1 = np.abs(x), np.abs(y)
        sw = y1 > x1
        x2 = np.where(sw, y1, x1)
        y2 = np.where(sw, x1, y1)
        zero = x2 == 0
        lz = Q.clz(x2, W)
        lz_s = np.where(zero, 0, lz)
        xn = np.left_shift(x2, lz_s) & np.int64((1 << W) - 1)
        yn = np.left_shift(y2, lz_s) & np.int64((1 << W) - 1)
        a = self.addr(xn, yn)
        phi_c, cs, sn = self.phi_c[a], self.cos_c[a], self.sin_c[a]
        xr = Q.wrap_s(Q.rnd_shr(xn * cs + yn * sn, 15), W + 2)
        yr = Q.wrap_s(Q.rnd_shr(yn * cs - xn * sn, 15), W + 2)
        z = np.zeros_like(x)
        for k, i in enumerate(range(self.I0, self.I0 + self.ITER_H)):
            d = Q.cordic_dir(yr)
            xs = np.right_shift(xr, i)
            ys = np.right_shift(yr, i)
            xr, yr = Q.wrap_s(xr - d * ys, W + 2), Q.wrap_s(yr + d * xs, W + 2)
            z = Q.wrap_s(z - d * np.int64(self.alphas[k]), AW + 1)
        mag_n = Q.rnd_shr(xr * np.int64(self.KINV_H), 15)
        m = rnd_shr_vec(mag_n, lz_s)
        self.n_sat += int(np.count_nonzero(~zero & ((m > (1 << (W - 1)) - 1) | (m < 0))))
        mag = np.where(zero, np.int64(0), Q.sat_u(m, W - 1))
        phi_oct = (phi_c + z) % full
        ph = np.where(sw, (full // 4 - phi_oct) % full, phi_oct)
        ph = np.where(sx, (full // 2 - ph) % full, ph)
        ph = np.where(sy, (-ph) % full, ph)
        phase = np.where(zero, np.int64(0), ph)
        return mag, phase

    def step(self, x: int, y: int) -> tuple[int, int]:
        W, AW = self.W, self.ANG_W
        full = 1 << AW
        x, y = int(x), int(y)
        sx, sy = x < 0, y < 0
        x1, y1 = abs(x), abs(y)
        sw = y1 > x1
        x2, y2 = (y1, x1) if sw else (x1, y1)
        if x2 == 0:
            return 0, 0
        lz = W - x2.bit_length()
        xn = (x2 << lz) & ((1 << W) - 1)
        yn = (y2 << lz) & ((1 << W) - 1)
        ax = (xn >> (W - 1 - self.b_x)) & ((1 << self.b_x) - 1)
        ay = yn >> (W - self.b_y)
        a = (ax << self.b_y) | ay
        phi_c, cs, sn = int(self.phi_c[a]), int(self.cos_c[a]), int(self.sin_c[a])
        xr = int(Q.wrap_s(int(Q.rnd_shr(xn * cs + yn * sn, 15)), W + 2))
        yr = int(Q.wrap_s(int(Q.rnd_shr(yn * cs - xn * sn, 15)), W + 2))
        z = 0
        for k, i in enumerate(range(self.I0, self.I0 + self.ITER_H)):
            d = -1 if yr >= 0 else 1
            xs, ys = xr >> i, yr >> i
            xr, yr = int(Q.wrap_s(xr - d * ys, W + 2)), int(Q.wrap_s(yr + d * xs, W + 2))
            z = int(Q.wrap_s(z - d * self.alphas[k], AW + 1))
        mag_n = int(Q.rnd_shr(xr * self.KINV_H, 15))
        m = int(Q.rnd_shr(mag_n, lz))
        mag = min(max(m, 0), (1 << (W - 1)) - 1)
        ph = (phi_c + z) % full
        if sw:
            ph = (full // 4 - ph) % full
        if sx:
            ph = (full // 2 - ph) % full
        if sy:
            ph = (-ph) % full
        return mag, ph
