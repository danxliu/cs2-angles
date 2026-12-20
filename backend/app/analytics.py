"""Bayesian-smoothed heatmap generation and Top-20 angle clustering for CS2."""

from __future__ import annotations

import base64
import io
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd
from PIL import Image
from scipy.ndimage import gaussian_filter

from app.config import (
    BAYESIAN_ALPHA,
    DEFAULT_CLUSTER_RADIUS_UNITS,
    DEFAULT_CONF_REF,
    DEFAULT_MAX_DUELS_PER_POSITION,
    DEFAULT_MIN_DUELS,
    DEFAULT_MIN_HOLD_SECONDS,
    DEFAULT_SIGHTLINE_SEP_DEG,
    DEFAULT_SIGMA_UNITS,
    DEFAULT_TOP_N,
    GRID_SIZE,
    SMOOTHING_PRIOR_KD,
)
from app.coords import MapOverview, units_to_radar_px, world_to_radar
from app.hold_detector import angular_diff_deg, circular_mean_deg, normalize_angle_deg


@dataclass(frozen=True)
class AnalysisFilters:
    """Interactive query parameters controlling heatmap & Top-20 positions."""

    layer: str | None = None
    side: str = "all"  # all | CT | T
    metric: str = "win_rate"  # win_rate | kda | held | kd
    rank_by: str = "win_rate"  # win_rate | kda | held | kd | volume
    phase: str = "all"  # all | pre_plant | post_plant
    weapon_class: str = "all"  # all | rifle | sniper | smg | pistol | heavy
    exclude_flashed: bool = False
    exclude_smoke: bool = False
    top_n: int = DEFAULT_TOP_N
    min_duels: int = DEFAULT_MIN_DUELS
    sigma_units: float = DEFAULT_SIGMA_UNITS
    min_hold_seconds: float = DEFAULT_MIN_HOLD_SECONDS
    cluster_radius_units: float = DEFAULT_CLUSTER_RADIUS_UNITS
    separate_sightlines: bool = True
    sightline_sep_deg: float = DEFAULT_SIGHTLINE_SEP_DEG
    bayesian_alpha: float = BAYESIAN_ALPHA
    conf_ref: float = DEFAULT_CONF_REF
    grid_size: int = GRID_SIZE
    max_duels_per_position: int = DEFAULT_MAX_DUELS_PER_POSITION


def bayesian_win_rate(
    kills: float | np.ndarray,
    deaths: float | np.ndarray,
    alpha: float = BAYESIAN_ALPHA,
) -> float | np.ndarray:
    """Beta-Binomial posterior mean centered at 0.5 prior.

    Prevents 1-0 samples (0.625) from beating 30-10 samples (0.733).
    """
    return (kills + alpha * 0.5) / (kills + deaths + alpha)


def smoothed_kd(
    kills: float | np.ndarray,
    deaths: float | np.ndarray,
    prior: float = SMOOTHING_PRIOR_KD,
) -> float | np.ndarray:
    """Smoothed K/D ratio ``(K + prior) / (D + prior)``."""
    return (kills + prior) / (deaths + prior)


_WEAPON_ALIASES: dict[str, str] = {
    "ak47": "ak47",
    "m4a4": "m4a1",
    "m4a1": "m4a1",
    "m4a1s": "m4a1_silencer",
    "m4a1silencer": "m4a1_silencer",
    "m4a1silenceroff": "m4a1_silencer",
    "awp": "awp",
    "ssg08": "ssg08",
    "usps": "usp_silencer",
    "uspsilencer": "usp_silencer",
    "uspsilenceroff": "usp_silencer",
    "p2000": "hkp2000",
    "hkp2000": "hkp2000",
    "glock": "glock",
    "glock18": "glock",
    "deagle": "deagle",
    "deserteagle": "deagle",
    "cz75a": "cz75a",
    "cz75auto": "cz75a",
    "tec9": "tec9",
    "fiveseven": "fiveseven",
    "elite": "elite",
    "dualberettas": "elite",
    "revolver": "revolver",
    "r8revolver": "revolver",
    "p250": "p250",
    "mp9": "mp9",
    "mac10": "mac10",
    "mp7": "mp7",
    "mp5sd": "mp5sd",
    "ump45": "ump45",
    "p90": "p90",
    "bizon": "bizon",
    "ppbizon": "bizon",
    "galilar": "galilar",
    "famas": "famas",
    "aug": "aug",
    "sg556": "sg556",
    "sg553": "sg556",
    "g3sg1": "g3sg1",
    "scar20": "scar20",
    "xm1014": "xm1014",
    "mag7": "mag7",
    "nova": "nova",
    "sawedoff": "sawedoff",
    "m249": "m249",
    "negev": "negev",
    "taser": "taser",
    "zeusx27": "taser",
    "hegrenade": "hegrenade",
    "molotov": "molotov",
    "inferno": "inferno",
}


def canonicalize_weapon(raw: str) -> str:
    """Normalize internal CS2 and display weapon names into a canonical key."""
    text = (raw or "").strip().lower()
    if not text:
        return "unknown"
    if text.startswith("weapon_"):
        text = text[len("weapon_") :]
    if text.startswith("knife"):
        return "knife"
    compact = re.sub(r"[^a-z0-9]+", "", text)
    if not compact:
        return "unknown"
    if compact in _WEAPON_ALIASES:
        return _WEAPON_ALIASES[compact]
    return re.sub(r"[\s\-]+", "_", text)


def smoothed_kda(
    kills: float | np.ndarray,
    deaths: float | np.ndarray,
    assists: float | np.ndarray,
    prior: float = SMOOTHING_PRIOR_KD,
) -> float | np.ndarray:
    """Smoothed KDA ratio ``(K + A + prior) / (D + prior)``."""
    return (kills + assists + prior) / (deaths + prior)


def _interpolate_rgb(
    t: np.ndarray,
    stops: list[tuple[float, tuple[int, int, int]]],
) -> np.ndarray:
    """Vectorized piecewise-linear RGB colormap interpolation for t in [0, 1]."""
    tc = np.clip(t, 0.0, 1.0)
    out = np.zeros((*tc.shape, 3), dtype=np.float32)
    for idx in range(len(stops) - 1):
        p0, c0 = stops[idx]
        p1, c1 = stops[idx + 1]
        if idx == len(stops) - 2:
            mask = (tc >= p0) & (tc <= p1)
        else:
            mask = (tc >= p0) & (tc < p1)
        if not np.any(mask):
            continue
        frac = (tc[mask] - p0) / max(p1 - p0, 1e-6)
        for ch in range(3):
            out[mask, ch] = c0[ch] + frac * (c1[ch] - c0[ch])
    return np.clip(out, 0, 255).astype(np.uint8)


# Perceptual Red (#dc2626) -> Amber (#facc15) -> Emerald (#16a34a)
_DIVERGING_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.0, (220, 38, 38)),
    (0.5, (250, 204, 21)),
    (1.0, (22, 163, 74)),
]

# Sequential Indigo (#312e81) -> Cyan (#06b6d4) -> Emerald (#34d399)
_SEQUENTIAL_STOPS: list[tuple[float, tuple[int, int, int]]] = [
    (0.0, (49, 46, 129)),
    (0.5, (6, 182, 212)),
    (1.0, (52, 211, 153)),
]


def _smoothstep(
    x: np.ndarray, edge0: float = 0.015, edge1: float = 1.0
) -> np.ndarray:
    """Cubic Hermite smoothstep in [0, 1] for banding-free alpha fadeouts."""
    u = np.clip((x - edge0) / max(edge1 - edge0, 1e-6), 0.0, 1.0)
    return u * u * (3.0 - 2.0 * u)


def _encode_rgba_png_data_url(rgba: np.ndarray) -> str:
    clean = rgba
    if clean.shape[2] == 4:
        zero_mask = clean[:, :, 3] == 0
        if np.any(zero_mask):
            clean = clean.copy()
            clean[zero_mask, :3] = 0
    img = Image.fromarray(clean, mode="RGBA")
    buf = io.BytesIO()
    img.save(buf, format="PNG", compress_level=1)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def _empty_heatmap(metric: str, grid_size: int) -> dict[str, Any]:
    rgba = np.zeros((grid_size, grid_size, 4), dtype=np.uint8)
    return {
        "metric": metric,
        "image_data_url": _encode_rgba_png_data_url(rgba),
        "min_val": 0.0,
        "max_val": 0.0,
        "max_held_s": 0.0,
    }


def _vectorized_world_to_radar(
    xs: np.ndarray, ys: np.ndarray, overview: MapOverview
) -> tuple[np.ndarray, np.ndarray]:
    """Convert arrays of CS2 world coordinates to radar pixel coordinates."""
    px = (xs - overview.pos_x) / overview.scale
    py = (overview.pos_y - ys) / overview.scale
    return px, py


def _splat_grid(
    px: np.ndarray,
    py: np.ndarray,
    weights: np.ndarray,
    grid_size: int,
    overview_size: int,
) -> np.ndarray:
    """Accumulate weighted points onto a (grid_size, grid_size) [row=py, col=px] grid."""
    if px.size == 0:
        return np.zeros((grid_size, grid_size), dtype=np.float64)
    scale = grid_size / float(overview_size)
    gx = np.floor(px * scale).astype(np.int64)
    gy = np.floor(py * scale).astype(np.int64)
    valid = (gx >= 0) & (gx < grid_size) & (gy >= 0) & (gy < grid_size)
    if not np.any(valid):
        return np.zeros((grid_size, grid_size), dtype=np.float64)
    flat = gy[valid] * grid_size + gx[valid]
    return np.bincount(flat, weights=weights[valid], minlength=grid_size * grid_size).reshape(
        (grid_size, grid_size)
    )


def render_heatmap(
    k_grid: np.ndarray,
    d_grid: np.ndarray,
    a_grid: np.ndarray,
    t_grid: np.ndarray,
    metric: str,
    overview: MapOverview,
    *,
    sigma_units: float = DEFAULT_SIGMA_UNITS,
    alpha: float = BAYESIAN_ALPHA,
    conf_ref: float = DEFAULT_CONF_REF,
) -> dict[str, Any]:
    """Smooth grids with Gaussian kernel and render crisp RGBA PNG data URL."""
    grid_size = k_grid.shape[0]
    sigma_px = units_to_radar_px(max(sigma_units, 1.0), overview)
    sigma_cells = max(0.5, float(sigma_px) * (grid_size / float(overview.size)))

    # Scale cell densities by Gaussian kernel area (2*pi*sigma^2) to recover
    # local neighborhood duel counts so Bayesian alpha / conf_ref apply cleanly.
    kernel_area = 2.0 * math.pi * sigma_cells * sigma_cells
    norm_metric = metric.lower()
    if norm_metric not in {"kd", "kda", "win_rate", "held"}:
        norm_metric = "kd"

    t_s = gaussian_filter(t_grid.astype(np.float32, copy=False), sigma=sigma_cells, mode="constant", cval=0.0)
    max_held_s = float(np.max(t_s)) if t_s.size else 0.0
    if norm_metric != "held":
        k_s = gaussian_filter(k_grid.astype(np.float32, copy=False), sigma=sigma_cells, mode="constant", cval=0.0) * kernel_area
        d_s = gaussian_filter(d_grid.astype(np.float32, copy=False), sigma=sigma_cells, mode="constant", cval=0.0) * kernel_area
        a_s = (
            gaussian_filter(a_grid.astype(np.float32, copy=False), sigma=sigma_cells, mode="constant", cval=0.0) * kernel_area
            if norm_metric == "kda"
            else None
        )
    else:
        k_s = d_s = a_s = None

    rgba = np.zeros((grid_size, grid_size, 4), dtype=np.uint8)

    if norm_metric == "held":
        nz = t_s[t_s > 1e-4]
        if nz.size == 0:
            return _empty_heatmap(norm_metric, grid_size)
        ref = float(np.percentile(nz, 98))
        ref = max(ref, 1e-4)
        norm = np.clip(t_s / ref, 0.0, 1.0)
        rgb = _interpolate_rgb(norm, _SEQUENTIAL_STOPS)
        alpha_f = _smoothstep(np.power(norm, 0.75))
        rgba[:, :, :3] = rgb
        rgba[:, :, 3] = np.clip(alpha_f * 224.0, 0, 224).astype(np.uint8)
        return {
            "metric": norm_metric,
            "image_data_url": _encode_rgba_png_data_url(rgba),
            "min_val": 0.0,
            "max_val": round(max_held_s, 2),
            "max_held_s": round(max_held_s, 2),
        }

    density = k_s + d_s
    nz = density[density > 1e-4]
    if nz.size == 0:
        return _empty_heatmap(norm_metric, grid_size)

    # Adapt confidence reference smoothly on sparse maps while honoring conf_ref
    p90 = float(np.percentile(nz, 90))
    eff_conf_ref = max(0.05, min(float(conf_ref), p90 * 1.15)) if p90 < conf_ref else float(conf_ref)
    confidence = np.power(np.clip(density / eff_conf_ref, 0.0, 1.0), 0.75)

    if norm_metric == "win_rate":
        values = bayesian_win_rate(k_s, d_s, alpha=alpha)
        # Centered at win_rate = 0.50 -> t = 0.5 (amber), spanning [0.35, 0.65]
        t = np.clip((values - 0.35) / 0.30, 0.0, 1.0)
        min_val = round(float(np.min(values[density > eff_conf_ref * 0.1])), 3) if np.any(density > eff_conf_ref * 0.1) else 0.0
        max_val = round(float(np.max(values[density > eff_conf_ref * 0.1])), 3) if np.any(density > eff_conf_ref * 0.1) else 1.0
    elif norm_metric == "kda":
        values = smoothed_kda(k_s, d_s, a_s, prior=SMOOTHING_PRIOR_KD)
        # Log2 scale centered at kda = 1.1 -> t = 0.5 (amber), spanning [0.60, 2.00]
        half_span = math.log2(2.0 / 1.1)
        t = np.clip((np.log2(np.maximum(values, 1e-4) / 1.1) + half_span) / (2.0 * half_span), 0.0, 1.0)
        min_val = round(float(np.min(values[density > eff_conf_ref * 0.1])), 2) if np.any(density > eff_conf_ref * 0.1) else 0.0
        max_val = round(float(np.max(values[density > eff_conf_ref * 0.1])), 2) if np.any(density > eff_conf_ref * 0.1) else 3.0
    else:  # kd
        values = smoothed_kd(k_s, d_s, prior=SMOOTHING_PRIOR_KD)
        # Log2 scale centered at kd = 1.0 -> t = 0.5 (amber), spanning [0.54, 1.85]
        half_span = math.log2(1.85)
        t = np.clip((np.log2(np.maximum(values, 1e-4)) + half_span) / (2.0 * half_span), 0.0, 1.0)
        min_val = round(float(np.min(values[density > eff_conf_ref * 0.1])), 2) if np.any(density > eff_conf_ref * 0.1) else 0.0
        max_val = round(float(np.max(values[density > eff_conf_ref * 0.1])), 2) if np.any(density > eff_conf_ref * 0.1) else 3.0

    rgb = _interpolate_rgb(t, _DIVERGING_STOPS)
    alpha_f = _smoothstep(confidence)
    rgba[:, :, :3] = rgb
    rgba[:, :, 3] = np.clip(alpha_f * 224.0, 0, 224).astype(np.uint8)

    return {
        "metric": norm_metric,
        "image_data_url": _encode_rgba_png_data_url(rgba),
        "min_val": min_val,
        "max_val": max_val,
        "max_held_s": round(max_held_s, 2),
    }


def _project_duel_observations(
    duels_df: pd.DataFrame,
    overview: MapOverview,
    layer: str,
    filters: AnalysisFilters,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Project linked kills into holder-perspective duel rows and assist rows."""
    if duels_df.empty:
        return pd.DataFrame(), pd.DataFrame()

    df = duels_df
    if filters.phase and filters.phase.lower() not in {"all", ""}:
        df = df.loc[df["phase"] == filters.phase.lower()]
    if filters.weapon_class and filters.weapon_class.lower() not in {"all", ""}:
        df = df.loc[df["weapon_class"].str.lower() == filters.weapon_class.lower()]
    if filters.exclude_flashed:
        df = df.loc[~df["attackerblind"].fillna(False).astype(bool)]
    if filters.exclude_smoke:
        df = df.loc[~df["throughsmoke"].fillna(False).astype(bool)]

    if df.empty:
        return pd.DataFrame(), pd.DataFrame()

    side_filter = filters.side.upper() if filters.side else "ALL"
    min_hold_s = float(filters.min_hold_seconds)

    holder_rows: list[dict[str, Any]] = []
    assist_rows: list[dict[str, Any]] = []

    def _col(name: str, default: Any) -> list[Any]:
        if name in df.columns:
            return df[name].tolist()
        return [default] * len(df)

    for (
        kill_id_v,
        weapon_v,
        weapon_class_v,
        headshot_v,
        throughsmoke_v,
        penetrated_v,
        attackerblind_v,
        round_num_v,
        phase_v,
        match_label_v,
        match_date_v,
        att_x_v,
        att_y_v,
        att_z_v,
        att_yaw_v,
        att_team_v,
        att_name_v,
        vic_x_v,
        vic_y_v,
        vic_z_v,
        vic_yaw_v,
        vic_team_v,
        vic_name_v,
        is_att_hold_v,
        att_hold_s_v,
        att_layer_v,
        att_ax_v,
        att_ay_v,
        att_ayaw_v,
        is_vic_hold_v,
        vic_hold_s_v,
        vic_layer_v,
        vic_ax_v,
        vic_ay_v,
        vic_ayaw_v,
        is_ass_hold_v,
        ass_hold_s_v,
        ass_layer_v,
        ass_team_v,
        ass_ax_v,
        ass_ay_v,
        ass_ayaw_v,
    ) in zip(
        _col("kill_id", ""),
        _col("weapon", "unknown"),
        _col("weapon_class", "unknown"),
        _col("headshot", False),
        _col("throughsmoke", False),
        _col("penetrated", False),
        _col("attackerblind", False),
        _col("round_num", 0),
        _col("phase", "pre_plant"),
        _col("match_label", ""),
        _col("match_date", ""),
        _col("attacker_X", 0.0),
        _col("attacker_Y", 0.0),
        _col("attacker_Z", 0.0),
        _col("attacker_yaw", 0.0),
        _col("attacker_team", ""),
        _col("attacker_name", "Unknown"),
        _col("user_X", 0.0),
        _col("user_Y", 0.0),
        _col("user_Z", 0.0),
        _col("user_yaw", 0.0),
        _col("user_team", ""),
        _col("user_name", "Unknown"),
        _col("is_attacker_holding", False),
        _col("attacker_hold_duration_s", 0.0),
        _col("attacker_layer", layer),
        _col("attacker_anchor_X", math.nan),
        _col("attacker_anchor_Y", math.nan),
        _col("attacker_anchor_yaw", math.nan),
        _col("is_victim_holding", False),
        _col("victim_hold_duration_s", 0.0),
        _col("victim_layer", layer),
        _col("victim_anchor_X", math.nan),
        _col("victim_anchor_Y", math.nan),
        _col("victim_anchor_yaw", math.nan),
        _col("is_assister_holding", False),
        _col("assister_hold_duration_s", 0.0),
        _col("assister_layer", layer),
        _col("assister_team", ""),
        _col("assister_anchor_X", math.nan),
        _col("assister_anchor_Y", math.nan),
        _col("assister_anchor_yaw", 0.0),
    ):
        kill_id = str(kill_id_v)
        weapon = canonicalize_weapon(str(weapon_v))
        weapon_class = str(weapon_class_v)
        headshot = bool(headshot_v)
        throughsmoke = bool(throughsmoke_v)
        wallbang = bool(penetrated_v)
        attackerblind = bool(attackerblind_v)
        round_num = int(round_num_v)
        phase = str(phase_v)
        match_label = str(match_label_v)
        match_date = str(match_date_v)

        att_x = float(att_x_v)
        att_y = float(att_y_v)
        att_z = float(att_z_v)
        att_yaw = float(att_yaw_v)
        att_team = str(att_team_v)
        att_name = str(att_name_v)

        vic_x = float(vic_x_v)
        vic_y = float(vic_y_v)
        vic_z = float(vic_z_v)
        vic_yaw = float(vic_yaw_v)
        vic_team = str(vic_team_v)
        vic_name = str(vic_name_v)

        dist_units = math.sqrt(
            (att_x - vic_x) ** 2 + (att_y - vic_y) ** 2 + (att_z - vic_z) ** 2
        )

        # 1. Attacker was holding -> holder WON duel
        if (
            bool(is_att_hold_v)
            and float(att_hold_s_v) >= min_hold_s
            and str(att_layer_v) == layer
            and (side_filter == "ALL" or att_team == side_filter)
        ):
            ax = float(att_ax_v)
            ay = float(att_ay_v)
            ayaw = float(att_ayaw_v)
            if not math.isfinite(ax) or not math.isfinite(ay):
                ax, ay = att_x, att_y
            fallback_yaw = normalize_angle_deg(ayaw if math.isfinite(ayaw) else att_yaw)
            dist_2d = math.hypot(vic_x - att_x, vic_y - att_y)
            duel_yaw = (
                normalize_angle_deg(math.degrees(math.atan2(vic_y - att_y, vic_x - att_x)))
                if dist_2d >= 1.0
                else fallback_yaw
            )
            h_px, h_py = world_to_radar(att_x, att_y, overview)
            e_px, e_py = world_to_radar(vic_x, vic_y, overview)
            a_px, a_py = world_to_radar(ax, ay, overview)
            holder_rows.append(
                {
                    "id": f"{kill_id}_att",
                    "holder_won": True,
                    "holder_side": att_team,
                    "holder_name": att_name,
                    "enemy_name": vic_name,
                    "holder_px": round(float(h_px), 2),
                    "holder_py": round(float(h_py), 2),
                    "holder_world_x": att_x,
                    "holder_world_y": att_y,
                    "enemy_px": round(float(e_px), 2),
                    "enemy_py": round(float(e_py), 2),
                    "holder_yaw": round(att_yaw, 1),
                    "enemy_yaw": round(vic_yaw, 1),
                    "duel_yaw": float(duel_yaw),
                    "anchor_px": float(a_px),
                    "anchor_py": float(a_py),
                    "anchor_world_x": ax,
                    "anchor_world_y": ay,
                    "anchor_yaw": fallback_yaw,
                    "weapon": weapon,
                    "weapon_class": weapon_class,
                    "headshot": headshot,
                    "throughsmoke": throughsmoke,
                    "wallbang": wallbang,
                    "attackerblind": attackerblind,
                    "hold_duration_s": round(float(att_hold_s_v), 2),
                    "distance_units": round(dist_units, 1),
                    "round_num": round_num,
                    "phase": phase,
                    "match_label": match_label,
                    "match_date": match_date,
                }
            )

        # 2. Victim was holding -> holder LOST duel
        if (
            bool(is_vic_hold_v)
            and float(vic_hold_s_v) >= min_hold_s
            and str(vic_layer_v) == layer
            and (side_filter == "ALL" or vic_team == side_filter)
        ):
            vx = float(vic_ax_v)
            vy = float(vic_ay_v)
            vyaw = float(vic_ayaw_v)
            if not math.isfinite(vx) or not math.isfinite(vy):
                vx, vy = vic_x, vic_y
            fallback_yaw = normalize_angle_deg(vyaw if math.isfinite(vyaw) else vic_yaw)
            dist_2d = math.hypot(att_x - vic_x, att_y - vic_y)
            duel_yaw = (
                normalize_angle_deg(math.degrees(math.atan2(att_y - vic_y, att_x - vic_x)))
                if dist_2d >= 1.0
                else fallback_yaw
            )
            h_px, h_py = world_to_radar(vic_x, vic_y, overview)
            e_px, e_py = world_to_radar(att_x, att_y, overview)
            a_px, a_py = world_to_radar(vx, vy, overview)
            holder_rows.append(
                {
                    "id": f"{kill_id}_vic",
                    "holder_won": False,
                    "holder_side": vic_team,
                    "holder_name": vic_name,
                    "enemy_name": att_name,
                    "holder_px": round(float(h_px), 2),
                    "holder_py": round(float(h_py), 2),
                    "holder_world_x": vic_x,
                    "holder_world_y": vic_y,
                    "enemy_px": round(float(e_px), 2),
                    "enemy_py": round(float(e_py), 2),
                    "holder_yaw": round(vic_yaw, 1),
                    "enemy_yaw": round(att_yaw, 1),
                    "duel_yaw": float(duel_yaw),
                    "anchor_px": float(a_px),
                    "anchor_py": float(a_py),
                    "anchor_world_x": vx,
                    "anchor_world_y": vy,
                    "anchor_yaw": fallback_yaw,
                    "weapon": weapon,
                    "weapon_class": weapon_class,
                    "headshot": headshot,
                    "throughsmoke": throughsmoke,
                    "wallbang": wallbang,
                    "attackerblind": attackerblind,
                    "hold_duration_s": round(float(vic_hold_s_v), 2),
                    "distance_units": round(dist_units, 1),
                    "round_num": round_num,
                    "phase": phase,
                    "match_label": match_label,
                    "match_date": match_date,
                }
            )

        # 3. Assister was holding
        ass_team = str(ass_team_v)
        if (
            bool(is_ass_hold_v)
            and float(ass_hold_s_v) >= min_hold_s
            and str(ass_layer_v) == layer
            and (side_filter == "ALL" or ass_team == side_filter)
        ):
            sx = float(ass_ax_v)
            sy = float(ass_ay_v)
            syaw = float(ass_ayaw_v)
            if math.isfinite(sx) and math.isfinite(sy):
                s_px, s_py = world_to_radar(sx, sy, overview)
                assist_rows.append(
                    {
                        "anchor_px": float(s_px),
                        "anchor_py": float(s_py),
                        "anchor_yaw": syaw if math.isfinite(syaw) else 0.0,
                        "hold_duration_s": float(ass_hold_s_v),
                    }
                )

    holder_df = pd.DataFrame(holder_rows) if holder_rows else pd.DataFrame()
    assist_df = pd.DataFrame(assist_rows) if assist_rows else pd.DataFrame()
    return holder_df, assist_df


def _filter_holding_ticks(
    holds_df: pd.DataFrame, layer: str, filters: AnalysisFilters
) -> pd.DataFrame:
    """Return holding ticks matching active filters for occupancy (T_s) grid."""
    if holds_df.empty or "is_holding" not in holds_df.columns:
        return pd.DataFrame()
    mask = holds_df["is_holding"].to_numpy(dtype=bool, copy=True)
    mask = mask & (
        holds_df["hold_duration_s"].to_numpy(dtype=np.float64)
        >= float(filters.min_hold_seconds)
    )
    if "layer" in holds_df.columns:
        mask = mask & (holds_df["layer"] == layer).to_numpy()
    if filters.side and filters.side.upper() != "ALL" and "team_norm" in holds_df.columns:
        mask = mask & (holds_df["team_norm"] == filters.side.upper()).to_numpy()
    if filters.phase and filters.phase.lower() not in {"all", ""} and "phase" in holds_df.columns:
        mask = mask & (holds_df["phase"] == filters.phase.lower()).to_numpy()
    if (
        filters.weapon_class
        and filters.weapon_class.lower() not in {"all", ""}
        and "weapon_class_norm" in holds_df.columns
    ):
        mask = mask & (holds_df["weapon_class_norm"] == filters.weapon_class.lower()).to_numpy()
    return holds_df.loc[mask]


def _public_duel_dict(record: dict[str, Any]) -> dict[str, Any]:
    """Strip internal clustering anchor fields to produce the API duel contract."""
    return {
        "id": record["id"],
        "holder_px": record["holder_px"],
        "holder_py": record["holder_py"],
        "enemy_px": record["enemy_px"],
        "enemy_py": record["enemy_py"],
        "holder_yaw": record["holder_yaw"],
        "enemy_yaw": record["enemy_yaw"],
        "duel_yaw": round(float(record["duel_yaw"]), 1),
        "holder_won": bool(record["holder_won"]),
        "holder_side": record["holder_side"],
        "holder_name": record["holder_name"],
        "enemy_name": record["enemy_name"],
        "weapon": record["weapon"],
        "weapon_class": record["weapon_class"],
        "headshot": bool(record["headshot"]),
        "throughsmoke": bool(record["throughsmoke"]),
        "wallbang": bool(record["wallbang"]),
        "attackerblind": bool(record["attackerblind"]),
        "hold_duration_s": record["hold_duration_s"],
        "distance_units": record["distance_units"],
        "round_num": int(record["round_num"]),
        "phase": record["phase"],
        "match_label": record["match_label"],
        "match_date": record["match_date"],
    }


def _angular_diff_array(yaw_a: float, yaws_b: np.ndarray) -> np.ndarray:
    diff = np.abs(((yaws_b - yaw_a + 180.0) % 360.0) - 180.0)
    return diff


def cluster_positions(
    holder_df: pd.DataFrame,
    assist_df: pd.DataFrame,
    tick_px: np.ndarray,
    tick_py: np.ndarray,
    tick_yaw: np.ndarray,
    tick_dt: np.ndarray,
    overview: MapOverview,
    map_name: str,
    layer: str,
    filters: AnalysisFilters,
) -> list[dict[str, Any]]:
    """Greedy weighted NMS clustering of hold-duel anchors into Top-N angles."""
    if holder_df.empty:
        return []

    radius_px = max(4.0, float(units_to_radar_px(filters.cluster_radius_units, overview)))
    radius_sq = radius_px * radius_px
    sep_deg = float(filters.sightline_sep_deg)
    separate = bool(filters.separate_sightlines)

    # Cluster on actual duel-moment holder position (not stale pre-kill anchor)
    # so every duel dot sits physically inside its angle circle, never across a wall.
    pos_x_col = "holder_px" if "holder_px" in holder_df.columns else "anchor_px"
    pos_y_col = "holder_py" if "holder_py" in holder_df.columns else "anchor_py"
    world_x_col = "holder_world_x" if "holder_world_x" in holder_df.columns else "anchor_world_x"
    world_y_col = "holder_world_y" if "holder_world_y" in holder_df.columns else "anchor_world_y"
    px = holder_df[pos_x_col].to_numpy(dtype=np.float64)
    py = holder_df[pos_y_col].to_numpy(dtype=np.float64)
    wx = holder_df[world_x_col].to_numpy(dtype=np.float64)
    wy = holder_df[world_y_col].to_numpy(dtype=np.float64)
    yaw_col = "duel_yaw" if "duel_yaw" in holder_df.columns else "anchor_yaw"
    yaw = holder_df[yaw_col].to_numpy(dtype=np.float64)
    n = len(holder_df)

    # Precompute local density scores: exact O(N^2) only for tiny N, fast
    # O(N) spatial+angular bin KDE for normal/large maps (<10ms for 4,000+ duels!).
    if n <= 400:
        dx = px[:, None] - px[None, :]
        dy = py[:, None] - py[None, :]
        d2 = dx * dx + dy * dy
        weights = np.exp(-d2 / (2.0 * (radius_px * 0.65) ** 2))
        if separate:
            ang = np.abs(((yaw[:, None] - yaw[None, :] + 180.0) % 360.0) - 180.0)
            weights *= (ang <= sep_deg).astype(np.float64)
        scores = weights.sum(axis=1)
    else:
        cell = max(2.0, radius_px * 0.5)
        bx = np.floor(px / cell).astype(np.int64)
        by = np.floor(py / cell).astype(np.int64)
        if separate:
            n_yaw_bins = 12  # 30 deg sectors; neighbor check covers +/-45 deg from center
            byaw = np.floor(((yaw + 180.0) % 360.0) / (360.0 / n_yaw_bins)).astype(np.int64) % n_yaw_bins
            counts3: Counter[tuple[int, int, int]] = Counter(
                zip(bx.tolist(), by.tolist(), byaw.tolist())
            )
            scores = np.array(
                [
                    sum(
                        counts3.get((x + ox, y + oy, (yb + ob) % n_yaw_bins), 0)
                        for ox in (-1, 0, 1)
                        for oy in (-1, 0, 1)
                        for ob in (-1, 0, 1)
                    )
                    for x, y, yb in zip(bx.tolist(), by.tolist(), byaw.tolist())
                ],
                dtype=np.float64,
            )
        else:
            counts2: Counter[tuple[int, int]] = Counter(zip(bx.tolist(), by.tolist()))
            scores = np.array(
                [
                    sum(
                        counts2.get((x + ox, y + oy), 0)
                        for ox in (-1, 0, 1)
                        for oy in (-1, 0, 1)
                    )
                    for x, y in zip(bx.tolist(), by.tolist())
                ],
                dtype=np.float64,
            )

    order = np.argsort(-scores, kind="mergesort")
    assigned = np.zeros(n, dtype=bool)
    raw_clusters: list[dict[str, Any]] = []

    records = holder_df.to_dict(orient="records")

    # Pre-extract assist arrays
    if not assist_df.empty:
        a_px = assist_df["anchor_px"].to_numpy(dtype=np.float64)
        a_py = assist_df["anchor_py"].to_numpy(dtype=np.float64)
        a_yaw = assist_df["anchor_yaw"].to_numpy(dtype=np.float64)
        a_assigned = np.zeros(len(assist_df), dtype=bool)
    else:
        a_px = a_py = a_yaw = np.empty(0, dtype=np.float64)
        a_assigned = np.empty(0, dtype=bool)

    # Pre-bin holding ticks once into a fast (grid, yaw_bins) accumulator so
    # per-cluster hold_time_seconds takes <1ms even with 1M+ holding ticks!
    t_grid_res = 256
    t_scale = t_grid_res / float(overview.size)
    t_n_yaw = 24  # 15-degree sectors for tighter sep_deg hold occupancy lookup
    t_yaw_step = 360.0 / t_n_yaw
    tick_bins_3d: np.ndarray | None = None
    tick_bins_2d: np.ndarray | None = None
    if tick_px.size > 0:
        tgx = np.floor(tick_px * t_scale).astype(np.int64)
        tgy = np.floor(tick_py * t_scale).astype(np.int64)
        tvalid = (tgx >= 0) & (tgx < t_grid_res) & (tgy >= 0) & (tgy < t_grid_res)
        if np.any(tvalid):
            tgx_v = tgx[tvalid]
            tgy_v = tgy[tvalid]
            tdt_v = tick_dt[tvalid]
            if separate and tick_yaw.size == tick_px.size:
                tby = (
                    np.floor(((tick_yaw[tvalid] + 180.0) % 360.0) / t_yaw_step).astype(np.int64)
                    % t_n_yaw
                )
                flat_3d = (tgy_v * t_grid_res + tgx_v) * t_n_yaw + tby
                tick_bins_3d = (
                    np.bincount(
                        flat_3d,
                        weights=tdt_v,
                        minlength=t_grid_res * t_grid_res * t_n_yaw,
                    )
                    .reshape((t_grid_res, t_grid_res, t_n_yaw))
                    .astype(np.float32)
                )
            else:
                flat_2d = tgy_v * t_grid_res + tgx_v
                tick_bins_2d = (
                    np.bincount(
                        flat_2d,
                        weights=tdt_v,
                        minlength=t_grid_res * t_grid_res,
                    )
                    .reshape((t_grid_res, t_grid_res))
                    .astype(np.float32)
                )
    bin_r = max(1, int(math.ceil(radius_px * t_scale)))
    # Precompute integer offsets inside the circle of radius radius_px * t_scale
    rad_cells = radius_px * t_scale
    rad_cells_sq = rad_cells * rad_cells
    patch_offsets = [
        (dy_i, dx_i)
        for dy_i in range(-bin_r, bin_r + 1)
        for dx_i in range(-bin_r, bin_r + 1)
        if dy_i * dy_i + dx_i * dx_i <= (rad_cells + 0.5) ** 2
    ]
    patch_dy = np.array([p[0] for p in patch_offsets], dtype=np.int64)
    patch_dx = np.array([p[1] for p in patch_offsets], dtype=np.int64)

    for seed_idx in order:
        if assigned[seed_idx]:
            continue
        sx, sy, syaw = px[seed_idx], py[seed_idx], yaw[seed_idx]

        d2 = (px - sx) ** 2 + (py - sy) ** 2
        in_cluster = (~assigned) & (d2 <= radius_sq)
        if separate:
            in_cluster &= _angular_diff_array(syaw, yaw) <= sep_deg

        members = np.flatnonzero(in_cluster)
        if members.size == 0:
            continue

        # Prune any duel_yaw outliers beyond max_dev_deg from circular mean dominant_yaw
        # back into the unassigned pool so opposite/off-angle duels form their own cluster.
        max_dev_deg = max(35.0, sep_deg + 5.0)
        if separate and members.size > 1:
            for _ in range(max(6, int(members.size))):
                dom_yaw = circular_mean_deg(yaw[members])
                diffs = _angular_diff_array(dom_yaw, yaw[members])
                keep = diffs <= max_dev_deg
                if np.all(keep):
                    break
                if not np.any(keep):
                    best = int(np.argmin(diffs))
                    members = members[best : best + 1]
                    break
                members = members[keep]

        assigned[members] = True

        cx = float(np.mean(px[members]))
        cy = float(np.mean(py[members]))
        cwx = float(np.mean(wx[members]))
        cwy = float(np.mean(wy[members]))
        dom_yaw = circular_mean_deg(yaw[members])

        member_recs = [records[int(m)] for m in members]
        kills = sum(1 for r in member_recs if r["holder_won"])
        deaths = len(member_recs) - kills
        duels_count = len(member_recs)

        # Assign unassigned holding assists to this cluster
        assists = 0
        if a_px.size > 0:
            ad2 = (a_px - cx) ** 2 + (a_py - cy) ** 2
            amask = (~a_assigned) & (ad2 <= radius_sq)
            if separate:
                amask &= _angular_diff_array(dom_yaw, a_yaw) <= sep_deg
            a_hits = np.flatnonzero(amask)
            assists = int(a_hits.size)
            a_assigned[a_hits] = True

        # Fast O(1) hold occupancy seconds lookup from pre-binned grid
        hold_time_s = 0.0
        cgx = int(math.floor(cx * t_scale))
        cgy = int(math.floor(cy * t_scale))
        rys = cgy + patch_dy
        rxs = cgx + patch_dx
        ok = (rys >= 0) & (rys < t_grid_res) & (rxs >= 0) & (rxs < t_grid_res)
        if np.any(ok):
            rys_ok = rys[ok]
            rxs_ok = rxs[ok]
            if tick_bins_3d is not None:
                c_bin = int(math.floor(((dom_yaw + 180.0) % 360.0) / t_yaw_step)) % t_n_yaw
                half_span = max(0, int(round(sep_deg / t_yaw_step)))
                yaw_bins = np.array(
                    [(c_bin + o) % t_n_yaw for o in range(-half_span, half_span + 1)],
                    dtype=np.int64,
                )
                hold_time_s = float(tick_bins_3d[rys_ok, rxs_ok][:, yaw_bins].sum())
            elif tick_bins_2d is not None:
                hold_time_s = float(tick_bins_2d[rys_ok, rxs_ok].sum())

        ct_count = sum(1 for r in member_recs if r["holder_side"] == "CT")
        t_count = sum(1 for r in member_recs if r["holder_side"] == "T")
        hs_count = sum(1 for r in member_recs if r["headshot"])
        avg_hold_s = float(np.mean([r["hold_duration_s"] for r in member_recs]))
        weapon_counts = Counter(canonicalize_weapon(r["weapon"]) for r in member_recs)
        top_weapons = [w for w, _ in weapon_counts.most_common(3)]

        # Sort duels most-recent first for clean stepper ordering
        member_recs.sort(
            key=lambda r: (r["match_date"], r["match_label"], r["round_num"], r["id"]),
            reverse=True,
        )
        duels_list = [
            _public_duel_dict(r) for r in member_recs[: filters.max_duels_per_position]
        ]

        kd = float(smoothed_kd(kills, deaths, prior=SMOOTHING_PRIOR_KD))
        kda = float(smoothed_kda(kills, deaths, assists, prior=SMOOTHING_PRIOR_KD))
        wr = float(bayesian_win_rate(kills, deaths, alpha=filters.bayesian_alpha))

        raw_clusters.append(
            {
                "px": round(cx, 2),
                "py": round(cy, 2),
                "world_x": round(cwx, 1),
                "world_y": round(cwy, 1),
                "layer": layer,
                "dominant_yaw": round(dom_yaw, 1),
                "kills": int(kills),
                "deaths": int(deaths),
                "assists": int(assists),
                "duels": int(duels_count),
                "kd": round(kd, 2),
                "kda": round(kda, 2),
                "win_rate": round(wr, 3),
                "ct_count": int(ct_count),
                "t_count": int(t_count),
                "avg_hold_seconds": round(avg_hold_s, 2),
                "hold_time_seconds": round(hold_time_s, 1),
                "hs_rate": round(hs_count / duels_count, 3) if duels_count else 0.0,
                "top_weapons": top_weapons,
                "duels_list": duels_list,
            }
        )

    if not raw_clusters:
        return []

    # Filter by min_duels with graceful fallback if sparse
    req_min = max(1, int(filters.min_duels))
    filtered: list[dict[str, Any]] = []
    for threshold in (req_min, min(req_min, 3), 2, 1):
        candidate = [c for c in raw_clusters if c["duels"] >= threshold]
        if candidate:
            filtered = candidate
            break

    # Deterministic tie-breaking by duels, px, py
    rank_by = (filters.rank_by or "win_rate").lower()
    if rank_by == "win_rate":
        filtered.sort(key=lambda c: (-c["win_rate"], -c["duels"], c["px"], c["py"]))
    elif rank_by == "kd":
        filtered.sort(key=lambda c: (-c["kd"], -c["win_rate"], -c["duels"], c["px"], c["py"]))
    elif rank_by == "kda":
        filtered.sort(key=lambda c: (-c["kda"], -c["win_rate"], -c["duels"], c["px"], c["py"]))
    elif rank_by == "held":
        filtered.sort(key=lambda c: (-c["hold_time_seconds"], -c["duels"], c["px"], c["py"]))
    else:  # volume
        filtered.sort(key=lambda c: (-c["duels"], -c["win_rate"], c["px"], c["py"]))

    top_positions = filtered[: max(1, int(filters.top_n))]
    result: list[dict[str, Any]] = []
    for idx, pos in enumerate(top_positions, start=1):
        pos_id = f"{map_name}_{layer}_p{idx}"
        entry = {"id": pos_id, "rank": idx, **pos}
        result.append(entry)
    return result


def analyze_map(
    map_name: str,
    overview: MapOverview,
    holds_df: pd.DataFrame,
    duels_df: pd.DataFrame,
    *,
    demo_count: int = 0,
    total_kills: int = 0,
    filters: AnalysisFilters | None = None,
) -> dict[str, Any]:
    """Compute heatmap PNG + Top-20 positions + summary for a single map & layer."""
    flt = filters or AnalysisFilters()
    valid_layer_ids = [lyr.id for lyr in overview.layers] or ["upper"]
    layer = flt.layer if flt.layer in valid_layer_ids else valid_layer_ids[0]
    grid_size = int(flt.grid_size)

    holder_df, assist_df = _project_duel_observations(duels_df, overview, layer, flt)
    holding_ticks = _filter_holding_ticks(holds_df, layer, flt)

    # Occupancy grid from holding ticks
    if not holding_ticks.empty:
        tx = holding_ticks["anchor_x"].to_numpy(dtype=np.float64)
        ty = holding_ticks["anchor_y"].to_numpy(dtype=np.float64)
        tyaw = holding_ticks["anchor_yaw"].to_numpy(dtype=np.float64)
        tdt = holding_ticks["dt_s"].to_numpy(dtype=np.float64)
        valid_t = np.isfinite(tx) & np.isfinite(ty) & np.isfinite(tdt)
        tx, ty, tyaw, tdt = tx[valid_t], ty[valid_t], tyaw[valid_t], tdt[valid_t]
        t_px, t_py = _vectorized_world_to_radar(tx, ty, overview)
    else:
        t_px = t_py = tyaw = tdt = np.empty(0, dtype=np.float64)

    k_grid = np.zeros((grid_size, grid_size), dtype=np.float64)
    d_grid = np.zeros((grid_size, grid_size), dtype=np.float64)
    a_grid = np.zeros((grid_size, grid_size), dtype=np.float64)
    t_grid = _splat_grid(t_px, t_py, tdt, grid_size, overview.size)

    if not holder_df.empty:
        hm_x_col = "holder_px" if "holder_px" in holder_df.columns else "anchor_px"
        hm_y_col = "holder_py" if "holder_py" in holder_df.columns else "anchor_py"
        won_mask = holder_df["holder_won"].to_numpy(dtype=bool)
        if np.any(won_mask):
            w_px = holder_df.loc[won_mask, hm_x_col].to_numpy(dtype=np.float64)
            w_py = holder_df.loc[won_mask, hm_y_col].to_numpy(dtype=np.float64)
            k_grid = _splat_grid(
                w_px, w_py, np.ones_like(w_px), grid_size, overview.size
            )
        lost_mask = ~won_mask
        if np.any(lost_mask):
            l_px = holder_df.loc[lost_mask, hm_x_col].to_numpy(dtype=np.float64)
            l_py = holder_df.loc[lost_mask, hm_y_col].to_numpy(dtype=np.float64)
            d_grid = _splat_grid(
                l_px, l_py, np.ones_like(l_px), grid_size, overview.size
            )

    if not assist_df.empty:
        apx = assist_df["anchor_px"].to_numpy(dtype=np.float64)
        apy = assist_df["anchor_py"].to_numpy(dtype=np.float64)
        a_grid = _splat_grid(apx, apy, np.ones_like(apx), grid_size, overview.size)

    heatmap = render_heatmap(
        k_grid,
        d_grid,
        a_grid,
        t_grid,
        metric=flt.metric,
        overview=overview,
        sigma_units=flt.sigma_units,
        alpha=flt.bayesian_alpha,
        conf_ref=flt.conf_ref,
    )

    positions = cluster_positions(
        holder_df,
        assist_df,
        t_px,
        t_py,
        tyaw,
        tdt,
        overview=overview,
        map_name=map_name,
        layer=layer,
        filters=flt,
    )

    # Summary stats
    total_hold_duels = int(len(holder_df))
    avg_hold_seconds = (
        round(float(holder_df["hold_duration_s"].mean()), 2)
        if total_hold_duels > 0
        else 0.0
    )
    if total_hold_duels > 0:
        ct_rows = holder_df.loc[holder_df["holder_side"] == "CT"]
        if len(ct_rows) > 0:
            ct_win_rate = round(float(ct_rows["holder_won"].mean()), 3)
        else:
            ct_win_rate = 0.5
    else:
        ct_win_rate = 0.5

    return {
        "map_name": map_name,
        "layer": layer,
        "grid_size": grid_size,
        "heatmap": heatmap,
        "summary": {
            "demo_count": int(demo_count),
            "total_kills": int(total_kills),
            "total_hold_duels": total_hold_duels,
            "avg_hold_seconds": avg_hold_seconds,
            "ct_win_rate": ct_win_rate,
        },
        "positions": positions,
    }
