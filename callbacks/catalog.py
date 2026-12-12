"""Колбэки модалки «Справка» (каталог форм + справочник Max Tip Force)."""

from dash import Input, Output, State, callback, ctx, html

from core.catalog import (
    SHAPES,
    find_profile,
    profile_options,
    shape_label,
)
from core.i18n import t
from components.catalog import catalog_card, tip_force_reference_view


@callback(
    Output("help-modal", "is_open"),
    [Input("help-open-btn", "n_clicks"), Input("help-close-btn", "n_clicks")],
    [State("help-modal", "is_open")],
)
def toggle_help_modal(open_clicks, close_clicks, is_open):
    if open_clicks or close_clicks:
        return not is_open
    return is_open


@callback(
    [
        Output("help-active-tab", "data"),
        Output("help-tab-catalog-btn", "className"),
        Output("help-tab-tip-force-btn", "className"),
        Output("help-panel-catalog", "style"),
        Output("help-panel-tip-force", "style"),
        Output("catalog-legend-bar", "style"),
    ],
    [
        Input("help-tab-catalog-btn", "n_clicks"),
        Input("help-tab-tip-force-btn", "n_clicks"),
    ],
    [State("help-active-tab", "data")],
)
def switch_help_tab(cat_clicks, tf_clicks, current_tab):
    trig = ctx.triggered_id
    if trig == "help-tab-tip-force-btn":
        active = "tip_force"
    elif trig == "help-tab-catalog-btn":
        active = "catalog"
    else:
        active = current_tab or "catalog"

    is_cat = active == "catalog"
    return (
        active,
        "help-tab-btn is-active" if is_cat else "help-tab-btn",
        "help-tab-btn is-active" if not is_cat else "help-tab-btn",
        {"display": "block"} if is_cat else {"display": "none"},
        {"display": "block"} if not is_cat else {"display": "none"},
        {"display": "inline-flex"} if is_cat else {"display": "none"},
    )


@callback(
    Output("help-panel-tip-force", "children"),
    Input("lang-store", "data"),
)
def render_tip_force_tab(lang):
    return tip_force_reference_view(lang or "en")


@callback(
    Output("catalog-shape", "options"),
    Input("lang-store", "data"),
)
def update_catalog_shape_options(lang):
    lang = lang or "en"
    return [{"label": shape_label(s, lang), "value": s} for s in SHAPES]


@callback(
    [
        Output("catalog-profile-a", "options"),
        Output("catalog-profile-a", "value"),
        Output("catalog-profile-b", "options"),
        Output("catalog-profile-b", "value"),
    ],
    [Input("catalog-shape", "value"), Input("lang-store", "data")],
    [State("catalog-profile-a", "value"), State("catalog-profile-b", "value")],
)
def update_catalog_profiles(shape, lang, cur_a, cur_b):
    lang = lang or "en"
    options = profile_options(shape, lang) if shape else []
    values = [o["value"] for o in options]
    first = values[0] if values else None
    second = values[1] if len(values) > 1 else first

    # При смене языка сохраняем текущий выбор, при смене формы — сбрасываем.
    val_a = cur_a if cur_a in values else first
    val_b = cur_b if (cur_b in values and cur_b != val_a) else second
    return options, val_a, options, val_b


@callback(
    Output("catalog-compare-inline", "style"),
    Input("catalog-compare", "value"),
)
def toggle_compare_block(compare):
    if bool(compare):
        return {"display": "flex"}
    return {"display": "none"}


@callback(
    Output("catalog-cards", "children"),
    [
        Input("catalog-shape", "value"),
        Input("catalog-profile-a", "value"),
        Input("catalog-profile-b", "value"),
        Input("catalog-compare", "value"),
        Input("catalog-only-diff", "value"),
        Input("lang-store", "data"),
    ],
)
def render_catalog_cards(shape, profile_a, profile_b, compare, only_diff, lang):
    lang = lang or "en"
    entry_a = find_profile(shape, profile_a)
    if entry_a is None:
        return html.Div(t("help.no_profile", lang), className="text-secondary")

    compare_on = bool(compare)
    only = bool(only_diff)

    if compare_on:
        entry_b = find_profile(shape, profile_b)
        cards = [catalog_card(entry_a, lang, other=entry_b, only_diff=only, compare_mode=True)]
        if entry_b is not None:
            cards.append(catalog_card(entry_b, lang, other=entry_a, only_diff=only, compare_mode=True))
        return html.Div(cards, className="catalog-cards catalog-cards-compare")

    return html.Div(
        catalog_card(entry_a, lang, compare_mode=False),
        className="catalog-cards catalog-cards-single",
    )


@callback(
    [
        Output("help-open-btn", "children"),
        Output("help-close-btn", "children"),
        Output("help-title", "children"),
        Output("help-tab-catalog-btn", "children"),
        Output("help-tab-tip-force-btn", "children"),
        Output("help-shape-label", "children"),
        Output("help-profile-label", "children"),
        Output("help-profile-label-b", "children"),
        Output("catalog-compare-label", "children"),
        Output("catalog-only-diff-label", "children"),
        Output("catalog-legend-input", "children"),
        Output("catalog-legend-calc", "children"),
    ],
    Input("lang-store", "data"),
)
def update_help_labels(lang):
    lang = lang or "en"
    return (
        t("help.button", lang),
        t("modal.close", lang),
        t("help.title", lang),
        t("help.tab_catalog", lang),
        t("help.tab_tip_force", lang),
        t("help.shape_label", lang),
        t("help.profile_label", lang),
        t("help.profile_label", lang),
        t("help.compare", lang),
        t("help.only_diff", lang),
        t("catalog.legend_input", lang),
        t("catalog.legend_calc", lang),
    )
