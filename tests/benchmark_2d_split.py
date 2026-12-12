"""
Бенчмарк разделения времени 2D рендеринга:
1. Математика + отрисовка (matplotlib drawing)
2. Экспорт в формат (SVG/PNG savefig)
"""

import sys
import time
import base64
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from core.defaults import BASE_DEFAULTS, PROFILE_DEFAULTS, SHAPE_SPECIFIC, BISECT_DEFAULTS
from core.engine import generate_mesh
from core.renderer import render_tablet, RenderStyle, _validate_params, _shape_meta
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt


TEST_SCENARIOS = {
    "round_concave": {
        "shape": "round",
        "profile": "concave",
        "is_modified": False,
        "W": 7.94,
        "L": 7.94,
        "Re": 0,
        "Rs": 0,
        "Dc": 0.55,
        "Rc_min": 8.8,
        "Rc_maj": 0,
        "Land": 0.08,
        "Hb": 0.5,
        "Tt": 1.6,
        "density": 1.2,
    },
    "oval_cbe": {
        "shape": "oval",
        "profile": "cbe",
        "is_modified": False,
        "W": 7.94,
        "L": 14.0,
        "Re": 4.0,
        "Rs": 15.0,
        "Dc": 0.4,
        "Rc_min": 12.0,
        "Rc_maj": 25.0,
        "Land": 0.1,
        "Hb": 0.3,
        "Tt": 1.1,
        "density": 1.2,
        "Bev_D": 0.51,
        "Bev_A": 40.0,
    },
}


def _build_params(scenario, render_format="svg"):
    params = {
        "shape": scenario["shape"],
        "profile": scenario["profile"],
        "is_modified": scenario.get("is_modified", False),
        "W": scenario.get("W", BASE_DEFAULTS["W"]),
        "L": scenario.get("L", BASE_DEFAULTS["L"]),
        "Re": scenario.get("Re", SHAPE_SPECIFIC["oval"]["re"]),
        "Rs": scenario.get("Rs", SHAPE_SPECIFIC["oval"]["rs"]),
        "Dc": scenario.get("Dc", BASE_DEFAULTS["dc"]),
        "Rc_min": scenario.get("Rc_min", PROFILE_DEFAULTS["concave"]["rc_min"]),
        "Rc_maj": scenario.get("Rc_maj", PROFILE_DEFAULTS["concave"]["rc_maj"]),
        "Land": scenario.get("Land", BASE_DEFAULTS["land"]),
        "Hb": scenario.get("Hb", BASE_DEFAULTS["hb"]),
        "Tt": scenario.get("Tt", BASE_DEFAULTS["tt"]),
        "density": scenario.get("density", BASE_DEFAULTS["density"]),
        "Bev_D": scenario.get("Bev_D", PROFILE_DEFAULTS["cbe"]["bev_d"]),
        "Bev_A": scenario.get("Bev_A", PROFILE_DEFAULTS["cbe"]["bev_a"]),
        "R_edge": scenario.get("R_edge", PROFILE_DEFAULTS["ffre"]["r_edge"]),
        "Blend_R": scenario.get("Blend_R", PROFILE_DEFAULTS["ffbe"]["blend_r"]),
        "R_maj_maj": scenario.get("R_maj_maj", PROFILE_DEFAULTS["compound"]["r_maj_maj"]),
        "R_maj_min": scenario.get("R_maj_min", PROFILE_DEFAULTS["compound"]["r_maj_min"]),
        "R_min_maj": scenario.get("R_min_maj", PROFILE_DEFAULTS["compound"]["r_min_maj"]),
        "R_min_min": scenario.get("R_min_min", PROFILE_DEFAULTS["compound"]["r_min_min"]),
        "b_type": "none",
        "b_width": BISECT_DEFAULTS["standard"]["width"],
        "b_depth": BISECT_DEFAULTS["standard"]["depth"],
        "b_angle": BISECT_DEFAULTS["standard"]["angle"],
        "b_Ri": BISECT_DEFAULTS["standard"]["ri"],
        "b_cruciform": False,
        "b_double_sided": False,
        "view_preset": "isometric",
        "render_mode": "shaded",
        "show_bbox": False,
        "render_2d_shaded": False,
        "render_2d_style": "web",
        "render_2d_format": render_format,
        "render_2d_tight_bbox": True,
    }
    return params


def benchmark_2d_detailed(scenario_name, scenario, render_format="svg", iterations=5):
    """
    Детальный бенчмарк 2D рендеринга с разделением времени.
    """
    params = _build_params(scenario, render_format)
    mesh_data = generate_mesh(params)
    
    times_drawing = []
    times_export = []
    times_total = []
    
    for i in range(iterations):
        from core.renderer import (
            _validate_params, _shape_meta, RenderStyle,
            _draw_shaded_polygon, _draw_solid_polygon,
            draw_ext, draw_ext_outside, draw_pointer,
            get_circle_contour, get_capsule_contour, get_oval_contour,
            apply_1d_groove, _major_profile_x, _minor_profile_y,
            _get_dim_label, _get_ref_flat_label, _format_dim_text,
            _dim_text_kwargs, _draw_arrowhead, _extension_segment,
        )
        from core.i18n import t
        
        render_style = RenderStyle(params, lang="en")
        cfg = _validate_params(params)
        shape, is_modified, w_val, l_val, land, re, rs = _shape_meta(cfg)
        
        t_total_start = time.perf_counter()
        
        # === ЭТАП 1: Создание figure и отрисовка (математика + matplotlib drawing) ===
        t_drawing_start = time.perf_counter()
        
        fig, ax = plt.subplots(figsize=(10, 10))
        fig.patch.set_facecolor("#ffffff")
        ax.set_aspect("equal")
        ax.axis("off")
        
        # Упрощённая отрисовка (только контуры, без деталей)
        if shape == "round":
            x_out, y_out = get_circle_contour(w_val / 2)
            ax.plot(x_out, y_out, "k-", linewidth=1.2)
        elif shape == "capsule":
            x_out, y_out = get_capsule_contour(l_val, w_val)
            ax.plot(y_out, x_out, "k-", linewidth=1.2)
        else:
            x_out, y_out = get_oval_contour(l_val, w_val, re, rs)
            ax.plot(y_out, x_out, "k-", linewidth=1.2)
        
        # Side view profile
        span = max(0.001, w_val / 2 - land) if shape == "round" else max(0.001, l_val / 2 - land)
        x_maj = np.linspace(-span, span, 400)
        from core.engine import get_1d_z_engine
        z_up = get_1d_z_engine(np.abs(x_maj), params, span, cfg.Dc)
        
        l_side = w_val if shape == "round" else l_val
        l_prof = np.concatenate([
            [-l_side/2, -l_side/2], [-l_side/2, -span], x_maj,
            [span, l_side/2], [l_side/2, l_side/2], [l_side/2, span],
            x_maj[::-1], [-span, -l_side/2], [-l_side/2]
        ])
        t_prof = np.concatenate([
            [-cfg.Hb/2, cfg.Hb/2], [cfg.Hb/2, cfg.Hb/2], z_up + cfg.Hb/2,
            [cfg.Hb/2, cfg.Hb/2], [cfg.Hb/2, -cfg.Hb/2], [-cfg.Hb/2, -cfg.Hb/2],
            -(z_up + cfg.Hb/2)[::-1], [-cfg.Hb/2, -cfg.Hb/2], [-cfg.Hb/2]
        ])
        ax.plot(t_prof, l_prof, "k-", linewidth=1.2)
        
        # Dimensions (несколько для примера)
        draw_ext(ax, -w_val/2, l_val/2, -w_val/2, -l_val/2, -4.5, 0, 
                 _get_dim_label("diameter", "en", w_val), render_style)
        draw_ext_outside(ax, cfg.Hb/2, -l_side/2, cfg.Hb/2, l_side/2, 0, -4,
                        _get_dim_label("belly_band", "en", cfg.Hb), render_style)
        
        # Настройка границ
        ax.set_xlim(-20, 20)
        ax.set_ylim(-20, 20)
        plt.tight_layout()
        
        t_drawing_end = time.perf_counter()
        times_drawing.append(t_drawing_end - t_drawing_start)
        
        # === ЭТАП 2: Экспорт в формат (savefig) ===
        t_export_start = time.perf_counter()
        
        buf = BytesIO()
        if render_format == "png":
            fig.savefig(buf, format="png", dpi=120, bbox_inches="tight")
        else:
            fig.savefig(buf, format="svg", bbox_inches="tight")
        
        plt.close(fig)
        buf.seek(0)
        img_data = base64.b64encode(buf.getvalue()).decode('ascii')
        
        t_export_end = time.perf_counter()
        times_export.append(t_export_end - t_export_start)
        
        t_total_end = time.perf_counter()
        times_total.append(t_total_end - t_total_start)
    
    output_size_kb = len(base64.b64decode(img_data)) / 1024 if img_data else 0
    
    return {
        "name": f"2D {render_format.upper()} ({scenario_name})",
        "iterations": iterations,
        "total_avg_ms": sum(times_total) / len(times_total) * 1000,
        "drawing_avg_ms": sum(times_drawing) / len(times_drawing) * 1000,
        "export_avg_ms": sum(times_export) / len(times_export) * 1000,
        "drawing_pct": (sum(times_drawing) / sum(times_total)) * 100,
        "export_pct": (sum(times_export) / sum(times_total)) * 100,
        "output_size_kb": output_size_kb,
    }


def print_results(results):
    print("\n" + "=" * 80)
    print("2D RENDERING TIME SPLIT BENCHMARK")
    print("=" * 80 + "\n")
    
    for result in results:
        print(f"[{result['name']}]")
        print("-" * 60)
        print(f"   Общее время:    {result['total_avg_ms']:.2f} ms")
        print(f"   Отрисовка:      {result['drawing_avg_ms']:.2f} ms ({result['drawing_pct']:.1f}%)")
        print(f"   Экспорт:        {result['export_avg_ms']:.2f} ms ({result['export_pct']:.1f}%)")
        print(f"   Размер вывода:  {result['output_size_kb']:.1f} KB")
        print()
    
    print("=" * 80)
    print("ВЫВОДЫ:")
    print("-" * 80)
    
    svg_results = [r for r in results if "SVG" in r["name"]]
    png_results = [r for r in results if "PNG" in r["name"]]
    
    if svg_results:
        svg_avg_export = sum(r["export_pct"] for r in svg_results) / len(svg_results)
        print(f"   SVG: Экспорт занимает ~{svg_avg_export:.0f}% времени")
    
    if png_results:
        png_avg_export = sum(r["export_pct"] for r in png_results) / len(png_results)
        print(f"   PNG: Экспорт занимает ~{png_avg_export:.0f}% времени")
    
    print("\n   РЕКОМЕНДАЦИИ:")
    print("   - Если экспорт >50%: рассмотреть кэширование SVG/PNG")
    print("   - Если отрисовка >70%: упростить геометрию (меньше точек)")
    print()


if __name__ == "__main__":
    import numpy as np
    
    print("Запуск детального бенчмарка 2D рендеринга...\n")
    
    results = []
    
    for scenario_name, scenario in TEST_SCENARIOS.items():
        print(f"Сценарий: {scenario_name}")
        print("-" * 40)
        
        # SVG
        print("   - SVG...")
        results.append(benchmark_2d_detailed(scenario_name, scenario, "svg", iterations=5))
        
        # PNG
        print("   - PNG...")
        results.append(benchmark_2d_detailed(scenario_name, scenario, "png", iterations=5))
    
    print_results(results)
