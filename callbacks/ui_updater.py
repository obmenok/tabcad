import dash
import numpy as np
from dash import Input, Output, State, callback, ctx, html
from core.defaults import BASE_DEFAULTS, PROFILE_DEFAULTS, BISECT_DEFAULTS, SHAPE_SPECIFIC
from core.engine import compute_bisect_width, compute_bisect_depth, generate_mesh


_BISECT_GEOM_TRIGGER_IDS = frozenset({
    "shape-dropdown",
    "profile-dropdown",
    "modified-switch",
    "input-w",
    "input-l",
    "input-re",
    "input-rs",
    "input-land",
    "input-dc",
    "input-r-maj-maj",
    "input-r-maj-min",
    "input-bev-d",
    "input-bev-a",
    "input-r-edge",
    "input-blend-r",
})


def _auto_bisect_depth(dc, b_type):
    # Автоматическая глубина риски по глубине чаши Dc:
    # для cut_through — 95% от Dc, для standard/decreasing — 34% от Dc - 0.005 мм.
    dc_safe = max(0.01, float(dc))
    max_d = round(dc_safe * 0.95, 4)
    min_d = min(0.01, max_d)
    if b_type == "cut_through":
        return max_d
    return round(max(min_d, min(max_d, dc_safe * 0.34 - 0.005)), 4)


def _out_if_changed(new_val, current_val, tol=1.5e-4):
    if new_val is None:
        return dash.no_update
    if current_val is not None and abs(float(new_val) - float(current_val)) < tol:
        return dash.no_update
    return round(float(new_val), 4)


def _build_bisect_params(
    shape,
    profile,
    is_modified,
    w,
    l,
    re,
    rs,
    land,
    dc,
    rc_min,
    r_maj_maj,
    r_maj_min,
    bev_d,
    bev_a,
    r_edge,
    blend_r,
):
    w_safe = max(0.1, float(w))
    land_safe = BASE_DEFAULTS["land"] if land is None else max(0.0, float(land))
    dc_safe = max(0.01, float(dc))
    span = max(0.001, w_safe / 2.0 - land_safe)

    # Для сферической чаши (CON) вычисляем согласованный Rc_min прямо из (span, Dc),
    # чтобы исключить рассинхрон с sync_cup_radii_depth в одном такте Dash.
    if profile == "concave":
        rc_min_val = (span**2 + dc_safe**2) / (2.0 * dc_safe)
    else:
        rc_min_val = rc_min if rc_min is not None else PROFILE_DEFAULTS["concave"]["rc_min"]

    shape_defaults = SHAPE_SPECIFIC.get(shape, SHAPE_SPECIFIC["oval"])
    default_bev_a = (
        PROFILE_DEFAULTS["ffbe"]["bev_a"]
        if profile == "ffbe"
        else PROFILE_DEFAULTS["cbe"]["bev_a"]
    )
    return {
        "shape": shape,
        "profile": profile,
        "is_modified": bool(is_modified),
        "W": w_safe,
        "L": l if l is not None else BASE_DEFAULTS["L"],
        "Re": re if re is not None else shape_defaults["re"],
        "Rs": rs if rs is not None else shape_defaults["rs"],
        "Land": land_safe,
        "Dc": dc_safe,
        "Rc_min": rc_min_val,
        "R_maj_maj": r_maj_maj if r_maj_maj is not None else PROFILE_DEFAULTS["compound"]["r_maj_maj"],
        "R_maj_min": r_maj_min if r_maj_min is not None else PROFILE_DEFAULTS["compound"]["r_maj_min"],
        "Bev_D": bev_d if bev_d is not None else PROFILE_DEFAULTS["cbe"]["bev_d"],
        "Bev_A": default_bev_a if bev_a is None else min(60.0, float(bev_a)),
        "R_edge": r_edge if r_edge is not None else PROFILE_DEFAULTS["ffre"]["r_edge"],
        "Blend_R": blend_r if blend_r is not None else PROFILE_DEFAULTS["ffbe"]["blend_r"],
    }


@callback(
    [
        Output("shape-dropdown", "value"),
        Output("profile-dropdown", "value", allow_duplicate=True),
        Output("shape-round-btn", "class_name"),
        Output("shape-capsule-btn", "class_name"),
        Output("shape-oval-btn", "class_name"),
        Output("input-w", "value", allow_duplicate=True),
        Output("input-l", "value", allow_duplicate=True),
        Output("input-re", "value", allow_duplicate=True),
        Output("input-rs", "value", allow_duplicate=True),
        Output("input-dc", "value", allow_duplicate=True),
        Output("input-rc-min", "value", allow_duplicate=True),
        Output("input-rc-maj", "value", allow_duplicate=True),
        Output("input-land", "value", allow_duplicate=True),
        Output("input-hb", "value", allow_duplicate=True),
        Output("input-tt", "value", allow_duplicate=True),
        Output("input-density", "value", allow_duplicate=True),
        Output("input-weight", "value", allow_duplicate=True),
        Output("input-b-width", "value", allow_duplicate=True),
        Output("input-b-depth", "value", allow_duplicate=True),
        Output("is-loading-preset", "data", allow_duplicate=True),
    ],
    [
        Input("shape-round-btn", "n_clicks"),
        Input("shape-capsule-btn", "n_clicks"),
        Input("shape-oval-btn", "n_clicks"),
    ],
    [
        State("bisect-type", "value"),
        State("input-b-angle", "value"),
        State("input-b-ri", "value"),
    ],
    prevent_initial_call=True
)
def update_shape_selection(round_clicks, capsule_clicks, oval_clicks, b_type=None, b_angle=None, b_ri=None):
    trig = ctx.triggered_id
    new_shape = "round" # Default

    if trig == "shape-round-btn":
        new_shape = "round"
    elif trig == "shape-capsule-btn":
        new_shape = "capsule"
    elif trig == "shape-oval-btn":
        new_shape = "oval"
    else:
        return [dash.no_update] * 20

    def get_class(shape):
        base = "plotly-toolbar-btn"
        if new_shape == shape:
            return f"{base} active"
        return base

    # Дефолтные значения для сброса
    w = BASE_DEFAULTS["W"]
    l = BASE_DEFAULTS["L"]
    re = SHAPE_SPECIFIC[new_shape]["re"]
    rs = SHAPE_SPECIFIC[new_shape]["rs"]
    dc = BASE_DEFAULTS["dc"]
    rc_min = PROFILE_DEFAULTS["concave"]["rc_min"]
    rc_maj = PROFILE_DEFAULTS["concave"]["rc_maj"]
    land = BASE_DEFAULTS["land"]
    hb = BASE_DEFAULTS["hb"]
    tt = BASE_DEFAULTS["tt"]
    density = BASE_DEFAULTS["density"]
    weight = None # Пересчитается автоматически

    # Пересчитываем риску под сброшенную форму, чтобы при is_loading=True не залипали старые значения.
    out_b_width = dash.no_update
    out_b_depth = dash.no_update
    if b_type and b_type != "none":
        safe_angle = (
            BISECT_DEFAULTS["standard"]["angle"]
            if b_angle is None
            else max(1.0, min(179.0, float(b_angle)))
        )
        safe_ri = (
            BISECT_DEFAULTS["standard"]["ri"]
            if b_ri is None
            else max(0.01, float(b_ri))
        )
        bisect_params = _build_bisect_params(
            new_shape, "concave", False, w, l, re, rs, land, dc, rc_min,
            None, None, None, None, None, None,
        )
        out_b_depth = _auto_bisect_depth(dc, b_type)
        out_b_width = round(compute_bisect_width(bisect_params, out_b_depth, safe_angle, safe_ri), 4)

    # Мы ставим is_loading=True, чтобы не сработали другие колбэки во время сброса,
    # а потом система сама его скинет.
    return (
        new_shape,
        "concave",
        get_class("round"),
        get_class("capsule"),
        get_class("oval"),
        w, l, re, rs, dc, rc_min, rc_maj, land, hb, tt, density, weight,
        out_b_width, out_b_depth,
        True
    )


_PROFILE_LABEL_KEYS = {
    "concave": "cup.con",
    "compound": "cup.com",
    "cbe": "cup.cbe",
    "ffre": "cup.ffre",
    "ffbe": "cup.ffbe",
    "modified_oval": "cup.mod",
}

_BISECT_LABEL_KEYS = {
    "none": "scoring.none",
    "standard": "scoring.std",
    "cut_through": "scoring.cut",
    "decreasing": "scoring.decr",
}


def _profile_options(shape, is_modified, lang="en"):
    from core.i18n import t

    def opt(value):
        return {"label": t(_PROFILE_LABEL_KEYS[value], lang), "value": value}

    if shape == "round":
        return [opt("concave"), opt("compound"), opt("cbe"), opt("ffre"), opt("ffbe")]

    if shape == "capsule":
        if is_modified:
            return [opt("concave"), opt("cbe")]
        return [opt("concave"), opt("cbe"), opt("ffre"), opt("ffbe")]

    return [opt("concave"), opt("modified_oval"), opt("compound"), opt("cbe"), opt("ffre"), opt("ffbe")]


def _bisect_options(profile, lang="en"):
    from core.i18n import t

    def opt(value):
        return {"label": t(_BISECT_LABEL_KEYS[value], lang), "value": value}

    if profile in ("ffre", "ffbe"):
        return [opt("none"), opt("cut_through")]
    return [opt("none"), opt("standard"), opt("cut_through"), opt("decreasing")]


@callback(
    [Output("profile-dropdown", "options"), Output("profile-dropdown", "value")],
    [Input("shape-dropdown", "value"), Input("modified-switch", "value"), Input("lang-store", "data")],
    [State("profile-dropdown", "value"), State("is-loading-preset", "data")],
)
def update_profile_options(shape, is_modified, lang, current_profile, is_loading):
    options = _profile_options(shape, bool(is_modified), lang or "en")
    available = {o["value"] for o in options}
    value = current_profile if current_profile in available else options[0]["value"]
    if is_loading:
        return options, dash.no_update
    return options, value


@callback(
    Output("profile-dropdown", "value", allow_duplicate=True),
    [
        Input("profile-btn-con", "n_clicks"),
        Input("profile-btn-com", "n_clicks"),
        Input("profile-btn-cbe", "n_clicks"),
        Input("profile-btn-ffre", "n_clicks"),
        Input("profile-btn-ffbe", "n_clicks"),
        Input("profile-btn-mod", "n_clicks"),
    ],
    prevent_initial_call=True,
)
def set_profile_from_buttons(*_):
    trigger = ctx.triggered_id
    mapping = {
        "profile-btn-con": "concave",
        "profile-btn-com": "compound",
        "profile-btn-cbe": "cbe",
        "profile-btn-ffre": "ffre",
        "profile-btn-ffbe": "ffbe",
        "profile-btn-mod": "modified_oval",
    }
    return mapping.get(trigger, dash.no_update)


@callback(
    [
        Output("profile-btn-con", "style"),
        Output("profile-btn-com", "style"),
        Output("profile-btn-cbe", "style"),
        Output("profile-btn-ffre", "style"),
        Output("profile-btn-ffbe", "style"),
        Output("profile-btn-mod", "style"),
        Output("profile-btn-con", "active"),
        Output("profile-btn-com", "active"),
        Output("profile-btn-cbe", "active"),
        Output("profile-btn-ffre", "active"),
        Output("profile-btn-ffbe", "active"),
        Output("profile-btn-mod", "active"),
    ],
    [Input("shape-dropdown", "value"), Input("modified-switch", "value"), Input("profile-dropdown", "value")],
)
def sync_profile_buttons(shape, is_modified, profile):
    options = _profile_options(shape, bool(is_modified))
    ordered = [o["value"] for o in options]
    allowed = set(ordered)
    order_map = {value: idx for idx, value in enumerate(ordered, start=1)}
    first_visible = ordered[0] if ordered else None
    last_visible = ordered[-1] if ordered else None

    def style_for(value):
        if value not in allowed:
            return {"display": "none"}
        style = {"order": order_map.get(value, 99)}
        if value == first_visible:
            style.update({"borderTopLeftRadius": "6px", "borderBottomLeftRadius": "6px"})
        else:
            style.update({"borderTopLeftRadius": "0", "borderBottomLeftRadius": "0"})
        if value == last_visible:
            style.update({"borderTopRightRadius": "6px", "borderBottomRightRadius": "6px"})
        else:
            style.update({"borderTopRightRadius": "0", "borderBottomRightRadius": "0"})
        return style

    active_map = {
        "concave": False,
        "compound": False,
        "cbe": False,
        "ffre": False,
        "ffbe": False,
        "modified_oval": False,
    }
    if profile in active_map:
        active_map[profile] = True

    return (
        style_for("concave"),
        style_for("compound"),
        style_for("cbe"),
        style_for("ffre"),
        style_for("ffbe"),
        style_for("modified_oval"),
        active_map["concave"],
        active_map["compound"],
        active_map["cbe"],
        active_map["ffre"],
        active_map["ffbe"],
        active_map["modified_oval"],
    )


@callback(
    [Output("bisect-type", "options"), Output("bisect-type", "value")],
    [Input("profile-dropdown", "value"), Input("lang-store", "data")],
    [State("bisect-type", "value"), State("is-loading-preset", "data")],
)
def update_bisect_options(profile, lang, current_type, is_loading):
    options = _bisect_options(profile, lang or "en")
    available = {o["value"] for o in options}
    value = current_type if current_type in available else options[0]["value"]
    if is_loading:
        return options, dash.no_update
    return options, value


@callback(
    Output("bisect-type", "value", allow_duplicate=True),
    [
        Input("bisect-btn-none", "n_clicks"),
        Input("bisect-btn-standard", "n_clicks"),
        Input("bisect-btn-cut", "n_clicks"),
        Input("bisect-btn-dec", "n_clicks"),
    ],
    prevent_initial_call=True,
)
def set_bisect_type_from_buttons(*_):
    trig = ctx.triggered_id
    mapping = {
        "bisect-btn-none": "none",
        "bisect-btn-standard": "standard",
        "bisect-btn-cut": "cut_through",
        "bisect-btn-dec": "decreasing",
    }
    return mapping.get(trig, dash.no_update)


@callback(
    [
        Output("bisect-btn-none", "style"),
        Output("bisect-btn-standard", "style"),
        Output("bisect-btn-cut", "style"),
        Output("bisect-btn-dec", "style"),
        Output("bisect-btn-none", "active"),
        Output("bisect-btn-standard", "active"),
        Output("bisect-btn-cut", "active"),
        Output("bisect-btn-dec", "active"),
    ],
    [Input("profile-dropdown", "value"), Input("bisect-type", "value")],
)
def sync_bisect_buttons(profile, bisect_type):
    options = _bisect_options(profile)
    ordered = [o["value"] for o in options]
    allowed = set(ordered)
    first_visible = ordered[0] if ordered else None
    last_visible = ordered[-1] if ordered else None

    results = []
    # Styles
    for val in ["none", "standard", "cut_through", "decreasing"]:
        if val not in allowed:
            results.append({"display": "none"})
        else:
            style = {}
            if val == first_visible:
                style.update({"borderTopLeftRadius": "6px", "borderBottomLeftRadius": "6px"})
            else:
                style.update({"borderTopLeftRadius": "0", "borderBottomLeftRadius": "0"})
            if val == last_visible:
                style.update({"borderTopRightRadius": "6px", "borderBottomRightRadius": "6px"})
            else:
                style.update({"borderTopRightRadius": "0", "borderBottomRightRadius": "0"})
            results.append(style)

    # Active states
    for val in ["none", "standard", "cut_through", "decreasing"]:
        results.append(bisect_type == val)

    return results


@callback(
    [Output("div-bisect-double-sided", "style"), Output("bisect-double-sided", "value")],
    [Input("shape-dropdown", "value"), Input("bisect-type", "value")],
    [State("bisect-double-sided", "value"), State("is-loading-preset", "data")],
)
def toggle_double_sided_bisect(shape, b_type, current_value, is_loading):
    show = shape in ("capsule", "oval") and (b_type or "none") != "none"
    style = {"display": "block"} if show else {"display": "none"}
    if is_loading:
        return style, dash.no_update
    val = (current_value or []) if show else []
    return style, val


@callback(
    [Output("div-bisect-cruciform", "style"), Output("bisect-cruciform", "value")],
    [Input("shape-dropdown", "value"), Input("bisect-type", "value")],
    [State("bisect-cruciform", "value"), State("is-loading-preset", "data")],
)
def toggle_cruciform_bisect(shape, b_type, current_value, is_loading):
    show = shape == "round" and (b_type or "none") != "none"
    style = {"display": "block"} if show else {"display": "none"}
    if is_loading:
        return style, dash.no_update
    val = (current_value or []) if show else []
    return style, val


@callback(
    Output("bisect-edit-open", "data"),
    [Input("bisect-edit-btn", "n_clicks"), Input("bisect-type", "value")],
    [State("bisect-edit-open", "data")],
    prevent_initial_call=True,
)
def toggle_bisect_edit(n_clicks, b_type, is_open):
    b_type = b_type or "none"
    if b_type == "none":
        return False

    trigger = ctx.triggered_id
    if trigger == "bisect-edit-btn":
        return not bool(is_open)
    return bool(is_open)


@callback(
    [
        Output("div-bisect-controls-row", "style"),
        Output("bisect-edit-btn", "style"),
        Output("div-input-b-width", "style"),
        Output("div-input-b-depth", "style"),
        Output("div-input-b-angle", "style"),
        Output("div-input-b-ri", "style"),
    ],
    [Input("bisect-type", "value"), Input("bisect-edit-open", "data")],
)
def toggle_bisect_edit_fields(b_type, is_open):
    b_type = b_type or "none"
    show_row = {
        "display": "flex",
        "alignItems": "center",
        "justifyContent": "space-between",
        "width": "100%",
    }
    show_btn = {"display": "inline-flex"}
    hide = {"display": "none"}
    show_input = {"display": "block"}

    if b_type == "none":
        return hide, hide, hide, hide, hide, hide

    if bool(is_open):
        return show_row, show_btn, show_input, show_input, show_input, show_input
    return show_row, show_btn, hide, hide, hide, hide


@callback(
    [
        Output("label-input-w", "children"),
        Output("label-input-rc-min", "children"),
        Output("label-input-rc-maj", "children"),
        Output("label-input-r-maj-maj", "children"),
        Output("label-input-r-maj-min", "children"),
        Output("label-input-r-min-maj", "children"),
        Output("label-input-r-min-min", "children"),
        Output("div-input-l", "style"),
        Output("div-input-re", "style"),
        Output("div-input-rs", "style"),
        Output("div-input-rc-min", "style"),
        Output("div-input-rc-maj", "style"),
        Output("div-input-bev-d", "style"),
        Output("div-input-bev-a", "style"),
        Output("div-input-r-edge", "style"),
        Output("div-input-blend-r", "style"),
        Output("div-modified-switch", "style"),
        Output("div-input-r-maj-maj", "style"),
        Output("div-input-r-maj-min", "style"),
        Output("div-input-r-min-maj", "style"),
        Output("div-input-r-min-min", "style"),
        Output("input-rc-min", "disabled"),
        Output("input-rc-maj", "disabled"),
        Output("sidebar-container", "style"),
    ],
    [Input("shape-dropdown", "value"), Input("profile-dropdown", "value"), Input("lang-store", "data")],
)
def update_ui_visibility(shape, profile, lang):
    from core.i18n import t
    show = {"display": "block"}
    hide = {"display": "none"}
    reveal_style = {"opacity": "1", "transition": "opacity 0.1s"}

    label_w = t("dim.w", lang)
    # Default labels for non-Oval shapes
    label_rc_min = t("dim.rc_min", lang)
    label_rc_maj = t("dim.rc_maj", lang)

    # Default labels for radius fields (Round Compound)
    label_r_maj_maj = t("dim.r_maj_maj", lang)
    label_r_maj_min = t("dim.r_maj_min", lang)
    label_r_min_maj = t("dim.r_min_maj", lang)
    label_r_min_min = t("dim.r_min_min", lang)

    # Oval-specific labels for cup radii.
    if shape == "oval":
        label_rc_min = t("dim.oval_rc_min", lang)
        label_rc_maj = t("dim.oval_rc_maj", lang)
        if profile in ("modified_oval", "compound"):
            label_r_maj_maj = t("dim.oval_r_maj_maj", lang)
            label_r_maj_min = t("dim.oval_r_maj_min", lang)
            if profile == "compound":
                label_r_min_maj = t("dim.oval_r_min_maj", lang)
                label_r_min_min = t("dim.oval_r_min_min", lang)

    vis_l = show
    vis_re = hide
    vis_rs = hide
    vis_rc_min = show
    vis_rc_maj = hide
    vis_bev_d = hide
    vis_bev_a = hide
    vis_r_edge = hide
    vis_blend_r = hide
    vis_mod_switch = hide
    vis_r_maj_maj = hide
    vis_r_maj_min = hide
    vis_r_min_maj = hide
    vis_r_min_min = hide
    rc_min_disabled = False
    rc_maj_disabled = True

    if shape == "round":
        label_w = t("dim.w_round", lang)
        vis_l = hide
    elif shape == "capsule":
        vis_mod_switch = show
        vis_re = show
        vis_rs = show
    else:
        vis_mod_switch = hide
        vis_re = show
        vis_rs = show
        vis_rc_maj = show
        rc_maj_disabled = False

    if profile in ("compound", "modified_oval"):
        vis_rc_min = show
        vis_rc_maj = hide
        vis_r_maj_maj = show
        vis_r_maj_min = show
        if shape == "oval" and profile == "compound":
            vis_r_min_maj = show
            vis_r_min_min = show
    elif profile == "cbe":
        vis_bev_d = show
        vis_bev_a = show
    elif profile == "ffre":
        vis_r_edge = show
    elif profile == "ffbe":
        vis_bev_a = show
        vis_blend_r = show

    if profile == "modified_oval":
        rc_min_disabled = True
    if shape == "oval" and profile == "concave":
        rc_min_disabled = True
        rc_maj_disabled = True
    if shape == "oval" and profile == "cbe":
        # minor and major cup radius locked, controlled by cup depth.
        rc_min_disabled = True
        rc_maj_disabled = True
    if shape == "oval" and profile in ("ffre", "ffbe"):
        rc_min_disabled = True
        rc_maj_disabled = True
    if shape == "oval" and profile == "compound":
        rc_min_disabled = True
        rc_maj_disabled = True
    if (shape == "round" and profile in ("ffre", "ffbe")) or (shape == "capsule" and profile in ("ffre", "ffbe")):
        rc_min_disabled = True

    if shape == "round" and profile in ("concave", "cbe"):
        rc_min_disabled = False
    if shape == "round" and profile == "compound":
        rc_min_disabled = True
    if shape == "capsule" and profile in ("concave", "cbe"):
        rc_min_disabled = False
    if shape == "capsule" and profile in ("ffre", "ffbe"):
        rc_min_disabled = True

    return (
        label_w,
        label_rc_min,
        label_rc_maj,
        label_r_maj_maj,
        label_r_maj_min,
        label_r_min_maj,
        label_r_min_min,
        vis_l,
        vis_re,
        vis_rs,
        vis_rc_min,
        vis_rc_maj,
        vis_bev_d,
        vis_bev_a,
        vis_r_edge,
        vis_blend_r,
        vis_mod_switch,
        vis_r_maj_maj,
        vis_r_maj_min,
        vis_r_min_maj,
        vis_r_min_min,
        rc_min_disabled,
        rc_maj_disabled,
        reveal_style
    )


@callback(
    [Output("input-re", "disabled"), Output("input-rs", "disabled")],
    [Input("shape-dropdown", "value"), Input("modified-switch", "value")],
)
def lock_radii_inputs(shape, is_modified):
    if shape == "capsule" and not bool(is_modified):
        return True, True
    return False, False


@callback(
    [Output("input-w", "value", allow_duplicate=True), Output("input-l", "value")],
    [Input("input-w", "value"), Input("input-l", "value")],
    [State("is-loading-preset", "data")],
    prevent_initial_call=True,
)
def clamp_main_axes_non_negative(w, l, is_loading):
    if is_loading:
        return dash.no_update, dash.no_update

    trigger = ctx.triggered_id
    out_w = dash.no_update
    out_l = dash.no_update

    if trigger == "input-w" and w is not None:
        if w < 0.01:
            out_w = 0.01
            w = 0.01
        elif w > 25.0:
            out_w = 25.0
            w = 25.0
        if l is not None and w > l:
            out_l = w

    if trigger == "input-l" and l is not None:
        if l < 0.01:
            out_l = 0.01
            l = 0.01
        elif l > 25.0:
            out_l = 25.0
            l = 25.0
        if w is not None and l < w:
            out_l = w
    return out_w, out_l


def _flat_profile_inset(profile, dc_val, r_edge, blend_r, bev_a):
    inset = 0.0
    if profile == "ffre":
        r_edge_val = PROFILE_DEFAULTS["ffre"]["r_edge"] if r_edge is None else max(0.01, float(r_edge))
        r_eff = max(dc_val, r_edge_val)
        disc = r_eff**2 - (r_eff - dc_val) ** 2
        inset = float(np.sqrt(max(0.0, disc)))
    elif profile == "ffbe":
        rb = PROFILE_DEFAULTS["ffbe"]["blend_r"] if blend_r is None else max(0.01, min(float(blend_r), dc_val))
        bev_a_val = PROFILE_DEFAULTS["ffbe"]["bev_a"] if bev_a is None else min(60.0, max(1.0, float(bev_a)))
        alpha = np.radians(bev_a_val)
        if 1e-6 < alpha < (np.pi / 2 - 1e-6):
            tan_a = np.tan(alpha)
            sin_a = np.sin(alpha)
            if abs(tan_a) > 1e-9 and abs(sin_a) > 1e-9:
                inset = float((dc_val - rb) / tan_a + rb / sin_a)
    return inset


def _max_land_for_width(w_val):
    w_safe = max(0.1, float(w_val))
    margin = 0.10 if w_safe >= 0.25 else 0.02
    return round(max(0.0, w_safe / 2.0 - margin), 4)


@callback(
    [Output("input-re", "value"), Output("input-rs", "value")],
    [
        Input("shape-dropdown", "value"),
        Input("modified-switch", "value"),
        Input("profile-dropdown", "value"),
        Input("input-w", "value"),
        Input("input-l", "value"),
        Input("input-land", "value"),
        Input("input-dc", "value"),
        Input("input-r-edge", "value"),
        Input("input-blend-r", "value"),
        Input("input-bev-a", "value"),
        Input("input-re", "value"),
        Input("input-rs", "value"),
    ],
    [State("is-loading-preset", "data")],
    prevent_initial_call=True,
)
def sync_end_side_radii(shape, is_modified, profile, w, l, land, dc, r_edge, blend_r, bev_a, re, rs, is_loading):
    if is_loading:
        return dash.no_update, dash.no_update

    if w is None or l is None:
        return dash.no_update, dash.no_update

    is_mod = bool(is_modified)
    if shape not in ("oval", "capsule"):
        return dash.no_update, dash.no_update
    if shape == "capsule" and not is_mod:
        target_re = round(max(0.01, float(w) / 2.0), 2)
        return _out_if_changed(target_re, re), _out_if_changed(0.0, rs)

    w = max(0.1, float(w))
    l = max(w, float(l))
    land_val = BASE_DEFAULTS["land"] if land is None else min(max(0.0, float(land)), _max_land_for_width(w))
    dc_val = 0.01 if dc is None else max(0.01, float(dc))
    trigger = ctx.triggered_id
    is_capsule_mod_concave = shape == "capsule" and is_mod and profile in ("concave", "cbe")
    is_oval_flat = shape == "oval" and profile in ("ffre", "ffbe")

    # Жёсткий геометрический потолок: Re всегда строго < W/2 (иначе знаменатель W - 2*Re <= 0 -> Rs = inf).
    re_max = round(max(0.02, w / 2.0 - 0.01), 4)
    re_min_base = 0.1 if is_capsule_mod_concave else 0.01
    re_min = min(re_max, max(re_min_base, round(land_val + 0.02, 4)))
    if is_oval_flat:
        inset = _flat_profile_inset(profile, dc_val, r_edge, blend_r, bev_a)
        # Re_flat = Re - Land - inset > 0, но Re никогда не превышает re_max = W/2 - 0.01.
        re_min = min(re_max, max(re_min, round(land_val + inset + 0.01, 4)))

    def _rs_from_re(re_val):
        den = w - 2.0 * re_val
        if den <= 1e-8:
            return float("inf")
        num = (l / 2.0 - re_val) ** 2 + (w / 2.0) ** 2 - re_val**2
        return float(num / den)

    rs_min = max(l / 2.0 + 0.01, _rs_from_re(re_min))
    rs_max = max(rs_min, _rs_from_re(re_max))

    re_val = re_max if re is None else float(re)
    re_val = min(max(re_min, re_val), re_max)

    if trigger == "input-rs":
        if rs is None:
            return dash.no_update, dash.no_update
        rs_val = min(max(rs_min, float(rs)), rs_max)
        denom = 2.0 * rs_val - l
        new_re = (rs_val * w - (w / 2.0) ** 2 - (l / 2.0) ** 2) / denom if denom > 1e-8 else re_min
        new_re = min(max(re_min, new_re), re_max)
        return _out_if_changed(new_re, re), _out_if_changed(rs_val, rs)

    rs_calc = min(max(rs_min, _rs_from_re(re_val)), rs_max)
    return _out_if_changed(re_val, re), _out_if_changed(rs_calc, rs)


@callback(
    [
        Output("input-b-width", "value"),
        Output("input-b-depth", "value"),
        Output("input-b-angle", "value"),
        Output("input-b-ri", "value"),
    ],
    [
        Input("bisect-type", "value"),
        Input("input-b-width", "value"),
        Input("input-b-depth", "value"),
        Input("input-b-angle", "value"),
        Input("input-b-ri", "value"),
        Input("shape-dropdown", "value"),
        Input("profile-dropdown", "value"),
        Input("modified-switch", "value"),
        Input("input-w", "value"),
        Input("input-l", "value"),
        Input("input-re", "value"),
        Input("input-rs", "value"),
        Input("input-land", "value"),
        Input("input-dc", "value"),
        Input("input-r-maj-maj", "value"),
        Input("input-r-maj-min", "value"),
        Input("input-bev-d", "value"),
        Input("input-bev-a", "value"),
        Input("input-r-edge", "value"),
        Input("input-blend-r", "value"),
    ],
    [
        State("input-rc-min", "value"),
        State("is-loading-preset", "data"),
    ],
)
def sync_bisect_logic(
    b_type,
    b_width,
    b_depth,
    b_angle,
    b_ri,
    shape,
    profile,
    is_modified,
    w,
    l,
    re,
    rs,
    land,
    dc,
    r_maj_maj,
    r_maj_min,
    bev_d,
    bev_a,
    r_edge,
    blend_r,
    rc_min,
    is_loading,
):
    no_upd = (dash.no_update, dash.no_update, dash.no_update, dash.no_update)
    if is_loading:
        return no_upd

    if dc is None or w is None or profile is None:
        return no_upd

    if not b_type or b_type == "none":
        return no_upd

    trigger = ctx.triggered_id
    triggered_ids = set(ctx.triggered_prop_ids.values()) if ctx.triggered_prop_ids else set()

    params = _build_bisect_params(
        shape,
        profile,
        is_modified,
        w,
        l,
        re,
        rs,
        land,
        dc,
        rc_min,
        r_maj_maj,
        r_maj_min,
        bev_d,
        bev_a,
        r_edge,
        blend_r,
    )

    dc_safe = params["Dc"]
    max_d = round(dc_safe * 0.95, 4)
    min_d = min(0.01, max_d)
    default_angle = BISECT_DEFAULTS["standard"]["angle"]
    default_ri = BISECT_DEFAULTS["standard"]["ri"]
    safe_angle = default_angle if b_angle is None else max(1.0, min(179.0, float(b_angle)))
    safe_ri = default_ri if b_ri is None else max(0.01, float(b_ri))

    try:
        # 1. Инициализация или переключение типа риски: сбрасываем угол/радиус в стандарт и пересчитываем глубину и ширину.
        if trigger is None or trigger == "bisect-type" or "bisect-type" in triggered_ids:
            depth = _auto_bisect_depth(dc_safe, b_type)
            width = round(compute_bisect_width(params, depth, default_angle, default_ri), 4)
            return (
                _out_if_changed(width, b_width),
                _out_if_changed(depth, b_depth),
                _out_if_changed(default_angle, b_angle),
                _out_if_changed(default_ri, b_ri),
            )

        # 2. Изменение любого параметра формы или профиля: автоматически перестраиваем глубину и ширину риски.
        if trigger in _BISECT_GEOM_TRIGGER_IDS or bool(triggered_ids & _BISECT_GEOM_TRIGGER_IDS):
            depth = _auto_bisect_depth(dc_safe, b_type)
            width = round(compute_bisect_width(params, depth, safe_angle, safe_ri), 4)
            return (
                _out_if_changed(width, b_width),
                _out_if_changed(depth, b_depth),
                dash.no_update,
                dash.no_update,
            )

        # 3. Защита от эха, когда сам колбэк одновременно обновил и ширину, и глубину.
        if {"input-b-width", "input-b-depth"}.issubset(triggered_ids):
            if b_width is not None and b_depth is not None and min_d <= float(b_depth) <= max_d:
                expected_w = compute_bisect_width(params, float(b_depth), safe_angle, safe_ri)
                if abs(expected_w - float(b_width)) <= 5e-4:
                    return no_upd

        # 4. Ручное редактирование ширины риски -> пересчёт глубины (с клампингом по [min_d, max_d]).
        if trigger == "input-b-width":
            if b_width is None:
                return no_upd
            target_w = max(0.01, float(b_width))
            depth = compute_bisect_depth(params, target_w, safe_angle, safe_ri)
            clamped_depth = round(min(max(min_d, depth), max_d), 4)
            if abs(clamped_depth - depth) > 1e-9 or abs(target_w - float(b_width)) > 1e-9:
                clamped_w = round(compute_bisect_width(params, clamped_depth, safe_angle, safe_ri), 4)
                return (
                    _out_if_changed(clamped_w, b_width),
                    _out_if_changed(clamped_depth, b_depth),
                    dash.no_update,
                    dash.no_update,
                )
            return (
                dash.no_update,
                _out_if_changed(clamped_depth, b_depth),
                dash.no_update,
                dash.no_update,
            )

        # 5. Ручное редактирование глубины, угла или внутреннего радиуса риски -> пересчёт ширины.
        if b_depth is None:
            return no_upd
        safe_depth = round(min(max(min_d, float(b_depth)), max_d), 4)
        width = round(compute_bisect_width(params, safe_depth, safe_angle, safe_ri), 4)
        out_angle = _out_if_changed(safe_angle, b_angle) if trigger == "input-b-angle" else dash.no_update
        out_ri = _out_if_changed(safe_ri, b_ri) if trigger == "input-b-ri" else dash.no_update
        return (
            _out_if_changed(width, b_width),
            _out_if_changed(safe_depth, b_depth),
            out_angle,
            out_ri,
        )
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Geometry error in sync_bisect_logic: {e}")
        return no_upd


@callback(
    [
        Output("input-hb", "value"),
        Output("input-tt", "value"),
    ],
    [
        Input("input-hb", "value"),
        Input("input-tt", "value"),
        Input("input-dc", "value"),
        Input("input-w", "value"),
        Input("input-land", "value"),
    ],
    [
        State("is-loading-preset", "data"),
        State("shape-dropdown", "value"),
        State("profile-dropdown", "value"),
        State("input-bev-d", "value"),
        State("input-bev-a", "value"),
        State("input-r-edge", "value"),
        State("input-blend-r", "value"),
        State("input-r-maj-maj", "value"),
        State("input-r-maj-min", "value"),
    ],
    prevent_initial_call=True,
)
def sync_physical_params(hb, tt, dc, w, land, is_loading, shape, profile, bev_d, bev_a, r_edge, blend_r, r_mm, r_mn):
    if is_loading:
        return dash.no_update, dash.no_update

    trigger = ctx.triggered_id
    if any(v is None for v in [hb, tt, dc, w]):
        return dash.no_update, dash.no_update
    # RULE: Diameter/width (W) limits Tt and Dc
    land_val = BASE_DEFAULTS["land"] if land is None else min(max(0.0, float(land)), _max_land_for_width(w))
    current_dc = max(0.01, float(dc))
    if shape == "round":
        concave_span = max(0.01, float(w) / 2.0 - land_val)
        max_dc = min(round(concave_span, 4), round(max(0.01, (float(w) - 0.01) / 2.0), 4))

        # 1. Cup Depth (Dc) profile max
        if profile == "ffre":
            r_edge_val = r_edge if r_edge is not None else PROFILE_DEFAULTS["ffre"]["r_edge"]
            ffre_max = _ffre_dc_max_from_r_edge(concave_span, r_edge_val)
            if ffre_max is not None:
                max_dc = min(max_dc, round(max(0.01, ffre_max), 4))
        elif profile == "ffbe":
            blend_r_val = blend_r if blend_r is not None else PROFILE_DEFAULTS["ffbe"]["blend_r"]
            bev_a_val = bev_a if bev_a is not None else PROFILE_DEFAULTS["ffbe"]["bev_a"]
            ffbe_max = _ffbe_dc_max_from_ref_flat(concave_span, blend_r_val, bev_a_val)
            if ffbe_max is not None:
                max_dc = min(max_dc, round(max(0.01, ffbe_max), 4))
        elif profile == "cbe":
            bev_a_val = min(60.0, max(1.0, float(bev_a if bev_a is not None else PROFILE_DEFAULTS["cbe"]["bev_a"])))
            b_d_raw = float(bev_d if bev_d is not None else PROFILE_DEFAULTS["cbe"]["bev_d"])
            b_d = min(b_d_raw, _cbe_max_bevel_depth(concave_span, bev_a_val, max_dc))
            cbe_max, _ = _round_cbe_tangent_limits(concave_span, b_d, bev_a_val)
            if cbe_max is not None:
                max_dc = min(max_dc, round(max(0.01, cbe_max), 4))
        elif profile == "compound":
            r_mm_val = r_mm if r_mm is not None else PROFILE_DEFAULTS["compound"]["r_maj_maj"]
            r_mn_val = r_mn if r_mn is not None else PROFILE_DEFAULTS["compound"]["r_maj_min"]
            _, c_max = _compound_dc_bounds(concave_span, r_mm_val, r_mn_val)
            if c_max is not None:
                max_dc = min(max_dc, round(max(0.01, c_max), 4))

        current_dc = min(current_dc, max_dc)

    hb_val = float(hb)
    tt_val = float(tt)
    w_val = max(0.1, float(w))

    # 2. Tablet Thickness (Tt) limit: Tt <= W
    if tt_val > w_val:
        tt_val = w_val
        hb_val = round(tt_val - 2.0 * current_dc, 4)

    # 3. Trigger handling
    if trigger == "input-tt":
        if tt_val > w_val:
            tt_val = w_val
        new_hb = round(tt_val - 2.0 * current_dc, 4)
        if new_hb < 0.01:
            return _out_if_changed(0.01, hb), _out_if_changed(round(2.0 * current_dc + 0.01, 4), tt)
        return _out_if_changed(new_hb, hb), _out_if_changed(tt_val, tt)

    if trigger in ("input-hb", "input-dc", "input-w", "input-land"):
        if hb_val + 2.0 * current_dc > w_val:
            tt_val = w_val
            hb_val = round(tt_val - 2.0 * current_dc, 4)

        hb_final = max(0.01, hb_val)
        tt_final = round(hb_final + 2.0 * current_dc, 4)
        return _out_if_changed(hb_final, hb), _out_if_changed(tt_final, tt)

    return dash.no_update, dash.no_update


def _build_mass_params(
    shape,
    profile,
    is_mod,
    w,
    l,
    re,
    rs,
    dc,
    rc_min,
    rc_maj,
    land,
    hb,
    bev_d,
    bev_a,
    r_edge,
    blend_r,
    r_maj_maj,
    r_maj_min,
    r_min_maj,
    r_min_min,
    b_type,
    b_width,
    b_depth,
    b_angle,
    b_ri,
    b_cruciform,
    b_double_sided,
):
    return {
        "shape": shape,
        "profile": profile,
        "is_modified": bool(is_mod),
        "W": w,
        "L": l,
        "Re": re,
        "Rs": rs,
        "Dc": dc,
        "Rc_min": rc_min,
        "Rc_maj": rc_maj,
        "Land": land,
        "Hb": hb,
        "Bev_D": bev_d,
        "Bev_A": bev_a,
        "R_edge": r_edge,
        "Blend_R": blend_r,
        "R_maj_maj": r_maj_maj,
        "R_maj_min": r_maj_min,
        "R_min_maj": r_min_maj,
        "R_min_min": r_min_min,
        "b_type": b_type,
        "b_width": b_width,
        "b_depth": b_depth,
        "b_angle": b_angle,
        "b_Ri": b_ri,
        "b_cruciform": bool(b_cruciform and "on" in b_cruciform),
        "b_double_sided": bool(b_double_sided and "on" in b_double_sided),
    }


@callback(
    [
        Output("input-tt", "value", allow_duplicate=True),
        Output("input-weight", "value", allow_duplicate=True),
        Output("input-density", "value", allow_duplicate=True),
    ],
    [
        Input("shape-dropdown", "value"),
        Input("profile-dropdown", "value"),
        Input("modified-switch", "value"),
        Input("input-w", "value"),
        Input("input-l", "value"),
        Input("input-re", "value"),
        Input("input-rs", "value"),
        Input("input-dc", "value"),
        Input("input-rc-min", "value"),
        Input("input-rc-maj", "value"),
        Input("input-land", "value"),
        Input("input-tt", "value"),
        Input("input-bev-d", "value"),
        Input("input-bev-a", "value"),
        Input("input-r-edge", "value"),
        Input("input-blend-r", "value"),
        Input("input-r-maj-maj", "value"),
        Input("input-r-maj-min", "value"),
        Input("input-r-min-maj", "value"),
        Input("input-r-min-min", "value"),
        Input("bisect-type", "value"),
        Input("input-b-width", "value"),
        Input("input-b-depth", "value"),
        Input("input-b-angle", "value"),
        Input("input-b-ri", "value"),
        Input("bisect-cruciform", "value"),
        Input("bisect-double-sided", "value"),
        Input("input-density", "value"),
        Input("input-weight", "value"),
        Input("calc-constant", "data"),
    ],
    [State("is-loading-preset", "data")],
    prevent_initial_call="initial_duplicate",
)
def sync_weight_density_with_volume(
    shape, profile, is_mod, w, l, re, rs, dc, rc_min, rc_maj, land, tt, bev_d, bev_a, r_edge, blend_r, r_maj_maj, r_maj_min, r_min_maj, r_min_min, b_type, b_width, b_depth, b_angle, b_ri, b_cruciform, b_double_sided, density, weight, calc_constant, is_loading,
):
    if is_loading:
        return dash.no_update, dash.no_update, dash.no_update

    w_val = BASE_DEFAULTS["W"] if w is None else max(0.1, w)
    dc_val = BASE_DEFAULTS["dc"] if dc is None else max(0.0, dc)

    try:
        density_val = BASE_DEFAULTS["density"] if density is None else max(0.01, float(density))
        tt_val = BASE_DEFAULTS["tt"] if tt is None else float(tt)
        dc_val_safe = float(dc_val)
        hb_val = max(0.01, tt_val - 2.0 * dc_val_safe)

        params = _build_mass_params(
            shape, profile, is_mod, w_val, l or BASE_DEFAULTS["L"], re or SHAPE_SPECIFIC["oval"]["re"], rs or SHAPE_SPECIFIC["oval"]["rs"], dc_val_safe, rc_min or PROFILE_DEFAULTS["concave"]["rc_min"], rc_maj or PROFILE_DEFAULTS["concave"]["rc_maj"], land or BASE_DEFAULTS["land"], hb_val, bev_d or PROFILE_DEFAULTS["cbe"]["bev_d"], bev_a if bev_a is not None else PROFILE_DEFAULTS["cbe"]["bev_a"], r_edge or PROFILE_DEFAULTS["ffre"]["r_edge"], blend_r if blend_r is not None else PROFILE_DEFAULTS["ffbe"]["blend_r"], r_maj_maj or PROFILE_DEFAULTS["compound"]["r_maj_maj"], r_maj_min or PROFILE_DEFAULTS["compound"]["r_maj_min"], r_min_maj or PROFILE_DEFAULTS["compound"]["r_min_maj"], r_min_min or PROFILE_DEFAULTS["compound"]["r_min_min"], b_type, b_width, b_depth, b_angle, b_ri, b_cruciform, b_double_sided,
        )
        mesh = generate_mesh(params)
        m = mesh["metrics"]
        vol_now = float(m.get("Tablet_Vol", 0.0))
        die_hole_sa = float(m.get("Die_Hole_SA", 0.0))
        fixed_vol = max(0.0, vol_now - die_hole_sa * hb_val)
        expected_weight = density_val * vol_now

        trig = ctx.triggered_id

        if calc_constant == "weight":
            if trig == "input-tt":
                if vol_now > 1e-9 and weight is not None:
                    new_density = float(weight) / vol_now
                    return dash.no_update, dash.no_update, round(new_density, 4)
            else:
                if weight is not None and density_val > 1e-9:
                    target_vol = float(weight) / density_val
                    hb_new = max(0.01, (target_vol - fixed_vol) / die_hole_sa)
                    tt_new = hb_new + 2.0 * dc_val
                    return round(tt_new, 4), dash.no_update, dash.no_update

        elif calc_constant == "thickness":
            if trig == "input-weight":
                if vol_now > 1e-9 and weight is not None:
                    new_density = float(weight) / vol_now
                    return dash.no_update, dash.no_update, round(new_density, 4)
            else:
                return dash.no_update, round(expected_weight, 2), dash.no_update

        else: # density
            if trig == "input-weight" and weight is not None and die_hole_sa > 1e-9:
                target_weight = max(0.0, float(weight))
                if abs(target_weight - expected_weight) <= max(5e-3, expected_weight * 1e-4):
                    return dash.no_update, round(expected_weight, 2), dash.no_update

                target_vol = target_weight / density_val
                hb_new = max(0.01, (target_vol - fixed_vol) / die_hole_sa)
                tt_new = hb_new + 2.0 * dc_val
                actual_vol = die_hole_sa * hb_new + fixed_vol
                actual_weight = density_val * actual_vol
                return round(tt_new, 4), round(actual_weight, 2), dash.no_update

            return dash.no_update, round(expected_weight, 2), dash.no_update

        return dash.no_update, dash.no_update, dash.no_update
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Error in sync_weight_density_with_volume: {e}")
        return dash.no_update, dash.no_update, dash.no_update

def _calc_rc_from_dc(span, dc):
    if span <= 0 or dc is None or dc <= 0:
        return None
    return (span**2 + dc**2) / (2 * dc)


def _calc_dc_from_rc(span, rc):
    if span <= 0 or rc is None or rc <= span:
        return None
    disc = rc**2 - span**2
    if disc < 0:
        return None
    return rc - np.sqrt(disc)


def _calc_cbe_rc_from_dc(span, dc, bev_d, bev_a):
    if span <= 0 or dc is None or dc <= 0:
        return None
    alpha = np.radians(bev_a)
    if alpha <= 1e-6 or alpha >= np.pi / 2 - 1e-6:
        return None
    db = 0.0 if bev_d is None else max(0.0, min(bev_d, dc - 1e-6))
    hc = dc - db
    if hc <= 1e-6:
        return None
    tan_a = np.tan(alpha)
    if abs(tan_a) <= 1e-9:
        return None
    r_in = span - db / tan_a
    if r_in <= 1e-6:
        return None
    return (r_in**2 + hc**2) / (2 * hc)


def _calc_dc_from_cbe_rc(span, rc, bev_d, bev_a):
    if span <= 0 or rc is None:
        return None
    alpha = np.radians(bev_a)
    if alpha <= 1e-6 or alpha >= np.pi / 2 - 1e-6:
        return None
    db = max(0.0, 0.0 if bev_d is None else bev_d)
    tan_a = np.tan(alpha)
    if abs(tan_a) <= 1e-9:
        return None
    r_in = span - db / tan_a
    if r_in <= 1e-6 or rc <= r_in:
        return None
    hc = _calc_dc_from_rc(r_in, rc)
    if hc is None:
        return None
    return hc + db


def _compound_dc_bounds(span, r_maj, r_min):
    if span <= 0 or r_maj is None or r_min is None:
        return None, None
    if r_maj < span:
        return None, None
    d_min = float(r_maj - np.sqrt(max(0.0, r_maj**2 - span**2)))
    if r_min >= span:
        d_max = float(r_min - np.sqrt(max(0.0, r_min**2 - span**2)))
    else:
        # Когда краевой радиус r_min < span (например, Oval COM), дуга r_min смещена к краю,
        # а верхняя граница глубины определяется её радиусом и полушириной span.
        d_max = float(min(span, max(0.01, r_min)))
    return d_min, d_max


def _cbe_max_bevel_depth(span, bev_a_deg, dc_hard_max):
    alpha = np.radians(min(60.0, max(1.0, float(bev_a_deg))))
    tan_a = float(np.tan(alpha))
    tan_half = float(np.tan(alpha / 2.0))
    if tan_a <= 1e-9 or tan_half <= 1e-9:
        return 0.01
    # Оставляем внутренний радиус чаши r_in достаточным, чтобы касательная сфера имела высоту >= 0.01 мм.
    r_in_req = min(span * 0.75, max(0.05, 0.012 / tan_half))
    bev_d_span = max(0.01, (span - r_in_req) * tan_a)
    bev_d_dc = max(0.01, dc_hard_max - 0.01)
    return round(max(0.01, min(bev_d_span, bev_d_dc)), 4)


def _round_cbe_tangent_limits(span, bev_d, bev_a_deg):
    if span <= 0 or bev_d is None or bev_a_deg is None:
        return None, None
    alpha = np.radians(bev_a_deg)
    if alpha <= 1e-6 or alpha >= np.pi / 2 - 1e-6:
        return None, None
    tan_a = np.tan(alpha)
    if abs(tan_a) <= 1e-9:
        return None, None
    db = max(0.0, bev_d)
    r_in = span - db / tan_a
    if r_in <= 1e-9:
        return None, None
    # Tangency-limited maximum cup depth:
    # hc_max = r_in * tan(alpha/2), Dc_max = Db + hc_max
    hc_max = r_in * np.tan(alpha / 2.0)
    dc_max = db + hc_max
    # Equivalent minimum cup radius at tangency limit:
    # Rc_min = r_in / sin(alpha)
    sin_a = np.sin(alpha)
    rc_min = r_in / sin_a if sin_a > 1e-9 else None
    return dc_max, rc_min


def _ffre_dc_max_from_r_edge(span, r_edge):
    if span <= 0 or r_edge is None:
        return None
    r_val = max(0.01, float(r_edge))
    if r_val < span:
        return r_val
    return float(r_val - np.sqrt(max(0.0, r_val**2 - span**2)))


def _ffbe_max_blend_r(span, bev_a_deg, ref_flat_min=0.1):
    alpha = np.radians(min(60.0, max(1.0, float(bev_a_deg))))
    sin_a = float(np.sin(alpha))
    d_inset_max = max(0.02, span - min(ref_flat_min / 2.0, span * 0.4))
    return round(max(0.01, d_inset_max * sin_a - 0.005), 4)


def _ffbe_dc_max_from_ref_flat(span, blend_r, bev_a_deg, ref_flat_min=0.1):
    if span <= 0 or blend_r is None or bev_a_deg is None:
        return None
    alpha = np.radians(min(60.0, max(1.0, float(bev_a_deg))))
    if alpha <= 1e-6 or alpha >= np.pi / 2 - 1e-6:
        return None
    tan_a = np.tan(alpha)
    sin_a = np.sin(alpha)
    if abs(tan_a) <= 1e-9 or abs(sin_a) <= 1e-9:
        return None

    rb = max(0.01, float(blend_r))
    # For round/capsule/oval front view in FFBE:
    # r_flat = span - D_inset, RefFlat = 2*r_flat.
    # Keep RefFlat >= ref_flat_min  =>  D_inset <= span - ref_flat_min/2.
    d_inset_max = max(0.02, span - min(ref_flat_min / 2.0, span * 0.4))
    rhs = d_inset_max - rb / sin_a
    dc_max = rb + tan_a * rhs
    return max(0.01, float(dc_max))


def _clamp_compound_pair(span_axis, r1, r2, dc_cur, dc_hard_max, trig_r1, trig_r2):
    """Ensure compound radii (r1 >= r2) and return feasible (r1, r2, d_min, d_max) for span_axis."""
    r1 = max(0.01, float(r1))
    r2 = max(0.01, float(r2))
    dc_ref = min(max(0.01, float(dc_cur)), dc_hard_max)

    # Минимальный центральный радиус r1: не меньше span_axis и не меньше сферы для dc_hard_max.
    r1_min_hard = max(
        span_axis + 0.01,
        (span_axis**2 + dc_hard_max**2) / (2.0 * max(0.01, dc_hard_max)),
    )
    if trig_r1:
        # При ручном вводе R_maj_maj / R_min_maj не даём уронить его ниже сферы текущей глубины dc_ref,
        # чтобы 3D-купол не взрывался и не сдвигал Dc без необходимости.
        r_sph_cur = (span_axis**2 + dc_ref**2) / (2.0 * dc_ref)
        r1_floor = max(r1_min_hard, r_sph_cur)
        if r1 < r1_floor:
            r1 = round(float(np.ceil(r1_floor / 0.01) * 0.01), 4)
    elif r1 < r1_min_hard:
        r1 = round(float(np.ceil(r1_min_hard / 0.01) * 0.01), 4)

    if trig_r2:
        r2 = min(r2, r1)
    elif r1 < r2:
        r1 = r2

    d_min, d_max = _compound_dc_bounds(span_axis, r1, r2)
    if d_min is None or d_max is None:
        return r1, r2, 0.01, dc_hard_max

    if d_max < d_min:
        if trig_r2:
            r2 = round(min(r1, float(np.ceil(d_min / 0.01) * 0.01)), 4)
        else:
            r2 = round(min(r1, max(r2, float(np.ceil(d_min / 0.01) * 0.01))), 4)
        d_min, d_max = _compound_dc_bounds(span_axis, r1, r2)

    lo = max(0.01, float(d_min))
    hi = min(dc_hard_max, max(lo, float(d_max)))
    return r1, r2, lo, hi


def _clamp_to_step_range(value, lo, hi, step=0.01):
    if value is None or lo is None or hi is None:
        return None
    lo_v = max(0.01, float(min(lo, hi)))
    hi_v = max(lo_v, float(max(lo, hi)))
    v = min(max(float(value), lo_v), hi_v)
    # Keep number on UI step-grid to avoid browser "nearest valid values" error.
    k = np.floor((v + 1e-12) / step) if v >= hi_v else np.round(v / step)
    v_step = float(k * step)
    v_step = min(max(v_step, lo_v), hi_v)
    # If rounded point escaped above hi due step-grid, move one step down.
    if v_step > hi_v:
        v_step = max(lo_v, v_step - step)
    return round(max(0.01, v_step), 4)


@callback(
    [
        Output("input-rc-min", "value", allow_duplicate=True),
        Output("input-rc-maj", "value", allow_duplicate=True),
        Output("input-dc", "value", allow_duplicate=True),
        Output("input-w", "value", allow_duplicate=True),
        Output("input-r-maj-maj", "value", allow_duplicate=True),
        Output("input-r-maj-min", "value", allow_duplicate=True),
        Output("input-bev-a", "value", allow_duplicate=True),
        Output("input-land", "value", allow_duplicate=True),
        Output("input-bev-d", "value", allow_duplicate=True),
        Output("input-blend-r", "value", allow_duplicate=True),
        Output("input-r-min-maj", "value", allow_duplicate=True),
        Output("input-r-min-min", "value", allow_duplicate=True),
    ],
    [
        Input("shape-dropdown", "value"),
        Input("profile-dropdown", "value"),
        Input("modified-switch", "value"),
        Input("input-w", "value"),
        Input("input-l", "value"),
        Input("input-land", "value"),
        Input("input-blend-r", "value"),
        Input("input-r-edge", "value"),
        Input("input-r-maj-maj", "value"),
        Input("input-r-maj-min", "value"),
        Input("input-r-min-maj", "value"),
        Input("input-r-min-min", "value"),
        Input("input-bev-d", "value"),
        Input("input-bev-a", "value"),
        Input("input-dc", "value"),
        Input("input-rc-min", "value"),
        Input("input-rc-maj", "value"),
    ],
    [
        State("is-loading-preset", "data"),
        State("input-w", "value"),
        State("input-dc", "value"),
        State("input-rc-min", "value"),
        State("input-rc-maj", "value"),
        State("input-r-maj-maj", "value"),
        State("input-r-maj-min", "value"),
        State("input-r-min-maj", "value"),
        State("input-r-min-min", "value"),
        State("input-bev-a", "value"),
        State("input-land", "value"),
        State("input-bev-d", "value"),
        State("input-blend-r", "value"),
    ],
    prevent_initial_call=True,
)
def sync_cup_radii_depth(
    shape,
    profile,
    is_modified,
    w,
    l,
    land,
    blend_r,
    r_edge,
    r_maj_maj,
    r_maj_min,
    r_min_maj,
    r_min_min,
    bev_d,
    bev_a,
    dc,
    rc_min,
    rc_maj,
    is_loading,
    w_s,
    dc_s,
    rc_min_s,
    rc_maj_s,
    r_mm_s,
    r_mn_s,
    r_min_maj_s,
    r_min_min_s,
    bev_a_s,
    land_s,
    bev_d_s,
    blend_r_s,
):
    if is_loading:
        return [dash.no_update] * 12

    trig = ctx.triggered_id

    # --- ГЛОБАЛЬНЫЕ ПРАВИЛА ВАЛИДАЦИИ ---
    # 1. Если поле стерто (None), восстанавливаем из State или defaults.
    w_f = w if w is not None else (w_s if w_s is not None else BASE_DEFAULTS["W"])
    dc_f = dc if dc is not None else (dc_s if dc_s is not None else BASE_DEFAULTS["dc"])
    r_mm_f = r_maj_maj if r_maj_maj is not None else (r_mm_s if r_mm_s is not None else PROFILE_DEFAULTS["compound"]["r_maj_maj"])
    r_mn_f = r_maj_min if r_maj_min is not None else (r_mn_s if r_mn_s is not None else PROFILE_DEFAULTS["compound"]["r_maj_min"])
    r_min_maj_f = r_min_maj if r_min_maj is not None else (r_min_maj_s if r_min_maj_s is not None else PROFILE_DEFAULTS["compound"]["r_min_maj"])
    r_min_min_f = r_min_min if r_min_min is not None else (r_min_min_s if r_min_min_s is not None else PROFILE_DEFAULTS["compound"]["r_min_min"])
    default_bev_a = PROFILE_DEFAULTS["ffbe"]["bev_a"] if profile == "ffbe" else PROFILE_DEFAULTS["cbe"]["bev_a"]
    bev_a_f = bev_a if bev_a is not None else (bev_a_s if bev_a_s is not None else default_bev_a)
    land_f = land if land is not None else (land_s if land_s is not None else BASE_DEFAULTS["land"])
    bev_d_f = bev_d if bev_d is not None else (bev_d_s if bev_d_s is not None else PROFILE_DEFAULTS["cbe"]["bev_d"])
    blend_r_f = blend_r if blend_r is not None else (blend_r_s if blend_r_s is not None else PROFILE_DEFAULTS["ffbe"]["blend_r"])

    # 2. Ограничение Bevel Angle (1..60°) — сквозное для всех форм.
    bev_a_f = min(60.0, max(1.0, float(bev_a_f)))
    # -----------------------------------

    w_val = max(0.1, float(w_f))
    l_val = max(w_val, w_val if l is None else float(l))

    # 3. Ограничение Land сверху, чтобы чаша никогда не схлопывалась в 0 (span >= 0.10 мм).
    land_max = _max_land_for_width(w_val)
    land_val = min(max(0.0, float(land_f)), land_max)

    s_min = max(0.01, w_val / 2.0 - land_val)
    s_maj = max(0.01, l_val / 2.0 - land_val)
    concave_span = s_min

    # Общий геометрический потолок глубины чаши:
    # Dc <= span; для Round дополнительно 2*Dc + Hb_min <= W => Dc <= (W - 0.01)/2.
    dc_hard_max = round(concave_span, 4)
    if shape == "round":
        dc_hard_max = min(dc_hard_max, round(max(0.01, (w_val - 0.01) / 2.0), 4))

    editable_min = (
        (shape == "round" and profile in ("concave", "cbe"))
        or (shape == "capsule" and profile in ("concave", "cbe"))
    )
    editable_maj = False
    is_concave = profile == "concave"

    dc_f = max(0.01, float(dc_f))

    # --- Ограничения по профилям ---
    if is_concave:
        if dc_f > dc_hard_max:
            dc_f = _clamp_to_step_range(dc_hard_max, 0.01, dc_hard_max, step=0.01)

        if trig == "input-rc-min" and rc_min is not None:
            if rc_min < concave_span:
                rc_min = round(float(np.ceil(concave_span / 0.01) * 0.01), 4)
            new_dc = _calc_dc_from_rc(s_min, rc_min)
            if new_dc is not None:
                dc_f = min(max(0.01, new_dc), dc_hard_max)

    elif profile == "cbe":
        # Единые ограничения CBE для Round, Capsule, Modified Capsule и Oval:
        # сначала не даём фаске перехлестнуть центр чаши (r_in > 0), затем ограничиваем Dc по касательной.
        bev_d_max = _cbe_max_bevel_depth(concave_span, bev_a_f, dc_hard_max)
        if bev_d_f > bev_d_max or bev_d_f < 0.01:
            bev_d_f = _clamp_to_step_range(bev_d_f, 0.01, bev_d_max, step=0.01)
        min_dc = round(bev_d_f + 0.01, 4)

        dc_max_tan, rc_min_tan = _round_cbe_tangent_limits(concave_span, bev_d_f, bev_a_f)
        dc_hi = min(dc_hard_max, dc_max_tan) if dc_max_tan is not None else dc_hard_max
        if dc_hi < min_dc:
            dc_hi = max(0.01, dc_hi)
            bev_d_f = round(max(0.01, dc_hi - 0.01), 4)
            min_dc = round(bev_d_f + 0.01, 4)

        if trig == "input-rc-min" and editable_min and rc_min is not None and rc_min_tan is not None:
            if rc_min < rc_min_tan:
                rc_min = round(float(np.ceil(rc_min_tan / 0.01) * 0.01), 4)
            new_dc = _calc_dc_from_cbe_rc(s_min, rc_min, bev_d_f, bev_a_f)
            if new_dc is not None:
                dc_f = new_dc

        if dc_f < min_dc:
            dc_f = min_dc
        if dc_f > dc_hi:
            dc_f = _clamp_to_step_range(dc_hi, min_dc, dc_hi, step=0.01)

    elif profile in ("compound", "modified_oval"):
        if shape == "oval" and profile == "compound":
            # Oval COM: проверяем обе оси — длинную (R_maj_maj/min по s_maj) и короткую (R_min_maj/min по s_min).
            r_mm_f, r_mn_f, lo_maj, hi_maj = _clamp_compound_pair(
                s_maj, r_mm_f, r_mn_f, dc_f, dc_hard_max,
                trig == "input-r-maj-maj", trig == "input-r-maj-min",
            )
            r_min_maj_f, r_min_min_f, lo_min, hi_min = _clamp_compound_pair(
                s_min, r_min_maj_f, r_min_min_f, dc_f, dc_hard_max,
                trig == "input-r-min-maj", trig == "input-r-min-min",
            )
            lo = max(0.01, lo_maj, lo_min)
            hi = min(dc_hard_max, hi_maj, hi_min)
            if lo > hi:
                dc_f = round(max(0.01, hi), 4)
                # Подтягиваем центральные радиусы так, чтобы обе оси сошлись на dc_f.
                r_maj_need = (s_maj**2 + dc_f**2) / (2.0 * dc_f)
                r_min_need = (s_min**2 + dc_f**2) / (2.0 * dc_f)
                if r_mm_f < r_maj_need:
                    r_mm_f = round(float(np.ceil(r_maj_need / 0.01) * 0.01), 4)
                if r_min_maj_f < r_min_need:
                    r_min_maj_f = round(float(np.ceil(r_min_need / 0.01) * 0.01), 4)
            else:
                if dc_f < lo:
                    dc_f = round(lo, 4)
                if dc_f > hi:
                    dc_f = round(hi, 4)
        else:
            # Round COM и Oval MOD: профиль строится по s_min с парой (R_maj_maj, R_maj_min).
            r_mm_f, r_mn_f, lo, hi = _clamp_compound_pair(
                s_min, r_mm_f, r_mn_f, dc_f, dc_hard_max,
                trig == "input-r-maj-maj", trig == "input-r-maj-min",
            )
            if dc_f < lo:
                dc_f = round(lo, 4)
            if dc_f > hi:
                dc_f = round(hi, 4)

    elif profile == "ffre":
        r_edge_val = r_edge if r_edge is not None else PROFILE_DEFAULTS["ffre"]["r_edge"]
        dc_max_ffre = _ffre_dc_max_from_r_edge(concave_span, r_edge_val)
        # Для Oval FFRE дополнительно требуем inset < W/2 - 0.02 - Land = concave_span - 0.02.
        if shape == "oval":
            oval_ffre_max = _ffre_dc_max_from_r_edge(max(0.01, concave_span - 0.02), r_edge_val)
            if oval_ffre_max is not None:
                dc_max_ffre = min(dc_max_ffre, oval_ffre_max) if dc_max_ffre is not None else oval_ffre_max
        dc_hi = min(dc_hard_max, dc_max_ffre) if dc_max_ffre is not None else dc_hard_max
        if dc_f > dc_hi:
            dc_f = _clamp_to_step_range(dc_hi, 0.01, dc_hi, step=0.01)

    elif profile == "ffbe":
        # Сначала зажимаем Blend_R так, чтобы при любом Land/W оставалась ненулевая площадка и Dc_max >= 0.01.
        span_ffbe = max(0.01, concave_span - 0.02) if shape == "oval" else concave_span
        blend_r_max = _ffbe_max_blend_r(span_ffbe, bev_a_f)
        if blend_r_f > blend_r_max or blend_r_f < 0.01:
            blend_r_f = _clamp_to_step_range(blend_r_f, 0.01, blend_r_max, step=0.01)
        dc_max_ffbe = _ffbe_dc_max_from_ref_flat(span_ffbe, blend_r_f, bev_a_f)
        dc_hi = min(dc_hard_max, dc_max_ffbe) if dc_max_ffbe is not None else dc_hard_max
        if dc_f > dc_hi:
            dc_f = _clamp_to_step_range(dc_hi, 0.01, dc_hi, step=0.01)
        if blend_r_f > dc_f:
            blend_r_f = round(max(0.01, dc_f), 4)

    dc_f = max(0.01, float(dc_f))

    # Final calculations for Rc values
    def rc_min_from_dc(v):
        if profile == "cbe":
            return _calc_cbe_rc_from_dc(s_min, v, bev_d_f, bev_a_f)
        return _calc_rc_from_dc(s_min, v)

    def rc_maj_from_dc(v):
        if shape == "oval":
            if profile == "cbe":
                return _calc_cbe_rc_from_dc(s_maj, v, bev_d_f, bev_a_f)
            if profile == "concave":
                return _calc_rc_from_dc(s_maj, v)
        return None

    new_rc_min = rc_min_from_dc(dc_f)
    new_rc_maj = rc_maj_from_dc(dc_f)

    out_rc_min = _out_if_changed(new_rc_min, rc_min) if new_rc_min is not None else dash.no_update
    out_rc_maj = _out_if_changed(new_rc_maj, rc_maj) if new_rc_maj is not None else dash.no_update
    out_dc = _out_if_changed(dc_f, dc)
    out_w = _out_if_changed(w_f, w)
    out_rmm = _out_if_changed(r_mm_f, r_maj_maj)
    out_rmn = _out_if_changed(r_mn_f, r_maj_min)
    out_beva = _out_if_changed(bev_a_f, bev_a)
    out_land = _out_if_changed(land_val, land)
    out_bevd = _out_if_changed(bev_d_f, bev_d)
    out_blendr = _out_if_changed(blend_r_f, blend_r)
    out_r_min_maj = _out_if_changed(r_min_maj_f, r_min_maj)
    out_r_min_min = _out_if_changed(r_min_min_f, r_min_min)

    if trig == "input-rc-min" and editable_min:
        curr_rc = rc_min if rc_min is not None else rc_min_s
        if curr_rc is not None:
            out_rc_min = _out_if_changed(curr_rc, rc_min)
    if trig == "input-rc-maj" and editable_maj:
        curr_rc = rc_maj if rc_maj is not None else rc_maj_s
        if curr_rc is not None:
            out_rc_maj = _out_if_changed(curr_rc, rc_maj)

    return (
        out_rc_min,
        out_rc_maj,
        out_dc,
        out_w,
        out_rmm,
        out_rmn,
        out_beva,
        out_land,
        out_bevd,
        out_blendr,
        out_r_min_maj,
        out_r_min_min,
    )

@callback(
    Output("calc-constant", "data"),
    [
        Input("lock-density", "n_clicks"),
        Input("lock-weight", "n_clicks"),
        Input("lock-tt", "n_clicks")
    ],
    State("calc-constant", "data"),
    prevent_initial_call=True
)
def handle_lock_clicks(n_d, n_w, n_t, current_constant):
    trig = ctx.triggered_id
    if trig == "lock-density": return "density"
    if trig == "lock-weight": return "weight"
    if trig == "lock-tt": return "thickness"
    return dash.no_update

@callback(
    [
        Output("lock-density", "children"),
        Output("lock-weight", "children"),
        Output("lock-tt", "children"),
    ],
    Input("calc-constant", "data")
)
def update_lock_icons(constant):
    def lock_icon(is_locked):
        state_class = "is-locked" if is_locked else "is-unlocked"
        return html.Span(
            className=f"tablet-lock-icon {state_class}",
            **{"aria-hidden": "true"},
        )

    return (
        lock_icon(constant == "density"),
        lock_icon(constant == "weight"),
        lock_icon(constant == "thickness"),
    )
