"""ADAD-resilient sliding-window angle-hold detector for CS2 tick & kill data.

Never relies on ``velocity == 0``: pro players routinely jiggle / ADAD strafe
inside a tight box while keeping their crosshair anchored on a doorway or angle.
A player is classified as *holding* at tick time ``t`` when, across valid combat
ticks in ``[t - W, t]``:
  1. Enough valid samples exist (>= 60% of expected window ticks and >= 4).
  2. 95th-percentile radial distance from window centroid <= ``max_radius`` (120u).
  3. Vertical span ``max(Z) - min(Z)`` <= ``max_z_span`` (45u).
  4. Circular yaw standard deviation <= ``max_yaw_std_deg`` (25 deg).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from app.config import (
    COMBAT_WEAPON_CLASSES,
    DEFAULT_KILL_LOOKBACK_END_S,
    DEFAULT_KILL_LOOKBACK_START_S,
    DEFAULT_MAX_HOLD_RADIUS,
    DEFAULT_MAX_YAW_STD_DEG,
    DEFAULT_MAX_Z_SPAN,
    DEFAULT_MIN_SAMPLE_FRACTION,
    DEFAULT_MIN_SAMPLES_ABS,
    DEFAULT_WINDOW_SECONDS,
    MAX_WINDOW_SECONDS,
    MIN_WINDOW_SECONDS,
)
from app.coords import MapOverview, get_layer


@dataclass(frozen=True)
class HoldDetectorConfig:
    """Parameters governing sliding-window hold detection and kill linking."""

    window_seconds: float = DEFAULT_WINDOW_SECONDS
    max_radius: float = DEFAULT_MAX_HOLD_RADIUS
    max_z_span: float = DEFAULT_MAX_Z_SPAN
    max_yaw_std_deg: float = DEFAULT_MAX_YAW_STD_DEG
    min_sample_fraction: float = DEFAULT_MIN_SAMPLE_FRACTION
    min_samples_abs: int = DEFAULT_MIN_SAMPLES_ABS
    kill_lookback_start_s: float = DEFAULT_KILL_LOOKBACK_START_S
    kill_lookback_end_s: float = DEFAULT_KILL_LOOKBACK_END_S
    combat_weapon_classes: frozenset[str] = COMBAT_WEAPON_CLASSES

    def clamped_window(self) -> float:
        return float(
            max(MIN_WINDOW_SECONDS, min(MAX_WINDOW_SECONDS, self.window_seconds))
        )


def normalize_team_name(raw: Any) -> str:
    """Normalize CS2 team values to 'CT', 'T', or ''."""
    if raw is None or (isinstance(raw, float) and math.isnan(raw)):
        return ""
    text = str(raw).strip().upper()
    if text in {"CT", "COUNTERTERRORIST", "COUNTER-TERRORIST", "3"}:
        return "CT"
    if text in {"T", "TERRORIST", "2"}:
        return "T"
    return text


def normalize_angle_deg(angle: float) -> float:
    """Wrap an angle in degrees to [-180, 180)."""
    return ((angle + 180.0) % 360.0) - 180.0


def angular_diff_deg(a: float, b: float) -> float:
    """Smallest unsigned angular difference between two angles in degrees."""
    return abs(normalize_angle_deg(a - b))


def circular_mean_deg(angles_deg: np.ndarray) -> float:
    """Compute circular mean angle in degrees in [-180, 180)."""
    if angles_deg.size == 0:
        return 0.0
    rad = np.deg2rad(angles_deg)
    sin_mean = float(np.mean(np.sin(rad)))
    cos_mean = float(np.mean(np.cos(rad)))
    if sin_mean == 0.0 and cos_mean == 0.0:
        return 0.0
    return float(np.rad2deg(np.arctan2(sin_mean, cos_mean)))


def circular_std_deg(angles_deg: np.ndarray) -> float:
    """Compute circular standard deviation in degrees.

    Uses the standard directional statistics definition:
    ``sigma = sqrt(-2 * ln(R))`` where ``R`` is the mean resultant length.
    """
    if angles_deg.size <= 1:
        return 0.0
    rad = np.deg2rad(angles_deg)
    sin_mean = float(np.mean(np.sin(rad)))
    cos_mean = float(np.mean(np.cos(rad)))
    resultant = math.hypot(sin_mean, cos_mean)
    if resultant >= 1.0 - 1e-12:
        return 0.0
    if resultant <= 1e-12:
        return 180.0
    return float(np.rad2deg(math.sqrt(-2.0 * math.log(resultant))))


def _to_pandas(df: Any) -> pd.DataFrame:
    """Accept either a pandas or polars DataFrame without hard dependency."""
    if isinstance(df, pd.DataFrame):
        return df
    if hasattr(df, "to_pandas"):
        return df.to_pandas()
    return pd.DataFrame(df)


def _estimate_dt_seconds(ticks_df: pd.DataFrame) -> float:
    """Estimate typical sampling interval in seconds across player traces."""
    if ticks_df.empty or "game_time" not in ticks_df.columns:
        return 0.125
    # Use unique sorted game_time values from a sample of rounds to stay fast
    if "round_num" in ticks_df.columns:
        sample_round = ticks_df["round_num"].iloc[0]
        times = np.sort(
            ticks_df.loc[ticks_df["round_num"] == sample_round, "game_time"]
            .dropna()
            .unique()
        )
    else:
        times = np.sort(ticks_df["game_time"].dropna().unique())
    if times.size < 2:
        return 0.125
    diffs = np.diff(times)
    pos = diffs[(diffs > 1e-4) & (diffs <= 2.0)]
    if pos.size == 0:
        return 0.125
    return float(np.median(pos))


def _bool_col(df: pd.DataFrame, col: str, default: bool = False) -> np.ndarray:
    if col not in df.columns:
        return np.full(len(df), default, dtype=bool)
    return df[col].fillna(default).astype(bool).to_numpy()


def _resolve_layer(z: float, overview: MapOverview | None) -> str:
    if overview is None:
        return "upper"
    layer_id = get_layer(float(z), overview)
    if isinstance(layer_id, str) and layer_id:
        return layer_id
    return overview.layers[0].id if overview.layers else "upper"


def detect_holds(
    ticks_df: Any,
    config: HoldDetectorConfig | None = None,
    overview: MapOverview | None = None,
) -> pd.DataFrame:
    """Run ADAD-resilient sliding-window hold detection over a demo's ticks.

    Returns a DataFrame containing only the valid active combat ticks with
    appended columns:
      - ``is_holding`` (bool)
      - ``hold_duration_s`` (float32)
      - ``anchor_x``, ``anchor_y``, ``anchor_z`` (float32)
      - ``anchor_yaw`` (float32)
      - ``r_p95`` (float32)
      - ``z_span`` (float32)
      - ``yaw_std_deg`` (float32)
      - ``dt_s`` (float32) — elapsed seconds represented by this tick sample
      - ``layer`` (str)
      - ``phase`` (str: "pre_plant" | "post_plant")
      - ``team_norm`` (str: "CT" | "T")
    """
    cfg = config or HoldDetectorConfig()
    pdf = _to_pandas(ticks_df)
    if pdf.empty:
        return _empty_holds_df()

    required_cols = {"round_num", "game_time", "steamid", "X", "Y", "Z", "yaw"}
    if not required_cols.issubset(pdf.columns):
        return _empty_holds_df()

    # Active round combat filter
    is_alive = _bool_col(pdf, "is_alive", True)
    is_active = _bool_col(pdf, "is_active_round", True)
    is_defusing = _bool_col(pdf, "is_defusing", False)
    is_planting = _bool_col(pdf, "is_planting", False)

    if "weapon_class" in pdf.columns:
        wc_series = pdf["weapon_class"].fillna("").astype(str).str.lower()
        is_combat = wc_series.isin(cfg.combat_weapon_classes).to_numpy()
    else:
        wc_series = pd.Series("rifle", index=pdf.index)
        is_combat = np.ones(len(pdf), dtype=bool)

    finite_coords = (
        np.isfinite(pdf["X"].to_numpy(dtype=np.float64, na_value=np.nan))
        & np.isfinite(pdf["Y"].to_numpy(dtype=np.float64, na_value=np.nan))
        & np.isfinite(pdf["Z"].to_numpy(dtype=np.float64, na_value=np.nan))
        & np.isfinite(pdf["yaw"].to_numpy(dtype=np.float64, na_value=np.nan))
        & np.isfinite(pdf["game_time"].to_numpy(dtype=np.float64, na_value=np.nan))
    )

    valid_mask = (
        is_alive & is_active & (~is_defusing) & (~is_planting) & is_combat & finite_coords
    )
    valid = pdf.loc[valid_mask].copy()
    if valid.empty:
        return _empty_holds_df()

    # Estimate typical tick interval from the full tick stream (before combat filtering)
    dt = _estimate_dt_seconds(pdf)
    window_s = cfg.clamped_window()
    expected_samples = max(1.0, window_s / max(dt, 1e-3))
    min_samples = max(
        cfg.min_samples_abs,
        int(math.ceil(cfg.min_sample_fraction * expected_samples)),
    )
    # Guard against sparse demos where a full window has fewer than min_samples
    # but still respect the >= 4 floor.
    max_gap_s = max(0.75, 3.0 * dt)
    max_dt_credit = max(0.5, 2.5 * dt)

    valid["team_norm"] = (
        valid["team_name"].map(normalize_team_name)
        if "team_name" in valid.columns
        else ""
    )
    valid["weapon_class_norm"] = (
        valid["weapon_class"].fillna("").astype(str).str.lower()
        if "weapon_class" in valid.columns
        else "rifle"
    )
    if "is_post_plant" in valid.columns:
        valid["phase"] = np.where(
            valid["is_post_plant"].fillna(False).astype(bool),
            "post_plant",
            "pre_plant",
        )
    else:
        valid["phase"] = "pre_plant"

    # Sort deterministically for sliding-window computation
    valid = valid.sort_values(
        ["round_num", "steamid", "game_time"], kind="mergesort"
    ).reset_index(drop=True)

    n_rows = len(valid)
    is_holding = np.zeros(n_rows, dtype=bool)
    hold_duration_s = np.zeros(n_rows, dtype=np.float32)
    anchor_x = np.full(n_rows, np.nan, dtype=np.float32)
    anchor_y = np.full(n_rows, np.nan, dtype=np.float32)
    anchor_z = np.full(n_rows, np.nan, dtype=np.float32)
    anchor_yaw = np.full(n_rows, np.nan, dtype=np.float32)
    r_p95_arr = np.full(n_rows, np.nan, dtype=np.float32)
    z_span_arr = np.full(n_rows, np.nan, dtype=np.float32)
    yaw_std_arr = np.full(n_rows, np.nan, dtype=np.float32)
    dt_arr = np.full(n_rows, min(dt, max_dt_credit), dtype=np.float32)

    rounds = valid["round_num"].to_numpy()
    steamids = valid["steamid"].to_numpy()
    times = valid["game_time"].to_numpy(dtype=np.float64)
    xs = valid["X"].to_numpy(dtype=np.float64)
    ys = valid["Y"].to_numpy(dtype=np.float64)
    zs = valid["Z"].to_numpy(dtype=np.float64)
    yaws = valid["yaw"].to_numpy(dtype=np.float64)

    # Precompute sin/cos once for fast circular statistics
    yaws_rad = np.deg2rad(yaws)
    sin_y = np.sin(yaws_rad)
    cos_y = np.cos(yaws_rad)

    # Find contiguous (round_num, steamid) group boundaries
    change = np.empty(n_rows, dtype=bool)
    change[0] = True
    change[1:] = (rounds[1:] != rounds[:-1]) | (steamids[1:] != steamids[:-1])
    group_starts = np.flatnonzero(change)
    group_ends = np.append(group_starts[1:], n_rows)

    max_radius = float(cfg.max_radius)
    max_radius_sq = max_radius * max_radius
    max_z_span = float(cfg.max_z_span)
    max_yaw_std = float(cfg.max_yaw_std_deg)
    # Precompute circular resultant threshold equivalent to yaw_std <= max_yaw_std_deg
    # sqrt(-2 * ln(R)) <= rad  <=>  R >= exp(-0.5 * rad^2)
    min_yaw_resultant = (
        math.exp(-0.5 * (math.radians(max_yaw_std) ** 2))
        if max_yaw_std < 180.0
        else 0.0
    )

    # Require the window to actually span nearly W seconds (prevents short
    # partial startup windows from falsely triggering while rotating/climbing).
    min_window_span_s = max(0.0, window_s - max(2.0 * dt, 0.15 * window_s))

    for gs, ge in zip(group_starts, group_ends):
        g_len = ge - gs
        if g_len < cfg.min_samples_abs:
            continue

        g_t = times[gs:ge]
        g_x = xs[gs:ge]
        g_y = ys[gs:ge]
        g_z = zs[gs:ge]
        g_sin = sin_y[gs:ge]
        g_cos = cos_y[gs:ge]

        # Track elapsed dt per sample
        if g_len >= 2:
            g_diffs = np.diff(g_t)
            dt_arr[gs + 1 : ge] = np.clip(g_diffs, 0.0, max_dt_credit).astype(np.float32)

        # Prefix sums for O(1) mean X, Y, sin, cos
        ps_x = np.concatenate(([0.0], np.cumsum(g_x)))
        ps_y = np.concatenate(([0.0], np.cumsum(g_y)))
        ps_sin = np.concatenate(([0.0], np.cumsum(g_sin)))
        ps_cos = np.concatenate(([0.0], np.cumsum(g_cos)))

        left_indices = np.searchsorted(g_t, g_t - window_s, side="left")

        prev_holding = False
        prev_duration = 0.0
        prev_time = g_t[0]

        for i in range(g_len):
            l = int(left_indices[i])
            r = i + 1
            count = r - l
            if count < min_samples or (g_t[i] - g_t[l]) < min_window_span_s:
                prev_holding = False
                prev_duration = 0.0
                prev_time = g_t[i]
                continue

            # O(1) centroid & circular yaw stats first to fast-reject moving/spinning players
            inv_c = 1.0 / count
            s_mean = (ps_sin[r] - ps_sin[l]) * inv_c
            c_mean = (ps_cos[r] - ps_cos[l]) * inv_c
            resultant_sq = s_mean * s_mean + c_mean * c_mean

            idx = gs + i
            if resultant_sq < min_yaw_resultant * min_yaw_resultant:
                resultant = math.sqrt(resultant_sq)
                yaw_std_arr[idx] = (
                    180.0
                    if resultant <= 1e-12
                    else math.degrees(math.sqrt(-2.0 * math.log(resultant)))
                )
                prev_holding = False
                prev_duration = 0.0
                prev_time = g_t[i]
                continue

            wz = g_z[l:r]
            z_span = float(wz.max() - wz.min())
            z_span_arr[idx] = z_span
            if z_span > max_z_span:
                prev_holding = False
                prev_duration = 0.0
                prev_time = g_t[i]
                continue

            cx = (ps_x[r] - ps_x[l]) * inv_c
            cy = (ps_y[r] - ps_y[l]) * inv_c
            wx = g_x[l:r]
            wy = g_y[l:r]
            dx_w = wx - cx
            dy_w = wy - cy
            r2 = dx_w * dx_w + dy_w * dy_w
            max_r2 = float(r2.max())
            if max_r2 <= max_radius_sq:
                # Exact p95 <= max <= max_radius: fast path skips sort/percentile entirely
                r_p95 = math.sqrt(max_r2)
            else:
                r_p95 = math.sqrt(float(np.percentile(r2, 95)))
            r_p95_arr[idx] = r_p95
            if r_p95 > max_radius:
                prev_holding = False
                prev_duration = 0.0
                prev_time = g_t[i]
                continue

            resultant = math.sqrt(resultant_sq)
            if resultant >= 1.0 - 1e-12:
                yaw_std = 0.0
            else:
                yaw_std = math.degrees(math.sqrt(-2.0 * math.log(resultant)))
            yaw_std_arr[idx] = yaw_std

            # Sample qualifies as holding!
            is_holding[idx] = True
            anchor_x[idx] = cx
            anchor_y[idx] = cy
            anchor_z[idx] = float(np.median(wz))
            anchor_yaw[idx] = math.degrees(math.atan2(s_mean, c_mean))

            if prev_holding and (g_t[i] - prev_time) <= max_gap_s:
                cur_dur = prev_duration + float(g_t[i] - prev_time)
            else:
                cur_dur = max(dt, float(g_t[i] - g_t[l]))
            hold_duration_s[idx] = cur_dur
            prev_holding = True
            prev_duration = cur_dur
            prev_time = g_t[i]

    valid["is_holding"] = is_holding
    valid["hold_duration_s"] = hold_duration_s
    valid["anchor_x"] = anchor_x
    valid["anchor_y"] = anchor_y
    valid["anchor_z"] = anchor_z
    valid["anchor_yaw"] = anchor_yaw
    valid["r_p95"] = r_p95_arr
    valid["z_span"] = z_span_arr
    valid["yaw_std_deg"] = yaw_std_arr
    valid["dt_s"] = dt_arr

    # Assign map layer using anchor_z where holding, else tick Z
    if overview is not None and len(overview.layers) > 1:
        z_for_layer = np.where(
            np.isfinite(anchor_z),
            anchor_z,
            valid["Z"].to_numpy(dtype=np.float32),
        )
        valid["layer"] = [_resolve_layer(float(zv), overview) for zv in z_for_layer]
    else:
        default_layer = (
            overview.layers[0].id
            if overview is not None and overview.layers
            else "upper"
        )
        valid["layer"] = default_layer

    return valid


def _empty_holds_df() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "tick",
            "round_num",
            "game_time",
            "steamid",
            "name",
            "team_name",
            "team_norm",
            "X",
            "Y",
            "Z",
            "yaw",
            "pitch",
            "weapon_class",
            "weapon_class_norm",
            "is_holding",
            "hold_duration_s",
            "anchor_x",
            "anchor_y",
            "anchor_z",
            "anchor_yaw",
            "r_p95",
            "z_span",
            "yaw_std_deg",
            "dt_s",
            "layer",
            "phase",
        ]
    )


def _empty_duels_df() -> pd.DataFrame:
    return pd.DataFrame(
        columns=[
            "kill_id",
            "demo_id",
            "match_label",
            "match_date",
            "round_num",
            "tick",
            "game_time",
            "phase",
            "weapon",
            "weapon_class",
            "headshot",
            "throughsmoke",
            "penetrated",
            "attackerblind",
            "attacker_steamid",
            "attacker_name",
            "attacker_team",
            "attacker_X",
            "attacker_Y",
            "attacker_Z",
            "attacker_yaw",
            "is_attacker_holding",
            "attacker_anchor_X",
            "attacker_anchor_Y",
            "attacker_anchor_Z",
            "attacker_anchor_yaw",
            "attacker_hold_duration_s",
            "attacker_layer",
            "user_steamid",
            "user_name",
            "user_team",
            "user_X",
            "user_Y",
            "user_Z",
            "user_yaw",
            "is_victim_holding",
            "victim_anchor_X",
            "victim_anchor_Y",
            "victim_anchor_Z",
            "victim_anchor_yaw",
            "victim_hold_duration_s",
            "victim_layer",
            "assister_steamid",
            "assister_name",
            "assister_team",
            "is_assister_holding",
            "assister_anchor_X",
            "assister_anchor_Y",
            "assister_anchor_Z",
            "assister_anchor_yaw",
            "assister_hold_duration_s",
            "assister_layer",
            # Holder-perspective convenience columns (populated per view)
            "holder_X",
            "holder_Y",
            "holder_Z",
            "holder_yaw",
            "enemy_X",
            "enemy_Y",
            "enemy_Z",
            "enemy_yaw",
            "layer",
        ]
    )


def _build_hold_index(
    holds_df: pd.DataFrame,
) -> dict[tuple[int, int], tuple[np.ndarray, ...]]:
    """Index holding ticks by (round_num, steamid) for O(log N) kill lookup."""
    index: dict[tuple[int, int], tuple[np.ndarray, ...]] = {}
    if holds_df.empty or "is_holding" not in holds_df.columns:
        return index
    holding = holds_df.loc[holds_df["is_holding"]]
    if holding.empty:
        return index

    holding = holding.sort_values(
        ["round_num", "steamid", "game_time"], kind="mergesort"
    )
    rounds = holding["round_num"].to_numpy(dtype=np.int64)
    steamids = holding["steamid"].to_numpy(dtype=np.int64)
    times = holding["game_time"].to_numpy(dtype=np.float64)
    ax = holding["anchor_x"].to_numpy(dtype=np.float64)
    ay = holding["anchor_y"].to_numpy(dtype=np.float64)
    az = holding["anchor_z"].to_numpy(dtype=np.float64)
    ayaw = holding["anchor_yaw"].to_numpy(dtype=np.float64)
    dur = holding["hold_duration_s"].to_numpy(dtype=np.float64)
    teams = holding["team_norm"].to_numpy()
    layers = holding["layer"].to_numpy()

    change = np.empty(len(holding), dtype=bool)
    change[0] = True
    change[1:] = (rounds[1:] != rounds[:-1]) | (steamids[1:] != steamids[:-1])
    starts = np.flatnonzero(change)
    ends = np.append(starts[1:], len(holding))

    for gs, ge in zip(starts, ends):
        key = (int(rounds[gs]), int(steamids[gs]))
        index[key] = (
            times[gs:ge],
            ax[gs:ge],
            ay[gs:ge],
            az[gs:ge],
            ayaw[gs:ge],
            dur[gs:ge],
            teams[gs:ge],
            layers[gs:ge],
        )
    return index


def _lookup_hold(
    index: dict[tuple[int, int], tuple[np.ndarray, ...]],
    round_num: int,
    steamid: int,
    kill_time: float,
    lookback_start_s: float,
    lookback_end_s: float,
) -> tuple[bool, float, float, float, float, float, str, str]:
    """Return latest holding state in ``[t_k - lookback_start_s, t_k - lookback_end_s]``."""
    entry = index.get((round_num, steamid))
    if entry is None:
        return (False, math.nan, math.nan, math.nan, math.nan, 0.0, "", "")
    times, ax, ay, az, ayaw, dur, teams, layers = entry
    lo = kill_time - lookback_start_s
    hi = kill_time - lookback_end_s
    idx_hi = int(np.searchsorted(times, hi, side="right")) - 1
    if idx_hi < 0 or times[idx_hi] < lo:
        return (False, math.nan, math.nan, math.nan, math.nan, 0.0, "", "")
    return (
        True,
        float(ax[idx_hi]),
        float(ay[idx_hi]),
        float(az[idx_hi]),
        float(ayaw[idx_hi]),
        float(dur[idx_hi]),
        str(teams[idx_hi]),
        str(layers[idx_hi]),
    )


def _safe_int(val: Any, default: int = 0) -> int:
    if val is None:
        return default
    if isinstance(val, (float, np.floating)) and math.isnan(val):
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = math.nan) -> float:
    if val is None:
        return default
    try:
        f = float(val)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default


def _safe_bool(val: Any, default: bool = False) -> bool:
    if val is None or (isinstance(val, (float, np.floating)) and math.isnan(val)):
        return default
    return bool(val)


def _safe_str(val: Any, default: str = "") -> str:
    if val is None or (isinstance(val, (float, np.floating)) and math.isnan(val)):
        return default
    return str(val)


def link_kills_to_holds(
    kills_df: Any,
    holds_df: pd.DataFrame,
    *,
    demo_id: str = "",
    match_label: str = "",
    match_date: str = "",
    config: HoldDetectorConfig | None = None,
    overview: MapOverview | None = None,
) -> pd.DataFrame:
    """Link every valid kill to attacker, victim, and assister hold states.

    Evaluates hold states in ``[t_k - 1.5s, t_k - 0.1s]`` before flick /
    knockback / ragdoll. Handles missing assisters and sparse ticks cleanly.
    """
    cfg = config or HoldDetectorConfig()
    kpdf = _to_pandas(kills_df)
    if kpdf.empty:
        return _empty_duels_df()

    index = _build_hold_index(holds_df)
    lb_start = float(cfg.kill_lookback_start_s)
    lb_end = float(cfg.kill_lookback_end_s)

    records: list[dict[str, Any]] = []
    for i, row in enumerate(kpdf.to_dict(orient="records")):
        att_id = _safe_int(row.get("attacker_steamid"))
        vic_id = _safe_int(row.get("user_steamid"))
        att_team = normalize_team_name(row.get("attacker_team"))
        vic_team = normalize_team_name(row.get("user_team"))

        # Guard against suicides / world kills / teamkills
        if att_id == 0 or vic_id == 0 or att_id == vic_id:
            continue
        if att_team and vic_team and att_team == vic_team:
            continue

        round_num = _safe_int(row.get("round_num"))
        kill_time = _safe_float(row.get("game_time"), math.nan)
        if not math.isfinite(kill_time):
            continue

        att_x = _safe_float(row.get("attacker_X"))
        att_y = _safe_float(row.get("attacker_Y"))
        att_z = _safe_float(row.get("attacker_Z"))
        att_yaw = _safe_float(row.get("attacker_yaw"), 0.0)
        vic_x = _safe_float(row.get("user_X"))
        vic_y = _safe_float(row.get("user_Y"))
        vic_z = _safe_float(row.get("user_Z"))
        vic_yaw = _safe_float(row.get("user_yaw"), 0.0)

        if not (
            math.isfinite(att_x)
            and math.isfinite(att_y)
            and math.isfinite(vic_x)
            and math.isfinite(vic_y)
        ):
            continue

        att_hold = _lookup_hold(index, round_num, att_id, kill_time, lb_start, lb_end)
        vic_hold = _lookup_hold(index, round_num, vic_id, kill_time, lb_start, lb_end)

        ass_id = _safe_int(row.get("assister_steamid"), 0)
        ass_name = _safe_str(row.get("assister_name"), "")
        if ass_id != 0 and ass_id != att_id and ass_id != vic_id:
            ass_hold = _lookup_hold(
                index, round_num, ass_id, kill_time, lb_start, lb_end
            )
        else:
            ass_hold = (False, math.nan, math.nan, math.nan, math.nan, 0.0, "", "")

        att_layer = (
            att_hold[7]
            if att_hold[0] and att_hold[7]
            else _resolve_layer(att_z if math.isfinite(att_z) else 0.0, overview)
        )
        vic_layer = (
            vic_hold[7]
            if vic_hold[0] and vic_hold[7]
            else _resolve_layer(vic_z if math.isfinite(vic_z) else 0.0, overview)
        )
        ass_layer = (
            ass_hold[7]
            if ass_hold[0] and ass_hold[7]
            else (
                _resolve_layer(ass_hold[3], overview)
                if math.isfinite(ass_hold[3])
                else ""
            )
        )

        phase = "post_plant" if _safe_bool(row.get("is_post_plant"), False) else "pre_plant"
        weapon = _safe_str(row.get("weapon"), "unknown")
        weapon_class = _safe_str(row.get("weapon_class"), "unknown").lower()

        # Convenience holder_X/Y/Z pointing to attacker if holding, else victim if holding
        if att_hold[0]:
            h_x, h_y, h_z, h_yaw = att_x, att_y, att_z, att_yaw
            e_x, e_y, e_z, e_yaw = vic_x, vic_y, vic_z, vic_yaw
            primary_layer = att_layer
        elif vic_hold[0]:
            h_x, h_y, h_z, h_yaw = vic_x, vic_y, vic_z, vic_yaw
            e_x, e_y, e_z, e_yaw = att_x, att_y, att_z, att_yaw
            primary_layer = vic_layer
        else:
            h_x, h_y, h_z, h_yaw = att_x, att_y, att_z, att_yaw
            e_x, e_y, e_z, e_yaw = vic_x, vic_y, vic_z, vic_yaw
            primary_layer = att_layer

        records.append(
            {
                "kill_id": f"{demo_id}_r{round_num}_k{i}" if demo_id else f"r{round_num}_k{i}",
                "demo_id": demo_id,
                "match_label": match_label,
                "match_date": match_date,
                "round_num": round_num,
                "tick": _safe_int(row.get("tick")),
                "game_time": kill_time,
                "phase": phase,
                "weapon": weapon,
                "weapon_class": weapon_class,
                "headshot": _safe_bool(row.get("headshot"), False),
                "throughsmoke": _safe_bool(row.get("throughsmoke"), False),
                "penetrated": _safe_bool(row.get("penetrated"), False),
                "attackerblind": _safe_bool(row.get("attackerblind"), False),
                "attacker_steamid": att_id,
                "attacker_name": _safe_str(row.get("attacker_name"), "Unknown"),
                "attacker_team": att_team or att_hold[6],
                "attacker_X": att_x,
                "attacker_Y": att_y,
                "attacker_Z": att_z if math.isfinite(att_z) else 0.0,
                "attacker_yaw": att_yaw,
                "is_attacker_holding": att_hold[0],
                "attacker_anchor_X": att_hold[1],
                "attacker_anchor_Y": att_hold[2],
                "attacker_anchor_Z": att_hold[3],
                "attacker_anchor_yaw": att_hold[4],
                "attacker_hold_duration_s": att_hold[5],
                "attacker_layer": att_layer,
                "user_steamid": vic_id,
                "user_name": _safe_str(row.get("user_name"), "Unknown"),
                "user_team": vic_team or vic_hold[6],
                "user_X": vic_x,
                "user_Y": vic_y,
                "user_Z": vic_z if math.isfinite(vic_z) else 0.0,
                "user_yaw": vic_yaw,
                "is_victim_holding": vic_hold[0],
                "victim_anchor_X": vic_hold[1],
                "victim_anchor_Y": vic_hold[2],
                "victim_anchor_Z": vic_hold[3],
                "victim_anchor_yaw": vic_hold[4],
                "victim_hold_duration_s": vic_hold[5],
                "victim_layer": vic_layer,
                "assister_steamid": ass_id if ass_id != 0 else None,
                "assister_name": ass_name if ass_id != 0 else None,
                "assister_team": ass_hold[6] if ass_hold[0] else "",
                "is_assister_holding": ass_hold[0],
                "assister_anchor_X": ass_hold[1],
                "assister_anchor_Y": ass_hold[2],
                "assister_anchor_Z": ass_hold[3],
                "assister_anchor_yaw": ass_hold[4],
                "assister_hold_duration_s": ass_hold[5],
                "assister_layer": ass_layer,
                "holder_X": h_x,
                "holder_Y": h_y,
                "holder_Z": h_z if math.isfinite(h_z) else 0.0,
                "holder_yaw": h_yaw,
                "enemy_X": e_x,
                "enemy_Y": e_y,
                "enemy_Z": e_z if math.isfinite(e_z) else 0.0,
                "enemy_yaw": e_yaw,
                "layer": primary_layer,
            }
        )

    if not records:
        return _empty_duels_df()
    return pd.DataFrame(records)


def process_demo_holds(
    ticks_df: Any,
    kills_df: Any,
    *,
    demo_id: str = "",
    match_label: str = "",
    match_date: str = "",
    config: HoldDetectorConfig | None = None,
    overview: MapOverview | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Convenience helper returning ``(holds_ticks_df, linked_kills_df)``."""
    holds_df = detect_holds(ticks_df, config=config, overview=overview)
    duels_df = link_kills_to_holds(
        kills_df,
        holds_df,
        demo_id=demo_id,
        match_label=match_label,
        match_date=match_date,
        config=config,
        overview=overview,
    )
    return holds_df, duels_df
