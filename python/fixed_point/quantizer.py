"""Fixed-point primitives shared by every *Fixed model (design 2.2, 2.4, 5.1, 5.3, 13).

Mirrors rtl/common/dsp_common_pkg.sv: rnd_shr, sat_s, sat_u, resize_q, clz,
plus the width-independent constant rules alpha(i, ang_w) and rcp(k, W, N).

Conventions
- All signals are numpy int64 arrays (or Python ints); loops are over stages,
  never over samples.
- ONE rounding rule for RTL golden data: round-half-up then saturate.
  `Quantizer` additionally supports truncate / convergent and wrap for the
  exploration axis of experiment_precision.py --rounding.
- rnd_shr never takes a negative count (ValueError); every left-shift site
  chooses its arm on the sign of an elaboration constant.
- Constant narrowing (alpha, LUT phi_c) ALWAYS uses round-half-up, whatever
  the exploration mode, because the RTL constants are elaboration-time.
- CORDIC direction: d = -1 if y >= 0 else +1 (np.where, never np.sign).

CLI: `python -m python.fixed_point.quantizer --emit-vectors` writes the
directed vector set read by tb/tb_dsp_common.sv (format in emit_vectors()).
"""
from __future__ import annotations

import math
import os
import sys

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.abspath(os.path.join(_HERE, "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

ArrayLike = "np.ndarray | int"


def _as_i64(x):
    return np.asarray(x, dtype=np.int64)


# --------------------------------------------------------------------------
# Core functions (round-half-up / saturate; the RTL contract)
# --------------------------------------------------------------------------
def rnd_shr(x, s: int):
    """floor((x + 2^(s-1)) / 2^s) for s >= 1, x for s == 0; ValueError for s < 0."""
    s = int(s)
    if s < 0:
        raise ValueError(f"rnd_shr: negative shift count {s} (choose the left-shift arm explicitly)")
    x = _as_i64(x)
    if s == 0:
        return x
    return np.right_shift(x + np.int64(1 << (s - 1)), s)


def trunc_shr(x, s: int):
    s = int(s)
    if s < 0:
        raise ValueError(f"trunc_shr: negative shift count {s}")
    return np.right_shift(_as_i64(x), s)


def conv_shr(x, s: int):
    """Round-half-even (convergent) arithmetic right shift."""
    s = int(s)
    if s < 0:
        raise ValueError(f"conv_shr: negative shift count {s}")
    x = _as_i64(x)
    if s == 0:
        return x
    q = np.right_shift(x, s)
    r = x & np.int64((1 << s) - 1)
    half = np.int64(1 << (s - 1))
    up = (r > half) | ((r == half) & ((q & 1) == 1))
    return q + up.astype(np.int64)


def sat_s(v, W: int):
    """Signed saturation to W bits."""
    W = int(W)
    hi = (1 << (W - 1)) - 1
    lo = -(1 << (W - 1))
    return np.clip(_as_i64(v), lo, hi)


def wrap_s(v, W: int):
    """Two's-complement modular wrap to W bits (signed result)."""
    W = int(W)
    half = np.int64(1 << (W - 1))
    mask = np.int64((1 << W) - 1)
    return ((_as_i64(v) + half) & mask) - half


def count_sat_s(v, W: int) -> int:
    """Number of elements of v outside the signed W-bit range."""
    W = int(W)
    v = _as_i64(v)
    return int(np.count_nonzero((v > (1 << (W - 1)) - 1) | (v < -(1 << (W - 1)))))


def sat_u(v, N: int):
    """Unsigned saturation to the N-bit CEILING 2^N - 1 (N = bits of the ceiling, not the port)."""
    N = int(N)
    return np.clip(_as_i64(v), 0, (1 << N) - 1)


def count_sat_u(v, N: int) -> int:
    N = int(N)
    v = _as_i64(v)
    return int(np.count_nonzero((v > (1 << N) - 1) | (v < 0)))


def resize_q(x, w_in: int, w_out: int):
    """Q1.(w_in-1) -> Q1.(w_out-1): exact left shift when widening, rnd_shr + sat_s when narrowing."""
    w_in, w_out = int(w_in), int(w_out)
    x = _as_i64(x)
    if w_out >= w_in:
        return np.left_shift(x, w_out - w_in)
    return sat_s(rnd_shr(x, w_in - w_out), w_out)


def resize_q_count(x, w_in: int, w_out: int) -> tuple[np.ndarray, int]:
    """resize_q plus the number of saturation events (0 when widening)."""
    w_in, w_out = int(w_in), int(w_out)
    x = _as_i64(x)
    if w_out >= w_in:
        return np.left_shift(x, w_out - w_in), 0
    r = rnd_shr(x, w_in - w_out)
    return sat_s(r, w_out), count_sat_s(r, w_out)


def to_q(x, W: int):
    """Float -> Q1.(W-1) integer: round(x * 2^(W-1)) saturated."""
    W = int(W)
    v = np.rint(np.asarray(x, dtype=np.float64) * (1 << (W - 1))).astype(np.int64)
    return sat_s(v, W)


def from_q(v, W: int):
    return np.asarray(v, dtype=np.float64) / float(1 << (int(W) - 1))


def to_bam(phi, ang_w: int):
    """Radians -> unsigned BAM: round(phi / 2pi * 2^ang_w) mod 2^ang_w."""
    ang_w = int(ang_w)
    v = np.rint(np.asarray(phi, dtype=np.float64) / (2 * math.pi) * (1 << ang_w)).astype(np.int64)
    return v & np.int64((1 << ang_w) - 1)


def from_bam(v, ang_w: int):
    return np.asarray(v, dtype=np.float64) * (2 * math.pi) / float(1 << int(ang_w))


def bam_diff(a, b, ang_w: int):
    """Shortest-arc signed difference (a - b) modulo 2^ang_w."""
    ang_w = int(ang_w)
    full = np.int64(1 << ang_w)
    d = (_as_i64(a) - _as_i64(b)) % full
    return np.where(d >= full // 2, d - full, d)


def cordic_dir(y):
    """d = -1 if y >= 0 else +1 (drive y to zero). Never np.sign."""
    return np.where(_as_i64(y) >= 0, np.int64(-1), np.int64(1))


def clz(x, W: int):
    """Count leading zeros over W bits (W for x == 0). Vectorized; loop is over bits."""
    W = int(W)
    x = _as_i64(x) & np.int64((1 << W) - 1)
    bl = np.zeros_like(x)
    for b in range(W):
        bl = np.where(np.right_shift(x, b) > 0, np.int64(b + 1), bl)
    return np.int64(W) - bl


# --------------------------------------------------------------------------
# Width-independent constant rules (design 5.1, 5.3)
# --------------------------------------------------------------------------
ALPHA_N = 32
ALPHA16 = np.array([int(round(math.atan(2.0 ** -i) / (2 * math.pi) * (1 << 16))) for i in range(ALPHA_N)],
                   dtype=np.int64)


def alpha(i, ang_w: int):
    """alpha_i(ANG_W) = rnd_shr(ALPHA16[i], 16 - ANG_W)  (always round-half-up)."""
    ang_w = int(ang_w)
    if not (C.W_MIN <= ang_w <= C.ANG_W_MAX):
        raise ValueError(f"alpha: ang_w={ang_w} outside {C.W_MIN}..{C.ANG_W_MAX}")
    i = _as_i64(i)
    return rnd_shr(ALPHA16[i], C.ANG_W_MAX - ang_w)


def alpha_sum(i0: int, n: int, ang_w: int) -> int:
    return int(np.sum(alpha(np.arange(i0, i0 + n), ang_w)))


def rcp(k: int, W: int, N: int) -> int:
    """RCP[k] = floor((N*2^W + k) / (2k)) == round(N * 2^(W-1) / k) for k >= 1."""
    k, W, N = int(k), int(W), int(N)
    if k < 1:
        raise ValueError("rcp: k must be >= 1 (RCP[0] is unused)")
    return (N * (1 << W) + k) // (2 * k)


def kinv_q15(i0: int, n: int) -> int:
    """round(2^15 / prod_{i=i0}^{i0+n-1} sqrt(1 + 2^-2i))."""
    k = 1.0
    for i in range(i0, i0 + n):
        k *= math.sqrt(1.0 + 2.0 ** (-2 * i))
    return int(round((1.0 / k) * (1 << 15)))


# --------------------------------------------------------------------------
# Quantizer with exploration modes
# --------------------------------------------------------------------------
class Quantizer:
    """Rounding/overflow policy object. The RTL contract is the default instance.

    rounding: truncate | round_half_up | convergent
    overflow: saturate | wrap
    """

    def __init__(self, rounding: str = C.RTL_ROUNDING, overflow: str = C.RTL_OVERFLOW):
        if rounding not in C.ROUNDING_MODES:
            raise ValueError(f"rounding '{rounding}' not in {C.ROUNDING_MODES}")
        if overflow not in C.OVERFLOW_MODES:
            raise ValueError(f"overflow '{overflow}' not in {C.OVERFLOW_MODES}")
        self.rounding = rounding
        self.overflow = overflow

    @property
    def is_rtl(self) -> bool:
        return self.rounding == C.RTL_ROUNDING and self.overflow == C.RTL_OVERFLOW

    def rnd_shr(self, x, s: int):
        if self.rounding == "round_half_up":
            return rnd_shr(x, s)
        if self.rounding == "truncate":
            return trunc_shr(x, s)
        return conv_shr(x, s)

    def sat_s(self, v, W: int):
        return sat_s(v, W) if self.overflow == "saturate" else wrap_s(v, W)

    def narrow(self, x, s: int, W: int) -> tuple[np.ndarray, int]:
        """Shift right by s with the rounding mode, then overflow-handle to W bits; returns (y, n_sat)."""
        r = self.rnd_shr(x, s)
        return self.sat_s(r, W), count_sat_s(r, W)

    @staticmethod
    def sat_u(v, N: int):
        return sat_u(v, N)

    def resize_q(self, x, w_in: int, w_out: int):
        w_in, w_out = int(w_in), int(w_out)
        if w_out >= w_in:
            return np.left_shift(_as_i64(x), w_out - w_in)
        return self.sat_s(self.rnd_shr(x, w_in - w_out), w_out)

    def resize_q_count(self, x, w_in: int, w_out: int) -> tuple[np.ndarray, int]:
        w_in, w_out = int(w_in), int(w_out)
        if w_out >= w_in:
            return np.left_shift(_as_i64(x), w_out - w_in), 0
        return self.narrow(x, w_in - w_out, w_out)

    # constant rules are policy-independent
    to_q = staticmethod(to_q)
    to_bam = staticmethod(to_bam)
    cordic_dir = staticmethod(cordic_dir)
    alpha = staticmethod(alpha)
    rcp = staticmethod(rcp)
    clz = staticmethod(clz)


RTL_Q = Quantizer()

# --------------------------------------------------------------------------
# Directed vectors for tb_dsp_common (design 9.4, D9, D10)
# --------------------------------------------------------------------------
OP_RND_SHR, OP_SAT_S, OP_SAT_U, OP_RESIZE_Q, OP_CLZ, OP_MUL, OP_LEVEL_SELECT, OP_ALPHA, OP_RCP = range(9)
VEC_FIELD_BITS = (8, 32, 32, 32, 32)   # op, a, b, c, expected  -> 136 bits per line
VEC_WORD_BITS = sum(VEC_FIELD_BITS)


def _u32(v: int) -> int:
    return int(v) & 0xFFFFFFFF


def pack_vector(op: int, a: int, b: int, c: int, exp: int) -> int:
    return (int(op) << 128) | (_u32(a) << 96) | (_u32(b) << 64) | (_u32(c) << 32) | _u32(exp)


def unpack_vector(word: int) -> tuple[int, int, int, int, int]:
    def s32(v):
        v &= 0xFFFFFFFF
        return v - (1 << 32) if v & 0x80000000 else v
    return ((word >> 128) & 0xFF, s32(word >> 96), s32(word >> 64), s32(word >> 32), s32(word))


def directed_vectors() -> list[tuple[int, int, int, int, int]]:
    """(op, a, b, c, expected) tuples. Semantics per op:
    0 rnd_shr(a, s=b)        1 sat_s(a, W=b)          2 sat_u(a, N=b)
    3 resize_q(a, w_in=b, w_out=c)                    4 clz(a, W=b)
    5 a * b (signed 16x16, negative x negative included; D9)
    6 level_select(A=a, W=b, N=c) -> exp = {k[7:0], t[23:0]}
    7 alpha(i=a, ang_w=b)    8 rcp(k=a, W=b, N=c)
    """
    from python.scs.scs_model import level_select_scalar  # lazy: scs_model imports this module
    v: list[tuple[int, int, int, int, int]] = []
    for a in (0, 1, -1, 7, -7, 8, -8, 12345, -12345, 32767, -32768, 65535, -65536, 2**20 + 3, -(2**20) - 5):
        for s in (0, 1, 2, 3, 4, 8, 15):
            v.append((OP_RND_SHR, a, s, 0, int(rnd_shr(a, s))))
    for W in (8, 12, 16):
        hi, lo = (1 << (W - 1)) - 1, -(1 << (W - 1))
        for a in (0, hi, hi + 1, hi + 1000, lo, lo - 1, lo - 1000, 2**30, -(2**30)):
            v.append((OP_SAT_S, a, W, 0, int(sat_s(a, W))))
    for N in (7, 14, 15):
        for a in (0, (1 << N) - 1, 1 << N, (1 << N) + 77, -1, -1000, 2**30):
            v.append((OP_SAT_U, a, N, 0, int(sat_u(a, N))))
    for (wi, wo) in ((16, 16), (16, 12), (16, 8), (12, 16), (8, 16), (10, 16), (16, 10)):
        hi = (1 << (wi - 1)) - 1
        for a in (0, 1, -1, hi, -hi - 1, hi // 3, -(hi // 3), 0x5555 & hi, -(0x2AAA & hi)):
            v.append((OP_RESIZE_Q, a, wi, wo, int(resize_q(a, wi, wo))))
    for W in (8, 16):
        for a in (0, 1, 2, 3, (1 << (W - 1)), (1 << W) - 1, 1 << (W // 2)):
            v.append((OP_CLZ, a, W, 0, int(clz(a, W))))
    for (a, b) in ((-20315, -12345), (-32768, -32768), (32767, -32768), (-1, -1), (-19898, 30000),
                   (12345, 23456), (0, -32768), (-7, 3)):
        v.append((OP_MUL, a, b, 0, a * b))
    for W in (8, 12, 16):
        for N in (2, 4, 8):
            A = (1 << (W - 1)) - 1
            k, t = level_select_scalar(A, W, N, force_top=False)
            assert k == N and t == (1 << (W - 1)) - 1, (W, N, k, t)
            v.append((OP_LEVEL_SELECT, A, W, N, (k << 24) | t))
            for A2 in (0, 1, (1 << (W - 1)) // N, (1 << (W - 1)) // N + 1, (1 << (W - 2))):
                k, t = level_select_scalar(A2, W, N, force_top=False)
                v.append((OP_LEVEL_SELECT, A2, W, N, (k << 24) | t))
            k, t = level_select_scalar(0, W, N, force_top=True)
            v.append((OP_LEVEL_SELECT, 0, W, N | 0x100, (k << 24) | t))  # bit 8 of c = force_top
    for aw in range(8, 17):
        for i in (0, 1, 2, aw - 2, aw - 1, 15, 31):
            v.append((OP_ALPHA, i, aw, 0, int(alpha(i, aw))))
    for W in (8, 12, 16):
        for N in (2, 4, 8):
            for k in range(1, N + 1):
                v.append((OP_RCP, k, W, N, rcp(k, W, N)))
    return v


def emit_vectors(out_dir: str | None = None) -> str:
    out_dir = out_dir or os.path.join(C.DATA_PY_DIR, "common")
    os.makedirs(out_dir, exist_ok=True)
    vecs = directed_vectors()
    path = os.path.join(out_dir, "dsp_common_vectors.hex")
    with open(path, "w") as fh:
        fh.write("// dsp_common_vectors.hex: one 136-bit word per line = {op[7:0], a[31:0], b[31:0], c[31:0], exp[31:0]}\n")
        fh.write("// ops: 0 rnd_shr(a,b) 1 sat_s(a,W=b) 2 sat_u(a,N=b) 3 resize_q(a,b->c) 4 clz(a,W=b) 5 a*b\n")
        fh.write("//      6 level_select(A=a,W=b,N=c[7:0],force_top=c[8]) exp={k[7:0],t[23:0]} 7 alpha(i=a,ang_w=b) 8 rcp(k=a,W=b,N=c)\n")
        for t in vecs:
            fh.write(f"{pack_vector(*t):0{VEC_WORD_BITS // 4}x}\n")
    with open(os.path.join(out_dir, "meta.plusargs"), "w") as fh:
        fh.write(f"+CASE=common +N_IN={len(vecs)} +N_OUT={len(vecs)} +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 "
                 f"+INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0\n")
    return path


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="fixed-point primitives / directed vector emitter")
    ap.add_argument("--emit-vectors", action="store_true")
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args(argv)
    if a.emit_vectors:
        p = emit_vectors(a.out_dir)
        print(f"wrote {p} ({len(directed_vectors())} vectors)")
    else:
        ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
