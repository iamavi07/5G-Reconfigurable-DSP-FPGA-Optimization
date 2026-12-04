"""Stage-wise precision sweep (design 6.3; plan D1, D4, D5).

One-at-a-time: each key in (hbf1, hbf2, hbf3, cic_in, cordic, ang) is swept 16 -> 8
with the others at BASE, on SWEEP_SET = {mod 2,3} x {bw 0,1,2} x L16 x mode 3, at the
CURRENT OPT hybrid point (hybrid CORDIC), against the BASE profile with the same
hybrid point.  accept(w) <=> for every case: EVM <= EVM_base (1 + m_evm) and
ACLR <= ACLR_base + m_aclr and EVM <= EVM_guard[1] and ACLR <= ACLR_guard[1].
Refused before simulation (logged as `# refused <key>=<width> reason=...`): a (cordic, ang)
pair whose ACOS_GATE_OK bit is 0, and ang < I0 + ITER_H + 1 (useful-iteration cap).
Selected width per key = minimum accepted width (the accepted set may be
non-contiguous).

Joint step (D5): start from the one-at-a-time minima; while not accept(cfg): raise
by one bit the key whose single-key EVM degradation at its current width is
largest (tie / already-16 fallback order cic_in, hbf3, hbf2, hbf1, cordic, ang),
skipping refused values; terminates at BASE. The joint result is what --apply
writes through config.write_opt_block (the single writer).

Outputs: results/tables/precision_sweep.csv, results/tables/precision_selected.json.
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Callable

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

SWEEP_CSV = os.path.join(C.TABLES_DIR, "precision_sweep.csv")
SELECTED_JSON = os.path.join(C.TABLES_DIR, "precision_selected.json")
COLUMNS = ["key", "width", "mod_sel", "bw_sel", "L", "mode", "evm_pct", "evm_base_pct", "aclr_db", "aclr_base_db",
           "evm_floor_pct", "accepted", "cfg"]

Evaluator = Callable[[dict], list[tuple[float, float]]]   # widths dict -> [(evm_pct, aclr_db)] per SWEEP_SET case


class Refusals:
    def __init__(self, gate_ok: int, i0: int, iter_h: int, base: dict):
        self.gate_ok, self.i0, self.iter_h, self.base = gate_ok, i0, iter_h, base
        self.ang_min = i0 + iter_h + 1
        self.log: list[tuple[str, int, str]] = []

    def reason(self, key: str, w: int, widths: dict) -> str | None:
        """None if (key=w in the context `widths`) is admissible, else the refusal reason."""
        cordic = widths["cordic"] if key != "cordic" else w
        ang = widths["ang"] if key != "ang" else w
        if key in ("cordic", "ang"):
            bit = (self.gate_ok >> ((cordic - 8) * 9 + (ang - 8))) & 1
            if not bit:
                return f"ACOS_GATE_OK[({cordic},{ang})]==0"
        if key == "ang" and w < self.ang_min:
            return f"ang<I0+ITER_H+1={self.ang_min}"
        return None

    def refused(self, key: str, w: int, widths: dict) -> bool:
        r = self.reason(key, w, widths)
        if r is not None:
            self.log.append((key, w, r))
            return True
        return False


def accept(results: list[tuple[float, float]], base: list[tuple[float, float]],
           m_evm: float = C.M_EVM, m_aclr: float = C.M_ACLR) -> bool:
    for (e, a), (eb, ab) in zip(results, base):
        if e > eb * (1 + m_evm) or a > ab + m_aclr:
            return False
        if e > C.EVM_GUARD_PCT[1] or a > C.ACLR_GUARD_DB[1]:
            return False
    return True


def make_evaluator(n_sym: int, seed: int, hybrid_point: dict, rounding: str = C.RTL_ROUNDING) -> Evaluator:
    """Real evaluator: runs the fixed-point chain on SWEEP_SET for a widths dict."""
    from python.fixed_point.fixed_point_model import run_chain
    from python.metrics.metrics import evaluate
    from python.signal_generator import generate
    stim = {(mod, bw): generate(mod, bw, n_sym, seed) for (mod, bw, _, _) in C.SWEEP_SET}

    def ev(widths: dict) -> list[tuple[float, float]]:
        out = []
        for (mod, bw, L, mode) in C.SWEEP_SET:
            cfg = dict(widths, iter=C.BASE_PROFILE["iter"], hybrid=True, lut_addr_w=hybrid_point["lut_addr_w"],
                       iter_h=hybrid_point["iter_h"], L=L, mode=mode, n_levels=C.N_LEVELS, rounding=rounding)
            g = stim[(mod, bw)]
            r = run_chain(cfg, g["baseband"], with_float_ref=False)
            m = evaluate(r["x_hat"], g["symbols"], bw, L)
            out.append((m["evm_pct"], m["aclr_db"]))
        return out
    return ev


def sweep(evaluator: Evaluator, refusals: Refusals, base_widths: dict, verbose: bool = True,
          m_evm: float = C.M_EVM, m_aclr: float = C.M_ACLR) -> dict:
    """One-at-a-time + joint back-off. Returns a dict with rows, selected, joint, trail, baseline."""
    t0 = time.time()
    base_res = evaluator(dict(base_widths))
    rows: list[dict] = []
    accepted: dict[str, dict[int, bool]] = {k: {} for k in C.SWEEP_KEYS}
    degradation: dict[str, dict[int, float]] = {k: {} for k in C.SWEEP_KEYS}

    def add_rows(key: str, w: int, widths: dict, res, ok: bool):
        for (mod, bw, L, mode), (e, a), (eb, ab) in zip(C.SWEEP_SET, res, base_res):
            rows.append({"key": key, "width": w, "mod_sel": mod, "bw_sel": bw, "L": L, "mode": mode,
                         "evm_pct": e, "evm_base_pct": eb, "aclr_db": a, "aclr_base_db": ab,
                         "evm_floor_pct": _floor(bw, L), "accepted": int(ok),
                         "cfg": "/".join(f"{k}={widths[k]}" for k in C.SWEEP_KEYS)})

    add_rows("base", 16, base_widths, base_res, True)
    for key in C.SWEEP_KEYS:
        for w in range(C.W_MAX, C.W_MIN - 1, -1):
            widths = dict(base_widths)
            widths[key] = w
            if refusals.refused(key, w, widths):
                continue
            res = evaluator(widths)
            ok = accept(res, base_res, m_evm, m_aclr)
            accepted[key][w] = ok
            degradation[key][w] = max(e / eb - 1.0 for (e, _), (eb, _) in zip(res, base_res))
            add_rows(key, w, widths, res, ok)
            if verbose:
                worst = max(e for e, _ in res)
                print(f"  {key:6s} {w:2d}: {'accept' if ok else 'reject'}  worst EVM {worst:.3f} %  "
                      f"max degradation {degradation[key][w]:+.1%}")
    selected = {}
    for key in C.SWEEP_KEYS:
        acc = [w for w, ok in accepted[key].items() if ok]
        selected[key] = min(acc) if acc else C.W_MAX
    # Joint back-off (D5)
    joint = dict(selected)
    trail: list[dict] = []
    while True:
        res = evaluator(joint)
        ok = accept(res, base_res, m_evm, m_aclr)
        trail.append({"cfg": dict(joint), "accepted": ok, "worst_evm_pct": max(e for e, _ in res),
                      "worst_aclr_db": max(a for _, a in res)})
        add_rows("joint", -1, joint, res, ok)
        if ok:
            break
        if all(joint[k] >= C.W_MAX for k in C.SWEEP_KEYS):
            raise RuntimeError("joint back-off reached BASE without acceptance (impossible by construction)")
        # candidate = key with the largest single-key EVM degradation at its current width
        cands = sorted((k for k in C.SWEEP_KEYS if joint[k] < C.W_MAX),
                       key=lambda k: (-degradation[k].get(joint[k], 0.0), C.BACKOFF_FALLBACK_ORDER.index(k)))
        key = cands[0]
        w = joint[key] + 1
        while w < C.W_MAX and refusals.reason(key, w, joint) is not None:
            w += 1
        trail[-1]["raise"] = {"key": key, "from": joint[key], "to": w}
        joint[key] = w
        if verbose:
            print(f"  back-off: raise {key} {trail[-1]['raise']['from']} -> {w}")
    return {"rows": rows, "selected": selected, "joint": joint, "trail": trail, "base_results": base_res,
            "accepted": accepted, "degradation": degradation, "wall_s": time.time() - t0}


def _floor(bw: int, L: int) -> float:
    try:
        return C.evm_floor(bw, L)
    except (FileNotFoundError, KeyError):
        return float("nan")


def write_outputs(result: dict, refusals: Refusals, params: dict, csv_path: str = SWEEP_CSV,
                  json_path: str = SELECTED_JSON) -> None:
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    with open(csv_path, "w") as fh:
        for k, v in params.items():
            fh.write(f"# {k}={v}\n")
        for key, w, reason in refusals.log:
            fh.write(f"# refused {key}={w} reason={reason}\n")
        for i, t in enumerate(result["trail"]):
            fh.write(f"# backoff step={i} cfg={'/'.join(f'{k}={v}' for k, v in t['cfg'].items())} "
                     f"accepted={int(t['accepted'])}" + (f" raise={t['raise']['key']}:{t['raise']['from']}->{t['raise']['to']}"
                                                         if "raise" in t else "") + "\n")
        fh.write(",".join(COLUMNS) + "\n")
        for r in result["rows"]:
            fh.write(",".join(f"{r[c]:.6f}" if isinstance(r[c], float) else str(r[c]) for c in COLUMNS) + "\n")
    with open(json_path, "w") as fh:
        json.dump({"params": params, "selected_one_at_a_time": result["selected"], "joint": result["joint"],
                   "backoff_trail": result["trail"], "refused": [{"key": k, "width": w, "reason": r} for k, w, r in refusals.log],
                   "base_results": [{"mod_sel": m, "bw_sel": b, "L": L, "mode": md, "evm_pct": e, "aclr_db": a}
                                    for (m, b, L, md), (e, a) in zip(C.SWEEP_SET, result["base_results"])],
                   "accepted_widths": {k: sorted(w for w, ok in v.items() if ok) for k, v in result["accepted"].items()},
                   "wall_s": result["wall_s"]}, fh, indent=2)


def _main(argv: list[str]) -> int:
    import argparse
    from python.cordic.acos_reference import acos_constants
    from python.cordic.hybrid_cordic import hybrid_point
    ap = argparse.ArgumentParser(description="stage-wise precision sweep")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--seed", type=int, default=C.SEED)
    ap.add_argument("--rounding", default=C.RTL_ROUNDING, choices=C.ROUNDING_MODES)
    ap.add_argument("--apply", action="store_true", help="after the sweep, write the joint result into precision_config.sv")
    ap.add_argument("--apply-json", metavar="PATH", default=None,
                    help="apply the joint result of an existing precision_selected.json without sweeping")
    ap.add_argument("--csv", default=SWEEP_CSV)
    ap.add_argument("--json", default=SELECTED_JSON)
    a = ap.parse_args(argv)
    if a.apply_json:
        with open(a.apply_json) as fh:
            joint = json.load(fh)["joint"]
        opt = C.write_opt_block({k: joint[k] for k in C.SWEEP_KEYS})
        print(f"applied joint widths {joint} -> {C.PRECISION_CONFIG_SV} (cfg_hash {C.cfg_hash(opt)})")
        return 0
    opt = C.current_opt()
    hp = {"lut_addr_w": opt["lut_addr_w"], "iter_h": opt["iter_h"]}
    i0, _ = hybrid_point(hp["lut_addr_w"], hp["iter_h"])
    acos = acos_constants()
    base_widths = {k: C.BASE_PROFILE[k] for k in C.SWEEP_KEYS}
    refusals = Refusals(acos["gate_ok"], i0, hp["iter_h"], base_widths)
    params = {"sweep_set": ";".join(f"mod{m}_bw{b}_L{L}_m{md}" for m, b, L, md in C.SWEEP_SET), "m_evm": C.M_EVM,
              "m_aclr": C.M_ACLR, "n_sym": a.n_sym, "seed": a.seed, "hybrid_point": f"lut_addr_w={hp['lut_addr_w']}/iter_h={hp['iter_h']}",
              "i0": i0, "ang_admissible": f"{refusals.ang_min}..16", "rounding": a.rounding,
              "guard_profile1": f"evm<={C.EVM_GUARD_PCT[1]}%/aclr<={C.ACLR_GUARD_DB[1]}dB", "cfg_hash": C.cfg_hash()}
    print("precision sweep:", params)
    ev = make_evaluator(a.n_sym, a.seed, hp, a.rounding)
    result = sweep(ev, refusals, base_widths)
    print(f"one-at-a-time minima: {result['selected']}")
    print(f"joint result: {result['joint']} after {len(result['trail'])} back-off evaluation(s) "
          f"[{result['wall_s']:.1f}s]")
    for k, w, r in refusals.log:
        print(f"  refused {k}={w}: {r}")
    write_outputs(result, refusals, params, a.csv, a.json)
    print(f"wrote {a.csv}, {a.json}")
    if a.apply:
        opt = C.write_opt_block({k: result["joint"][k] for k in C.SWEEP_KEYS})
        print(f"applied joint widths -> {C.PRECISION_CONFIG_SV} (cfg_hash {C.cfg_hash(opt)})")
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
