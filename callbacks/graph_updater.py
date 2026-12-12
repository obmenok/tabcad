import dash
import base64
import traceback
import logging
import time
import hashlib
import json
from urllib.parse import unquote
from dash import Input, Output, State, callback, html, dcc, ctx
import dash_bootstrap_components as dbc
import plotly.io as pio
from core.engine import generate_mesh
from core.renderer import render_tablet
from core.renderer_3d import render_tablet_3d
from core.stl_exporter import generate_tablet_stl
from core.tip_force import calculate_tip_force
from core.pdf_generator import (
    TabletPDFGenerator,
    pdf_supports_svg_drawings,
    ISO_SCALE_FACTORS,
)
from core.defaults import BASE_DEFAULTS, PROFILE_DEFAULTS, BISECT_DEFAULTS, SHAPE_SPECIFIC
from core import db
from core.rate_limiter import check_export_rate_limit

logger = logging.getLogger("gunicorn.error")
try:
    # Avoid remote MathJax resolution inside headless Docker during kaleido startup.
    # This often removes long hangs on first static export call.
    pio.kaleido.scope.mathjax = None
except Exception:
    pass


MESH_PARAM_KEYS = (
    "shape",
    "profile",
    "is_modified",
    "W",
    "L",
    "Re",
    "Rs",
    "Land",
    "Dc",
    "Hb",
    "b_type",
    "b_depth",
    "b_angle",
    "b_Ri",
    "b_cruciform",
    "b_double_sided",
    "R_maj_maj",
    "R_maj_min",
    "R_min_maj",
    "R_min_min",
    "Rc_min",
    "Rc_maj",
    "Bev_A",
    "Bev_D",
    "R_edge",
    "Blend_R",
)


def _mesh_params_hash(params: dict) -> str:
    subset = {key: params.get(key) for key in MESH_PARAM_KEYS}
    payload = json.dumps(subset, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.md5(payload.encode("utf-8")).hexdigest()


def _pdf_drawing_zone_size_mm(params):
    orientation = str(params.get("pdf_orientation", "portrait")).lower()
    if orientation == "landscape":
        # Fixed zone from core/pdf_generator.py::_landscape_drawing_zone
        return 130.0, 130.0
    # Fixed zone from core/pdf_generator.py::_portrait_drawing_zone
    return 130.0, 130.0


def _pick_iso_scale_from_bounds(bounds, zone_w_mm, zone_h_mm, geom_w=0, geom_h=0, current_scale=1.0):
    if not isinstance(bounds, dict):
        return 1.0
    try:
        obj_w = float(bounds["content_xmax"]) - float(bounds["content_xmin"])
        obj_h = float(bounds["content_ymax"]) - float(bounds["content_ymin"])
    except Exception:
        return 1.0
        
    obj_w = max(1e-6, obj_w)
    obj_h = max(1e-6, obj_h)
    
    # Calculate physical size with the current scale
    current_phys_w = obj_w * current_scale
    current_phys_h = obj_h * current_scale
    
    # Extract the constant padding (gaps, text sizes, arrows) in physical mm
    # (geom_w is the pure geometry width in data units)
    padding_w = max(0.0, current_phys_w - geom_w * current_scale)
    padding_h = max(0.0, current_phys_h - geom_h * current_scale)
    
    fits = []
    for s in ISO_SCALE_FACTORS:
        # A new scale s only scales the pure geometry.
        # The padding remains constant in physical mm on the printed page.
        new_phys_w = geom_w * s + padding_w
        new_phys_h = geom_h * s + padding_h
        if new_phys_w <= zone_w_mm and new_phys_h <= zone_h_mm:
            fits.append(s)
            
    return max(fits) if fits else 1.0


@callback(
    Output("download-pdf", "data"),
    Input("export-pdf-btn", "n_clicks"),
    [
        State("shape-dropdown", "value"),
        State("profile-dropdown", "value"),
        State("modified-switch", "value"),
        State("input-w", "value"),
        State("input-l", "value"),
        State("input-re", "value"),
        State("input-rs", "value"),
        State("input-dc", "value"),
        State("input-rc-min", "value"),
        State("input-rc-maj", "value"),
        State("input-land", "value"),
        State("input-hb", "value"),
        State("input-tt", "value"),
        State("input-bev-d", "value"),
        State("input-bev-a", "value"),
        State("input-r-edge", "value"),
        State("input-blend-r", "value"),
        State("input-r-maj-maj", "value"),
        State("input-r-maj-min", "value"),
        State("input-r-min-maj", "value"),
        State("input-r-min-min", "value"),
        State("bisect-type", "value"),
        State("input-b-width", "value"),
        State("input-b-depth", "value"),
        State("input-b-angle", "value"),
        State("input-b-ri", "value"),
        State("bisect-cruciform", "value"),
        State("bisect-double-sided", "value"),
        State("input-density", "value"),
        State("input-tip-force-steel", "value"),
        State("input-tip-force-method", "value"),
        State("app-settings-store", "data"),
        State("user-token-store", "data"),
    ],
    prevent_initial_call=True,
)
def export_pdf_callback(
    n_clicks,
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
    tt,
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
    density,
    tip_force_steel,
    tip_force_method,
    app_settings,
    user_token,
):
    if not n_clicks:
        return dash.no_update
    user_id = db.register_or_get_user(user_token)
    if not user_id:
        return dash.no_update
    rate_limit = check_export_rate_limit("pdf", user_token)
    if not rate_limit.allowed:
        logger.warning(
            "PDF export rate-limited: reason=%s retry_after=%ss",
            rate_limit.reason,
            rate_limit.retry_after_seconds,
        )
        return dash.no_update

    try:
        params = _build_params(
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
            tt,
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
            density=density,
        )
        params["tip_force_steel"] = tip_force_steel if tip_force_steel else BASE_DEFAULTS["tip_force_steel"]
        params["tip_force_method"] = tip_force_method if tip_force_method else BASE_DEFAULTS["tip_force_method"]
        if app_settings:
            params.update(app_settings)
        params["is_pdf_export"] = True

        mesh_data = generate_mesh(params)
        metrics = mesh_data.get("metrics", {})

        # Generate high-res 2D drawing for PDF with SHADING enabled
        params_2d = dict(params)
        params_2d["render_2d_shaded"] = True
        params_2d["render_2d_style"] = "iso_pdf"
        params_2d["render_2d_tight_bbox"] = False
        params_2d["render_2d_use_annotation_bounds"] = True
        zone_w_mm, zone_h_mm = _pdf_drawing_zone_size_mm(params)
        params_2d["render_2d_format"] = "svg" if pdf_supports_svg_drawings() else "png"
        
        # Compute pure geometry sizes for accurate scale calculation
        w_val = float(params["W"])
        l_val = float(params["L"])
        if shape == "round":
            l_val = w_val
        tt_val = float(params["Tt"])
        geom_w = w_val + tt_val
        geom_h = l_val + tt_val
        
        # Multi-pass stabilization:
        # 1) detect ISO scale by true annotated bounds
        # 2) render with inverse text compensation for fixed visual font size in PDF
        # We loop until both the scale and the bounding box width (view_w) stabilize.
        iso_scale_ratio = 1.0
        prev_view_w = None
        for _ in range(5):
            params_2d["render_2d_pdf_scale_ratio"] = iso_scale_ratio
            drawing_2d_b64 = render_tablet(mesh_data, params_2d, dpi=300)
            
            bounds = params_2d.get("_render_2d_bounds")
            view_w = (bounds["view_xmax"] - bounds["view_xmin"]) if bounds else 0
            
            detected = _pick_iso_scale_from_bounds(
                bounds,
                zone_w_mm,
                zone_h_mm,
                geom_w=geom_w,
                geom_h=geom_h,
                current_scale=iso_scale_ratio
            )
            
            scale_stable = abs(detected - iso_scale_ratio) < 1e-9
            view_stable = prev_view_w is not None and abs(view_w - prev_view_w) < 1e-3
            
            if scale_stable and view_stable:
                break
                
            iso_scale_ratio = detected
            prev_view_w = view_w
            
        # Crucial: use the EXACT scale that was used to generate the final drawing_2d_b64
        params_2d["_render_2d_scale_ratio"] = params_2d["render_2d_pdf_scale_ratio"]

        # Capture 3D view for PDF (Isometric only) - only if enabled in settings.
        # If static image export backend is unavailable in the deployment env (e.g. missing kaleido),
        # do not fail the whole PDF export: continue with 2D-only PDF.
        import base64
        views_3d = []
        if params.get("pdf_include_3d", True):
            try:
                for preset in ["Isometric"]:
                    p_3d = dict(params)
                    p_3d["view_preset"] = preset.lower()
                    p_3d["render_mode"] = "shaded"
                    p_3d["show_bbox"] = False
                    fig_3d = render_tablet_3d(mesh_data, p_3d)

                    # Absolute clean layout for export
                    fig_3d.update_layout(
                        paper_bgcolor="white",
                        plot_bgcolor="white",
                        scene=dict(
                            xaxis=dict(visible=False),
                            yaxis=dict(visible=False),
                            zaxis=dict(visible=False)
                        )
                    )
                    img_bytes = fig_3d.to_image(
                        format="png",
                        width=500,
                        height=500,
                        engine="kaleido",
                    )
                    b64 = f"data:image/png;base64,{base64.b64encode(img_bytes).decode('ascii')}"
                    views_3d.append((b64, preset))
            except Exception as e:
                logger.warning(
                    "Warning in export_pdf_callback: failed to render 3D for PDF, fallback to 2D-only PDF. %s",
                    e,
                )

        # Generate PDF in a temporary file
        import tempfile
        import os

        # We create a temporary file and close it immediately so PDFGenerator can open it
        fd, temp_pdf_path = tempfile.mkstemp(suffix=".pdf", prefix=f"tablet_specification_{shape}_{profile}_")
        os.close(fd)

        gen = TabletPDFGenerator(
            temp_pdf_path,
            params_2d,
            metrics,
            drawing_2d_b64=drawing_2d_b64,
            views_3d=views_3d,
        )
        gen.generate()

        # Define the filename the user will see when downloading
        download_name = f"tablet_specification_{shape}_{profile}.pdf"

        # Send file to user
        data = dcc.send_file(temp_pdf_path, filename=download_name)

        # Note: dcc.send_file will read the file. Dash does not currently have a built-in 
        # automatic cleanup for files sent via send_file, but storing them in the OS temp directory 
        # means the OS will clean them up periodically, keeping our project root clean.
        return data
    except Exception as e:
        logger.error("Error in export_pdf_callback: %s", e)
        logger.error(traceback.format_exc())
        return dash.no_update


def _build_params(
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
    tt,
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
    density=None,
    drawing_2d_shaded=False,
    view_preset="isometric",
    show_edges=False,
    show_bbox=False,
    render_2d_style="web",
    render_2d_format="svg",
):
    return {
        "shape": shape,
        "profile": profile,
        "is_modified": bool(is_mod),
        "W": w if w is not None else BASE_DEFAULTS["W"],
        "L": l if l is not None else BASE_DEFAULTS["L"],
        "Re": re if re is not None else SHAPE_SPECIFIC["oval"]["re"],
        "Rs": rs if rs is not None else SHAPE_SPECIFIC["oval"]["rs"],
        "Dc": dc if dc is not None else BASE_DEFAULTS["dc"],
        "Rc_min": rc_min if rc_min is not None else PROFILE_DEFAULTS["concave"]["rc_min"],
        "Rc_maj": rc_maj if rc_maj is not None else PROFILE_DEFAULTS["concave"]["rc_maj"],
        "Land": land if land is not None else BASE_DEFAULTS["land"],
        "Hb": hb if hb is not None else BASE_DEFAULTS["hb"],
        "Tt": tt if tt is not None else BASE_DEFAULTS["tt"],
        "density": density if density is not None else BASE_DEFAULTS["density"],
        "Bev_D": bev_d if bev_d is not None else PROFILE_DEFAULTS["cbe"]["bev_d"],
        "Bev_A": bev_a if bev_a is not None else PROFILE_DEFAULTS["cbe"]["bev_a"],
        "R_edge": r_edge if r_edge is not None else PROFILE_DEFAULTS["ffre"]["r_edge"],
        "Blend_R": blend_r if blend_r is not None else PROFILE_DEFAULTS["ffbe"]["blend_r"],
        "R_maj_maj": r_maj_maj if r_maj_maj is not None else PROFILE_DEFAULTS["compound"]["r_maj_maj"],
        "R_maj_min": r_maj_min if r_maj_min is not None else PROFILE_DEFAULTS["compound"]["r_maj_min"],
        "R_min_maj": r_min_maj if r_min_maj is not None else PROFILE_DEFAULTS["compound"]["r_min_maj"],
        "R_min_min": r_min_min if r_min_min is not None else PROFILE_DEFAULTS["compound"]["r_min_min"],
        "b_type": b_type if b_type is not None else "none",
        "b_width": b_width if b_width is not None else BISECT_DEFAULTS["standard"]["width"],
        "b_depth": b_depth if b_depth is not None else BISECT_DEFAULTS["standard"]["depth"],
        "b_angle": b_angle if b_angle is not None else BISECT_DEFAULTS["standard"]["angle"],
        "b_Ri": b_ri if b_ri is not None else BISECT_DEFAULTS["standard"]["ri"],
        "b_cruciform": bool(b_cruciform and "on" in b_cruciform),
        "b_double_sided": bool(b_double_sided and "on" in b_double_sided),
        "view_preset": view_preset or "isometric",
        "render_mode": "edges" if bool(show_edges) else "shaded",
        "show_bbox": bool(show_bbox),
        "render_2d_shaded": bool(drawing_2d_shaded),
        "render_2d_style": render_2d_style or "web",
        "render_2d_format": render_2d_format or "svg",
    }


def _build_calc_html(metrics, density, tip_force_value=None, lang="en"):
    from core.i18n import t
    m = metrics
    tablet_sa = float(m.get("Tablet_SA", 0.0) or 0.0)
    tablet_vol = float(m.get("Tablet_Vol", 0.0) or 0.0)
    tablet_sa_v = (tablet_sa / tablet_vol) if tablet_vol > 1e-12 else 0.0

    def fmt4(value):
        return f"{float(value):.4f}".replace(".", ",")

    def label_with_unit(label, unit):
        return f"{label}, {unit}" if unit else label

    def calc_table_row(label, value, unit=None, is_text=False):
        display_value = str(value) if is_text else fmt4(value)
        return dbc.InputGroup(
            [
                dbc.InputGroupText(
                    label_with_unit(label, unit),
                    className="tablet-input-label calc-table-label",
                    style={"width": "70%"},
                ),
                html.Div(
                    display_value,
                    className="tablet-input-control calc-table-value",
                ),
            ],
            className="mb-2 input-group-sm",
            size="sm",
        )

    calc_rows = [
        calc_table_row(
            t("calc.die_hole_sa", lang),
            m.get("Die_Hole_SA", 0),
            t("units.mm2", lang),
        ),
        calc_table_row(t("calc.cup_sa", lang), m.get("Cup_SA", 0), t("units.mm2", lang)),
        calc_table_row(
            t("calc.cup_vol", lang),
            m.get("Cup_Volume", 0),
            t("units.mm3", lang),
        ),
        calc_table_row(t("calc.tablet_sa", lang), tablet_sa, t("units.mm2", lang)),
        calc_table_row(t("calc.tablet_vol", lang), tablet_vol, t("units.mm3", lang)),
        calc_table_row(t("calc.tablet_sa_v", lang), tablet_sa_v, t("units.inv_mm", lang)),
        calc_table_row(t("calc.perimeter", lang), m.get("Perimeter", 0), t("units.mm", lang)),
    ]

    if tip_force_value is not None:
        tip_force_label = t("tip_force.max", lang).split(",", 1)[0]
        if lang == "en":
            tip_force_label = "Max Tip Force"
        tip_force_unit = t("units.kn", lang)
        calc_rows.append(
            calc_table_row(
                tip_force_label,
                tip_force_value,
                tip_force_unit,
                is_text=True,
            )
        )

    return html.Div(
        [
            html.Div(
                t("calc.title", lang),
                className="fw-bold text-secondary mb-2",
                style={"fontSize": "1rem"},
            ),
            html.Div(
                calc_rows,
                className="dimensions-table-block calculations-table-block",
            ),
        ],
        style={"fontSize": "14px"},
    )


@callback(
    [
        Output("tablet-drawing", "src"),
        Output("drawing-2d-png-src", "data"),
        Output("tablet-3d", "children"),
        Output("mesh-data-store", "data"),
    ],
    [
        Input("btn-generate", "n_clicks"),
        Input("drawing-2d-shaded", "data"),
        Input("plotly-view-preset", "data"),
        Input("plotly-show-edges", "data"),
        Input("plotly-show-bbox", "data"),
        Input("viewer-mode-store", "data"),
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
        Input("input-hb", "value"),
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
        Input("lang-store", "data"),
    ],
    State("app-settings-store", "data"),
    prevent_initial_call=True,
)
def generate_graphics(
    n_clicks,
    drawing_2d_shaded,
    view_preset,
    show_edges,
    show_bbox,
    viewer_mode,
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
    tt,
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
    lang,
    app_settings,
):
    if w is None or dc is None or profile is None:
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update

    t_total_start = time.perf_counter()
    trigger = ctx.triggered_id
    print(
        (
            "generate_graphics start: "
            f"trigger={trigger}, n_clicks={n_clicks}, shape={shape}, profile={profile}, "
            f"modified={bool(is_mod)}"
        ),
        flush=True,
    )

    params = _build_params(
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
        tt,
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
        drawing_2d_shaded=drawing_2d_shaded,
        view_preset=view_preset,
        show_edges=show_edges,
        show_bbox=show_bbox,
    )
    if app_settings:
        params.update(app_settings)

    try:
        t_mesh_start = time.perf_counter()
        mesh_data = generate_mesh(params)
        print(
            f"generate_graphics mesh: {(time.perf_counter() - t_mesh_start):.3f}s",
            flush=True,
        )

        viewer_mode = (viewer_mode or "2d").lower()
        render_2d_active = viewer_mode != "3d"
        render_3d_active = viewer_mode == "3d"

        img_src = dash.no_update
        png_src = dash.no_update
        fig_3d = dash.no_update

        if render_2d_active:
            t_svg_start = time.perf_counter()
            img_src = render_tablet(mesh_data, params, lang=lang or "en")
            png_src = None
            print(
                f"generate_graphics render_2d_svg: {(time.perf_counter() - t_svg_start):.3f}s",
                flush=True,
            )
        else:
            print("generate_graphics render_2d_svg: skipped", flush=True)

        if render_3d_active:
            t_3d_start = time.perf_counter()
            fig = render_tablet_3d(mesh_data, params)
            print(
                f"generate_graphics render_3d: {(time.perf_counter() - t_3d_start):.3f}s",
                flush=True,
            )

            fig_3d = dcc.Graph(
                figure=fig,
                style={"height": "100%", "width": "100%"},
                config={"displaylogo": False, "displayModeBar": False, "responsive": True},
                id="tablet-3d-graph",
            )
        else:
            print("generate_graphics render_3d: skipped", flush=True)
        print(
            f"generate_graphics total: {(time.perf_counter() - t_total_start):.3f}s",
            flush=True,
        )
        mesh_store = {
            "metrics": mesh_data.get("metrics", {}),
            "params_hash": _mesh_params_hash(params),
        }
        return img_src, png_src, fig_3d, mesh_store
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Error in generate_graphics: {e}")
        return dash.no_update, dash.no_update, dash.no_update, dash.no_update


@callback(
    Output("download-2d", "data"),
    Input("drawing-download-png-btn", "n_clicks"),
    Input("drawing-download-svg-btn", "n_clicks"),
    State("tablet-drawing", "src"),
    State("drawing-2d-shaded", "data"),
    State("shape-dropdown", "value"),
    State("profile-dropdown", "value"),
    State("modified-switch", "value"),
    State("input-w", "value"),
    State("input-l", "value"),
    State("input-re", "value"),
    State("input-rs", "value"),
    State("input-dc", "value"),
    State("input-rc-min", "value"),
    State("input-rc-maj", "value"),
    State("input-land", "value"),
    State("input-hb", "value"),
    State("input-tt", "value"),
    State("input-bev-d", "value"),
    State("input-bev-a", "value"),
    State("input-r-edge", "value"),
    State("input-blend-r", "value"),
    State("input-r-maj-maj", "value"),
    State("input-r-maj-min", "value"),
    State("input-r-min-maj", "value"),
    State("input-r-min-min", "value"),
    State("bisect-type", "value"),
    State("input-b-width", "value"),
    State("input-b-depth", "value"),
    State("input-b-angle", "value"),
    State("input-b-ri", "value"),
    State("bisect-cruciform", "value"),
    State("bisect-double-sided", "value"),
    State("app-settings-store", "data"),
    State("lang-store", "data"),
    prevent_initial_call=True,
)
def download_2d_snapshot(
    png_clicks,
    svg_clicks,
    svg_src,
    drawing_2d_shaded,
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
    tt,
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
    app_settings,
    lang,
):
    trig = ctx.triggered_id

    if trig == "drawing-download-svg-btn":
        if not svg_src or not str(svg_src).startswith("data:"):
            return dash.no_update
        try:
            header, payload = str(svg_src).split(",", 1)
        except ValueError:
            return dash.no_update
        is_base64 = ";base64" in header
        mime = header[5:].split(";")[0]
        if mime != "image/svg+xml":
            return dash.no_update
        content = (
            base64.b64decode(payload).decode("utf-8")
            if is_base64
            else unquote(payload)
        )
        return dict(content=content, filename="tabletcad-2d.svg", type=mime)

    if trig != "drawing-download-png-btn" or not png_clicks:
        return dash.no_update

    if w is None or dc is None or profile is None:
        return dash.no_update

    t_start = time.perf_counter()
    print("download_2d_png start", flush=True)
    try:
        params = _build_params(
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
            tt,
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
            drawing_2d_shaded=drawing_2d_shaded,
            render_2d_format="png",
        )
        if app_settings:
            params.update(app_settings)
        mesh_data = generate_mesh(params)
        png_src = render_tablet(mesh_data, params, lang=lang or "en")
        if not png_src or not str(png_src).startswith("data:image/png;base64,"):
            return dash.no_update
        payload = str(png_src).split(",", 1)[1]
        binary = base64.b64decode(payload)
        print(
            f"download_2d_png done: {(time.perf_counter() - t_start):.3f}s",
            flush=True,
        )
        return dcc.send_bytes(lambda buffer: buffer.write(binary), "tabletcad-2d.png")
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Error in download_2d_snapshot: {e}", flush=True)
        return dash.no_update



@callback(
    Output("calc-output", "children"),
    [
        Input("mesh-data-store", "data"),
        Input("input-density", "value"),
        Input("input-tip-force-steel", "value"),
        Input("input-tip-force-method", "value"),
        Input("lang-store", "data"),
    ],
    [
        State("shape-dropdown", "value"),
        State("profile-dropdown", "value"),
        State("modified-switch", "value"),
        State("input-w", "value"),
        State("input-l", "value"),
        State("input-re", "value"),
        State("input-rs", "value"),
        State("input-dc", "value"),
        State("input-rc-min", "value"),
        State("input-rc-maj", "value"),
        State("input-land", "value"),
        State("input-hb", "value"),
        State("input-tt", "value"),
        State("input-bev-d", "value"),
        State("input-bev-a", "value"),
        State("input-r-edge", "value"),
        State("input-blend-r", "value"),
        State("input-r-maj-maj", "value"),
        State("input-r-maj-min", "value"),
        State("input-r-min-maj", "value"),
        State("input-r-min-min", "value"),
        State("bisect-type", "value"),
        State("input-b-width", "value"),
        State("input-b-depth", "value"),
        State("input-b-angle", "value"),
        State("input-b-ri", "value"),
        State("bisect-cruciform", "value"),
        State("bisect-double-sided", "value"),
    ],
    prevent_initial_call=False,
)
def update_calc_panel_live(
    mesh_store,
    density,
    tip_force_steel,
    tip_force_method,
    lang,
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
    tt,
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
    if w is None or dc is None or profile is None:
        return html.Div("Please enter valid dimensions", className="text-danger")

    params = _build_params(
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
        tt,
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
        density=density,
    )

    try:
        lang = lang or "en"
        params["tip_force_steel"] = tip_force_steel if tip_force_steel else BASE_DEFAULTS["tip_force_steel"]
        params["tip_force_method"] = tip_force_method if tip_force_method else BASE_DEFAULTS["tip_force_method"]
        tip_force = calculate_tip_force(params)
        tip_force_value = (
            tip_force["selected_force"]
            if tip_force["supported"] and tip_force["selected_force"] is not None
            else "N/A"
        )
        current_hash = _mesh_params_hash(params)
        metrics = None
        if (
            isinstance(mesh_store, dict)
            and mesh_store.get("params_hash") == current_hash
            and isinstance(mesh_store.get("metrics"), dict)
        ):
            metrics = mesh_store["metrics"]

        if metrics is None:
            mesh_data = generate_mesh(params)
            metrics = mesh_data["metrics"]

        return _build_calc_html(metrics, density, tip_force_value, lang)
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Error in update_calc_output: {e}")
        return html.Div(
            [
                html.H6("Invalid Geometry", className="text-danger fw-bold"),
                html.P("Current parameters result in impossible geometry. Please check your dimensions.", className="small mb-0")
            ],
            className="p-2 border border-danger rounded bg-light"
        )


@callback(
    Output("download-stl", "data"),
    Input("plotly-stl-btn", "n_clicks"),
    [
        State("shape-dropdown", "value"),
        State("profile-dropdown", "value"),
        State("modified-switch", "value"),
        State("input-w", "value"),
        State("input-l", "value"),
        State("input-re", "value"),
        State("input-rs", "value"),
        State("input-dc", "value"),
        State("input-rc-min", "value"),
        State("input-rc-maj", "value"),
        State("input-land", "value"),
        State("input-hb", "value"),
        State("input-tt", "value"),
        State("input-bev-d", "value"),
        State("input-bev-a", "value"),
        State("input-r-edge", "value"),
        State("input-blend-r", "value"),
        State("input-r-maj-maj", "value"),
        State("input-r-maj-min", "value"),
        State("input-r-min-maj", "value"),
        State("input-r-min-min", "value"),
        State("bisect-type", "value"),
        State("input-b-width", "value"),
        State("input-b-depth", "value"),
        State("input-b-angle", "value"),
        State("input-b-ri", "value"),
        State("bisect-cruciform", "value"),
        State("bisect-double-sided", "value"),
        State("user-token-store", "data"),
    ],
    prevent_initial_call=True,
)
def export_stl_callback(
    n_clicks,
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
    tt,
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
    user_token,
):
    if n_clicks is None:
        return dash.no_update
    rate_limit = check_export_rate_limit("stl", user_token)
    if not rate_limit.allowed:
        logger.warning(
            "STL export rate-limited: reason=%s retry_after=%ss",
            rate_limit.reason,
            rate_limit.retry_after_seconds,
        )
        return dash.no_update

    try:
        params = _build_params(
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
            tt,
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
        )

        mesh_data = generate_mesh(params)
        stl_bytes = generate_tablet_stl(mesh_data, params)

        filename = f"tablet_{shape}_{profile}.stl"
        return dcc.send_bytes(stl_bytes, filename)
    except (ValueError, ZeroDivisionError, OverflowError) as e:
        print(f"Error in export_stl_callback: {e}")
        return dash.no_update
