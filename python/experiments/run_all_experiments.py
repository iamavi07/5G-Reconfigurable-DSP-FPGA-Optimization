"""Run every Python-side experiment in order (plan D14, D15):

    A experiment_cordic -> B experiment_lut -> experiment_final (gen_all -> C --apply -> gen_all -> D --apply
    -> gen_all -> cap assert -> E --emit -> derive-profiles -> gen_wrappers) -> plot_baseline -> results_summary

Each step is a subprocess from the project root; the first non-zero exit aborts the run (the
degenerate-selector gate inside experiment_final is never weakened). Per-step wall times are
printed and written to results/reports/experiments_wall_times.md. Budget: <= 15 min total.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

WALL_MD = os.path.join(C.REPORTS_DIR, "experiments_wall_times.md")


def steps(n_sym: int, no_plots: bool) -> list[tuple[str, list[str]]]:
    np_ = ["--no-plots"] if no_plots else []
    return [
        ("A  experiment_cordic", ["python.experiments.experiment_cordic"] + np_),
        ("B  experiment_lut", ["python.experiments.experiment_lut", "--n-sym", str(n_sym)] + np_),
        ("F  experiment_final (C -> D -> cap -> E -> derive -> wrappers -> ladder)",
         ["python.experiments.experiment_final", "--n-sym", str(n_sym)] + np_),
        ("P  plot_baseline", ["python.experiments.plot_baseline"]),
        ("S  results_summary", ["python.experiments.results_summary"]),
    ]


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="run experiments A-F (Python side) and the summary")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM)
    ap.add_argument("--no-plots", action="store_true")
    a = ap.parse_args(argv)
    t_all = time.time()
    log = []
    rc = 0
    for name, args in steps(a.n_sym, a.no_plots):
        t0 = time.time()
        print(f"\n[run_all_experiments] ===== {name}", flush=True)
        r = subprocess.run([sys.executable, "-m"] + args, cwd=_ROOT, text=True)
        wall = time.time() - t0
        log.append((name, args, r.returncode, wall))
        print(f"[run_all_experiments] ===== {name}: exit {r.returncode}, {wall:.1f}s", flush=True)
        if r.returncode != 0:
            rc = r.returncode
            break
    total = time.time() - t_all
    os.makedirs(os.path.dirname(WALL_MD), exist_ok=True)
    with open(WALL_MD, "w") as fh:
        fh.write("# Experiment wall times (python -m python.experiments.run_all_experiments)\n\n")
        fh.write(f"n_sym (sweeps) = {a.n_sym}; cfg_hash after the run = `{C.cfg_hash()}`\n\n| step | command | exit | wall [s] |\n|---|---|---|---|\n")
        for name, args, code, wall in log:
            fh.write(f"| {name} | `python -m {' '.join(args)}` | {code} | {wall:.1f} |\n")
        fh.write(f"| **total** | | {rc} | **{total:.1f}** |\n")
    print("\n[run_all_experiments] summary:")
    for name, _, code, wall in log:
        print(f"  {name:70s} exit {code}  {wall:7.1f}s")
    print(f"  {'total':70s} exit {rc}  {total:7.1f}s  ({total / 60:.1f} min; budget 15 min)")
    print(f"[run_all_experiments] wrote {WALL_MD}")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
