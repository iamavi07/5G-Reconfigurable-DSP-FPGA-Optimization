"""Documentation consistency checker (plan item 34, FEAT-005). Exit 1 on any violation.

    .venv/bin/python -m python.verify.check_docs [--verbose]

(a) CODE_MAP coverage: every file under python/, rtl/, tb/, quartus/ (excluding __pycache__, .pyc,
    .DS_Store, build artefacts) appears as a path in docs/CODE_MAP.md, and every path listed in
    docs/CODE_MAP.md exists. Generated families (rtl/top/dsp_top_exp_hybrid_*.sv, ..._prec_*.sv and
    their quartus/*.qsf) may be covered by one row whose path is the family pattern.
(b) Numbers of docs/results_summary.md: every numeric token in the document is either the literal
    `TBM`, a structural integer (|n| <= 128: table indices, bit widths, L values, section numbers,
    counts), a power of two up to 2^16, a constant of python/config.py (N_SYM, seed, RRC parameters,
    guards, margins), or present -- with formatting tolerance (rounding to the token's number of
    decimals) -- in some cell / header value of results/tables/*.csv or results/tables/*.json or in the
    regression summaries of results/reports/*.md that the document copies. Hex hashes, dates, times
    and file names are skipped by the tokenizer.
(c) No invented FPGA numbers: in docs/PROJECT_GUIDE.md and README.md every markdown table column whose
    header names an FPGA metric (ALM, register, DSP, M10K/memory, Fmax, power/mW, slack) holds only
    `TBM` or non-numeric text, and no prose line contains "<number> ALM(s)".
"""
from __future__ import annotations

import argparse
import csv
import glob
import json
import os
import re
import sys

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from python import config as C  # noqa: E402

CODE_DIRS = ("python", "rtl", "tb", "quartus")
CODE_MAP = C.root_path("docs", "CODE_MAP.md")
RESULTS_MD = C.root_path("docs", "results_summary.md")
FPGA_DOCS = (C.root_path("docs", "PROJECT_GUIDE.md"), C.root_path("README.md"), C.root_path("docs", "architecture.md"))
SKIP_NAMES = {"__pycache__", ".DS_Store", ".pytest_cache"}
SKIP_EXT = {".pyc", ".vvp", ".vcd"}
FPGA_HEADER_RE = re.compile(r"\b(alms?|registers?|dsp|m10k|memory|fmax|power|mw|slack)\b", re.I)
PROSE_FPGA_RE = re.compile(r"\b\d[\d,]*(\.\d+)?\s*(ALMs?|M10K blocks?|DSP blocks?)\b")
# first cell of a row-oriented comparison table that names an FPGA metric (the spec-44 final table)
FPGA_ROW_RE = re.compile(r"^\s*\**(alms?|logic utilization|registers?|dsp blocks?|memory|m10k|fmax|power|static power|dynamic power|total power|setup slack)\b", re.I)
NUM_RE = re.compile(r"(?<![\w.\-])[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?(?![\w.])")


# ------------------------------------------------------------------------------------------------ (a)
def tree_files() -> list[str]:
    out = []
    for d in CODE_DIRS:
        for dp, dns, fns in os.walk(C.root_path(d)):
            dns[:] = [x for x in dns if x not in SKIP_NAMES]
            for fn in fns:
                if fn in SKIP_NAMES or os.path.splitext(fn)[1] in SKIP_EXT:
                    continue
                out.append(os.path.relpath(os.path.join(dp, fn), C.PROJECT_ROOT))
    return sorted(out)


def code_map_paths() -> list[str]:
    paths = []
    with open(CODE_MAP) as fh:
        for line in fh:
            if not line.startswith("|"):
                continue
            cell = line.strip().strip("|").split("|")[0].strip().strip("`")
            if cell and cell not in ("path", "---") and not cell.startswith("-") and "/" in cell:
                paths.append(cell)
    return paths


def path_covered(path: str, entries: list[str]) -> bool:
    for e in entries:
        if e == path:
            return True
        if "*" in e or "<" in e:
            pat = re.escape(e).replace(r"\*", "[^/]*")
            pat = re.sub(r"\\<[^>]*\\>", "[^/]*", pat)
            if re.fullmatch(pat, path):
                return True
    return False


def check_code_map(verbose: bool) -> list[str]:
    errs = []
    if not os.path.exists(CODE_MAP):
        return [f"(a) {os.path.relpath(CODE_MAP, C.PROJECT_ROOT)} missing"]
    files = tree_files()
    entries = code_map_paths()
    for f in files:
        if not path_covered(f, entries):
            errs.append(f"(a) not in CODE_MAP.md: {f}")
    for e in entries:
        if "*" in e or "<" in e:
            if not any(path_covered(f, [e]) for f in files):
                errs.append(f"(a) CODE_MAP.md pattern matches no file: {e}")
        elif not os.path.exists(C.root_path(e)):
            errs.append(f"(a) CODE_MAP.md lists a file that does not exist: {e}")
    if verbose:
        print(f"(a) {len(files)} files in the tree, {len(entries)} CODE_MAP rows")
    return errs


# ------------------------------------------------------------------------------------------------ (b)
def _add_number_tokens(pool: set[str], text: str) -> None:
    for m in NUM_RE.finditer(text):
        pool.add(m.group(0))


def number_pool() -> set[str]:
    pool: set[str] = set()
    for p in glob.glob(os.path.join(C.TABLES_DIR, "*.csv")):
        with open(p) as fh:
            for line in fh:
                _add_number_tokens(pool, line)
    for p in glob.glob(os.path.join(C.TABLES_DIR, "*.json")):
        with open(p) as fh:
            _add_number_tokens(pool, fh.read())
    for p in glob.glob(os.path.join(C.REPORTS_DIR, "*.md")):           # regression summaries copied verbatim
        with open(p) as fh:
            _add_number_tokens(pool, fh.read())
    consts = [C.N_SYM, C.SWEEP_N_SYM, C.SEED, C.RRC_SPAN, C.RRC_ALPHA, C.PEAK_NORM, C.P_IN, C.L_MAX, C.M_EVM, C.M_ACLR,
              C.N_LEVELS, C.CIC_N, C.CIC_R_MAX, C.COEF_W, C.HBF_DESIGN_BW_OVER_FIN, C.ACOS_GATE_RAD, *C.EVM_GUARD_PCT,
              *C.ACLR_GUARD_DB, *C.HBF_NTAPS]
    for c in consts:
        pool.add(str(c))
        if isinstance(c, float):
            pool.add(f"{c:g}")
    return pool


def _pool_values(pool: set[str]) -> list[float]:
    """Numeric pool incl. the rad -> mrad unit scaling the summary applies to the error columns."""
    vals = []
    for t in pool:
        try:
            v = float(t)
        except ValueError:
            continue
        vals.append(v)
        if "e" in t.lower() or ("." in t and abs(v) < 1):
            vals.append(v * 1e3)
    return vals


def token_ok(tok: str, pool: set[str], pool_vals: list[float]) -> bool:
    if tok in pool:
        return True
    try:
        v = float(tok)
    except ValueError:
        return False
    if re.fullmatch(r"[-+]?\d+", tok):
        n = int(tok)
        if abs(n) <= 128 or (n > 0 and n & (n - 1) == 0 and n <= 65536):
            return True
    nd = len(tok.split(".")[1]) if "." in tok and "e" not in tok.lower() else 0
    for pv in pool_vals:
        if abs(round(pv, nd) - v) < 10 ** (-nd) / 2 + 1e-12:
            return True
        if nd == 0 and abs(pv - v) < 0.5 + 1e-12:          # integer token of a float cell (e.g. 1296.9 -> 1297)
            return True
    return False


def doc_tokens(text: str) -> list[tuple[int, str]]:
    toks = []
    for ln, line in enumerate(text.splitlines(), 1):
        s = re.sub(r"`[0-9a-f]{20,}`|\b[0-9a-f]{20,}\b", " ", line)           # hashes
        s = re.sub(r"\b\d{4}-\d{2}-\d{2}\b|\b\d{2}:\d{2}:\d{2}\b", " ", s)   # dates / times
        s = re.sub(r"0x[0-9A-Fa-f]+", " ", s)                                  # hex literals (seed)
        s = re.sub(r"\b(design|section|sections|plan|spec|item|finding|D)\s*\d+(\.\d+)*\b", " ", s)   # cross-references
        s = re.sub(r"^#+\s*\d+(\.\d+)*\.?", " ", s)                              # heading numbers
        s = re.sub(r"[\w./-]+\.(csv|png|md|sv|hex|json|py|txt|tcl|qsf|qpf|sdc)\b", " ", s)   # file names
        s = re.sub(r"\b(qam\d+|bw\d+|L\d+|Q\d|m\d|_n\d+|h\d+_\d+|rep\d+_\d+_\d+|plain_\d+_\d+|Q\d\.\d+|UQ\d\.\d+|x\d+|iter_h\d+|r\d|w\d+)\b", " ", s)
        s = re.sub(r"\^-?\(?[\w\s+-]*\)?", " ", s)                              # exponents like 2^-(ITER-1)
        for m in NUM_RE.finditer(s):
            toks.append((ln, m.group(0)))
    return toks


def check_results_numbers(verbose: bool) -> list[str]:
    if not os.path.exists(RESULTS_MD):
        return [f"(b) {os.path.relpath(RESULTS_MD, C.PROJECT_ROOT)} missing"]
    pool = number_pool()
    pool_vals = _pool_values(pool)
    with open(RESULTS_MD) as fh:
        text = fh.read()
    errs = []
    n = 0
    for ln, tok in doc_tokens(text):
        n += 1
        if not token_ok(tok, pool, pool_vals):
            errs.append(f"(b) results_summary.md:{ln}: number {tok} is not in any results/tables cell")
    if verbose:
        print(f"(b) {n} numeric tokens checked against {len(pool)} pool values")
    return errs


# ------------------------------------------------------------------------------------------------ (c)
def check_fpga_numbers(verbose: bool) -> list[str]:
    errs = []
    n_tables = 0
    for doc in FPGA_DOCS:
        if not os.path.exists(doc):
            errs.append(f"(c) {os.path.relpath(doc, C.PROJECT_ROOT)} missing")
            continue
        rel = os.path.relpath(doc, C.PROJECT_ROOT)
        with open(doc) as fh:
            lines = fh.read().splitlines()
        in_code = False
        i = 0
        while i < len(lines):
            line = lines[i]
            if line.strip().startswith("```"):
                in_code = not in_code
                i += 1
                continue
            if in_code:
                i += 1
                continue
            if line.startswith("|") and i + 1 < len(lines) and re.match(r"^\|[\s:|-]+\|$", lines[i + 1].strip()):
                header = [c.strip() for c in line.strip().strip("|").split("|")]
                fpga_cols = [k for k, h in enumerate(header) if FPGA_HEADER_RE.search(h) and not re.search(r"latency|cycles|clk", h, re.I)]
                j = i + 2
                fpga_rows = 0
                while j < len(lines) and lines[j].startswith("|"):
                    cells = [c.strip() for c in lines[j].strip().strip("|").split("|")]
                    # column-oriented table: FPGA metric named in the header
                    check = list(fpga_cols)
                    # row-oriented table (the final comparison table): FPGA metric named in the first cell
                    if cells and FPGA_ROW_RE.match(cells[0]):
                        check += list(range(1, len(cells)))
                        fpga_rows += 1
                    for k in check:
                        if k < len(cells) and cells[k] != "TBM" and re.search(r"\d", cells[k]) and "TBM" not in cells[k]:
                            # a number in an FPGA cell is a violation unless the cell is clearly not a result
                            if not re.search(r"target|constraint|not run|design|nominal|cost proxy|proxy|by construction", cells[k], re.I):
                                errs.append(f"(c) {rel}:{j + 1}: numeric FPGA cell '{cells[k]}' in row '{cells[0]}' / column '{header[k] if k < len(header) else k}'")
                    j += 1
                if fpga_cols or fpga_rows:
                    n_tables += 1
                i = j
                continue
            if PROSE_FPGA_RE.search(line):
                errs.append(f"(c) {rel}:{i + 1}: prose names a number of ALMs / DSP blocks / M10K blocks: {line.strip()[:80]}")
            i += 1
    if verbose:
        print(f"(c) {n_tables} tables with FPGA columns inspected")
    return errs


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="documentation consistency checks (CODE_MAP coverage, traceable numbers, no invented FPGA numbers)")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    errs = check_code_map(a.verbose) + check_results_numbers(a.verbose) + check_fpga_numbers(a.verbose)
    for e in errs:
        print(e)
    print(f"check_docs: {'OK' if not errs else str(len(errs)) + ' violation(s)'}")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
