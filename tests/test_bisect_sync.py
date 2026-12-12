from contextvars import copy_context
from dash._callback_context import context_value
from dash._utils import AttributeDict
import dash
import pytest

from callbacks.ui_updater import (
    _auto_bisect_depth,
    sync_bisect_logic,
    update_shape_selection,
)
from core.defaults import BASE_DEFAULTS, BISECT_DEFAULTS, PROFILE_DEFAULTS, SHAPE_SPECIFIC


def _run_with_ctx(fn, triggered_ids, *args, **kwargs):
    """Run a Dash callback function directly with mocked dash.ctx triggers."""
    if isinstance(triggered_ids, str):
        triggered_ids = [triggered_ids]
    triggered_inputs = (
        [{"prop_id": f"{tid}.value", "value": None} for tid in triggered_ids]
        if triggered_ids
        else []
    )

    def _call():
        context_value.set(AttributeDict(**{"triggered_inputs": triggered_inputs}))
        return fn(*args, **kwargs)

    return copy_context().run(_call)


def _call_sync_bisect(triggered_ids, **overrides):
    defaults = dict(
        b_type="standard",
        b_width=0.6532,
        b_depth=0.3078,
        b_angle=BISECT_DEFAULTS["standard"]["angle"],
        b_ri=BISECT_DEFAULTS["standard"]["ri"],
        shape="round",
        profile="concave",
        is_modified=False,
        w=BASE_DEFAULTS["W"],
        l=BASE_DEFAULTS["L"],
        re=SHAPE_SPECIFIC["round"]["re"],
        rs=SHAPE_SPECIFIC["round"]["rs"],
        land=BASE_DEFAULTS["land"],
        dc=BASE_DEFAULTS["dc"],
        r_maj_maj=PROFILE_DEFAULTS["compound"]["r_maj_maj"],
        r_maj_min=PROFILE_DEFAULTS["compound"]["r_maj_min"],
        bev_d=PROFILE_DEFAULTS["cbe"]["bev_d"],
        bev_a=PROFILE_DEFAULTS["cbe"]["bev_a"],
        r_edge=PROFILE_DEFAULTS["ffre"]["r_edge"],
        blend_r=PROFILE_DEFAULTS["ffbe"]["blend_r"],
        rc_min=8.8113,
        is_loading=False,
    )
    defaults.update(overrides)
    return _run_with_ctx(sync_bisect_logic, triggered_ids, **defaults)


def test_dc_increase_recalculates_standard_bisect_immediately():
    """Reproduces the reported bug: changing Dc from 0.92 -> 1.50 on Round CON Standard."""
    # Even if State rc_min is still stale (8.8113 from Dc=0.92), bisect must recalculate accurately.
    w_from_dc, d_from_dc, ang_out, ri_out = _call_sync_bisect(
        "input-dc", dc=1.5, rc_min=8.8113
    )
    # Must exactly match toggling None -> Standard at Dc=1.5 with updated Rc_min=5.8721.
    w_from_toggle, d_from_toggle, _, _ = _call_sync_bisect(
        "bisect-type", dc=1.5, rc_min=5.8721, b_width=0.0, b_depth=0.0
    )
    assert d_from_dc == 0.505
    assert d_from_dc == d_from_toggle
    assert w_from_dc == w_from_toggle
    assert w_from_dc == pytest.approx(1.0157, abs=1e-4)
    assert ang_out is dash.no_update
    assert ri_out is dash.no_update


def test_dc_change_recalculates_cut_through_bisect():
    w_out, d_out, _, _ = _call_sync_bisect(
        "input-dc", b_type="cut_through", dc=1.5, b_depth=0.874, b_width=1.7141
    )
    assert d_out == round(1.5 * 0.95, 4)
    assert w_out == pytest.approx(2.6068, abs=1e-4)


def test_profile_and_diameter_changes_recalculate_bisect():
    # Widening diameter on Round CON flattens the cup, widening the bisect at same Dc.
    w_wide, d_wide, _, _ = _call_sync_bisect("input-w", w=12.0, dc=0.92)
    assert d_wide is dash.no_update  # depth 0.3078 unchanged since Dc unchanged
    assert isinstance(w_wide, float) and w_wide > 0.6532

    # Switching CON -> FFRE while cut_through is active must update bisect width for flat face.
    w_con, _, _, _ = _call_sync_bisect(
        "bisect-type", b_type="cut_through", profile="concave", dc=0.64, b_width=0.0, b_depth=0.0
    )
    w_ffre, _, _, _ = _call_sync_bisect(
        "profile-dropdown", b_type="cut_through", profile="ffre", dc=0.64, b_width=w_con, b_depth=round(0.64 * 0.95, 4)
    )
    assert isinstance(w_ffre, float) and w_ffre > w_con


def test_dc_change_preserves_custom_angle_and_ri():
    # If user customized Angle=60° and then changed Dc, depth & width recalculate using 60°.
    w_60, d_60, ang_out, ri_out = _call_sync_bisect(
        "input-dc", dc=1.5, b_angle=60.0, b_ri=0.10
    )
    w_90, d_90, _, _ = _call_sync_bisect(
        "input-dc", dc=1.5, b_angle=90.0, b_ri=0.06
    )
    assert d_60 == d_90 == 0.505
    assert w_60 < w_90  # narrower V-angle gives narrower cut width at same depth
    assert ang_out is dash.no_update
    assert ri_out is dash.no_update


def test_manual_width_depth_angle_edits_still_work():
    # Manual depth edit recalculates width.
    w_out, d_out, _, _ = _call_sync_bisect("input-b-depth", b_depth=0.45)
    assert isinstance(w_out, float) and w_out > 0.6532
    assert d_out is dash.no_update

    # Manual width edit recalculates depth.
    w_out2, d_out2, _, _ = _call_sync_bisect("input-b-width", b_width=w_out, b_depth=0.3078)
    assert w_out2 is dash.no_update
    assert d_out2 == pytest.approx(0.45, abs=5e-4)

    # Manual width exceeding max_d gets clamped cleanly.
    w_clamp, d_clamp, _, _ = _call_sync_bisect("input-b-width", b_width=5.0)
    assert d_clamp == round(BASE_DEFAULTS["dc"] * 0.95, 4)
    assert isinstance(w_clamp, float) and w_clamp < 5.0

    # Manual angle edit recalculates width without touching depth.
    w_ang, d_ang, ang_out, _ = _call_sync_bisect("input-b-angle", b_angle=60.0)
    assert isinstance(w_ang, float) and w_ang < 0.6532
    assert d_ang is dash.no_update
    assert ang_out is dash.no_update


def test_echo_guard_prevents_callback_loop():
    # Simultaneous update of input-b-width & input-b-depth (echo of own output) must return no_update,
    # even at extreme Dc=3.80 where round-trip depth differs by 0.0001.
    res = _call_sync_bisect(
        ["input-b-width", "input-b-depth"],
        b_type="cut_through",
        dc=3.80,
        b_depth=3.6100,
        b_width=5.2519,
    )
    assert res == (dash.no_update, dash.no_update, dash.no_update, dash.no_update)


def test_preset_loading_and_none_bisect_return_no_update():
    assert _call_sync_bisect("input-dc", dc=1.5, is_loading=True) == (
        dash.no_update, dash.no_update, dash.no_update, dash.no_update
    )
    assert _call_sync_bisect("input-dc", dc=1.5, b_type="none") == (
        dash.no_update, dash.no_update, dash.no_update, dash.no_update
    )
    assert _call_sync_bisect("input-b-depth", b_depth=None) == (
        dash.no_update, dash.no_update, dash.no_update, dash.no_update
    )


def test_min_dc_produces_positive_bisect_depth():
    d = _auto_bisect_depth(0.01, "standard")
    assert 0 < d <= round(0.01 * 0.95, 4)


def test_shape_button_switch_resets_bisect_for_active_scoring():
    res = _run_with_ctx(
        update_shape_selection,
        "shape-capsule-btn",
        0, 1, 0,
        b_type="standard",
        b_angle=90.0,
        b_ri=0.06,
    )
    # Outputs: ..., out_b_width (-3), out_b_depth (-2), is_loading (-1)
    assert res[0] == "capsule"
    assert res[-1] is True
    assert res[-2] == 0.3078
    assert res[-3] == pytest.approx(0.6532, abs=1e-4)

    res_none = _run_with_ctx(
        update_shape_selection,
        "shape-oval-btn",
        0, 0, 1,
        b_type="none",
        b_angle=90.0,
        b_ri=0.06,
    )
    assert res_none[-3] is dash.no_update
    assert res_none[-2] is dash.no_update
