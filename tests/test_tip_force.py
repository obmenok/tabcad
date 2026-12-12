"""Regression tests for Max Tip Force calculations (Natoli TabletCAD & TSM Manual)."""

import pytest

from core.tip_force import calculate_tip_force


def _p(shape, profile, is_mod=False, **kw):
    base = {
        "shape": shape,
        "profile": profile,
        "is_modified": is_mod,
        "W": 7.94,
        "L": 7.94,
        "Re": 3.97,
        "Rs": 0.0,
        "Dc": 0.64,
        "Land": 0.08,
        "Bev_D": 0.51,
        "Bev_A": 40.0,
        "R_edge": 6.35,
        "Blend_R": 0.38,
        "R_maj_maj": 88.9,
        "R_maj_min": 6.35,
        "R_min_maj": 12.7,
        "R_min_min": 3.81,
        "b_type": "none",
        "tip_force_steel": "S7",
        "tip_force_method": "natoli",
    }
    base.update(kw)
    return base


# All 23 golden benchmarks verified directly against Natoli TabletCAD (2026-12-12).
# Tolerance is +-1 kN to account for Natoli displaying inch inputs rounded to 2 decimal mm.
NATOLI_BENCHMARKS = [
    # 5 Round profiles
    ("round_con", 69, 0, _p("round", "concave")),
    ("round_com", 48, 0, _p("round", "compound", R_maj_maj=88.9, R_maj_min=6.35)),
    ("round_cbe", 20, 0, _p("round", "cbe", Bev_D=0.51, Bev_A=40)),
    ("round_ffre", 48, 0, _p("round", "ffre", R_edge=6.35)),
    ("round_ffbe", 16, 0, _p("round", "ffbe", Bev_A=30, Blend_R=0.38)),
    # 4 Standard Capsule profiles
    ("capsule_con", 65, 0, _p("capsule", "concave", L=19.05, Dc=1.47)),
    ("capsule_cbe", 56, 0, _p("capsule", "cbe", L=19.05, Dc=1.47, Bev_D=0.51, Bev_A=40)),
    ("capsule_ffre", 68, 0, _p("capsule", "ffre", L=19.05, Dc=1.47, R_edge=6.35)),
    ("capsule_ffbe", 44, 0, _p("capsule", "ffbe", L=19.05, Dc=1.47, Bev_A=30)),
    # 2 Modified Capsule profiles
    ("caps_mod_con", 63, 1, _p("capsule", "concave", True, L=19.05, Re=3.818, Rs=111.0316, Dc=1.47)),
    ("caps_mod_cbe", 55, 0, _p("capsule", "cbe", True, L=19.05, Re=3.818, Rs=111.0316, Dc=1.47, Bev_D=0.51, Bev_A=40)),
    # 6 Oval profiles
    ("oval_con", 50, 1, _p("oval", "concave", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42)),
    ("oval_mod", 50, 1, _p("oval", "modified_oval", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42)),
    ("oval_com", 28, 1, _p("oval", "compound", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42, R_min_min=3.81)),
    ("oval_cbe", 41, 1, _p("oval", "cbe", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42, Bev_D=0.51, Bev_A=40)),
    ("oval_ffre", 51, 0, _p("oval", "ffre", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42, R_edge=6.35)),
    ("oval_ffbe", 32, 0, _p("oval", "ffbe", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42, Bev_A=30)),
    # Bisect, Bevel Angle, Cup Depth, and D2 steel checks
    ("round_con_bisect", 55, 0, _p("round", "concave", b_type="standard")),
    ("round_ffre_bisect", 38, 1, _p("round", "ffre", R_edge=6.35, b_type="standard")),
    ("round_ffbe_30_bisect", 13, 0, _p("round", "ffbe", Bev_A=30, b_type="standard")),
    ("round_ffbe_45_bisect", 13, 0, _p("round", "ffbe", Bev_A=45, b_type="standard")),
    ("round_cbe_dc1_bisect", 16, 0, _p("round", "cbe", Dc=1.0, Bev_D=0.51, Bev_A=40, b_type="standard")),
    ("round_cbe_d2_bisect", 13, 0, _p("round", "cbe", Dc=1.0, Bev_D=0.51, Bev_A=40, b_type="standard", tip_force_steel="D2")),
]


@pytest.mark.parametrize("name,expected,tol,params", NATOLI_BENCHMARKS, ids=[c[0] for c in NATOLI_BENCHMARKS])
def test_natoli_benchmarks(name, expected, tol, params):
    res = calculate_tip_force(params)
    assert res["supported"] is True
    assert res["method"] == "natoli"
    assert abs(res["selected_force"] - expected) <= tol, (
        f"{name}: got {res['selected_force']} kN, expected {expected} +- {tol} kN"
    )


def test_tsm_manual_worked_examples():
    # TSM Manual p. 88: Capsule Concave (W=0.2812", L=0.6875", Dc=0.060", Land=0.005") -> 33.5 kN
    res_cap = calculate_tip_force(
        _p(
            "capsule",
            "concave",
            W=0.2812 * 25.4,
            L=0.6875 * 25.4,
            Dc=0.060 * 25.4,
            Land=0.005 * 25.4,
            tip_force_method="tsm",
        )
    )
    assert res_cap["method"] == "tsm"
    assert abs(res_cap["s7_force"] - 33.5) <= 1.0

    # TSM Manual Table 17/19 p. 85 & 89: 3/8" Round FFBE (Dc=0.015", Land=0.003") -> 22.0 kN
    res_ffbe = calculate_tip_force(
        _p(
            "round",
            "ffbe",
            W=0.375 * 25.4,
            Dc=0.015 * 25.4,
            Land=0.003 * 25.4,
            Bev_A=30.0,
            tip_force_method="tsm",
        )
    )
    assert res_ffbe["s7_force"] == 22

    # TSM Manual p. 85 Note 7 & p. 90: embossing/bisect does NOT reduce FFBE or FFRE rating
    res_ffbe_bis = calculate_tip_force(
        _p(
            "round",
            "ffbe",
            W=0.375 * 25.4,
            Dc=0.015 * 25.4,
            Land=0.003 * 25.4,
            Bev_A=30.0,
            b_type="standard",
            tip_force_method="tsm",
        )
    )
    assert res_ffbe_bis["s7_force"] == res_ffbe["s7_force"]

    res_ffre_no_bis = calculate_tip_force(_p("round", "ffre", R_edge=6.35, tip_force_method="tsm"))
    res_ffre_bis = calculate_tip_force(_p("round", "ffre", R_edge=6.35, b_type="standard", tip_force_method="tsm"))
    assert res_ffre_bis["s7_force"] == res_ffre_no_bis["s7_force"]

    # Concave bisect DOES reduce by 20% in TSM mode (p. 85 Note 7 & p. 88)
    res_con = calculate_tip_force(_p("round", "concave", tip_force_method="tsm"))
    res_con_bis = calculate_tip_force(_p("round", "concave", b_type="standard", tip_force_method="tsm"))
    assert res_con["s7_force"] == 51
    assert res_con_bis["s7_force"] == 41

    # Steel D2 = 0.80 * S7 in both methods (TSM p. 84 & 88)
    assert res_con["d2_force"] == round(res_con["s7_force"] * 0.8)


def test_tsm_mode_is_consistently_more_conservative_than_natoli():
    for params in (
        _p("round", "concave"),
        _p("round", "compound"),
        _p("round", "cbe"),
        _p("round", "ffre"),
        _p("round", "ffbe"),
        _p("oval", "concave", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42),
        _p("oval", "compound", L=15.56, Re=3.05, Rs=15.66918, Dc=1.42),
    ):
        nat = calculate_tip_force({**params, "tip_force_method": "natoli"})["s7_force"]
        tsm = calculate_tip_force({**params, "tip_force_method": "tsm"})["s7_force"]
        assert tsm < nat, f"Expected TSM ({tsm}) < Natoli ({nat}) for {params['shape']} {params['profile']}"
