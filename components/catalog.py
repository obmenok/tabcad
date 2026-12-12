"""Модалка «Справка» с каталогом форм таблеток и сворачиваемой матмоделью."""

from dash import dcc, html
import dash_bootstrap_components as dbc

from core.catalog import (
    SHAPES,
    PARAM_SECTIONS,
    entry_description,
    entry_summary,
    is_analytic_model,
    model_type_label,
    param_label,
    profile_label,
    profile_options,
    shape_label,
    svg_url,
)
from core.i18n import t


def _section_key(section: str) -> str:
    """'shape_params' -> 'shape' (ключ i18n catalog.section_*)."""
    return section.replace("_params", "")


def _param_row(param: dict, lang: str):
    role = param.get("role") or "input"
    link = param.get("link")

    code_cls = "catalog-param-code is-calc" if role == "calc" else "catalog-param-code is-input"
    children = [
        html.Span(param["code"], className=code_cls),
        html.Span(param_label(param, lang), className="catalog-param-name"),
    ]
    if link:
        link_text = t("catalog.badge_auto", lang) if link == "auto" else link
        link_cls = "catalog-param-link is-calc" if role == "calc" else "catalog-param-link"
        children.append(html.Span(link_text, className=link_cls))

    return html.Div(children, className="catalog-param-row")


def _param_section(entry, section, lang, other=None, only_diff=False):
    """Секция параметров карточки; None, если секция пуста."""
    params = entry.get(section) or []

    if only_diff and other is not None:
        other_map = {p["code"]: p for p in (other.get(section) or [])}
        params = [
            p
            for p in params
            if p["code"] not in other_map
            or other_map[p["code"]].get("role") != p.get("role")
            or param_label(other_map[p["code"]], lang) != param_label(p, lang)
        ]

    if not params:
        return None

    return html.Div(
        [
            html.Div(
                t(f"catalog.section_{_section_key(section)}", lang),
                className="catalog-param-section-label",
            ),
            *[_param_row(p, lang) for p in params],
        ],
        className="catalog-param-section",
    )


def catalog_card(entry, lang, other=None, only_diff=False, compare_mode=False):
    """Карточка профиля: в обычном режиме — крупный чертёж слева + параметры
    справа; инженерная математика и формулы — в сворачиваемом спойлере."""
    sections = []
    for section in PARAM_SECTIONS:
        sec = _param_section(entry, section, lang, other=other, only_diff=only_diff)
        if sec is not None:
            sections.append(sec)

    model_label = model_type_label(entry, lang)
    model_badge_cls = (
        "catalog-model-badge is-analytic"
        if is_analytic_model(entry)
        else "catalog-model-badge is-cad"
    )

    summary_text = entry_summary(entry, lang)
    desc_text = entry_description(entry, lang)
    formulas = entry.get("formulas") or []

    info_children = []
    if summary_text:
        info_children.append(html.P(summary_text, className="catalog-summary"))

    info_children.append(
        html.Div(
            sections if sections else [html.Div(t("catalog.no_diff", lang), className="catalog-empty-diff")],
            className="catalog-params-col",
        )
    )

    # Инженерно-математические подробности и формулы — свёрнуты по умолчанию.
    if desc_text or formulas:
        details_body = []
        if desc_text:
            details_body.append(html.P(desc_text, className="catalog-math-desc"))
        if formulas:
            details_body.append(
                html.Div(
                    [html.Div(f, className="catalog-formula-line") for f in formulas],
                    className="catalog-formula-box",
                )
            )
        details_body.append(
            html.Div(t("catalog.metrics_note", lang), className="catalog-metrics-inline")
        )
        info_children.append(
            html.Details(
                [
                    html.Summary(t("catalog.math_toggle", lang), className="catalog-math-summary"),
                    html.Div(details_body, className="catalog-math-content"),
                ],
                className="catalog-math-details",
            )
        )

    header_left = html.Div(
        [
            html.Span(entry["code"], className="catalog-code"),
            html.Span(profile_label(entry["profile"], lang), className="catalog-title"),
        ],
        className="catalog-card-header-left",
    )
    header_items = [header_left]
    if model_label:
        header_items.append(html.Span(model_label, className=model_badge_cls))

    main_cls = "catalog-card-main is-compare" if compare_mode else "catalog-card-main is-single"
    return html.Div(
        [
            html.Div(header_items, className="catalog-card-header"),
            html.Div(
                [
                    html.Div(
                        html.Img(src=svg_url(entry, lang), className="catalog-card-img", alt=entry["code"]),
                        className="catalog-card-drawing",
                    ),
                    html.Div(info_children, className="catalog-card-info"),
                ],
                className=main_cls,
            ),
        ],
        className="catalog-card",
    )


def help_modal():
    shape_options = [{"label": shape_label(s, "en"), "value": s} for s in SHAPES]

    return dbc.Modal(
        [
            dbc.ModalHeader(
                html.Div(
                    [
                        dbc.ModalTitle(
                            t("help.title", "en"),
                            id="help-title",
                            style={"fontSize": "16px", "fontWeight": 600},
                        ),
                        html.Div(
                            [
                                html.Span(
                                    [
                                        html.Span(className="catalog-legend-dot is-input"),
                                        html.Span(t("catalog.legend_input", "en"), id="catalog-legend-input"),
                                    ],
                                    className="catalog-legend-item",
                                ),
                                html.Span(
                                    [
                                        html.Span(className="catalog-legend-dot is-calc"),
                                        html.Span(t("catalog.legend_calc", "en"), id="catalog-legend-calc"),
                                    ],
                                    className="catalog-legend-item",
                                ),
                            ],
                            className="catalog-legend",
                        ),
                    ],
                    className="catalog-modal-header-row",
                ),
                className="preset-modal-header",
            ),
            dbc.ModalBody(
                [
                    html.Div(
                        [
                            html.Div(
                                [
                                    html.Label(
                                        t("help.shape_label", "en"),
                                        id="help-shape-label",
                                        className="catalog-ctrl-label",
                                    ),
                                    dcc.Dropdown(
                                        id="catalog-shape",
                                        options=shape_options,
                                        value="Round",
                                        clearable=False,
                                        searchable=False,
                                        className="catalog-dropdown",
                                    ),
                                ],
                                className="catalog-ctrl",
                                style={"width": "185px"},
                            ),
                            html.Div(
                                [
                                    html.Label(
                                        t("help.profile_label", "en"),
                                        id="help-profile-label",
                                        className="catalog-ctrl-label",
                                    ),
                                    dcc.Dropdown(
                                        id="catalog-profile-a",
                                        options=profile_options("Round"),
                                        value="Concave",
                                        clearable=False,
                                        searchable=False,
                                        className="catalog-dropdown",
                                    ),
                                ],
                                className="catalog-ctrl",
                                style={"width": "240px"},
                            ),
                            html.Div(
                                dbc.Checklist(
                                    options=[
                                        {
                                            "label": html.Span(t("help.compare", "en"), id="catalog-compare-label"),
                                            "value": True,
                                        }
                                    ],
                                    value=[],
                                    id="catalog-compare",
                                    switch=True,
                                ),
                                className="catalog-ctrl catalog-ctrl-toggle",
                            ),
                            html.Div(
                                [
                                    html.Span("vs", className="catalog-vs"),
                                    html.Div(
                                        [
                                            html.Label(
                                                t("help.profile_label", "en"),
                                                id="help-profile-label-b",
                                                className="catalog-ctrl-label",
                                            ),
                                            dcc.Dropdown(
                                                id="catalog-profile-b",
                                                options=profile_options("Round"),
                                                value="Compound",
                                                clearable=False,
                                                searchable=False,
                                                className="catalog-dropdown",
                                            ),
                                        ],
                                        className="catalog-ctrl",
                                        style={"width": "240px"},
                                    ),
                                    html.Div(
                                        dbc.Checklist(
                                            options=[
                                                {
                                                    "label": html.Span(
                                                        t("help.only_diff", "en"),
                                                        id="catalog-only-diff-label",
                                                    ),
                                                    "value": True,
                                                }
                                            ],
                                            value=[],
                                            id="catalog-only-diff",
                                            switch=True,
                                        ),
                                        className="catalog-ctrl catalog-ctrl-toggle",
                                    ),
                                ],
                                id="catalog-compare-inline",
                                className="catalog-compare-inline",
                                style={"display": "none"},
                            ),
                        ],
                        className="catalog-controls",
                    ),
                    html.Div(id="catalog-cards"),
                ],
                className="catalog-modal-body",
            ),
            dbc.ModalFooter(
                dbc.Button(
                    t("modal.close", "en"),
                    id="help-close-btn",
                    outline=True,
                    color="secondary",
                    className="outline-soft-btn preset-modal-btn",
                ),
                style={"justifyContent": "flex-end", "borderTop": "none", "gap": "8px"},
            ),
        ],
        id="help-modal",
        is_open=False,
        size="xl",
        centered=True,
        scrollable=True,
        className="preset-modal help-catalog-modal",
    )
