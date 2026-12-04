"""Hex-file exchange format and stage packings shared by the golden exporter
(fixed_point_model.py) and the comparator (compare_rtl.py); design 10.1.

Words are unsigned two's-complement images of the declared width, one per line,
written like `$fwrite(fd, "%0h\\n", word)` (no zero padding) and parsed with
`int(line, 16) & ((1 << width) - 1)`. Multi-field words are packed MSB-first in
the order listed in the packing table. Lines that are empty or start with `//`
are ignored on read.
"""
from __future__ import annotations

import os
from typing import Iterable

import numpy as np

# field types: signed (two's complement), unsigned, angle (BAM, differenced modulo 2^width)
SIGNED, UNSIGNED, ANGLE = "signed", "unsigned", "angle"


def field(name: str, width: int, kind: str) -> dict:
    return {"name": name, "width": int(width), "type": kind}


def iq_packing(w: int) -> list[dict]:
    return [field("i", w, SIGNED), field("q", w, SIGNED)]


def polar_packing(w: int, ang_w: int, mag_name: str = "mag", ang_name: str = "phase") -> list[dict]:
    return [field(mag_name, w, UNSIGNED), field(ang_name, ang_w, ANGLE)]


def scs_packing() -> list[dict]:
    """44-bit {amp7, phase7, theta7, phase1_7, phase2_7, level3, 6'b0}."""
    return [field("amp7", 7, UNSIGNED), field("phase7", 7, ANGLE), field("theta7", 7, ANGLE),
            field("phase1_7", 7, ANGLE), field("phase2_7", 7, ANGLE), field("level3", 3, UNSIGNED),
            field("pad6", 6, UNSIGNED)]


def packing_width(packing: list[dict]) -> int:
    return sum(int(f["width"]) for f in packing)


def pack_fields(packing: list[dict], values: dict) -> np.ndarray:
    """Pack named int64 arrays into unsigned int64 words (total width <= 63)."""
    total = packing_width(packing)
    if total > 63:
        raise ValueError(f"packing of {total} bits does not fit int64")
    word = None
    shift = total
    for f in packing:
        w = int(f["width"])
        shift -= w
        v = np.asarray(values[f["name"]], dtype=np.int64) & np.int64((1 << w) - 1)
        part = np.left_shift(v, shift)
        word = part if word is None else (word | part)
    return word


def unpack_fields(packing: list[dict], words: np.ndarray) -> dict:
    """Unsigned int64 words -> {name: int64 array}; signed fields are sign-extended."""
    total = packing_width(packing)
    words = np.asarray(words, dtype=np.int64)
    out = {}
    shift = total
    for f in packing:
        w = int(f["width"])
        shift -= w
        v = np.right_shift(words, shift) & np.int64((1 << w) - 1)
        if f["type"] == SIGNED:
            v = np.where(v & np.int64(1 << (w - 1)), v - np.int64(1 << w), v)
        out[f["name"]] = v
    return out


def write_hex(path: str, words, width: int, comments: Iterable[str] = ()) -> int:
    """Write words (ints, masked to `width`) one per line; returns the line count."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    mask = (1 << int(width)) - 1
    if isinstance(words, np.ndarray) and width <= 63:
        vals = (words.astype(np.int64) & np.int64(mask)).tolist()
    else:
        vals = [int(w) & mask for w in words]
    with open(path, "w") as fh:
        for c in comments:
            fh.write(f"// {c}\n")
        if vals:
            fh.write("\n".join(format(v, "x") for v in vals))
            fh.write("\n")
    return len(vals)


def read_hex(path: str, width: int):
    """Read unsigned words masked to `width`. Returns an int64 array (width <= 63) or a list of ints."""
    mask = (1 << int(width)) - 1
    vals = []
    with open(path) as fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s or s.startswith("//"):
                continue
            try:
                vals.append(int(s, 16) & mask)
            except ValueError as exc:
                raise ValueError(f"{path}:{ln}: malformed hex '{s}'") from exc
    if width <= 63:
        return np.array(vals, dtype=np.int64)
    return vals


def count_lines(path: str) -> int:
    n = 0
    with open(path) as fh:
        for line in fh:
            s = line.strip()
            if s and not s.startswith("//"):
                n += 1
    return n


def plusargs_line(fields: dict) -> str:
    """One line '+CASE=.. +N_IN=.. ...' in the fixed key order of plan D2."""
    order = ("CASE", "N_IN", "N_OUT", "MODE", "MOD_SEL", "BW_SEL", "QP", "INTERP_SEL", "EXP_SEL", "EXP_FB")
    return " ".join(f"+{k}={fields[k]}" for k in order)


def parse_plusargs(line: str) -> dict:
    out = {}
    for tok in line.strip().split():
        if not tok.startswith("+") or "=" not in tok:
            raise ValueError(f"malformed plusarg token '{tok}'")
        k, v = tok[1:].split("=", 1)
        out[k] = v
    return out


def plusargs_from_meta(meta: dict) -> dict:
    """The plusargs fields implied by a meta.json (what meta.plusargs must contain)."""
    return {"CASE": meta["case"], "N_IN": int(meta["N_in"]), "N_OUT": int(meta["N_out"]), "MODE": int(meta["mode"]),
            "MOD_SEL": int(meta["mod_sel"]), "BW_SEL": int(meta["bw_sel"]), "QP": int(meta["qp"]),
            "INTERP_SEL": int(meta["interp_sel"]), "EXP_SEL": int(meta["expected_interp_sel"]),
            "EXP_FB": int(meta["expected_sel_fallback"])}
