import math
from typing import Optional

from core.domain.shapes import calc_oval_rs, oval_metrics


TSM_TABLE_19 = {
    0.007: 0.463,
    0.008: 0.432,
    0.009: 0.405,
    0.010: 0.383,
    0.011: 0.364,
    0.012: 0.348,
    0.013: 0.333,
    0.014: 0.321,
    0.015: 0.309,
    0.016: 0.299,
    0.017: 0.289,
    0.018: 0.280,
    0.019: 0.272,
    0.020: 0.265,
    0.021: 0.258,
    0.022: 0.252,
    0.023: 0.246,
    0.024: 0.241,
    0.025: 0.235,
}

STEEL_FACTORS = {
    "S7": 1.0,
    "D2": 0.8,
}

TIP_FORCE_METHODS = ("natoli", "tsm")
NATOLI_MULTIPLIER = 1.35


def get_k_factor(land_mm: float) -> float:
    """TSM Table 18 land-width slope K(land) with linear interpolation."""
    land_in = land_mm / 25.4
    if land_in <= 0.002:
        return 4.6665
    if land_in <= 0.003:
        return 4.6665 + (land_in - 0.002) * (-148.1)
    if land_in <= 0.004:
        return 4.5184 + (land_in - 0.003) * (-132.3)
    if land_in <= 0.005:
        return 4.3861 + (land_in - 0.004) * (-119.6)
    if land_in <= 0.006:
        return 4.2665 + (land_in - 0.005) * (-109.0)
    if land_in <= 0.007:
        return 4.1575 + (land_in - 0.006) * (-100.2)
    if land_in <= 0.008:
        return 4.0573 + (land_in - 0.007) * (-92.0)
    return 3.9653


def _safe_float(value, fallback: float = 0.0) -> float:
    if value is None:
        return fallback
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def _has_bisect(params: dict) -> bool:
    return params.get("b_type", "none") != "none"


def _tsm_table_18_pressure(sf: float, land_mm: float) -> float:
    sf_limited = max(0.0, min(sf, 0.35))
    return 10 ** (0.3775 - get_k_factor(land_mm) * sf_limited)


def _tsm_table_19_pressure(depth_mm: float) -> Optional[float]:
    if depth_mm <= 0:
        return None
    depth_in = depth_mm / 25.4
    depth_in_limited = round(max(0.007, min(depth_in, 0.025)), 3)
    return TSM_TABLE_19.get(depth_in_limited)


def _edge_radius_sf(depth_mm: float, edge_radius_mm: float) -> Optional[float]:
    if depth_mm <= 0 or edge_radius_mm <= 0 or depth_mm > edge_radius_mm:
        return None
    term = 2.0 * edge_radius_mm * depth_mm - depth_mm ** 2
    if term <= 0:
        return None
    d_cap = 2.0 * math.sqrt(term)
    if d_cap <= 0:
        return None
    return max(0.0, min(depth_mm / d_cap, 0.35))


def _tsm_compound_sf(
    w_mm: float,
    land_mm: float,
    depth_mm: float,
    r1_mm: float,
    r2_mm: float,
) -> Optional[float]:
    """TSM Manual (pp. 86 & 88, Illustrations 3 & 5) compound cup shape factor.

    Extends the peripheral (minor) arc R2 to the land plane z = 0:
    De = R2 - Y = R2 + zc, We = 2 * X = 2 * (W/2 - xc), SF = De / We.
    """
    span = max(0.001, w_mm / 2.0 - max(0.0, land_mm))
    if depth_mm <= 0 or r1_mm <= 0 or r2_mm <= 0:
        return None
    z1 = depth_mm - r1_mm
    k = ((r1_mm - r2_mm) ** 2 - r2_mm ** 2 + span ** 2 - z1 ** 2) / 2.0
    m = (k / span) - span
    n = z1 / span
    a = n ** 2 + 1.0
    b = 2.0 * m * n
    c = m ** 2 - r2_mm ** 2
    discr = b ** 2 - 4.0 * a * c
    if discr < 0:
        return _edge_radius_sf(depth_mm, r2_mm)

    zc = (-b + math.sqrt(discr)) / (2.0 * a)
    xc = (k + z1 * zc) / span
    de = r2_mm + zc
    we = 2.0 * (w_mm / 2.0 - xc)
    if de <= 0 or we <= 0:
        return _edge_radius_sf(depth_mm, r2_mm)
    return max(0.0, min(de / we, 0.35))


def _cbe_natoli_force(
    d_eq_mm: float,
    bevel_depth_mm: float,
    angle_deg: float,
    land_mm: float,
) -> Optional[float]:
    if d_eq_mm <= 0 or bevel_depth_mm <= 0:
        return None
    log_f = (
        0.2987
        + 2.0446 * math.log10(d_eq_mm)
        - 0.02133 * angle_deg
        - 0.2132 * bevel_depth_mm
        + 1.4361 * land_mm
    )
    return 10 ** log_f


def _round_area_mm2(params: dict) -> Optional[float]:
    d_mm = _safe_float(params.get("W"))
    if d_mm <= 0:
        return None
    return math.pi / 4.0 * (d_mm ** 2)


def _capsule_standard_area_mm2(params: dict) -> Optional[float]:
    w_mm = _safe_float(params.get("W"))
    l_mm = _safe_float(params.get("L"))
    if w_mm <= 0 or l_mm <= 0:
        return None
    l_mm = max(l_mm, w_mm)
    rect_len = max(0.0, l_mm - w_mm)
    return rect_len * w_mm + math.pi / 4.0 * (w_mm ** 2)


def _four_arc_area_mm2(l_mm: float, w_mm: float, re_mm: float, rs_mm: float) -> Optional[float]:
    if w_mm <= 0 or l_mm <= 0 or re_mm <= 0:
        return None
    l_mm = max(l_mm, w_mm)
    re_clamped = min(max(0.01, re_mm), w_mm / 2.0 - 0.01)
    if rs_mm <= 0:
        rs_mm = calc_oval_rs(l_mm, w_mm, re_clamped)
    rs_clamped = max(l_mm / 2.0 + 0.01, rs_mm)
    _, die_hole_sa = oval_metrics(l_mm, w_mm, re_clamped, rs_clamped)
    return float(die_hole_sa)


def _capsule_area_mm2(params: dict) -> Optional[float]:
    w_mm = _safe_float(params.get("W"))
    l_mm = _safe_float(params.get("L"))
    if w_mm <= 0 or l_mm <= 0:
        return None
    l_mm = max(l_mm, w_mm)
    if bool(params.get("is_modified")):
        re_mm = _safe_float(params.get("Re"))
        rs_mm = _safe_float(params.get("Rs"))
        area = _four_arc_area_mm2(l_mm, w_mm, re_mm, rs_mm)
        if area is not None and area > 0:
            return area
    return _capsule_standard_area_mm2(params)


def _capsule_equivalent_diameter_mm(params: dict) -> Optional[float]:
    area_mm2 = _capsule_area_mm2(params)
    if area_mm2 is None or area_mm2 <= 0:
        return None
    return math.sqrt(4.0 * area_mm2 / math.pi)


def _oval_area_mm2(params: dict) -> Optional[float]:
    w_mm = _safe_float(params.get("W"))
    l_mm = _safe_float(params.get("L"))
    if w_mm <= 0 or l_mm <= 0:
        return None
    re_mm = _safe_float(params.get("Re"))
    rs_mm = _safe_float(params.get("Rs"))
    # Точная площадь 4-дугового овала совпадает с Die Hole SA и Natoli.
    # Если Re не задан, откатываемся на консервативную оценку TSM π/4·W·L.
    if re_mm > 0 and re_mm < w_mm / 2.0:
        area = _four_arc_area_mm2(l_mm, w_mm, re_mm, rs_mm)
        if area is not None and area > 0:
            return area
    return math.pi / 4.0 * w_mm * l_mm


def _oval_equivalent_diameter_mm(params: dict) -> Optional[float]:
    area_mm2 = _oval_area_mm2(params)
    if area_mm2 is None or area_mm2 <= 0:
        return None
    return math.sqrt(4.0 * area_mm2 / math.pi)


def _shape_area_mm2(params: dict) -> Optional[float]:
    shape = params.get("shape")
    if shape == "round":
        return _round_area_mm2(params)
    if shape == "capsule":
        return _capsule_area_mm2(params)
    if shape == "oval":
        return _oval_area_mm2(params)
    return None


def _shape_equivalent_diameter_mm(params: dict) -> Optional[float]:
    shape = params.get("shape")
    if shape == "round":
        d_mm = _safe_float(params.get("W"))
        return d_mm if d_mm > 0 else None
    if shape == "capsule":
        return _capsule_equivalent_diameter_mm(params)
    if shape == "oval":
        return _oval_equivalent_diameter_mm(params)
    return None


def _base_force_s7(params: dict, method: str) -> Optional[float]:
    shape = params.get("shape")
    profile = params.get("profile")
    area_mm2 = _shape_area_mm2(params)
    w_mm = _safe_float(params.get("W"))
    depth_mm = _safe_float(params.get("Dc"))
    land_mm = _safe_float(params.get("Land"))

    if area_mm2 is None or area_mm2 <= 0 or w_mm <= 0:
        return None

    scale = NATOLI_MULTIPLIER if method == "natoli" else 1.0

    if profile == "ffbe":
        pressure_p = _tsm_table_19_pressure(depth_mm)
        if pressure_p is None:
            return None
        return area_mm2 * pressure_p * scale

    if profile == "concave" or (shape == "oval" and profile == "modified_oval"):
        if depth_mm <= 0:
            return None
        pressure_p = _tsm_table_18_pressure(depth_mm / w_mm, land_mm)
        return area_mm2 * pressure_p * scale

    if profile == "ffre":
        sf = _edge_radius_sf(depth_mm, _safe_float(params.get("R_edge")))
        if sf is None:
            return None
        pressure_p = _tsm_table_18_pressure(sf, land_mm)
        return area_mm2 * pressure_p * scale

    if profile == "compound" and shape in ("round", "oval"):
        r1_key = "R_maj_maj" if shape == "round" else "R_min_maj"
        r2_key = "R_maj_min" if shape == "round" else "R_min_min"
        r1_mm = _safe_float(params.get(r1_key))
        r2_mm = _safe_float(params.get(r2_key))
        if method == "tsm" and r1_mm > 0:
            sf = _tsm_compound_sf(w_mm, land_mm, depth_mm, r1_mm, r2_mm)
        else:
            sf = _edge_radius_sf(depth_mm, r2_mm)
        if sf is None:
            return None
        pressure_p = _tsm_table_18_pressure(sf, land_mm)
        return area_mm2 * pressure_p * scale

    if profile == "cbe":
        d_eq_mm = _shape_equivalent_diameter_mm(params)
        bevel_depth_mm = _safe_float(params.get("Bev_D"))
        angle_deg = _safe_float(params.get("Bev_A"))
        if d_eq_mm is None:
            return None
        natoli_f = _cbe_natoli_force(d_eq_mm, bevel_depth_mm, angle_deg, land_mm)
        if natoli_f is None:
            return None
        return natoli_f if method == "natoli" else natoli_f / NATOLI_MULTIPLIER

    return None


def calculate_tip_force(params: dict) -> dict:
    steel = params.get("tip_force_steel", "S7")
    if steel not in STEEL_FACTORS:
        steel = "S7"

    method = str(params.get("tip_force_method", "natoli") or "natoli").lower()
    if method not in TIP_FORCE_METHODS:
        method = "natoli"

    unsupported = {
        "supported": False,
        "steel": steel,
        "method": method,
        "selected_force": None,
        "s7_force": None,
        "d2_force": None,
    }

    base_s7 = _base_force_s7(params, method)
    if base_s7 is None:
        return unsupported

    # В Natoli риска снижает усилие на 20% для всех профилей.
    # По TSM Manual (стр. 85 прим. 7 и стр. 90) для FFRE и FFBE риска не снижает усилие.
    profile = params.get("profile")
    apply_bisect = _has_bisect(params) and not (method == "tsm" and profile in ("ffre", "ffbe"))
    if apply_bisect:
        base_s7 *= 0.80

    s7_force = round(base_s7)
    d2_force = round(base_s7 * STEEL_FACTORS["D2"])
    selected_force = s7_force if steel == "S7" else d2_force

    return {
        "supported": True,
        "steel": steel,
        "method": method,
        "selected_force": selected_force,
        "s7_force": s7_force,
        "d2_force": d2_force,
    }
