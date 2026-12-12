"""Каталог форм таблеток: загрузка данных, переводы и маппинги.

Единый источник правды — Profiles/catalog.json (17 комбинаций форма × профиль,
инженерные коды параметров со ссылками на ключи locales/*.json, роли
input/coupled/calc, краткие описания, формулы и подробная 3D/матмодель на
EN/RU/CN). SVG-иллюстрации раздаются Dash из assets/catalog/.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_CATALOG_PATH = _ROOT / "Profiles" / "catalog.json"

# Отображаемые в каталоге имена форм -> (внутренняя форма, is_modified).
SHAPE_MAP = {
    "Round": ("round", False),
    "Capsule": ("capsule", False),
    "Capsule Mod": ("capsule", True),
    "Oval": ("oval", False),
}

# Отображаемые имена профилей -> внутренние значения приложения.
PROFILE_MAP = {
    "Concave": "concave",
    "Compound": "compound",
    "Concave Bevel Edge": "cbe",
    "Flat Face Radius Edge": "ffre",
    "Flat Face Bevel Edge": "ffbe",
    "Modified Oval": "modified_oval",
}

# Порядок форм для селектора.
SHAPES = ["Round", "Capsule", "Capsule Mod", "Oval"]

# Секции параметров карточки и порядок их вывода.
PARAM_SECTIONS = ["shape_params", "cup_params", "edge_params", "common_params"]

_SHAPE_LABEL_KEYS = {
    "Round": "shape.round",
    "Capsule": "shape.capsule",
    "Capsule Mod": "shape.capsule_mod",
    "Oval": "shape.oval",
}

_PROFILE_LABEL_KEYS = {
    "Concave": "cup.con",
    "Compound": "cup.com",
    "Concave Bevel Edge": "cup.cbe",
    "Flat Face Radius Edge": "cup.ffre",
    "Flat Face Bevel Edge": "cup.ffbe",
    "Modified Oval": "cup.mod",
}

_MODEL_TYPE_KEYS = {
    "analytic_rev": "catalog.model_analytic_rev",
    "analytic_spine": "catalog.model_analytic_spine",
    "cad_trimmed": "catalog.model_cad_trimmed",
    "cad_radial": "catalog.model_cad_radial",
    "cad_loft": "catalog.model_cad_loft",
    "cad_sdf": "catalog.model_cad_sdf",
    "cad_hybrid": "catalog.model_cad_hybrid",
}

# Убирает суффикс единиц измерения из строк dim.* (", mm", ", мм", ", °").
_UNIT_SUFFIX_RE = re.compile(r",\s*(?:mm|мм|°|mg/mm³|мг/мм³|mg|мг)$")

_cache = None
_cache_mtime = None


def get_catalog() -> list:
    """Возвращает список профилей из catalog.json (кэшируется с проверкой mtime)."""
    global _cache, _cache_mtime
    mtime = _CATALOG_PATH.stat().st_mtime
    if _cache is None or _cache_mtime != mtime:
        data = json.loads(_CATALOG_PATH.read_text(encoding="utf-8"))
        _cache = data.get("profiles", [])
        _cache_mtime = mtime
    return _cache


def profiles_for_shape(shape: str) -> list:
    """Профили заданной формы (по витринному имени формы)."""
    return [p for p in get_catalog() if p["shape"] == shape]


def profile_options(shape: str, lang: str = "en") -> list:
    """Опции дропдауна профилей для заданной формы (локализованные)."""
    return [
        {"label": profile_label(p["profile"], lang), "value": p["profile"]}
        for p in profiles_for_shape(shape)
    ]


def find_profile(shape: str, profile: str) -> dict | None:
    for p in get_catalog():
        if p["shape"] == shape and p["profile"] == profile:
            return p
    return None


def _catalog_lang_key(lang: str) -> str:
    return "zh" if lang == "cn" else (lang or "en")


def param_label(param: dict, lang: str) -> str:
    """Локализованное название параметра напрямую из locales/*.json (1-в-1 с UI)."""
    label_key = param.get("label_key")
    if label_key:
        from core.i18n import t

        raw = t(label_key, lang or "en")
        if raw and raw != label_key:
            return _UNIT_SUFFIX_RE.sub("", raw).strip()
    key = _catalog_lang_key(lang)
    return param.get(key) or param.get("en") or param.get("code")


def entry_summary(entry: dict, lang: str) -> str:
    """Краткое понятное описание профиля для всех пользователей."""
    summary = entry.get("summary")
    if isinstance(summary, dict):
        key = _catalog_lang_key(lang)
        return summary.get(key) or summary.get("en") or ""
    return ""


def entry_description(entry: dict, lang: str) -> str:
    """Подробное инженерно-математическое описание 2D/3D-модели профиля."""
    desc = entry.get("description")
    if isinstance(desc, dict):
        key = _catalog_lang_key(lang)
        return desc.get(key) or desc.get("en") or ""
    return entry.get("notes") or ""


def model_type_label(entry: dict, lang: str) -> str:
    """Локализованная подпись типа 3D/математической модели."""
    from core.i18n import t

    mtype = entry.get("model_type")
    key = _MODEL_TYPE_KEYS.get(mtype)
    return t(key, lang) if key else ""


def is_analytic_model(entry: dict) -> bool:
    """True для аналитических поверхностей (вращение / протяжка по оси)."""
    return str(entry.get("model_type", "")).startswith("analytic_")


def shape_label(shape: str, lang: str = "en") -> str:
    """Локализованное название формы (по витринному имени)."""
    from core.i18n import t

    key = _SHAPE_LABEL_KEYS.get(shape)
    return t(key, lang) if key else shape


def profile_label(profile: str, lang: str = "en") -> str:
    """Локализованное название профиля (по витринному имени)."""
    from core.i18n import t

    key = _PROFILE_LABEL_KEYS.get(profile)
    return t(key, lang) if key else profile


def svg_url(entry: dict, lang: str) -> str:
    """URL SVG-иллюстрации профиля для текущего языка."""
    key = _catalog_lang_key(lang)
    filename = entry.get("svg", {}).get(key) or entry.get("svg", {}).get("en")
    return f"/assets/catalog/{filename}"
