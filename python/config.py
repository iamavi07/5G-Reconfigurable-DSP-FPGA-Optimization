"""Project-wide constants, case grammar, configuration hashes and the single
writer of the GENERATED block in rtl/precision/precision_config.sv.

Design references: design.md 2.1 (signal), 6.1/6.3/6.4 (profiles, sweep,
hash), 7.1 (quality-profile guards), 10.1/10.2 (case grammar, regression
set), 13 (validation); plan.md D1 (hash scheme / single writer), D7 (lazy
EVM floor), D12 (layout).

Everything is resolved relative to PROJECT_ROOT so the tools can be run from
the project root as `python -m python.<pkg>.<module>` or directly.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from typing import Any

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))


def root_path(*parts: str) -> str:
    """Absolute path of a project-root-relative location."""
    return os.path.join(PROJECT_ROOT, *parts)


# --------------------------------------------------------------------------
# Signal (design 2.1)
# --------------------------------------------------------------------------
N_SYM = 2048                 # shipped vectors
SWEEP_N_SYM = 512            # all sweeps (D14)
N_SYM_MIN = 256              # 64-symbol edge exclusion at both ends must leave symbols
SEED = 0x5A5A
RRC_SPAN = 64                # symbols
RRC_ALPHA = 0.22
PEAK_NORM = 0.8              # peak |baseband| after normalization
EDGE_EXCLUDE_SYM = RRC_SPAN  # symbols excluded at each end by the EVM estimator

# --------------------------------------------------------------------------
# Clocking / interpolation (design 3.1, 4.1)
# --------------------------------------------------------------------------
P_IN = 32
L_MAX = 32
INTERP_MAP = {0: 4, 1: 8, 2: 16, 3: 32}
L_TO_INTERP_SEL = {v: k for k, v in INTERP_MAP.items()}
CIC_R_OF_L = {16: 2, 32: 4}
CIC_N = 3
CIC_R_MAX = 4
CIC_EXTRA_BITS = CIC_N * 2   # N * log2(R_MAX) = 6
HBF_NTAPS = (19, 11, 7)
HBF_HALF_PERIOD = (16, 8, 4)
CIC_IN_PERIOD = 4
COEF_W = 16

# --------------------------------------------------------------------------
# Bandwidth classes and modulations (design 2.1)
# --------------------------------------------------------------------------
BW_CLASSES = {
    0: {"sps": 10, "label": "bw20", "b_over_fin": (1 + RRC_ALPHA) / 10},
    1: {"sps": 4, "label": "bw50", "b_over_fin": (1 + RRC_ALPHA) / 4},
    2: {"sps": 2, "label": "bw100", "b_over_fin": (1 + RRC_ALPHA) / 2},
    3: {"sps": 2, "label": "bw100", "b_over_fin": (1 + RRC_ALPHA) / 2},  # reserved -> 2
}
BW_LABEL_TO_SEL = {"bw20": 0, "bw50": 1, "bw100": 2}
MOD_MAP = {0: "qpsk", 1: "qam16", 2: "qam64", 3: "qam256"}
MOD_ORDER = {0: 4, 1: 16, 2: 64, 3: 256}
MOD_LABEL_TO_SEL = {v: k for k, v in MOD_MAP.items()}
HBF_DESIGN_BW_OVER_FIN = 0.61   # single design point for the HBF coefficients (4.2)

# --------------------------------------------------------------------------
# Precision (design 6)
# --------------------------------------------------------------------------
W_MIN = 8
W_MAX = 16
ANG_W_MAX = 16
PROFILE_KEYS = ("hbf1", "hbf2", "hbf3", "cic_in", "cordic", "ang")
SWEEP_KEYS = PROFILE_KEYS
M_EVM = 0.05
M_ACLR = 0.5
N_LEVELS = 4
# {mod 2,3} x {bw 0,1,2} x L16 x mode 3   (design 6.3)
SWEEP_SET = [(mod, bw, 16, 3) for mod in (2, 3) for bw in (0, 1, 2)]
BACKOFF_FALLBACK_ORDER = ("cic_in", "hbf3", "hbf2", "hbf1", "cordic", "ang")  # D5

# acos unit (design 5.2); the schedule is a controlled variable, not a profile
ACOS_SCHED_DEFAULT = [0, 0, 1, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]
ACOS_PLAIN_SCHED = list(range(15))
ACOS_GATE_RAD = 3.141592653589793 / 128.0

# Hybrid LUT-CORDIC grid (design 5.5)
HP_AW_MIN, HP_AW_MAX = 6, 10
HP_IH_MIN, HP_IH_MAX = 4, 15
KINV_Q1_15 = 19898

# --------------------------------------------------------------------------
# Quality profiles (design 7.1)
# --------------------------------------------------------------------------
EVM_GUARD_PCT = [12.5, 8.0, 3.5]
ACLR_GUARD_DB = [-25.0, -30.0, -40.0]
PROFILE_L = (4, 8, 16)   # (L_0, L_1, L_2) for the derived midpoints
REF_MOD_SEL, REF_BW_SEL = 2, 2

# --------------------------------------------------------------------------
# Rounding contract (design 2.4)
# --------------------------------------------------------------------------
ROUNDING_MODES = ("truncate", "round_half_up", "convergent")
OVERFLOW_MODES = ("saturate", "wrap")
RTL_ROUNDING = "round_half_up"
RTL_OVERFLOW = "saturate"

# --------------------------------------------------------------------------
# File locations (design 10.1, 12)
# --------------------------------------------------------------------------
PRECISION_CONFIG_SV = root_path("rtl", "precision", "precision_config.sv")
HBF_COEFFS_PKG_SV = root_path("rtl", "filters", "hbf_coeffs_pkg.sv")
CORDIC_TABLES_PKG_SV = root_path("rtl", "cordic", "cordic_tables_pkg.sv")
HYBRID_POINTS_PKG_SV = root_path("rtl", "cordic", "hybrid_points_pkg.sv")
INTERP_TABLE_PKG_SV = root_path("rtl", "adaptive", "interp_table_pkg.sv")
LUT_MEM_DIR = root_path("rtl", "cordic", "mem")
TABLES_DIR = root_path("results", "tables")
PLOTS_DIR = root_path("results", "plots")
REPORTS_DIR = root_path("results", "reports")
DATA_INPUT_DIR = root_path("data", "input")
DATA_PY_DIR = root_path("data", "python_output")
DATA_RTL_DIR = root_path("data", "rtl_output")
EVM_FLOOR_CSV = os.path.join(TABLES_DIR, "evm_floor.csv")
INTERP_TABLE_CSV = os.path.join(TABLES_DIR, "interp_table.csv")


def lut_hex_path(lut_addr_w: int) -> str:
    return os.path.join(LUT_MEM_DIR, f"angle_lut_{1 << lut_addr_w}.hex")


# --------------------------------------------------------------------------
# Case grammar (design 10.1, 13)
# --------------------------------------------------------------------------
class UsageError(ValueError):
    """A usage error; CLI wrappers translate it to exit code 2."""


_CASE_RE = re.compile(
    r"^(?P<mod>qpsk|qam16|qam64|qam256)_(?P<bw>bw20|bw50|bw100)_"
    r"(?:L(?P<L>\d+)|Q(?P<q>\d))_(?P<profile>base|opt)_(?P<cordic>cordic|hybrid)"
    r"(?:_m(?P<mode>\d))?$"
)


def parse_case(name: str) -> dict[str, Any]:
    """Parse `<mod>_<bw>_<L<L>|Q<q>>_<profile>_<cordic>[_m<mode>]`.

    Returns a dict with mod_sel, bw_sel, L (or None), qp (or None), profile,
    cordic, mode and the canonical name. Raises UsageError on any violation,
    including an explicit redundant `_m3` suffix.
    """
    m = _CASE_RE.match(name)
    if not m:
        raise UsageError(f"case name '{name}' does not match the grammar "
                         "<mod>_<bw>_<L<L>|Q<q>>_<profile>_<cordic>[_m<mode>]")
    mode_s = m.group("mode")
    if mode_s is not None:
        mode = int(mode_s)
        if mode == 3:
            raise UsageError(f"case name '{name}': the _m3 suffix is implied and must be omitted")
        if mode not in (0, 1, 2):
            raise UsageError(f"case name '{name}': mode {mode} out of range 0..3")
    else:
        mode = 3
    L = qp = None
    if m.group("L") is not None:
        L = int(m.group("L"))
        if L not in L_TO_INTERP_SEL:
            raise UsageError(f"case name '{name}': L={L} not in {sorted(L_TO_INTERP_SEL)}")
    else:
        qp = int(m.group("q"))
        if qp not in (0, 1, 2, 3):
            raise UsageError(f"case name '{name}': quality profile {qp} out of range 0..3")
    return {
        "name": name,
        "mod_sel": MOD_LABEL_TO_SEL[m.group("mod")],
        "bw_sel": BW_LABEL_TO_SEL[m.group("bw")],
        "L": L,
        "qp": qp,
        "profile": m.group("profile"),
        "cordic": m.group("cordic"),
        "hybrid": m.group("cordic") == "hybrid",
        "mode": mode,
        "selector_driven": qp is not None,
    }


def canonical_case(mod_sel: int, bw_sel: int, L: int | None = None, qp: int | None = None,
                   profile: str = "base", cordic: str = "cordic", mode: int = 3) -> str:
    """Build the canonical case name (short form, `_m3` never written)."""
    if mod_sel not in MOD_MAP:
        raise UsageError(f"mod_sel {mod_sel} out of range 0..3")
    if bw_sel not in BW_LABEL_TO_SEL.values():
        raise UsageError(f"bw_sel {bw_sel} out of range 0..2 for a case name")
    if (L is None) == (qp is None):
        raise UsageError("exactly one of L or qp must be given")
    if L is not None and L not in L_TO_INTERP_SEL:
        raise UsageError(f"L={L} not in {sorted(L_TO_INTERP_SEL)}")
    if qp is not None and qp not in (0, 1, 2, 3):
        raise UsageError(f"quality profile {qp} out of range 0..3")
    if profile not in ("base", "opt"):
        raise UsageError(f"profile '{profile}' must be base|opt")
    if cordic not in ("cordic", "hybrid"):
        raise UsageError(f"cordic '{cordic}' must be cordic|hybrid")
    if mode not in (0, 1, 2, 3):
        raise UsageError(f"mode {mode} out of range 0..3")
    third = f"L{L}" if L is not None else f"Q{qp}"
    bw_label = BW_CLASSES[bw_sel]["label"]
    name = f"{MOD_MAP[mod_sel]}_{bw_label}_{third}_{profile}_{cordic}"
    if mode != 3:
        name += f"_m{mode}"
    return name


def parse_case_or_exit(name: str) -> dict[str, Any]:
    try:
        return parse_case(name)
    except UsageError as exc:
        print(f"usage error: {exc}", file=sys.stderr)
        sys.exit(2)


def regression_cases() -> list[dict[str, Any]]:
    """The 45-run default regression set of design 10.2.

    Each entry: {"group", "wrapper", "case"}.
    """
    cases: list[dict[str, Any]] = []
    for bw in (0, 1, 2):
        for L in (4, 8, 16, 32):
            wrapper = "dsp_top_baseline" if L == 16 else "dsp_top_baseline_rt"
            cases.append({"group": "a", "wrapper": wrapper,
                          "case": canonical_case(2, bw, L=L, profile="base", cordic="cordic")})
    for bw in (0, 1, 2):
        for L in (4, 8, 16, 32):
            cases.append({"group": "b", "wrapper": "dsp_top_exp_opt_hybrid_rt",
                          "case": canonical_case(2, bw, L=L, profile="opt", cordic="hybrid")})
    for bw in (0, 1, 2):
        for q in (0, 1, 2, 3):
            cases.append({"group": "c", "wrapper": "dsp_top_proposed",
                          "case": canonical_case(2, bw, qp=q, profile="opt", cordic="hybrid")})
    for mode in (0, 1, 2):
        cases.append({"group": "d1", "wrapper": "dsp_top_baseline",
                      "case": canonical_case(2, 2, L=16, profile="base", cordic="cordic", mode=mode)})
    for mode in (0, 1, 2):
        cases.append({"group": "d2", "wrapper": "dsp_top_exp_opt_hybrid_rt",
                      "case": canonical_case(2, 2, L=16, profile="opt", cordic="hybrid", mode=mode)})
    for mode in (0, 1, 2):
        cases.append({"group": "d3", "wrapper": "dsp_top_proposed",
                      "case": canonical_case(2, 2, qp=1, profile="opt", cordic="hybrid", mode=mode)})
    assert len(cases) == 45
    return cases


REGRESSION_CASES = regression_cases()

# --------------------------------------------------------------------------
# Profiles: rtl/precision/precision_config.sv (design 6.1, D1)
# --------------------------------------------------------------------------
_SV_TO_KEY = {
    "HBF1_W": "hbf1", "HBF2_W": "hbf2", "HBF3_W": "hbf3", "CIC_IN_W": "cic_in",
    "CORDIC_W": "cordic", "ANG_W": "ang", "ITER": "iter",
    "LUT_ADDR_W": "lut_addr_w", "ITER_H": "iter_h",
}
_KEY_TO_SV = {v: k for k, v in _SV_TO_KEY.items()}
OPT_KEYS = ("hbf1", "hbf2", "hbf3", "cic_in", "cordic", "ang", "lut_addr_w", "iter_h")
BASE_PROFILE = {"hbf1": 16, "hbf2": 16, "hbf3": 16, "cic_in": 16, "cordic": 16, "ang": 16, "iter": 15}
OPT_PROFILE_INITIAL = {"hbf1": 16, "hbf2": 16, "hbf3": 16, "cic_in": 16, "cordic": 16, "ang": 16,
                       "lut_addr_w": 8, "iter_h": 8}

GEN_BEGIN = "  // BEGIN GENERATED (precision_sweep.py)"
GEN_END = "  // END GENERATED"

_PROFILE_LINE_RE = re.compile(r"^\s*localparam\s+int\s+(BASE|OPT)_([A-Z0-9_]+)\s*=\s*(\d+)\s*;")
_HASH_LINE_RE = re.compile(r'^\s*localparam\s+string\s+CFG_HASH\s*=\s*"([0-9a-f]*)"\s*;')


def read_profiles(path: str = PRECISION_CONFIG_SV) -> dict[str, dict[str, int]]:
    """Return {"BASE": {...}, "OPT": {...}, "CFG_HASH": str} parsed from the package."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path} missing: run python -m python.config --init")
    out: dict[str, Any] = {"BASE": {}, "OPT": {}, "CFG_HASH": ""}
    with open(path) as fh:
        for line in fh:
            m = _PROFILE_LINE_RE.match(line)
            if m and m.group(2) in _SV_TO_KEY:
                out[m.group(1)][_SV_TO_KEY[m.group(2)]] = int(m.group(3))
                continue
            h = _HASH_LINE_RE.match(line)
            if h:
                out["CFG_HASH"] = h.group(1)
    for k in BASE_PROFILE:
        if k not in out["BASE"]:
            raise ValueError(f"{path}: BASE_{_KEY_TO_SV[k]} not found")
    for k in OPT_KEYS:
        if k not in out["OPT"]:
            raise ValueError(f"{path}: OPT_{_KEY_TO_SV[k]} not found")
    return out


def validate_opt(opt: dict[str, int]) -> None:
    for k in PROFILE_KEYS:
        v = opt[k]
        if not (isinstance(v, int) and W_MIN <= v <= W_MAX):
            raise ValueError(f"OPT {k}={v} outside {W_MIN}..{W_MAX}")
    if not (HP_AW_MIN <= opt["lut_addr_w"] <= HP_AW_MAX):
        raise ValueError(f"OPT lut_addr_w={opt['lut_addr_w']} outside {HP_AW_MIN}..{HP_AW_MAX}")
    if not (HP_IH_MIN <= opt["iter_h"] <= HP_IH_MAX):
        raise ValueError(f"OPT iter_h={opt['iter_h']} outside {HP_IH_MIN}..{HP_IH_MAX}")


def _sha1_json(obj: Any) -> str:
    return hashlib.sha1(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def cfg_hash(opt: dict[str, int] | None = None) -> str:
    """sha1(JSON(OPT dict || hybrid point || ACOS_SCHED || HBF taps || N_SYM_sweep || seed)).

    With `opt=None` the OPT profile is read from precision_config.sv.
    """
    if opt is None:
        opt = read_profiles()["OPT"]
    payload = {
        "opt": {k: int(opt[k]) for k in PROFILE_KEYS},
        "hybrid_point": {"lut_addr_w": int(opt["lut_addr_w"]), "iter_h": int(opt["iter_h"])},
        "acos_sched": list(ACOS_SCHED_DEFAULT),
        "hbf_ntaps": list(HBF_NTAPS),
        "sweep_n_sym": SWEEP_N_SYM,
        "seed": SEED,
    }
    return _sha1_json(payload)


def gen_hash(inputs: dict[str, Any]) -> str:
    """sha1 of a generator's own inputs (CLI args + relevant config constants); D1."""
    return _sha1_json(inputs)


def _render_opt_block(opt: dict[str, int]) -> list[str]:
    lines = [GEN_BEGIN]
    for k in OPT_KEYS:
        lines.append(f"  localparam int OPT_{_KEY_TO_SV[k]} = {int(opt[k])};")
    lines.append(f'  localparam string CFG_HASH = "{cfg_hash(opt)}";')
    lines.append(GEN_END)
    return lines


def _render_precision_config(opt: dict[str, int]) -> str:
    base = BASE_PROFILE
    head = [
        "// rtl/precision/precision_config.sv",
        "// Precision profiles for the baseline (BASE_*) and proposed (OPT_*) tops (design 6.1).",
        "// The block between BEGIN/END GENERATED is written ONLY by python/config.py::write_opt_block",
        "// (called by precision_sweep.py --apply and experiment_lut.py --apply). Do not edit by hand.",
        "// Width range for every profile width: 8..16. Derived: CIC_W = CIC_IN_W + N*log2(R_MAX) = CIC_IN_W + 6.",
        "// ACOS_W = CORDIC_W + cordic_tables_pkg::ACOS_INT_BITS is derived by the modules that need it",
        "// (this package stays free of other package imports so it compiles standalone).",
        "package precision_config_pkg;",
        f"  localparam int BASE_HBF1_W   = {base['hbf1']};",
        f"  localparam int BASE_HBF2_W   = {base['hbf2']};",
        f"  localparam int BASE_HBF3_W   = {base['hbf3']};",
        f"  localparam int BASE_CIC_IN_W = {base['cic_in']};",
        f"  localparam int BASE_CORDIC_W = {base['cordic']};",
        f"  localparam int BASE_ANG_W    = {base['ang']};",
        f"  localparam int BASE_ITER     = {base['iter']};",
    ]
    tail = [
        "  // Derived widths",
        f"  localparam int CIC_EXTRA_BITS = {CIC_EXTRA_BITS};",
        "  localparam int BASE_CIC_W = BASE_CIC_IN_W + CIC_EXTRA_BITS;",
        "  localparam int OPT_CIC_W  = OPT_CIC_IN_W + CIC_EXTRA_BITS;",
        "  function automatic int cic_w_of(input int cic_in_w);",
        "    return cic_in_w + CIC_EXTRA_BITS;",
        "  endfunction",
        f"  localparam int W_MIN = {W_MIN};",
        f"  localparam int W_MAX = {W_MAX};",
        "endpackage",
        "",
        "`ifndef SYNTHESIS",
        "// Simulation-only elaboration self-check. It also gives iverilog a top-level module when the",
        "// package is compiled on its own (iverilog refuses a compilation unit without any root module).",
        "module precision_config_pkg_check;",
        "  import precision_config_pkg::*;",
        "  initial begin",
        "    if (OPT_HBF1_W < W_MIN || OPT_HBF1_W > W_MAX || OPT_HBF2_W < W_MIN || OPT_HBF2_W > W_MAX ||",
        "        OPT_HBF3_W < W_MIN || OPT_HBF3_W > W_MAX || OPT_CIC_IN_W < W_MIN || OPT_CIC_IN_W > W_MAX ||",
        "        OPT_CORDIC_W < W_MIN || OPT_CORDIC_W > W_MAX || OPT_ANG_W < W_MIN || OPT_ANG_W > W_MAX)",
        "      $fatal(1, \"precision_config_pkg: an OPT_* width is outside %0d..%0d\", W_MIN, W_MAX);",
        "    if (CFG_HASH.len() != 40)",
        "      $fatal(1, \"precision_config_pkg: CFG_HASH must be a 40-character sha1\");",
        "  end",
        "endmodule",
        "`endif",
        "",
    ]
    return "\n".join(head + _render_opt_block(opt) + tail)


def write_opt_block(updates: dict[str, int], path: str = PRECISION_CONFIG_SV) -> dict[str, int]:
    """Read-modify-write the GENERATED block (all OPT_* + CFG_HASH). Single writer (D1).

    `updates` maps profile keys (hbf1, ..., ang, lut_addr_w, iter_h) to new
    values; keys not given keep their current value. If the package does not
    exist yet it is created with OPT = BASE and the hybrid point 8/8.
    Returns the OPT dict that was written.
    """
    if os.path.exists(path):
        opt = dict(read_profiles(path)["OPT"])
    else:
        opt = dict(OPT_PROFILE_INITIAL)
    for k, v in updates.items():
        if k not in OPT_KEYS:
            raise ValueError(f"unknown OPT key '{k}' (allowed: {OPT_KEYS})")
        opt[k] = int(v)
    validate_opt(opt)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if os.path.exists(path):
        with open(path) as fh:
            lines = fh.read().split("\n")
        try:
            b = lines.index(GEN_BEGIN)
            e = lines.index(GEN_END)
        except ValueError as exc:
            raise ValueError(f"{path}: GENERATED markers missing") from exc
        new_lines = lines[:b] + _render_opt_block(opt) + lines[e + 1:]
        text = "\n".join(new_lines)
    else:
        text = _render_precision_config(opt)
    with open(path, "w") as fh:
        fh.write(text)
    return opt


def current_opt() -> dict[str, int]:
    return read_profiles()["OPT"]


def profile_cfg(profile: str, cordic: str, L: int | None = None, qp: int | None = None,
                mode: int = 3) -> dict[str, Any]:
    """run_chain cfg dict (design 6.2) for a (profile, cordic) pair."""
    prof = read_profiles()
    if profile == "base":
        p = prof["BASE"]
        widths = {k: p[k] for k in PROFILE_KEYS}
    else:
        p = prof["OPT"]
        widths = {k: p[k] for k in PROFILE_KEYS}
    cfg: dict[str, Any] = dict(widths)
    cfg["iter"] = prof["BASE"]["iter"]
    cfg["hybrid"] = cordic == "hybrid"
    cfg["lut_addr_w"] = prof["OPT"]["lut_addr_w"]
    cfg["iter_h"] = prof["OPT"]["iter_h"]
    if L is not None:
        cfg["L"] = L
    if qp is not None:
        cfg["quality_profile"] = qp
    cfg["mode"] = mode
    cfg["n_levels"] = N_LEVELS
    cfg["rounding"] = RTL_ROUNDING
    cfg["overflow"] = RTL_OVERFLOW
    return cfg


# --------------------------------------------------------------------------
# EVM floor (D7): lazily read, never hard-coded
# --------------------------------------------------------------------------
_EVM_FLOOR_CACHE: dict[tuple[int, int], dict[str, float]] | None = None


def _load_evm_floor() -> dict[tuple[int, int], dict[str, float]]:
    global _EVM_FLOOR_CACHE
    if _EVM_FLOOR_CACHE is None:
        if not os.path.exists(EVM_FLOOR_CSV):
            raise FileNotFoundError("run python -m python.metrics.metrics --floor")
        import csv
        table: dict[tuple[int, int], dict[str, float]] = {}
        with open(EVM_FLOOR_CSV) as fh:
            rows = [r for r in fh if not r.startswith("#")]
        for row in csv.DictReader(rows):
            key = (int(row["bw_sel"]), int(row["L"]))
            table[key] = {k: float(v) for k, v in row.items() if k not in ("bw_sel", "L")}
        _EVM_FLOOR_CACHE = table
    return _EVM_FLOOR_CACHE


def evm_floor(bw_sel: int, L: int) -> float:
    """Float-chain EVM floor (%) for (bw_sel, L); L=0 gives the no-chain floor."""
    bw = 2 if bw_sel == 3 else bw_sel
    table = _load_evm_floor()
    row = table[(bw, L)]
    return row["floor_nochain_pct"] if L == 0 else row["floor_floatchain_pct"]


def evm_floor_row(bw_sel: int, L: int) -> dict[str, float]:
    bw = 2 if bw_sel == 3 else bw_sel
    return _load_evm_floor()[(bw, L)]


def reset_evm_floor_cache() -> None:
    global _EVM_FLOOR_CACHE
    _EVM_FLOOR_CACHE = None


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------
def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="project configuration helpers")
    ap.add_argument("--init", action="store_true",
                    help="create rtl/precision/precision_config.sv (OPT = BASE, hybrid 8/8) if missing")
    ap.add_argument("--hash", action="store_true", help="print the current cfg_hash")
    ap.add_argument("--cases", action="store_true", help="print the 45-case regression list")
    ap.add_argument("--parse", metavar="CASE", help="parse a case name")
    a = ap.parse_args(argv)
    if a.init:
        if os.path.exists(PRECISION_CONFIG_SV):
            print(f"exists: {PRECISION_CONFIG_SV}")
        else:
            write_opt_block({})
            print(f"wrote {PRECISION_CONFIG_SV}")
    if a.hash:
        print(cfg_hash())
    if a.cases:
        for c in REGRESSION_CASES:
            print(f"{c['group']:3s} {c['wrapper']:28s} {c['case']}")
    if a.parse:
        print(json.dumps(parse_case_or_exit(a.parse), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))
