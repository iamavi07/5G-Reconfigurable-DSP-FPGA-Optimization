"""Double-iteration CORDIC acos unit (design 5.2). AcosDoubleIterFixed mirrors rtl/cordic/acos_unit.sv.

theta = acos(t), t in UQ1.(W-1) (1.0 = 2^(W-1)), via the Mazenc-Merrheim-Muller
scheme over a generated schedule ACOS_SCHED (indices with repeats):
    d = +1 if x >= t_s else -1; (x, y) rotated twice by index i; z += 2 d alpha_i;
    t_{s+1} = t_s + (t_s >> 2i)
Registers: x, y, t in ACOS_W = W + ACOS_INT_BITS signed; z signed ANG_W + 2;
output theta = sat_u(z, ANG_W - 2).

Blocking gate (exit 1 only if the DEFAULT schedule fails at W = ANG_W = 16):
max |theta - acos t| <= pi/128 over every t AND min z >= -2^(ANG_W-2), evaluated
in float and integer-exact for all 81 (W, ANG_W) pairs -> ACOS_GATE_OK bit
(W-8)*9 + (ANG_W-8). Per plan.md D4 the default schedule is NOT expected to
pass at every pair (fails for W in {8, 9, 11} and ANG_W <= 10).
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
from python.fixed_point import quantizer as Q  # noqa: E402


def sched_gain(sched) -> float:
    g = 1.0
    for i in sched:
        g *= (1.0 + 2.0 ** (-2 * int(i)))
    return g


def sched_int_bits(sched) -> int:
    return int(math.ceil(math.log2(sched_gain(sched))))


class AcosDoubleIterFixed:
    def __init__(self, W: int = 16, ANG_W: int = 16, sched=None, int_bits: int | None = None):
        self.W, self.ANG_W = int(W), int(ANG_W)
        self.sched = [int(i) for i in (sched if sched is not None else C.ACOS_SCHED_DEFAULT)]
        self.int_bits = int(int_bits) if int_bits is not None else sched_int_bits(self.sched)
        self.acos_w = self.W + self.int_bits
        self.z_w = self.ANG_W + 2
        self.alphas = [int(Q.alpha(i, self.ANG_W)) for i in self.sched]
        self.min_z = 0

    @property
    def nstages(self) -> int:
        return len(self.sched)

    def run(self, t: np.ndarray, track_min_z: bool = False) -> np.ndarray:
        """t: int64 UQ1.(W-1) in 0..2^(W-1); returns theta (unsigned BAM, 0..2^(ANG_W-2)-1)."""
        t = np.asarray(t, dtype=np.int64)
        aw, zw = self.acos_w, self.z_w
        x = np.full_like(t, 1 << (self.W - 1))
        y = np.zeros_like(t)
        z = np.zeros_like(t)
        ts = t.copy()
        min_z = 0
        for i, al in zip(self.sched, self.alphas):
            d = np.where(x >= ts, np.int64(1), np.int64(-1))
            for _ in range(2):
                xs = np.right_shift(x, i)
                ys = np.right_shift(y, i)
                x, y = Q.wrap_s(x - d * ys, aw), Q.wrap_s(y + d * xs, aw)
            z = Q.wrap_s(z + 2 * d * np.int64(al), zw)
            ts = Q.wrap_s(ts + np.right_shift(ts, 2 * i), aw)
            if track_min_z:
                min_z = min(min_z, int(np.min(z)))
        if track_min_z:
            self.min_z = min_z
        return Q.sat_u(z, self.ANG_W - 2)

    def step(self, t: int) -> int:
        aw, zw = self.acos_w, self.z_w
        x, y, z, ts = 1 << (self.W - 1), 0, 0, int(t)
        for i, al in zip(self.sched, self.alphas):
            d = 1 if x >= ts else -1
            for _ in range(2):
                xs, ys = x >> i, y >> i
                x, y = int(Q.wrap_s(x - d * ys, aw)), int(Q.wrap_s(y + d * xs, aw))
            z = int(Q.wrap_s(z + 2 * d * al, zw))
            ts = int(Q.wrap_s(ts + (ts >> (2 * i)), aw))
        return min(max(z, 0), (1 << (self.ANG_W - 2)) - 1)


def acos_float(t: np.ndarray, sched) -> tuple[np.ndarray, float]:
    """Float evaluation of the scheme; returns (theta_rad, min_z_rad)."""
    t = np.asarray(t, dtype=np.float64)
    x = np.ones_like(t)
    y = np.zeros_like(t)
    z = np.zeros_like(t)
    ts = t.copy()
    min_z = 0.0
    for i in sched:
        d = np.where(x >= ts, 1.0, -1.0)
        s = 2.0 ** (-i)
        for _ in range(2):
            x, y = x - d * y * s, y + d * x * s
        z = z + 2 * d * math.atan(s)
        ts = ts * (1 + s * s)
        min_z = min(min_z, float(np.min(z)))
    return z, min_z


def gate_fixed(W: int, ANG_W: int, sched) -> dict:
    """Exhaustive integer gate for one (W, ANG_W)."""
    m = AcosDoubleIterFixed(W, ANG_W, sched)
    t = np.arange(0, (1 << (W - 1)) + 1, dtype=np.int64)
    th = m.run(t, track_min_z=True)
    th_rad = th.astype(np.float64) * (2 * math.pi) / (1 << ANG_W)
    ref = np.arccos(np.clip(t.astype(np.float64) / (1 << (W - 1)), -1.0, 1.0))
    err = np.abs(th_rad - ref)
    k = int(np.argmax(err))
    max_err = float(err[k])
    ok = (max_err <= C.ACOS_GATE_RAD) and (m.min_z >= -(1 << (ANG_W - 2)))
    return {"W": W, "ANG_W": ANG_W, "max_err_rad": max_err, "max_err_half_lsb": max_err / C.ACOS_GATE_RAD,
            "worst_t": float(t[k]) / (1 << (W - 1)), "min_z": m.min_z, "min_z_rad": m.min_z * 2 * math.pi / (1 << ANG_W),
            "ok": bool(ok), "theta_1": float(th_rad[-1])}


def gate_float(sched, W: int = 16) -> dict:
    t = np.arange(0, (1 << (W - 1)) + 1, dtype=np.float64) / (1 << (W - 1))
    th, min_z = acos_float(t, sched)
    err = np.abs(th - np.arccos(t))
    max_err = float(np.max(err))
    return {"max_err_rad": max_err, "max_err_half_lsb": max_err / C.ACOS_GATE_RAD, "min_z_rad": min_z,
            "theta_1": float(th[-1]), "ok": bool(max_err <= C.ACOS_GATE_RAD and min_z >= -math.pi / 2)}


def gate_map(sched) -> tuple[int, list[dict]]:
    """ACOS_GATE_OK integer and the per-pair rows for all 81 (W, ANG_W)."""
    bits = 0
    rows = []
    for W in range(C.W_MIN, C.W_MAX + 1):
        for AW in range(C.W_MIN, C.ANG_W_MAX + 1):
            r = gate_fixed(W, AW, sched)
            rows.append(r)
            if r["ok"]:
                bits |= 1 << ((W - 8) * 9 + (AW - 8))
    return bits, rows


SCHEDULES = {
    "plain_0_14": C.ACOS_PLAIN_SCHED,
    "rep01_2_13": [0, 0, 1, 1] + list(range(2, 14)),
    "default_rep012_3_11": C.ACOS_SCHED_DEFAULT,
    "rep012_3_10": [0, 0, 1, 1, 2, 2] + list(range(3, 11)),
}

_ACOS_CACHE: dict | None = None


def acos_constants(sched=None, use_cache: bool = True) -> dict:
    """Default-schedule constants for the package: sched, int_bits, gate_ok (81-bit int), rows."""
    global _ACOS_CACHE
    sched = list(sched if sched is not None else C.ACOS_SCHED_DEFAULT)
    if use_cache and _ACOS_CACHE is not None and _ACOS_CACHE["sched"] == sched:
        return _ACOS_CACHE
    bits, rows = gate_map(sched)
    ok1616 = bool(bits >> ((16 - 8) * 9 + (16 - 8)) & 1)
    out = {"sched": sched, "int_bits": sched_int_bits(sched), "gate_ok": bits, "rows": rows,
           "default_ok_16_16": ok1616, "pass_count": bin(bits).count("1")}
    if use_cache and sched == list(C.ACOS_SCHED_DEFAULT):
        _ACOS_CACHE = out
    return out


def gate_ok_bit(gate_ok: int, W: int, ANG_W: int) -> bool:
    return bool((gate_ok >> ((W - 8) * 9 + (ANG_W - 8))) & 1)


def write_tables(acos: dict, err_csv: str, gate_csv: str) -> None:
    os.makedirs(os.path.dirname(err_csv), exist_ok=True)
    with open(gate_csv, "w") as fh:
        fh.write(f"# sched={acos['sched']}\n# gate_rad={C.ACOS_GATE_RAD}\n# pass_count={acos['pass_count']}/81\n")
        fh.write("W,ANG_W,max_err_rad,max_err_half_lsb,worst_t,min_z_bam,min_z_rad,theta_1_rad,ok\n")
        for r in acos["rows"]:
            fh.write(f"{r['W']},{r['ANG_W']},{r['max_err_rad']:.6e},{r['max_err_half_lsb']:.4f},{r['worst_t']:.6f},"
                     f"{r['min_z']},{r['min_z_rad']:.6e},{r['theta_1']:.6e},{int(r['ok'])}\n")
    with open(err_csv, "w") as fh:
        fh.write("name,nstages,sched,gain,int_bits,float_max_err_rad,float_max_err_half_lsb,float_min_z_rad,"
                 "float_theta_1_rad,fixed16_max_err_rad,fixed16_max_err_half_lsb,fixed16_min_z_bam,fixed16_ok,"
                 "gate_pass_count_81\n")
        for name, s in SCHEDULES.items():
            gf = gate_float(s)
            g16 = gate_fixed(16, 16, s)
            bits, _ = gate_map(s)
            fh.write(f"{name},{len(s)},{'-'.join(map(str, s))},{sched_gain(s):.4f},{sched_int_bits(s)},"
                     f"{gf['max_err_rad']:.6e},{gf['max_err_half_lsb']:.4f},{gf['min_z_rad']:.6e},{gf['theta_1']:.6e},"
                     f"{g16['max_err_rad']:.6e},{g16['max_err_half_lsb']:.4f},{g16['min_z']},{int(g16['ok'])},"
                     f"{bin(bits).count('1')}\n")


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="acos double-iteration CORDIC reference, schedule gate")
    ap.add_argument("--emit-pkg", action="store_true")
    ap.add_argument("--sched", type=int, nargs="+", default=None)
    ap.add_argument("--err-csv", default=os.path.join(C.TABLES_DIR, "acos_error.csv"))
    ap.add_argument("--gate-csv", default=os.path.join(C.TABLES_DIR, "acos_gate.csv"))
    ap.add_argument("--pkg", default=C.CORDIC_TABLES_PKG_SV)
    a = ap.parse_args(argv)
    acos = acos_constants(a.sched)
    g16 = gate_fixed(16, 16, acos["sched"])
    gf = gate_float(acos["sched"])
    print(f"schedule {acos['sched']} ({len(acos['sched'])} stages), gain {sched_gain(acos['sched']):.4f}, "
          f"ACOS_INT_BITS {acos['int_bits']}")
    print(f"float: max err {gf['max_err_rad']:.3e} rad = {gf['max_err_half_lsb']:.3f} half-LSB, min z {gf['min_z_rad']:.2e}")
    print(f"fixed (16,16): max err {g16['max_err_rad']:.3e} rad = {g16['max_err_half_lsb']:.3f} half-LSB, "
          f"min z {g16['min_z']} BAM, ok={g16['ok']}")
    failing = sorted({r["W"] for r in acos["rows"] if not r["ok"]})
    failing_aw = sorted({r["ANG_W"] for r in acos["rows"] if not r["ok"]})
    print(f"gate pass count {acos['pass_count']}/81; failing W set {failing}; failing ANG_W set {failing_aw}")
    write_tables(acos, a.err_csv, a.gate_csv)
    print(f"wrote {a.err_csv}, {a.gate_csv}")
    if not acos["default_ok_16_16"]:
        print("FAIL: schedule fails the gate at (16,16)")
        return 1
    if a.emit_pkg:
        from python.cordic.cordic_reference import write_cordic_tables_pkg
        gh = write_cordic_tables_pkg(acos, a.pkg)
        print(f"wrote {a.pkg} (gen_hash {gh})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
