"""Precision sweep logic on synthetic oracles (design 6.3, plan D4/D5)."""
import json
import os

import pytest

from python import config as C
from python.cordic.acos_reference import acos_constants
from python.fixed_point import precision_sweep as P

BASE = {k: 16 for k in C.SWEEP_KEYS}


def _oracle(fn):
    """fn(widths) -> worst-case EVM multiplier; returns the evaluator over SWEEP_SET."""
    def ev(widths):
        f = fn(widths)
        return [(0.3 * f, -50.0) for _ in C.SWEEP_SET]
    return ev


def test_refusals():
    acos = acos_constants()
    r = P.Refusals(acos["gate_ok"], i0=5, iter_h=8, base=BASE)
    assert r.ang_min == 14
    assert r.reason("cordic", 11, BASE).startswith("ACOS_GATE_OK")
    assert r.reason("cordic", 10, BASE) is None and r.reason("cordic", 12, BASE) is None
    assert r.reason("ang", 13, BASE).startswith("ang<")
    assert r.reason("ang", 10, BASE).startswith("ACOS_GATE_OK")
    assert r.reason("ang", 14, BASE) is None and r.reason("hbf1", 8, BASE) is None


def test_accept_rule():
    base = [(0.30, -50.0)] * 6
    assert P.accept([(0.31, -49.6)] * 6, base)
    assert not P.accept([(0.316, -50.0)] * 6, base)        # > 5 % worse
    assert not P.accept([(0.30, -49.4)] * 6, base)         # > 0.5 dB worse
    assert not P.accept([(0.30, -29.0)] * 6, [(0.3, -28.0)] * 6)   # absolute guard -30 dB
    assert not P.accept([(9.0, -50.0)] * 6, [(9.0, -50.0)] * 6)    # absolute guard 8 %


def test_backoff_terminates_at_base_on_always_fail_oracle():
    acos = acos_constants()
    refusals = P.Refusals(acos["gate_ok"], 5, 8, BASE)
    # Stateful oracle: during the one-at-a-time phase every width is accepted (tiny degradation that grows
    # with the pruning depth); in the joint phase everything except BASE fails ("always-fail" joint).
    n_probe = 1 + 4 * 9 + 6 + 3        # base + hbf1/2/3/cic_in (9 widths) + cordic (16,15,14,13,12,10) + ang (16,15,14)
    calls = {"n": 0}

    def fn(widths):
        calls["n"] += 1
        worst = max(16 - widths[k] for k in C.SWEEP_KEYS)
        if calls["n"] <= n_probe:
            return 1.0 + 0.001 * worst
        return 1.0 if widths == BASE else 10.0
    res = P.sweep(_oracle(fn), refusals, BASE, verbose=False)
    assert calls["n"] > n_probe
    assert res["selected"] == {"hbf1": 8, "hbf2": 8, "hbf3": 8, "cic_in": 8, "cordic": 10, "ang": 14}
    assert res["joint"] == BASE
    assert res["trail"][-1]["accepted"] and all(not t["accepted"] for t in res["trail"][:-1])
    raises = [t["raise"] for t in res["trail"] if "raise" in t]
    assert raises, "the back-off must have raised widths"
    # refused widths are skipped when raising (cordic 10 -> 12 skips the gate-failed 11)
    cordic_raises = [r for r in raises if r["key"] == "cordic"]
    assert all(r["to"] != 11 for r in cordic_raises)
    # ties fall back to the fixed order cic_in, hbf3, hbf2, hbf1, cordic, ang when degradations are equal
    first = raises[0]
    assert first["key"] in C.SWEEP_KEYS


def test_backoff_picks_largest_degradation_and_accepts():
    acos = acos_constants()
    refusals = P.Refusals(acos["gate_ok"], 5, 8, BASE)
    def fn(widths):
        # hbf1 is the sensitive key; joint is accepted once hbf1 >= 14
        pen = {"hbf1": 0.02, "hbf2": 0.002, "hbf3": 0.002, "cic_in": 0.002, "cordic": 0.002, "ang": 0.002}
        f = 1.0 + sum(pen[k] * (16 - widths[k]) for k in C.SWEEP_KEYS)
        return f
    res = P.sweep(_oracle(fn), refusals, BASE, verbose=False)
    assert res["selected"]["hbf1"] == 14          # single-key: 1 + 0.02*2 = 1.04 accepted, 1.06 rejected
    assert res["joint"]["hbf1"] >= 14 and res["trail"][-1]["accepted"]
    assert res["trail"][0]["cfg"] == res["selected"]
    assert res["trail"][0]["raise"]["key"] == "hbf1"


def test_write_outputs(tmp_path):
    acos = acos_constants()
    refusals = P.Refusals(acos["gate_ok"], 5, 8, BASE)
    res = P.sweep(_oracle(lambda w: 1.0), refusals, BASE, verbose=False)
    csv_p, json_p = tmp_path / "s.csv", tmp_path / "s.json"
    P.write_outputs(res, refusals, {"n_sym": 512}, str(csv_p), str(json_p))
    txt = csv_p.read_text()
    assert "# refused cordic=11 reason=ACOS_GATE_OK[(11,16)]==0" in txt
    assert "# refused ang=13 reason=ang<I0+ITER_H+1=14" in txt
    assert "# backoff step=0" in txt
    j = json.loads(json_p.read_text())
    assert j["joint"] == {k: 8 for k in ("hbf1", "hbf2", "hbf3", "cic_in")} | {"cordic": 10, "ang": 14}
    assert j["backoff_trail"][0]["accepted"]


def test_shipped_sweep_outputs_if_present():
    if not os.path.exists(P.SELECTED_JSON):
        pytest.skip("precision_selected.json not generated")
    j = json.load(open(P.SELECTED_JSON))
    for k in C.SWEEP_KEYS:
        assert 8 <= j["joint"][k] <= 16 and j["joint"][k] >= j["selected_one_at_a_time"][k]
    assert j["backoff_trail"][-1]["accepted"]
