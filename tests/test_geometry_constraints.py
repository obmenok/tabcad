"""Regression tests for geometry constraints, 3D stability, and profile/shape transitions."""
from contextvars import copy_context
import numpy as np
import dash
from dash._callback_context import context_value
from dash._utils import AttributeDict
import pytest

from core.defaults import BASE_DEFAULTS, BISECT_DEFAULTS, PROFILE_DEFAULTS, SHAPE_SPECIFIC
from core.domain.profiles import get_compound_profile
from core.engine import generate_mesh
from core.renderer_3d import render_tablet_3d
from callbacks.ui_updater import (
    _bisect_options,
    _profile_options,
    clamp_main_axes_non_negative,
    sync_bisect_logic,
    sync_cup_radii_depth,
    sync_end_side_radii,
    sync_physical_params,
)


def _run_cb(fn, trigger_id, *args, **kwargs):
    triggered = [{"prop_id": f"{trigger_id}.value", "value": None}] if trigger_id else []

    def _call():
        context_value.set(AttributeDict(**{"triggered_inputs": triggered}))
        return fn(*args, **kwargs)

    return copy_context().run(_call)


def _make_state(shape="round", profile="concave", is_mod=False):
    sh = SHAPE_SPECIFIC[shape]
    return {
        "shape": shape,
        "profile": profile,
        "is_modified": is_mod,
        "W": BASE_DEFAULTS["W"],
        "L": BASE_DEFAULTS["L"],
        "Re": sh["re"],
        "Rs": sh["rs"],
        "Dc": BASE_DEFAULTS["dc"],
        "Rc_min": PROFILE_DEFAULTS["concave"]["rc_min"],
        "Rc_maj": PROFILE_DEFAULTS["concave"]["rc_maj"],
        "Land": BASE_DEFAULTS["land"],
        "Hb": BASE_DEFAULTS["hb"],
        "Tt": BASE_DEFAULTS["tt"],
        "R_maj_maj": PROFILE_DEFAULTS["compound"]["r_maj_maj"],
        "R_maj_min": PROFILE_DEFAULTS["compound"]["r_maj_min"],
        "R_min_maj": PROFILE_DEFAULTS["compound"]["r_min_maj"],
        "R_min_min": PROFILE_DEFAULTS["compound"]["r_min_min"],
        "Bev_D": PROFILE_DEFAULTS["cbe"]["bev_d"],
        "Bev_A": PROFILE_DEFAULTS["ffbe"]["bev_a"] if profile == "ffbe" else PROFILE_DEFAULTS["cbe"]["bev_a"],
        "R_edge": PROFILE_DEFAULTS["ffre"]["r_edge"],
        "Blend_R": PROFILE_DEFAULTS["ffbe"]["blend_r"],
        "b_type": "cut_through" if profile in ("ffre", "ffbe") else "standard",
        "b_width": 0.6532,
        "b_depth": 0.3078,
        "b_angle": BISECT_DEFAULTS["standard"]["angle"],
        "b_Ri": BISECT_DEFAULTS["standard"]["ri"],
        "b_cruciform": False,
        "b_double_sided": False,
        "render_mode": "solid",
        "show_bbox": False,
        "view_preset": "isometric",
    }


def _propagate(st, trigger_id, max_steps=30):
    st = dict(st)
    pending = [trigger_id]
    steps = 0
    while pending and steps < max_steps:
        trig = pending.pop(0)
        steps += 1

        if trig in ("input-w", "input-l"):
            ow, ol = _run_cb(clamp_main_axes_non_negative, trig, st["W"], st["L"], False)
            if ow is not dash.no_update and ow != st["W"]:
                st["W"] = ow
                pending.append("input-w")
            if ol is not dash.no_update and ol != st["L"]:
                st["L"] = ol
                pending.append("input-l")

        if trig in (
            "shape-dropdown", "modified-switch", "profile-dropdown", "input-w", "input-l",
            "input-land", "input-dc", "input-r-edge", "input-blend-r", "input-bev-a",
            "input-re", "input-rs",
        ):
            ore, ors = _run_cb(
                sync_end_side_radii, trig,
                st["shape"], [True] if st["is_modified"] else [], st["profile"],
                st["W"], st["L"], st["Land"], st["Dc"], st["R_edge"], st["Blend_R"], st["Bev_A"],
                st["Re"], st["Rs"], False,
            )
            if ore is not dash.no_update:
                st["Re"] = ore
            if ors is not dash.no_update:
                st["Rs"] = ors

        if trig in (
            "shape-dropdown", "profile-dropdown", "modified-switch", "input-w", "input-l",
            "input-land", "input-blend-r", "input-r-edge", "input-r-maj-maj", "input-r-maj-min",
            "input-r-min-maj", "input-r-min-min", "input-bev-d", "input-bev-a",
            "input-dc", "input-rc-min", "input-rc-maj",
        ):
            out = _run_cb(
                sync_cup_radii_depth, trig,
                st["shape"], st["profile"], [True] if st["is_modified"] else [],
                st["W"], st["L"], st["Land"], st["Blend_R"], st["R_edge"],
                st["R_maj_maj"], st["R_maj_min"], st["R_min_maj"], st["R_min_min"],
                st["Bev_D"], st["Bev_A"],
                st["Dc"], st["Rc_min"], st["Rc_maj"], False,
                st["W"], st["Dc"], st["Rc_min"], st["Rc_maj"],
                st["R_maj_maj"], st["R_maj_min"], st["R_min_maj"], st["R_min_min"],
                st["Bev_A"], st["Land"], st["Bev_D"], st["Blend_R"],
            )
            keys = (
                "Rc_min", "Rc_maj", "Dc", "W", "R_maj_maj", "R_maj_min", "Bev_A",
                "Land", "Bev_D", "Blend_R", "R_min_maj", "R_min_min",
            )
            trig_map = {
                "Dc": "input-dc", "W": "input-w", "Bev_A": "input-bev-a",
                "Land": "input-land", "Bev_D": "input-bev-d", "Blend_R": "input-blend-r",
                "R_maj_maj": "input-r-maj-maj", "R_maj_min": "input-r-maj-min",
                "R_min_maj": "input-r-min-maj", "R_min_min": "input-r-min-min",
            }
            for k, val in zip(keys, out):
                if val is not dash.no_update and val != st[k]:
                    st[k] = val
                    if k in trig_map and trig_map[k] != trig:
                        pending.append(trig_map[k])

        if trig in ("input-hb", "input-tt", "input-dc", "input-w", "input-land"):
            ohb, ott = _run_cb(
                sync_physical_params, trig,
                st["Hb"], st["Tt"], st["Dc"], st["W"], st["Land"], False,
                st["shape"], st["profile"], st["Bev_D"], st["Bev_A"], st["R_edge"],
                st["Blend_R"], st["R_maj_maj"], st["R_maj_min"],
            )
            if ohb is not dash.no_update:
                st["Hb"] = ohb
            if ott is not dash.no_update:
                st["Tt"] = ott

        if trig in (
            "bisect-type", "input-b-width", "input-b-depth", "input-b-angle", "input-b-ri",
            "shape-dropdown", "profile-dropdown", "modified-switch", "input-w", "input-l",
            "input-re", "input-rs", "input-land", "input-dc", "input-r-maj-maj",
            "input-r-maj-min", "input-bev-d", "input-bev-a", "input-r-edge", "input-blend-r",
        ):
            obw, obd, oba, obri = _run_cb(
                sync_bisect_logic, trig,
                st["b_type"], st["b_width"], st["b_depth"], st["b_angle"], st["b_Ri"],
                st["shape"], st["profile"], [True] if st["is_modified"] else [],
                st["W"], st["L"], st["Re"], st["Rs"], st["Land"], st["Dc"],
                st["R_maj_maj"], st["R_maj_min"], st["Bev_D"], st["Bev_A"], st["R_edge"], st["Blend_R"],
                st["Rc_min"], False,
            )
            if obw is not dash.no_update:
                st["b_width"] = obw
            if obd is not dash.no_update:
                st["b_depth"] = obd
            if oba is not dash.no_update:
                st["b_angle"] = oba
            if obri is not dash.no_update:
                st["b_Ri"] = obri

    return st


def _assert_valid_3d(st):
    assert st["Dc"] >= 0.01
    assert st["Hb"] >= 0.01
    assert st["Tt"] == pytest.approx(st["Hb"] + 2 * st["Dc"], abs=0.02)
    assert st["Land"] < st["W"] / 2.0
    if st["shape"] == "oval" or (st["shape"] == "capsule" and st["is_modified"]):
        assert st["Land"] < st["Re"] < st["W"] / 2.0
        assert np.isfinite(st["Rs"]) and st["Rs"] > st["L"] / 2.0

    mesh = generate_mesh(st)
    z_max = float(np.nanmax(mesh["Z"]))
    assert np.all(np.isfinite(mesh["Z"]))
    assert mesh["metrics"]["Tablet_Vol"] > 0
    assert abs(z_max - st["Dc"]) <= max(0.05, st["Dc"] * 0.15)

    fig = render_tablet_3d(mesh, st)
    assert len(fig.data) > 0
    for tr in fig.data:
        if tr.type == "surface":
            z_arr = np.asarray(tr.z, dtype=float)
            assert np.all(np.isfinite(z_arr))
            assert float(np.max(np.abs(z_arr))) <= st["Hb"] / 2.0 + st["Dc"] + 0.2


def test_compound_profile_math_never_explodes_above_dc():
    x = np.linspace(0, 7.92, 400)
    for r1, r2, dc, span in [
        (3.0, 6.35, 0.92, 7.92),
        (2.0, 3.81, 0.92, 3.92),
        (3.0, 6.35, 0.92, 3.92),
        (0.5, 0.5, 0.92, 3.92),
    ]:
        z = get_compound_profile(x, r1, r2, dc, span)
        assert float(np.max(z)) == pytest.approx(dc, abs=1e-3)
        assert float(np.min(z)) >= 0.0


def test_oval_com_small_major_radius_clamped_and_3d_clean():
    st = _propagate(_make_state("oval", "compound"), "profile-dropdown")
    st["R_maj_maj"] = 3.0
    st = _propagate(st, "input-r-maj-maj")
    assert st["R_maj_maj"] >= 34.0
    _assert_valid_3d(st)


def test_oval_con_to_ffre_to_con_never_leaks_re_over_half_w():
    st = _propagate(_make_state("oval", "concave"), "profile-dropdown")
    st["Dc"] = 2.5
    st = _propagate(st, "input-dc")
    st["profile"] = "ffre"
    st["b_type"] = "none"
    st = _propagate(st, "profile-dropdown")
    assert st["Re"] < st["W"] / 2.0
    assert np.isfinite(st["Rs"]) and st["Rs"] > st["L"] / 2.0
    _assert_valid_3d(st)

    st["profile"] = "concave"
    st = _propagate(st, "profile-dropdown")
    assert st["Re"] < st["W"] / 2.0
    _assert_valid_3d(st)


def test_oval_shrinking_minor_axis_clamps_end_radius():
    st = _propagate(_make_state("oval", "concave"), "profile-dropdown")
    st["W"] = 3.0
    st = _propagate(st, "input-w")
    assert st["Re"] <= 1.49
    assert st["Tt"] <= 3.0 + 1e-4
    _assert_valid_3d(st)


def test_capsule_ffbe_extreme_land_never_produces_negative_dc():
    st = _propagate(_make_state("capsule", "ffbe"), "profile-dropdown")
    st["Land"] = 3.9
    st = _propagate(st, "input-land")
    assert st["Dc"] >= 0.01
    assert st["Tt"] >= st["Hb"]
    _assert_valid_3d(st)


def test_round_small_w_con_and_cbe_keep_tt_formula_and_no_bevel_spire():
    st = _propagate(_make_state("round", "concave"), "profile-dropdown")
    st["W"] = 1.0
    st = _propagate(st, "input-w")
    assert st["Tt"] == pytest.approx(1.0, abs=1e-4)
    assert st["Hb"] + 2 * st["Dc"] == pytest.approx(st["Tt"], abs=1e-4)
    _assert_valid_3d(st)

    st["profile"] = "cbe"
    st = _propagate(st, "profile-dropdown")
    assert st["Bev_D"] < st["Dc"]
    assert st["Hb"] + 2 * st["Dc"] == pytest.approx(st["Tt"], abs=1e-4)
    _assert_valid_3d(st)


def test_oval_and_capsule_profile_transition_matrix_clean():
    for shape in ("oval", "capsule"):
        for is_mod in ([False, True] if shape == "capsule" else [False]):
            profs = [o["value"] for o in _profile_options(shape, is_mod)]
            st = _propagate(_make_state(shape, profs[0], is_mod), "profile-dropdown")
            st["Dc"] = 2.5
            st = _propagate(st, "input-dc")
            for p_next in profs[1:] + [profs[0]]:
                st["profile"] = p_next
                avail_b = {o["value"] for o in _bisect_options(p_next)}
                if st["b_type"] not in avail_b:
                    st["b_type"] = "none"
                st = _propagate(st, "profile-dropdown")
                _assert_valid_3d(st)
