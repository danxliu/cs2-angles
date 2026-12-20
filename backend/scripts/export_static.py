"""Export precomputed CS2 angle analytics for zero-backend static hosting.

Generates:
  web/public/data/maps.json
  web/public/data/hm/<map>_<layer>_<metric>_<side>_<weapon>_<phase>.webp
  web/public/data/<map>/<layer>/<side>_<weapon>_<phase>.json

All 8 Active Duty layers x 3 overlays (win_rate, kda, held) x 3 sides (all, CT, T)
x 5 weapon classes (all, rifle, sniper, smg, pistol) x 3 phases (all, pre_plant, post_plant)
= 1,080 precomputed combinations (stored in 360 compact JSON bundles + WebP heatmaps).
"""

from __future__ import annotations

import argparse
import io
import json
import math
import shutil
import sys
import time
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image
from scipy.ndimage import gaussian_filter

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.analytics import (
    AnalysisFilters,
    _DIVERGING_STOPS,
    _SEQUENTIAL_STOPS,
    _filter_holding_ticks,
    _interpolate_rgb,
    _project_duel_observations,
    _smoothstep,
    _splat_grid,
    _vectorized_world_to_radar,
    bayesian_win_rate,
    cluster_positions,
    smoothed_kd,
    smoothed_kda,
)
from app.config import (
    ACTIVE_DUTY_MAPS,
    BAYESIAN_ALPHA,
    DEFAULT_CONF_REF,
    DEFAULT_MAX_HOLD_RADIUS,
    DEFAULT_MIN_DUELS,
    DEFAULT_MIN_HOLD_SECONDS,
    DEFAULT_SIGMA_UNITS,
    DEFAULT_TOP_N,
    GRID_SIZE,
    PROJECT_ROOT,
    SMOOTHING_PRIOR_KD,
)
from app.coords import units_to_radar_px
from app.main import DataStore

METRICS: tuple[str, ...] = ("win_rate", "kda", "held")
SIDES: tuple[str, ...] = ("all", "CT", "T")
WEAPON_CLASSES: tuple[str, ...] = ("all", "rifle", "sniper", "smg", "pistol")
PHASES: tuple[str, ...] = ("all", "pre_plant", "post_plant")

DEFAULT_OUT_DIR = PROJECT_ROOT / "web" / "public" / "data"


def _save_webp(rgba: np.ndarray, path: Path, quality: int = 86) -> None:
    """Save 32-bit RGBA array as a crisp, compact WebP with alpha."""
    out = rgba.copy()
    out[out[:, :, 3] == 0, :3] = 0
    img = Image.fromarray(out, mode="RGBA")
    img.save(path, format="WEBP", quality=quality, method=4, alpha_quality=90)


def _render_heatmap_rgba(
    k_s: np.ndarray,
    d_s: np.ndarray,
    a_s: np.ndarray,
    t_s: np.ndarray,
    max_held_s: float,
    metric: str,
    grid_size: int,
    alpha: float = BAYESIAN_ALPHA,
    conf_ref: float = DEFAULT_CONF_REF,
) -> tuple[np.ndarray, dict[str, Any]]:
    rgba = np.zeros((grid_size, grid_size, 4), dtype=np.uint8)

    if metric == "held":
        nz = t_s[t_s > 1e-4]
        if nz.size == 0:
            return rgba, {"metric": metric, "min_val": 0.0, "max_val": 0.0, "max_held_s": 0.0, "empty": True}
        ref = max(float(np.percentile(nz, 98)), 1e-4)
        norm = np.clip(t_s / ref, 0.0, 1.0)
        rgb = _interpolate_rgb(norm, _SEQUENTIAL_STOPS)
        alpha_f = _smoothstep(norm, edge0=0.015, edge1=1.0)
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = np.clip(alpha_f * 224.0, 0, 224).astype(np.uint8)
        return rgba, {
            "metric": metric,
            "min_val": 0.0,
            "max_val": round(max_held_s, 2),
            "max_held_s": round(max_held_s, 2),
            "empty": False,
        }

    density = k_s + d_s
    nz = density[density > 1e-4]
    if nz.size == 0:
        return rgba, {"metric": metric, "min_val": 0.0, "max_val": 0.0, "max_held_s": round(max_held_s, 2), "empty": True}

    p90 = float(np.percentile(nz, 90))
    eff_conf_ref = max(0.05, min(float(conf_ref), p90 * 1.15)) if p90 < conf_ref else float(conf_ref)
    conf_linear = np.clip(density / eff_conf_ref, 0.0, 1.0)
    confidence = _smoothstep(conf_linear, edge0=0.015, edge1=1.0)

    mask_hi = density > eff_conf_ref * 0.1
    if metric == "win_rate":
        values = bayesian_win_rate(k_s, d_s, alpha=alpha)
        t = np.clip((values - 0.35) / 0.30, 0.0, 1.0)
        min_val = round(float(np.min(values[mask_hi])), 3) if np.any(mask_hi) else 0.0
        max_val = round(float(np.max(values[mask_hi])), 3) if np.any(mask_hi) else 1.0
    elif metric == "kda":
        values = smoothed_kda(k_s, d_s, a_s, prior=SMOOTHING_PRIOR_KD)
        half_span = math.log2(2.0 / 1.1)
        t = np.clip((np.log2(np.maximum(values, 1e-4) / 1.1) + half_span) / (2.0 * half_span), 0.0, 1.0)
        min_val = round(float(np.min(values[mask_hi])), 2) if np.any(mask_hi) else 0.0
        max_val = round(float(np.max(values[mask_hi])), 2) if np.any(mask_hi) else 3.0
    else:
        values = smoothed_kd(k_s, d_s, prior=SMOOTHING_PRIOR_KD)
        half_span = math.log2(1.85)
        t = np.clip((np.log2(np.maximum(values, 1e-4)) + half_span) / (2.0 * half_span), 0.0, 1.0)
        min_val = round(float(np.min(values[mask_hi])), 2) if np.any(mask_hi) else 0.0
        max_val = round(float(np.max(values[mask_hi])), 2) if np.any(mask_hi) else 3.0

    rgb = _interpolate_rgb(t, _DIVERGING_STOPS)
    rgba[:, :, :3] = rgb
    rgba[:, :, 3] = np.clip(confidence * 224.0, 0, 224).astype(np.uint8)
    return rgba, {
        "metric": metric,
        "min_val": min_val,
        "max_val": max_val,
        "max_held_s": round(max_held_s, 2),
        "empty": False,
    }


def _compact_duel(d: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": d["id"],
        "holder_px": round(float(d["holder_px"]), 1),
        "holder_py": round(float(d["holder_py"]), 1),
        "enemy_px": round(float(d["enemy_px"]), 1),
        "enemy_py": round(float(d["enemy_py"]), 1),
        "holder_yaw": round(float(d["holder_yaw"]), 1),
        "enemy_yaw": round(float(d["enemy_yaw"]), 1),
        "duel_yaw": round(float(d.get("duel_yaw", 0.0)), 1),
        "holder_won": bool(d["holder_won"]),
        "holder_side": d["holder_side"],
        "holder_name": d["holder_name"],
        "enemy_name": d["enemy_name"],
        "weapon": d["weapon"],
        "weapon_class": d["weapon_class"],
        "headshot": bool(d["headshot"]),
        "throughsmoke": bool(d["throughsmoke"]),
        "wallbang": bool(d["wallbang"]),
        "attackerblind": bool(d["attackerblind"]),
        "hold_duration_s": round(float(d["hold_duration_s"]), 1),
        "distance_units": round(float(d["distance_units"]), 0),
        "round_num": int(d["round_num"]),
        "phase": d["phase"],
        "match_label": d["match_label"],
        "match_date": d["match_date"],
    }


def _compact_position(p: dict[str, Any]) -> dict[str, Any]:
    duels = [_compact_duel(d) for d in p.get("duels_list", [])]
    return {
        "id": p["id"],
        "rank": int(p["rank"]),
        "px": round(float(p["px"]), 1),
        "py": round(float(p["py"]), 1),
        "world_x": round(float(p["world_x"]), 1),
        "world_y": round(float(p["world_y"]), 1),
        "layer": p["layer"],
        "dominant_yaw": round(float(p["dominant_yaw"]), 1),
        "kills": int(p["kills"]),
        "deaths": int(p["deaths"]),
        "assists": int(p["assists"]),
        "duels": int(p["duels"]),
        "kd": round(float(p["kd"]), 2),
        "kda": round(float(p["kda"]), 2),
        "win_rate": round(float(p["win_rate"]), 3),
        "ct_count": int(p["ct_count"]),
        "t_count": int(p["t_count"]),
        "avg_hold_seconds": round(float(p["avg_hold_seconds"]), 1),
        "hold_time_seconds": round(float(p["hold_time_seconds"]), 1),
        "hs_rate": round(float(p["hs_rate"]), 3),
        "top_weapons": p["top_weapons"],
        "duels_list": duels,
    }


def _rank_clusters(
    raw_positions: list[dict[str, Any]],
    metric: str,
    top_n: int,
    min_duels: int,
) -> list[dict[str, Any]]:
    if not raw_positions:
        return []
    eligible = [p for p in raw_positions if p["duels"] >= min_duels]
    if not eligible and min_duels > 2:
        eligible = [p for p in raw_positions if p["duels"] >= max(2, min_duels // 2)]
    if not eligible:
        eligible = raw_positions

    if metric == "win_rate":
        sorted_pos = sorted(
            eligible,
            key=lambda p: (
                float(bayesian_win_rate(p["kills"], p["deaths"], alpha=BAYESIAN_ALPHA)),
                p["win_rate"],
                p["duels"],
            ),
            reverse=True,
        )
    elif metric == "kda":
        sorted_pos = sorted(
            eligible,
            key=lambda p: (p["kda"], p["duels"]),
            reverse=True,
        )
    else:  # held
        sorted_pos = sorted(
            eligible,
            key=lambda p: (p["hold_time_seconds"], p["duels"]),
            reverse=True,
        )

    out = []
    for idx, p in enumerate(sorted_pos[:top_n], start=1):
        copy = _compact_position(p)
        copy["rank"] = idx
        out.append(copy)
    return out


def export_all(out_dir: Path, max_hold_radius: float = DEFAULT_MAX_HOLD_RADIUS, min_hold_seconds: float = 2.0, webp_quality: int = 86) -> None:
    t_start = time.perf_counter()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    hm_dir = out_dir / "hm"
    hm_dir.mkdir(parents=True, exist_ok=True)

    # Shared transparent empty heatmap
    empty_rgba = np.zeros((GRID_SIZE, GRID_SIZE, 4), dtype=np.uint8)
    _save_webp(empty_rgba, hm_dir / "empty.webp", quality=webp_quality)

    store = DataStore()
    maps_meta = store.get_maps_meta()
    maps_list = [m for m in store.list_maps_payload() if m["name"] in ACTIVE_DUTY_MAPS]

    bundle_count = 0
    hm_count = 0

    for map_entry in maps_list:
        map_name = map_entry["name"]
        overview = maps_meta[map_name]
        mt0 = time.perf_counter()

        cached = store.load_map_holds(
            map_name,
            max_hold_radius=max_hold_radius,
        )
        holds_df = cached.holds_df
        duels_df = cached.duels_df
        demo_count = cached.demo_count
        total_kills = cached.total_kills
        # Update map_entry summary counts from exact 65u compute
        sigma_px = float(units_to_radar_px(DEFAULT_SIGMA_UNITS, overview))
        sigma_cells = max(0.75, sigma_px * (GRID_SIZE / float(overview.size)))
        kernel_area = 2.0 * math.pi * sigma_cells * sigma_cells

        map_default_duels = 0
        for layer_obj in overview.layers:
            layer_id = layer_obj.id
            layer_dir = out_dir / map_name / layer_id
            layer_dir.mkdir(parents=True, exist_ok=True)

            for side in SIDES:
                for weapon_class in WEAPON_CLASSES:
                    for phase in PHASES:
                        filters = AnalysisFilters(
                            layer=layer_id,
                            side=side,
                            metric="win_rate",
                            rank_by="win_rate",
                            phase=phase,
                            weapon_class=weapon_class,
                            top_n=DEFAULT_TOP_N,
                            min_duels=DEFAULT_MIN_DUELS,
                            sigma_units=DEFAULT_SIGMA_UNITS,
                            min_hold_seconds=min_hold_seconds,
                        )

                        holder_df, assist_df = _project_duel_observations(
                            duels_df, overview, layer_id, filters
                        )
                        filtered_ticks = _filter_holding_ticks(holds_df, layer_id, filters)

                        if not filtered_ticks.empty:
                            twx = filtered_ticks["anchor_x"].to_numpy(dtype=np.float64)
                            twy = filtered_ticks["anchor_y"].to_numpy(dtype=np.float64)
                            t_px, t_py = _vectorized_world_to_radar(twx, twy, overview)
                            t_yaw = (
                                filtered_ticks["anchor_yaw"].to_numpy(dtype=np.float64)
                                if "anchor_yaw" in filtered_ticks.columns
                                else np.zeros(len(filtered_ticks), dtype=np.float64)
                            )
                            t_dt = (
                                filtered_ticks["dt_s"].to_numpy(dtype=np.float64)
                                if "dt_s" in filtered_ticks.columns
                                else np.full(len(filtered_ticks), 0.125, dtype=np.float64)
                            )
                        else:
                            t_px = t_py = t_yaw = t_dt = np.empty(0, dtype=np.float64)

                        # Splat & smooth ONCE per (side, weapon, phase)
                        t_grid = _splat_grid(t_px, t_py, t_dt, GRID_SIZE, overview.size)
                        k_grid = np.zeros((GRID_SIZE, GRID_SIZE), dtype=np.float64)
                        d_grid = np.zeros((GRID_SIZE, GRID_SIZE), dtype=np.float64)
                        a_grid = np.zeros((GRID_SIZE, GRID_SIZE), dtype=np.float64)

                        if not holder_df.empty:
                            hx = holder_df["holder_px"].to_numpy(dtype=np.float64)
                            hy = holder_df["holder_py"].to_numpy(dtype=np.float64)
                            won_mask = holder_df["holder_won"].to_numpy(dtype=bool)
                            if np.any(won_mask):
                                k_grid = _splat_grid(hx[won_mask], hy[won_mask], np.ones(int(won_mask.sum())), GRID_SIZE, overview.size)
                            lost_mask = ~won_mask
                            if np.any(lost_mask):
                                d_grid = _splat_grid(hx[lost_mask], hy[lost_mask], np.ones(int(lost_mask.sum())), GRID_SIZE, overview.size)

                        if not assist_df.empty:
                            apx = assist_df["anchor_px"].to_numpy(dtype=np.float64)
                            apy = assist_df["anchor_py"].to_numpy(dtype=np.float64)
                            a_grid = _splat_grid(apx, apy, np.ones_like(apx), GRID_SIZE, overview.size)

                        t_s = gaussian_filter(t_grid.astype(np.float32), sigma=sigma_cells, mode="constant", cval=0.0).astype(np.float64)
                        k_s = gaussian_filter(k_grid.astype(np.float32), sigma=sigma_cells, mode="constant", cval=0.0).astype(np.float64) * kernel_area
                        d_s = gaussian_filter(d_grid.astype(np.float32), sigma=sigma_cells, mode="constant", cval=0.0).astype(np.float64) * kernel_area
                        a_s = gaussian_filter(a_grid.astype(np.float32), sigma=sigma_cells, mode="constant", cval=0.0).astype(np.float64) * kernel_area
                        max_held_s = float(t_s.max()) if t_s.size > 0 else 0.0

                        # Cluster ALL positions once (set top_n high so ranking per metric has full pool)
                        pool_filters = AnalysisFilters(
                            layer=layer_id,
                            side=side,
                            metric="win_rate",
                            rank_by="volume",
                            phase=phase,
                            weapon_class=weapon_class,
                            top_n=250,
                            min_duels=1,
                            sigma_units=DEFAULT_SIGMA_UNITS,
                            min_hold_seconds=min_hold_seconds,
                        )
                        all_clusters = cluster_positions(
                            holder_df,
                            assist_df,
                            t_px,
                            t_py,
                            t_yaw,
                            t_dt,
                            overview,
                            map_name,
                            layer_id,
                            pool_filters,
                        )

                        heatmaps_meta: dict[str, Any] = {}
                        positions_by_metric: dict[str, list[dict[str, Any]]] = {}

                        for metric in METRICS:
                            rgba, hm_info = _render_heatmap_rgba(
                                k_s, d_s, a_s, t_s, max_held_s, metric, GRID_SIZE
                            )
                            if hm_info.pop("empty", False):
                                hm_info["image_url"] = "/data/hm/empty.webp"
                            else:
                                fname = f"{map_name}_{layer_id}_{metric}_{side}_{weapon_class}_{phase}.webp"
                                _save_webp(rgba, hm_dir / fname, quality=webp_quality)
                                hm_info["image_url"] = f"/data/hm/{fname}"
                                hm_count += 1
                            heatmaps_meta[metric] = hm_info
                            positions_by_metric[metric] = _rank_clusters(
                                all_clusters, metric, DEFAULT_TOP_N, DEFAULT_MIN_DUELS
                            )

                        # Summary stats matching API contract
                        total_hold_duels = len(holder_df)
                        avg_hold_s = (
                            round(float(holder_df["hold_duration_s"].mean()), 2)
                            if not holder_df.empty
                            else 0.0
                        )
                        if not holder_df.empty:
                            ct_mask = holder_df["holder_side"] == "CT"
                            ct_total = int(ct_mask.sum())
                            ct_wins = int((ct_mask & holder_df["holder_won"]).sum())
                            ct_win_rate = round(ct_wins / ct_total, 4) if ct_total > 0 else 0.5
                        else:
                            ct_win_rate = 0.0

                        if side == "all" and weapon_class == "all" and phase == "all":
                            map_default_duels += total_hold_duels

                        bundle = {
                            "map_name": map_name,
                            "layer": layer_id,
                            "grid_size": GRID_SIZE,
                            "summary": {
                                "demo_count": demo_count,
                                "total_kills": total_kills,
                                "total_hold_duels": total_hold_duels,
                                "avg_hold_seconds": avg_hold_s,
                                "ct_win_rate": ct_win_rate,
                            },
                            "heatmaps": heatmaps_meta,
                            "positions": positions_by_metric,
                        }
                        out_path = layer_dir / f"{side}_{weapon_class}_{phase}.json"
                        out_path.write_text(
                            json.dumps(bundle, separators=(",", ":")),
                            encoding="utf-8",
                        )
                        bundle_count += 1

        map_entry["demo_count"] = demo_count
        map_entry["total_kills"] = total_kills
        map_entry["total_duels"] = map_default_duels
        print(f"Exported {map_name} ({len(overview.layers)} layer(s), {map_default_duels} duels) in {time.perf_counter() - mt0:.1f}s", flush=True)

    (out_dir / "maps.json").write_text(
        json.dumps(maps_list, separators=(",", ":")),
        encoding="utf-8",
    )

    total_bytes = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    print(
        f"DONE: {bundle_count} JSON bundles, {hm_count} WebP heatmaps, "
        f"{total_bytes / (1024 * 1024):.2f} MB total in {time.perf_counter() - t_start:.1f}s",
        flush=True,
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--max-hold-radius", type=float, default=DEFAULT_MAX_HOLD_RADIUS)
    parser.add_argument("--min-hold-seconds", type=float, default=2.0)
    parser.add_argument("--webp-quality", type=int, default=86)
    args = parser.parse_args()
    export_all(args.out_dir, args.max_hold_radius, args.min_hold_seconds, args.webp_quality)


if __name__ == "__main__":
    main()
