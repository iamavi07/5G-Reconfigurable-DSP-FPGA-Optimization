"""Configuration-aware interpolation-factor selection (design 7.1, 7.2; D1, D10).

Characterization: for every (mod_sel 0..3, bw_sel 0..2, interp_sel 0..3) run the
fixed-point model at the CURRENT OPT profile and hybrid point (the proposed
datapath) in mode 3 at --n-sym 512, compute EVM/ACLR, and write
results/tables/interp_table.csv (mode-1/2 rows are reported too, with a `mode`
column; only mode-3 rows go into the ROM; bw_sel 3 copies bw_sel 2).

--emit writes rtl/adaptive/interp_table_pkg.sv (EVM_X100_TBL / ACLR_X10_TBL, 64 x 16
packed, index {mod_sel, bw_sel, interp_sel}; EVM_TGT_X100 / ACLR_TGT_X10 4 x 16;
profile_source guard|derived; cfg_hash) and data/python_output/selector/decisions.hex
(48 lines {interp_sel[1:0], sel_fallback} indexed {mod_sel, bw_sel, quality_profile}).

--derive-profiles sets the profile targets to the geometric EVM midpoints and the
dB midpoints of adjacent L at the reference configuration (mod 2, bw 2), capped by
the guard, rounded to the integer ROM units, and refuses (exit 1) a degenerate
selector (< 2 distinct decisions over the 36 profile-0..2 entries, or < 2 over
the 3 profiles at the reference configuration).

InterpolationSelector.select(mod_sel, bw_sel, qp) -> (interp_sel, sel_fallback)
operates on the INTEGER columns exactly like the RTL (signed ACLR compare).
"""
from __future__ import annotations

import csv
import os
import sys
import time

import numpy as np

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

COLUMNS = ["mod_sel", "bw_sel", "interp_sel", "L", "mode", "evm_pct", "evm_floor_pct", "aclr_db", "evm_x100",
           "aclr_x10", "d_total", "d_frac", "delta", "n_sym", "seed"]
PROFILE3_EVM_TGT = 0
PROFILE3_ACLR_TGT = 0


def rom_index(mod_sel: int, bw_sel: int, interp_sel: int) -> int:
    return (int(mod_sel) << 4) | (int(bw_sel) << 2) | int(interp_sel)


def decision_index(mod_sel: int, bw_sel: int, qp: int) -> int:
    """Index into decisions.hex: {mod_sel, bw_sel(0..2), qp} -> mod*12 + bw*4 + qp (48 lines)."""
    return int(mod_sel) * 12 + int(bw_sel) * 4 + int(qp)


def to_x100(evm_pct: float) -> int:
    return int(round(100.0 * evm_pct))


def to_x10(aclr_db: float) -> int:
    return int(round(10.0 * aclr_db))


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v & 0x8000 else v


class InterpolationSelector:
    """Mirror of rtl/adaptive/interpolation_selector.sv on the integer ROM contents."""

    def __init__(self, table: dict[tuple[int, int, int], tuple[int, int]], evm_tgt_x100: list[int],
                 aclr_tgt_x10: list[int], cfg_hash: str = "", profile_source: str = "guard"):
        self.table = {k: (int(v[0]), int(v[1])) for k, v in table.items()}
        self.evm_tgt_x100 = [int(v) for v in evm_tgt_x100]
        self.aclr_tgt_x10 = [int(v) for v in aclr_tgt_x10]
        self.cfg_hash = cfg_hash
        self.profile_source = profile_source
        for m in range(4):
            for b in range(3):
                for s in range(4):
                    if (m, b, s) not in self.table:
                        raise ValueError(f"interp table missing entry {(m, b, s)}")

    def entry(self, mod_sel: int, bw_sel: int, interp_sel: int) -> tuple[int, int]:
        bw = 2 if int(bw_sel) == 3 else int(bw_sel)
        return self.table[(int(mod_sel), bw, int(interp_sel))]

    def select(self, mod_sel: int, bw_sel: int, qp: int) -> tuple[int, int]:
        if mod_sel not in (0, 1, 2, 3) or bw_sel not in (0, 1, 2, 3) or qp not in (0, 1, 2, 3):
            raise ValueError("mod_sel, bw_sel and quality_profile must be in 0..3")
        if qp == 3:
            return 3, 0
        for l in range(4):
            e, a = self.entry(mod_sel, bw_sel, l)
            # ROM slices are 16-bit; the EVM slice is unsigned, the ACLR slice is $signed-compared
            if (e & 0xFFFF) <= (self.evm_tgt_x100[qp] & 0xFFFF) and _s16(a) <= _s16(self.aclr_tgt_x10[qp]):
                return l, 0
        return 3, 1

    def decisions(self) -> dict[tuple[int, int, int], tuple[int, int]]:
        return {(m, b, q): self.select(m, b, q) for m in range(4) for b in range(3) for q in range(4)}

    def degenerate_check(self) -> tuple[set, set]:
        d = {self.select(m, b, p)[0] for m in range(4) for b in range(3) for p in range(3)}
        r = {self.select(C.REF_MOD_SEL, C.REF_BW_SEL, p)[0] for p in range(3)}
        return d, r

    @staticmethod
    def guard_targets() -> tuple[list[int], list[int]]:
        return ([to_x100(v) for v in C.EVM_GUARD_PCT] + [PROFILE3_EVM_TGT],
                [to_x10(v) for v in C.ACLR_GUARD_DB] + [PROFILE3_ACLR_TGT])

    @classmethod
    def from_rows(cls, rows: list[dict], header: dict, check_hash: bool = False) -> "InterpolationSelector":
        table = {}
        for r in rows:
            if int(r["mode"]) != 3 or int(r["bw_sel"]) == 3:
                continue
            table[(int(r["mod_sel"]), int(r["bw_sel"]), int(r["interp_sel"]))] = (int(r["evm_x100"]), int(r["aclr_x10"]))
        src = header.get("profile_source", "guard")
        if src == "derived":
            evm_t = [int(v) for v in header["evm_tgt_x100"].split("/")]
            aclr_t = [int(v) for v in header["aclr_tgt_x10"].split("/")]
        else:
            evm_t, aclr_t = cls.guard_targets()
        h = header.get("cfg_hash", "")
        if check_hash and h != C.cfg_hash():
            raise ValueError(f"interp_table.csv cfg_hash {h} != current {C.cfg_hash()}: re-run experiment_final.py")
        return cls(table, evm_t, aclr_t, h, src)

    @classmethod
    def load(cls, path: str = C.INTERP_TABLE_CSV, check_hash: bool = True) -> "InterpolationSelector":
        rows, header = read_table(path)
        return cls.from_rows(rows, header, check_hash)


# --------------------------------------------------------------------------
# CSV I/O
# --------------------------------------------------------------------------
def read_table(path: str = C.INTERP_TABLE_CSV) -> tuple[list[dict], dict]:
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} missing: run python -m python.adaptive.interpolation_selector")
    header: dict[str, str] = {}
    body = []
    with open(path) as fh:
        for line in fh:
            if line.startswith("#"):
                kv = line[1:].strip()
                if "=" in kv:
                    k, v = kv.split("=", 1)
                    header[k.strip()] = v.strip()
            else:
                body.append(line)
    rows = list(csv.DictReader(body))
    return rows, header


def write_table(rows: list[dict], header: dict, path: str = C.INTERP_TABLE_CSV) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        for k, v in header.items():
            fh.write(f"# {k}={v}\n")
        fh.write(",".join(COLUMNS) + "\n")
        for r in rows:
            fh.write(",".join(f"{r[c]:.6f}" if isinstance(r[c], float) else str(r[c]) for c in COLUMNS) + "\n")


def base_header(n_sym: int, seed: int, opt: dict) -> dict:
    ev, ac = InterpolationSelector.guard_targets()
    return {
        "cfg_hash": C.cfg_hash(opt), "n_sym": n_sym, "seed": seed,
        "opt_profile": "/".join(f"{k}={opt[k]}" for k in C.PROFILE_KEYS),
        "hybrid_point": f"lut_addr_w={opt['lut_addr_w']}/iter_h={opt['iter_h']}", "cordic": "hybrid",
        "evm_guard_pct": "/".join(str(v) for v in C.EVM_GUARD_PCT),
        "aclr_guard_db": "/".join(str(v) for v in C.ACLR_GUARD_DB),
        "evm_tgt_x100": "/".join(str(v) for v in ev), "aclr_tgt_x10": "/".join(str(v) for v in ac),
        "profile_source": "guard",
    }


# --------------------------------------------------------------------------
# Characterization
# --------------------------------------------------------------------------
def characterize(n_sym: int = C.SWEEP_N_SYM, seed: int = C.SEED, modes=(3, 1, 2), verbose: bool = True) -> tuple[list[dict], dict]:
    from python.fixed_point.fixed_point_model import run_chain
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate
    opt = C.current_opt()
    rows: list[dict] = []
    t_all = time.time()
    for mod in range(4):
        for bw in range(3):
            g = generate(mod, bw, n_sym, seed)
            for isel in range(4):
                L = C.INTERP_MAP[isel]
                for mode in modes:
                    cfg = C.profile_cfg("opt", "hybrid", L=L, mode=mode)
                    r = run_chain(cfg, g["baseband"], with_float_ref=False)
                    m = evaluate(r["x_hat"], g["symbols"], bw, L)
                    rows.append({"mod_sel": mod, "bw_sel": bw, "interp_sel": isel, "L": L, "mode": mode,
                                 "evm_pct": m["evm_pct"], "evm_floor_pct": C.evm_floor(bw, L), "aclr_db": m["aclr_db"],
                                 "evm_x100": to_x100(m["evm_pct"]), "aclr_x10": to_x10(m["aclr_db"]),
                                 "d_total": m["d_total"], "d_frac": m["d_frac"], "delta": m["delta"],
                                 "n_sym": n_sym, "seed": seed})
                    if verbose and mode == 3:
                        print(f"mod {mod} bw {bw} L {L:2d}: EVM {m['evm_pct']:.3f} % (floor {C.evm_floor(bw, L):.3f}) "
                              f"ACLR {m['aclr_db']:.2f} dB delta {m['delta']}")
    # bw_sel 3 copies bw_sel 2
    for r in [r for r in rows if r["bw_sel"] == 2]:
        rows.append(dict(r, bw_sel=3))
    rows.sort(key=lambda r: (r["mod_sel"], r["bw_sel"], r["interp_sel"], r["mode"]))
    if verbose:
        print(f"characterization: {len(rows)} rows in {time.time() - t_all:.1f}s")
    return rows, base_header(n_sym, seed, opt)


# --------------------------------------------------------------------------
# Derived profiles (design 7.1)
# --------------------------------------------------------------------------
def derive_targets(rows: list[dict]) -> dict:
    """Geometric EVM midpoints / dB midpoints at (REF_MOD_SEL, REF_BW_SEL), capped by the guard, integer-rounded."""
    ref = {int(r["L"]): (float(r["evm_pct"]), float(r["aclr_db"])) for r in rows
           if int(r["mod_sel"]) == C.REF_MOD_SEL and int(r["bw_sel"]) == C.REF_BW_SEL and int(r["mode"]) == 3}
    if set(ref) != {4, 8, 16, 32}:
        raise ValueError("reference configuration rows missing")
    evm_t, aclr_t, evm_pct, aclr_db = [], [], [], []
    for p, Lp in enumerate(C.PROFILE_L):
        e = min(C.EVM_GUARD_PCT[p], float(np.sqrt(ref[Lp][0] * ref[2 * Lp][0])))
        a = min(C.ACLR_GUARD_DB[p], 0.5 * (ref[Lp][1] + ref[2 * Lp][1]))
        evm_pct.append(e)
        aclr_db.append(a)
        evm_t.append(to_x100(e))
        aclr_t.append(to_x10(a))
    evm_t.append(PROFILE3_EVM_TGT)
    aclr_t.append(PROFILE3_ACLR_TGT)
    evms = [ref[L][0] for L in (4, 8, 16, 32)]
    aclrs = [ref[L][1] for L in (4, 8, 16, 32)]
    monotonic = all(evms[i] >= evms[i + 1] for i in range(3)) and all(aclrs[i] >= aclrs[i + 1] for i in range(3))
    return {"evm_tgt_x100": evm_t, "aclr_tgt_x10": aclr_t, "evm_tgt_pct": evm_pct, "aclr_tgt_db": aclr_db,
            "ref_evm": evms, "ref_aclr": aclrs, "monotonic": monotonic}


def apply_derived(rows: list[dict], header: dict) -> tuple[dict, InterpolationSelector, dict]:
    """Returns (new_header, selector, derived); raises RuntimeError on a degenerate selector."""
    d = derive_targets(rows)
    hdr = dict(header)
    hdr["evm_tgt_pct"] = "/".join(f"{v:.4f}" for v in d["evm_tgt_pct"])
    hdr["aclr_tgt_db"] = "/".join(f"{v:.3f}" for v in d["aclr_tgt_db"])
    hdr["evm_tgt_x100"] = "/".join(str(v) for v in d["evm_tgt_x100"])
    hdr["aclr_tgt_x10"] = "/".join(str(v) for v in d["aclr_tgt_x10"])
    hdr["profile_source"] = "derived"
    hdr["ref_monotonic"] = int(d["monotonic"])
    sel = InterpolationSelector.from_rows(rows, hdr)
    dset, rset = sel.degenerate_check()
    if len(dset) < 2 or len(rset) < 2:
        table = "\n".join(f"  mod {m} bw {b} qp {q}: interp_sel={s} fallback={f}"
                          for (m, b, q), (s, f) in sorted(sel.decisions().items()))
        raise RuntimeError(f"degenerate selector: decisions over 36 profile-0..2 entries = {sorted(dset)}, "
                           f"at the reference configuration = {sorted(rset)}\n{table}")
    return hdr, sel, d


# --------------------------------------------------------------------------
# Emitters
# --------------------------------------------------------------------------
def render_pkg(sel: InterpolationSelector, header: dict) -> str:
    evm_p = 0
    aclr_p = 0
    for m in range(4):
        for b in range(4):
            for s in range(4):
                e, a = sel.entry(m, b, s)
                idx = rom_index(m, b, s)
                evm_p |= (e & 0xFFFF) << (16 * idx)
                aclr_p |= (a & 0xFFFF) << (16 * idx)
    et = 0
    at = 0
    for p in range(4):
        et |= (sel.evm_tgt_x100[p] & 0xFFFF) << (16 * p)
        at |= (sel.aclr_tgt_x10[p] & 0xFFFF) << (16 * p)
    lines = [
        "// rtl/adaptive/interp_table_pkg.sv -- GENERATED by python/adaptive/interpolation_selector.py --emit; do not edit.",
        f"// cfg_hash = {sel.cfg_hash}",
        f"// profile_source={sel.profile_source}",
        f"// n_sym={header.get('n_sym')} seed={header.get('seed')} opt_profile={header.get('opt_profile')} "
        f"hybrid_point={header.get('hybrid_point')} mode=3 (modes 1-2 are reported in interp_table.csv only)",
        f"// evm_guard_pct={header.get('evm_guard_pct')} aclr_guard_db={header.get('aclr_guard_db')}",
        f"// targets: evm_tgt_x100={'/'.join(map(str, sel.evm_tgt_x100))} aclr_tgt_x10={'/'.join(map(str, sel.aclr_tgt_x10))} "
        "(profile 3 = force L=32, targets unused)",
        "// ROM index = {mod_sel[1:0], bw_sel[1:0], interp_sel[1:0]}; EVM slice unsigned 0.01 %, ACLR slice signed 0.1 dB:",
        "// compare as $signed(ACLR_X10_TBL[idx*16 +: 16]) <= $signed(ACLR_TGT_X10[p*16 +: 16]) (D9).",
        "package interp_table_pkg;",
        f"  localparam logic [64*16-1:0] EVM_X100_TBL = 1024'h{evm_p:0256x};",
        f"  localparam logic [64*16-1:0] ACLR_X10_TBL = 1024'h{aclr_p:0256x};",
        f"  localparam logic [4*16-1:0]  EVM_TGT_X100 = 64'h{et:016x};",
        f"  localparam logic [4*16-1:0]  ACLR_TGT_X10 = 64'h{at:016x};",
        f"  localparam string CFG_HASH = \"{sel.cfg_hash}\";",
        "  function automatic int rom_idx(input logic [1:0] mod_sel, input logic [1:0] bw_sel, input logic [1:0] interp_sel);",
        "    return {mod_sel, bw_sel, interp_sel};",
        "  endfunction",
        "endpackage",
        "",
        "`ifndef SYNTHESIS",
        "// Simulation-only self-check (also provides a root module for a standalone compile).",
        "module interp_table_pkg_check;",
        "  import interp_table_pkg::*;",
        "  initial begin",
        f"    if (EVM_X100_TBL[rom_idx(2, 2, 2)*16 +: 16] != 16'd{sel.entry(2, 2, 2)[0]}) $fatal(1, \"interp_table_pkg: EVM(2,2,2)\");",
        f"    if ($signed(ACLR_X10_TBL[rom_idx(2, 2, 2)*16 +: 16]) != {sel.entry(2, 2, 2)[1]}) $fatal(1, \"interp_table_pkg: ACLR(2,2,2)\");",
        "  end",
        "endmodule",
        "`endif",
        "",
    ]
    return "\n".join(lines)


def emit(sel: InterpolationSelector, header: dict, pkg_path: str = C.INTERP_TABLE_PKG_SV,
         sel_dir: str | None = None) -> None:
    os.makedirs(os.path.dirname(pkg_path), exist_ok=True)
    with open(pkg_path, "w") as fh:
        fh.write(render_pkg(sel, header))
    sel_dir = sel_dir or os.path.join(C.DATA_PY_DIR, "selector")
    os.makedirs(sel_dir, exist_ok=True)
    dec = sel.decisions()
    with open(os.path.join(sel_dir, "decisions.hex"), "w") as fh:
        for m in range(4):
            for b in range(3):
                for q in range(4):
                    s, f = dec[(m, b, q)]
                    fh.write(f"{(s << 1) | f:x}\n")
    with open(os.path.join(sel_dir, "meta.plusargs"), "w") as fh:
        fh.write("+CASE=selector +N_IN=48 +N_OUT=48 +MODE=3 +MOD_SEL=2 +BW_SEL=2 +QP=0 +INTERP_SEL=2 +EXP_SEL=2 +EXP_FB=0\n")


def print_decisions(sel: InterpolationSelector) -> None:
    print(f"decision table (profile_source={sel.profile_source}, evm_tgt_x100={sel.evm_tgt_x100}, "
          f"aclr_tgt_x10={sel.aclr_tgt_x10}):")
    print("  mod bw | qp0 qp1 qp2 qp3  (interp_sel/fallback)")
    for m in range(4):
        for b in range(3):
            cells = " ".join(f"{s}/{f}" for s, f in (sel.select(m, b, q) for q in range(4)))
            print(f"  {m}   {b}  | {cells}")


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="interpolation-factor characterization and selector")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--emit", action="store_true", help="characterize (unless --reuse) and emit the package + decisions")
    ap.add_argument("--reuse", action="store_true", help="reuse the existing interp_table.csv instead of re-characterizing")
    ap.add_argument("--derive-profiles", action="store_true", help="derive the profile targets from the table and re-emit")
    ap.add_argument("--guard-targets", action="store_true",
                    help="force the D1 guard targets even if the existing table at this cfg_hash is profile_source=derived")
    ap.add_argument("--csv", default=C.INTERP_TABLE_CSV)
    ap.add_argument("--pkg", default=C.INTERP_TABLE_PKG_SV)
    a = ap.parse_args(argv)
    t0 = time.time()
    if a.reuse or (a.derive_profiles and not a.emit):
        rows, header = read_table(a.csv)
        if header.get("cfg_hash") != C.cfg_hash():
            print(f"FAIL: {a.csv} cfg_hash {header.get('cfg_hash')} != current {C.cfg_hash()}; re-characterize")
            return 1
    else:
        # Re-characterizing at an UNCHANGED cfg_hash must not silently downgrade a derived-target table
        # (experiment_final E') back to the degenerate guard targets: the shipped goldens and the 45-run
        # regression were built against the derived decisions. Preserve the profile source unless told not to.
        if not a.derive_profiles and not a.guard_targets and os.path.exists(a.csv):
            _, prev = read_table(a.csv)
            if prev.get("profile_source") == "derived" and prev.get("cfg_hash") == C.cfg_hash():
                print(f"existing {a.csv} is profile_source=derived at the current cfg_hash: "
                      "re-deriving the profile targets after characterization (pass --guard-targets to override)")
                a.derive_profiles = True
        rows, header = characterize(a.n_sym, a.seed)
        write_table(rows, header, a.csv)
        print(f"wrote {a.csv}")
    if a.derive_profiles:
        try:
            header, sel, d = apply_derived(rows, header)
        except RuntimeError as exc:
            print(f"FAIL: {exc}")
            return 1
        print(f"reference (mod {C.REF_MOD_SEL}, bw {C.REF_BW_SEL}) EVM(L) = {[round(v, 3) for v in d['ref_evm']]} %, "
              f"ACLR(L) = {[round(v, 2) for v in d['ref_aclr']]} dB, monotonic={d['monotonic']}")
        print(f"derived targets: evm_tgt_pct={[round(v, 4) for v in d['evm_tgt_pct']]} -> x100 {d['evm_tgt_x100']}; "
              f"aclr_tgt_db={[round(v, 3) for v in d['aclr_tgt_db']]} -> x10 {d['aclr_tgt_x10']}")
        write_table(rows, header, a.csv)
    else:
        sel = InterpolationSelector.from_rows(rows, header)
    print_decisions(sel)
    dset, rset = sel.degenerate_check()
    print(f"distinct decisions over 36 profile-0..2 entries: {sorted(dset)}; at the reference configuration: {sorted(rset)}")
    if a.emit or a.derive_profiles:
        emit(sel, header, a.pkg)
        print(f"wrote {a.pkg} and data/python_output/selector/{{decisions.hex,meta.plusargs}} "
              f"(profile_source={sel.profile_source}, cfg_hash {sel.cfg_hash})")
    print(f"done in {time.time() - t0:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
