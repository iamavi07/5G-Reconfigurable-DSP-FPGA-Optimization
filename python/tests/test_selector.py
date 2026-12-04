"""InterpolationSelector exactness on synthetic tables and --derive-profiles gates (design 7.1, 7.2, 9.4)."""
import os
import re
import tempfile

import numpy as np
import pytest

from python import config as C
from python.adaptive import interpolation_selector as S


def _table(fn):
    """fn(mod, bw, isel) -> (evm_pct, aclr_db); returns rows + header in the CSV schema."""
    rows = []
    for m in range(4):
        for b in range(3):
            for s in range(4):
                e, a = fn(m, b, s)
                rows.append({"mod_sel": m, "bw_sel": b, "interp_sel": s, "L": C.INTERP_MAP[s], "mode": 3,
                             "evm_pct": e, "evm_floor_pct": 0.0, "aclr_db": a, "evm_x100": S.to_x100(e),
                             "aclr_x10": S.to_x10(a), "d_total": 0.0, "d_frac": 0.0, "delta": 0, "n_sym": 512, "seed": 1})
    header = {"cfg_hash": "x" * 40, "profile_source": "guard"}
    return rows, header


def test_select_guard_logic():
    def fn(m, b, s):
        # EVM 10/6/3/2 %, ACLR -28/-32/-42/-50 dB independent of (m, b), except (3, 2) which is bad everywhere
        e = [10.0, 6.0, 3.0, 2.0][s] + (20.0 if (m, b) == (3, 2) else 0.0)
        a = [-28.0, -32.0, -42.0, -50.0][s]
        return e, a
    rows, hdr = _table(fn)
    sel = S.InterpolationSelector.from_rows(rows, hdr)
    assert sel.evm_tgt_x100[:3] == [1250, 800, 350] and sel.aclr_tgt_x10[:3] == [-250, -300, -400]
    assert sel.select(0, 0, 0) == (0, 0)       # 10 % <= 12.5, -28 <= -25
    assert sel.select(0, 0, 1) == (1, 0)       # needs <= 8 % and <= -30
    assert sel.select(0, 0, 2) == (2, 0)       # needs <= 3.5 % and <= -40
    assert sel.select(0, 0, 3) == (3, 0)       # profile 3 forced, no fallback
    assert sel.select(3, 2, 0) == (3, 1)       # nothing satisfies -> L = 32 with fallback
    assert sel.select(3, 2, 3) == (3, 0)
    assert sel.select(0, 3, 1) == sel.select(0, 2, 1)   # bw_sel 3 copies 2
    with pytest.raises(ValueError):
        sel.select(4, 0, 0)


def test_negative_aclr_signed_compare_and_boundary_rounding():
    def fn(m, b, s):
        # ACLR boundary: -29.96 dB rounds to -300 (passes <= -300); -29.94 rounds to -299 (fails)
        a = [-20.0, -29.96, -29.94, -60.0][s]
        e = [1.0, 1.0, 1.0, 1.0][s]
        if s == 2:
            e = 7.996   # rounds to 800 -> passes profile 1's 800
        return e, a
    rows, hdr = _table(fn)
    sel = S.InterpolationSelector.from_rows(rows, hdr)
    assert sel.entry(0, 0, 1) == (100, -300) and sel.entry(0, 0, 2) == (800, -299)
    assert sel.select(0, 0, 1) == (1, 0)
    # a table where entry 1 is just past the boundary: -29.94 -> -299 > -300 fails, entry 2 passes
    rows2, _ = _table(lambda m, b, s: (1.0, [-20.0, -29.94, -31.0, -60.0][s]))
    sel2 = S.InterpolationSelector.from_rows(rows2, hdr)
    assert sel2.select(0, 0, 1) == (2, 0)
    # unsigned compare would have been wrong: -299 as u16 (65237) vs -300 (65236)
    assert (S._s16(-299) <= S._s16(-300)) is False and ((-299 & 0xFFFF) <= (-300 & 0xFFFF)) is False
    assert S._s16(-300) <= S._s16(-299)


def test_derive_profiles_flat_table_is_degenerate():
    rows, hdr = _table(lambda m, b, s: (1.0, -50.0))
    with pytest.raises(RuntimeError, match="degenerate"):
        S.apply_derived(rows, hdr)
    # the 48-entry decision set would contain {0, 3} and mask the collapse
    sel = S.InterpolationSelector.from_rows(rows, hdr)
    assert {v[0] for v in sel.decisions().values()} == {0, 3}
    d, r = sel.degenerate_check()
    assert d == {0} and r == {0}


def test_derive_profiles_monotonic_table():
    ref = {4: (0.46, -45.5), 8: (0.33, -48.4), 16: (0.26, -51.3), 32: (0.22, -53.9)}

    def fn(m, b, s):
        L = C.INTERP_MAP[s]
        e, a = ref[L]
        scale = 1.0 - 0.1 * (2 - b) - 0.05 * (2 - m)   # easier configurations are better than the reference
        return e * scale, a - (2 - b) * 2.0
    rows, hdr = _table(fn)
    hdr2, sel, d = S.apply_derived(rows, hdr)
    for p, Lp in enumerate((4, 8, 16)):
        e_exp = min(C.EVM_GUARD_PCT[p], np.sqrt(ref[Lp][0] * ref[2 * Lp][0]))
        a_exp = min(C.ACLR_GUARD_DB[p], 0.5 * (ref[Lp][1] + ref[2 * Lp][1]))
        assert sel.evm_tgt_x100[p] == round(100 * e_exp) and d["evm_tgt_x100"][p] == round(100 * e_exp)
        assert sel.aclr_tgt_x10[p] == round(10 * a_exp)
    assert hdr2["profile_source"] == "derived" and d["monotonic"]
    dset, rset = sel.degenerate_check()
    assert len(dset) >= 2 and rset == {1, 2, 3}
    assert [sel.select(2, 2, p)[0] for p in range(4)] == [1, 2, 3, 3]
    # guard cap applies: a huge midpoint is capped to the guard integers
    rows_big, _ = _table(lambda m, b, s: (50.0 - s, -10.0 - s))
    with pytest.raises(RuntimeError):
        S.apply_derived(rows_big, hdr)       # all fail the guards -> fallback 3 everywhere -> degenerate
    dd = S.derive_targets(rows_big)
    assert dd["evm_tgt_x100"][:3] == [1250, 800, 350] and dd["aclr_tgt_x10"][:3] == [-250, -300, -400]


def test_csv_roundtrip_and_emit(tmp_path):
    rows, hdr = _table(lambda m, b, s: (0.5 - 0.1 * s, -45.0 - 3 * s))
    hdr["cfg_hash"] = C.cfg_hash()
    p = tmp_path / "interp_table.csv"
    S.write_table(rows, hdr, str(p))
    rows2, hdr2 = S.read_table(str(p))
    assert hdr2["cfg_hash"] == C.cfg_hash() and len(rows2) == 48
    sel = S.InterpolationSelector.load(str(p), check_hash=True)
    pkg = tmp_path / "pkg.sv"
    S.emit(sel, hdr2, str(pkg), str(tmp_path / "sel"))
    txt = pkg.read_text()
    assert f"// cfg_hash = {C.cfg_hash()}" in txt and "profile_source=guard" in txt
    m = re.search(r"EVM_X100_TBL = 1024'h([0-9a-f]{256});", txt)
    assert m
    tbl = int(m.group(1), 16)
    assert (tbl >> (16 * S.rom_index(1, 2, 3))) & 0xFFFF == S.to_x100(0.2)
    m = re.search(r"ACLR_X10_TBL = 1024'h([0-9a-f]{256});", txt)
    assert S._s16((int(m.group(1), 16) >> (16 * S.rom_index(0, 0, 1))) & 0xFFFF) == -480
    dec = (tmp_path / "sel" / "decisions.hex").read_text().split()
    assert len(dec) == 48 and all(0 <= int(v, 16) < 8 for v in dec)
    assert int(dec[S.decision_index(0, 0, 3)], 16) == (3 << 1)
    hdr2["cfg_hash"] = "0" * 40
    with pytest.raises(ValueError, match="cfg_hash"):
        S.InterpolationSelector.from_rows(rows2, hdr2, check_hash=True)


def test_emit_preserves_derived_profile_at_same_hash(tmp_path, monkeypatch):
    """`--emit` (as run by gen_all) must not downgrade a derived-target table at an unchanged cfg_hash to guard
    targets (integration seam: the goldens / regression are built against the derived decisions)."""
    ref = {4: (0.46, -45.5), 8: (0.33, -48.4), 16: (0.26, -51.3), 32: (0.22, -53.9)}

    def fn(m, b, s):
        L = C.INTERP_MAP[s]
        e, a = ref[L]
        return e * (1.0 - 0.1 * (2 - b) - 0.05 * (2 - m)), a - (2 - b) * 2.0
    rows, hdr = _table(fn)
    hdr["cfg_hash"] = C.cfg_hash()
    derived_hdr, _, _ = S.apply_derived(rows, hdr)
    p = tmp_path / "interp_table.csv"
    S.write_table(rows, derived_hdr, str(p))
    emitted = {}
    monkeypatch.setattr(S, "characterize", lambda n_sym, seed: (rows, dict(hdr)))
    monkeypatch.setattr(S, "emit", lambda sel, header, pkg_path=None, sel_dir=None: emitted.update(sel=sel, hdr=header))
    # default: derived preserved
    assert S._main(["--emit", "--csv", str(p), "--pkg", str(tmp_path / "pkg.sv")]) == 0
    assert emitted["sel"].profile_source == "derived" and S.read_table(str(p))[1]["profile_source"] == "derived"
    assert emitted["sel"].evm_tgt_x100 == [int(v) for v in derived_hdr["evm_tgt_x100"].split("/")]
    # explicit override: guard
    assert S._main(["--emit", "--guard-targets", "--csv", str(p), "--pkg", str(tmp_path / "pkg.sv")]) == 0
    assert emitted["sel"].profile_source == "guard" and S.read_table(str(p))[1]["profile_source"] == "guard"
    # a guard table stays guard (no derivation is forced on a fresh profile)
    assert S._main(["--emit", "--csv", str(p), "--pkg", str(tmp_path / "pkg.sv")]) == 0
    assert emitted["sel"].profile_source == "guard"
    # a derived table at a DIFFERENT hash is re-characterized at guard targets (D1)
    stale = dict(derived_hdr)
    stale["cfg_hash"] = "0" * 40
    S.write_table(rows, stale, str(p))
    assert S._main(["--emit", "--csv", str(p), "--pkg", str(tmp_path / "pkg.sv")]) == 0
    assert emitted["sel"].profile_source == "guard"


def test_current_table_consistent():
    """The shipped interp_table.csv / package carry the current hash and reproduce the selector decisions."""
    sel = S.InterpolationSelector.load(check_hash=True)
    dec = sel.decisions()
    path = os.path.join(C.DATA_PY_DIR, "selector", "decisions.hex")
    if os.path.exists(path):
        lines = open(path).read().split()
        for (m, b, q), (s, f) in dec.items():
            assert int(lines[S.decision_index(m, b, q)], 16) == (s << 1) | f
