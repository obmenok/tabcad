"""
Генератор SVG-иллюстраций профилей для каталога форм (модалка Help).

Использует 2D-рендерер приложения (core.renderer.render_tablet) и генерирует
изображения в assets/catalog/, в которых вместо числовых значений подписаны
единые инженерные обозначения (D, W, L, Dc, Rc, R1, R2, R_L1, R_edge, α, ...),
раскрашенные по роли параметра (вводимый / расчётный).

Запуск (из корня проекта):
    .venv\\Scripts\\python.exe Profiles/generate_svg.py
"""

import base64
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core.defaults import BASE_DEFAULTS, PROFILE_DEFAULTS, BISECT_DEFAULTS, SHAPE_SPECIFIC
from core.domain.shapes import calc_oval_rs
from core.engine import generate_mesh
from core.renderer import render_tablet

BASE_DIR = Path(__file__).resolve().parent
CATALOG_PATH = BASE_DIR / "catalog.json"
SVG_DIR = ROOT / "assets" / "catalog"

# Отображаемые в каталоге имена -> внутренние значения приложения.
SHAPE_MAP = {
    "Round": ("round", False),
    "Capsule": ("capsule", False),
    "Capsule Mod": ("capsule", True),
    "Oval": ("oval", False),
}

PROFILE_MAP = {
    "Concave": "concave",
    "Compound": "compound",
    "Concave Bevel Edge": "cbe",
    "Flat Face Radius Edge": "ffre",
    "Flat Face Bevel Edge": "ffbe",
    "Modified Oval": "modified_oval",
}

# Коды языка в catalog.json -> коды языка приложения.
LANG_MAP = {"en": "en", "ru": "ru", "zh": "cn"}

# Иллюстративные торцевые радиусы (Re) для форм с независимым Re/Rs.
# Боковой радиус Rs всегда вычисляется из Re по условию касания (как в UI-колбэке
# sync_end_side_radii), поэтому контур никогда не разрывается.
ILLUSTRATIVE_END_RADIUS = {
    ("oval", False): SHAPE_SPECIFIC["oval"]["re"],  # 3.0 — как в приложении
    ("capsule", True): 3.5,                          # модифицированная капсула
}


def compute_radii(shape, is_modified, profile, w, l, land, dc, r_edge, blend_r, bev_a):
    """Возвращает тангенциально согласованную пару (Re, Rs) для формы."""
    if shape == "round":
        return SHAPE_SPECIFIC["round"]["re"], SHAPE_SPECIFIC["round"]["rs"]
    if shape == "capsule" and not is_modified:
        return SHAPE_SPECIFIC["capsule"]["re"], SHAPE_SPECIFIC["capsule"]["rs"]

    re = ILLUSTRATIVE_END_RADIUS[(shape, is_modified)]

    # Для овала с плоской гранью (FFRE/FFBE) держим Re достаточно большим,
    # чтобы плоская площадка оставалась видимой (то же правило, что в UI).
    if shape == "oval" and profile in ("ffre", "ffbe"):
        if profile == "ffre":
            inset = math.sqrt(max(0.0, r_edge ** 2 - (r_edge - dc) ** 2))
        else:
            a = math.radians(bev_a)
            inset = (dc - blend_r) / math.tan(a) + blend_r / math.sin(a)
        re = max(re, land + inset + 0.3)

    rs = calc_oval_rs(l, w, re)
    return re, rs


def calc_codes_for_entry(entry):
    """Возвращает множество кодов расчётных (auto) параметров для данной карточки."""
    codes = set()
    for sec in ("shape_params", "cup_params", "edge_params", "common_params"):
        for p in entry.get(sec) or []:
            if p.get("role") == "calc":
                codes.add(p["code"])
    return codes


def build_params(shape, profile, is_modified, calc_codes=None):
    """Собирает полный params dict с символьными подписями размеров."""
    w = BASE_DEFAULTS["W"]
    l = w if shape == "round" else BASE_DEFAULTS["L"]
    land = BASE_DEFAULTS["land"]
    dc = BASE_DEFAULTS["dc"]
    re, rs = compute_radii(
        shape,
        is_modified,
        profile,
        w,
        l,
        land,
        dc,
        PROFILE_DEFAULTS["ffre"]["r_edge"],
        PROFILE_DEFAULTS["ffbe"]["blend_r"],
        PROFILE_DEFAULTS["cbe"]["bev_a"],
    )

    return {
        "shape": shape,
        "profile": profile,
        "is_modified": is_modified,
        "W": w,
        "L": l,
        "Re": re,
        "Rs": rs,
        "Dc": dc,
        "Rc_min": PROFILE_DEFAULTS["concave"]["rc_min"],
        "Rc_maj": PROFILE_DEFAULTS["concave"]["rc_maj"],
        "Land": BASE_DEFAULTS["land"],
        "Hb": BASE_DEFAULTS["hb"],
        "Tt": BASE_DEFAULTS["tt"],
        "density": BASE_DEFAULTS["density"],
        "Bev_D": PROFILE_DEFAULTS["cbe"]["bev_d"],
        "Bev_A": PROFILE_DEFAULTS["cbe"]["bev_a"],
        "R_edge": PROFILE_DEFAULTS["ffre"]["r_edge"],
        "Blend_R": PROFILE_DEFAULTS["ffbe"]["blend_r"],
        "R_maj_maj": PROFILE_DEFAULTS["compound"]["r_maj_maj"],
        "R_maj_min": PROFILE_DEFAULTS["compound"]["r_maj_min"],
        "R_min_maj": PROFILE_DEFAULTS["compound"]["r_min_maj"],
        "R_min_min": PROFILE_DEFAULTS["compound"]["r_min_min"],
        "b_type": "none",
        "b_width": BISECT_DEFAULTS["standard"]["width"],
        "b_depth": BISECT_DEFAULTS["standard"]["depth"],
        "b_angle": BISECT_DEFAULTS["standard"]["angle"],
        "b_Ri": BISECT_DEFAULTS["standard"]["ri"],
        "b_cruciform": False,
        "b_double_sided": False,
        "render_2d_shaded": False,
        "render_2d_style": "web",
        "render_2d_format": "svg",
        "web_2d_dim_color": "#495057",
        "render_2d_web_font_size": 11.5,
        "render_2d_tight_bbox": True,
        "render_2d_padding": 0.015,
        "render_2d_square_axes": False,
        "render_2d_symbolic_labels": True,
        "render_2d_symbolic_calc_codes": set(calc_codes or ()),
    }


def render_svg(params, lang):
    """Возвращает SVG-байты чертежа для заданного языка."""
    mesh_data = generate_mesh(params)
    data_uri = render_tablet(mesh_data, params, lang=lang)
    _, b64 = data_uri.split(",", 1)
    return base64.b64decode(b64)


def main():
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    SVG_DIR.mkdir(parents=True, exist_ok=True)

    expected = set()
    generated = []
    for entry in catalog["profiles"]:
        shape, is_modified = SHAPE_MAP[entry["shape"]]
        profile = PROFILE_MAP[entry["profile"]]
        calc_codes = calc_codes_for_entry(entry)
        params = build_params(shape, profile, is_modified, calc_codes=calc_codes)

        for lang_key, filename in entry["svg"].items():
            expected.add(filename)
            svg_bytes = render_svg(params, LANG_MAP[lang_key])
            (SVG_DIR / filename).write_bytes(svg_bytes)
            generated.append(filename)
            print(f"OK  {filename}")

    # Удаляем устаревшие SVG в assets/catalog/, чтобы не копился мусор.
    removed = 0
    for stale in SVG_DIR.glob("*.svg"):
        if stale.name not in expected:
            stale.unlink()
            removed += 1

    print(f"Generated {len(generated)} files in {SVG_DIR} (removed {removed} stale)")


if __name__ == "__main__":
    main()
