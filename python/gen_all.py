"""Bootstrap: regenerate every generated package / table in dependency order (plan D1).

    metrics --floor -> design_hbf -> cordic_reference --emit-pkg -> acos_reference --emit-pkg
    -> lut_generator --all -> quantizer --emit-vectors -> interpolation_selector --emit
    -> gen_wrappers (dsp_top wrapper families, per-wrapper .qsf, de1_soc.qpf revisions, generated_wrappers.f)

Run from the project root: `.venv/bin/python -m python.gen_all [--n-sym 512]`.
Exits non-zero on the first failing step.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402


def steps(n_sym_sweep: int) -> list[tuple[str, list[str]]]:
    s = [
        ("metrics --floor", ["python.metrics.metrics", "--floor"]),
        ("design_hbf", ["python.filters.design_hbf"]),
        ("cordic_reference --emit-pkg", ["python.cordic.cordic_reference", "--emit-pkg"]),
        ("acos_reference --emit-pkg", ["python.cordic.acos_reference", "--emit-pkg"]),
        ("lut_generator --all", ["python.cordic.lut_generator", "--all"]),
        ("quantizer --emit-vectors", ["python.fixed_point.quantizer", "--emit-vectors"]),
        ("interpolation_selector --emit", ["python.adaptive.interpolation_selector", "--emit", "--n-sym", str(n_sym_sweep)]),
    ]
    s.append(("gen_wrappers", ["python.experiments.gen_wrappers"]))
    return s


def main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="regenerate all generated artefacts in dependency order")
    ap.add_argument("--n-sym", type=int, default=C.SWEEP_N_SYM, help="symbols for the selector characterization")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args(argv)
    if not os.path.exists(C.PRECISION_CONFIG_SV):
        C.write_opt_block({})
        print(f"[gen_all] created {C.PRECISION_CONFIG_SV}")
    t_all = time.time()
    for name, args in steps(a.n_sym):
        t0 = time.time()
        cmd = [sys.executable, "-m"] + args
        print(f"[gen_all] {name} ...", flush=True)
        r = subprocess.run(cmd, cwd=_ROOT, capture_output=True, text=True)
        if not a.quiet:
            tail = (r.stdout.strip().splitlines() or [""])[-1]
            print(f"[gen_all]   {tail}")
        if r.returncode != 0:
            print(r.stdout)
            print(r.stderr, file=sys.stderr)
            print(f"[gen_all] FAILED: {name} (exit {r.returncode})")
            return r.returncode
        print(f"[gen_all]   ok ({time.time() - t0:.1f}s)")
    print(f"[gen_all] all steps done in {time.time() - t_all:.1f}s; cfg_hash {C.cfg_hash()}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
