"""Core geometry, 2D renderer, profile catalog, and Dash app regression tests."""

import math
from pathlib import Path

import pytest

from Profiles.generate_svg import build_params, calc_codes_for_entry
from core.catalog import (
    PARAM_SECTIONS,
    PROFILE_MAP,
    SHAPE_MAP,
    entry_description,
    entry_summary,
    get_catalog,
    model_type_label,
    param_label,
    profile_label,
    shape_label,
    svg_url,
)
from core.engine import generate_mesh
from core.i18n import t
from core.renderer import _SYMBOLIC_DIM_CODES, render_tablet

ROOT = Path(__file__).resolve().parent.parent
CATALOG = get_catalog()
ALL_PROFILE_IDS = [entry["code"] for entry in CATALOG]


def _entry_params(entry):
    shape, is_mod = SHAPE_MAP[entry["shape"]]
    profile = PROFILE_MAP[entry["profile"]]
    return build_params(shape, profile, is_mod, calc_codes=calc_codes_for_entry(entry))


@pytest.mark.parametrize("entry", CATALOG, ids=ALL_PROFILE_IDS)
def test_geometry_mesh_and_metrics_all_17_profiles(entry):
    params = _entry_params(entry)
    mesh = generate_mesh(params)
    metrics = mesh["metrics"]

    for key in ("Die_Hole_SA", "Cup_Volume", "Cup_SA", "Perimeter", "Tablet_SA", "Tablet_Vol"):
        val = metrics[key]
        assert isinstance(val, (int, float))
        assert math.isfinite(val) and val > 0, f"{entry['code']}: invalid {key}={val}"

    # Thickness invariant: Tt = Hb + 2 * Dc
    assert math.isclose(params["Tt"], params["Hb"] + 2 * params["Dc"], abs_tol=1e-4)

    # Tablet volume must exceed belly band volume alone (positive cup volume on both faces)
    assert metrics["Tablet_Vol"] > metrics["Die_Hole_SA"] * params["Hb"]


@pytest.mark.parametrize("style", ["web", "iso_pdf"])
def test_render_2d_web_and_iso_pdf(style):
    entry = CATALOG[0]  # Round CON
    params = _entry_params(entry)
    params["render_2d_symbolic_labels"] = False
    params["render_2d_style"] = style
    params["render_2d_format"] = "svg"
    mesh = generate_mesh(params)
    uri = render_tablet(mesh, params, lang="en")
    assert uri.startswith("data:image/svg+xml;base64,")
    assert len(uri) > 1000


def test_catalog_completeness_and_svg_assets():
    assert len(CATALOG) == 17
    valid_codes = set(_SYMBOLIC_DIM_CODES.values()) | {"α"}

    for entry in CATALOG:
        assert entry["shape"] in SHAPE_MAP
        assert entry["profile"] in PROFILE_MAP
        assert entry.get("formulas"), f"{entry['code']}: missing formulas"

        for lang in ("en", "ru", "cn"):
            assert shape_label(entry["shape"], lang)
            assert profile_label(entry["profile"], lang)
            assert entry_summary(entry, lang), f"{entry['code']}: missing summary ({lang})"
            assert entry_description(entry, lang), f"{entry['code']}: missing description ({lang})"
            lbl = model_type_label(entry, lang)
            assert lbl and not lbl.startswith("catalog."), f"{entry['code']}: missing model label ({lang})"

            url = svg_url(entry, lang)
            rel_path = url.lstrip("/")
            svg_file = ROOT / rel_path
            assert svg_file.exists(), f"Missing SVG asset: {rel_path}"
            head = svg_file.read_text(encoding="utf-8")[:500]
            assert "<svg" in head

            for section in PARAM_SECTIONS:
                for p in entry.get(section) or []:
                    assert p["code"] in valid_codes, f"{entry['code']}: unknown symbol {p['code']}"
                    resolved = param_label(p, lang)
                    assert resolved and not resolved.startswith("dim."), (
                        f"{entry['code']}: unresolved label_key {p.get('label_key')} ({lang})"
                    )


@pytest.mark.parametrize("lang", ["en", "ru", "cn"])
def test_help_and_catalog_i18n_keys(lang):
    from components.catalog import tip_force_reference_view

    required = [
        "help.button",
        "help.title",
        "help.tab_catalog",
        "help.tab_tip_force",
        "help.shape_label",
        "help.profile_label",
        "help.compare",
        "help.only_diff",
        "help.no_profile",
        "catalog.section_shape",
        "catalog.section_cup",
        "catalog.section_edge",
        "catalog.section_common",
        "catalog.math_toggle",
        "catalog.legend_input",
        "catalog.legend_calc",
        "catalog.badge_auto",
        "catalog.no_diff",
        "catalog.metrics_note",
        "tip_force_ref.intro",
        "tip_force_ref.natoli_title",
        "tip_force_ref.tsm_title",
        "tip_force_ref.table_title",
        "tip_force_ref.factors_title",
        "tip_force_ref.formulas_toggle",
        "tip_force_ref.disclaimer",
    ]
    for key in required:
        val = t(key, lang)
        assert val and val != key, f"Missing translation {key} for lang={lang}"

    view = tip_force_reference_view(lang)
    assert view is not None


def test_dash_app_setup_and_callbacks():
    import app

    app.app._setup_server()
    assert len(app.app.callback_map) >= 55
