"""Shared configuration paths and algorithm defaults for CS2 Angle Viz backend."""

from __future__ import annotations

from pathlib import Path

# Project layout
APP_DIR = Path(__file__).resolve().parent
BACKEND_DIR = APP_DIR.parent
PROJECT_ROOT = BACKEND_DIR.parent

DATA_DIR = PROJECT_ROOT / "data"
PARSED_DIR = DATA_DIR / "parsed"
CACHE_DIR = DATA_DIR / "cache"
MANIFEST_PATH = DATA_DIR / "manifest.json"
MAPS_META_PATH = PROJECT_ROOT / "frontend" / "public" / "maps" / "maps_meta.json"

# Target dataset size per map
TARGET_DEMOS_PER_MAP = 20

# Maps ordering / defaults
ACTIVE_DUTY_MAPS: tuple[str, ...] = (
    "de_mirage",
    "de_dust2",
    "de_inferno",
    "de_nuke",
    "de_ancient",
    "de_anubis",
    "de_cache",
)

# Combat weapon classes eligible for angle holding
COMBAT_WEAPON_CLASSES: frozenset[str] = frozenset(
    {"rifle", "sniper", "smg", "pistol", "heavy"}
)

# Hold detector defaults (ADAD-resilient sliding window)
DEFAULT_WINDOW_SECONDS = 2.5
MIN_WINDOW_SECONDS = 1.0
MAX_WINDOW_SECONDS = 5.0
DEFAULT_MAX_HOLD_RADIUS = 120.0
DEFAULT_MAX_Z_SPAN = 45.0
DEFAULT_MAX_YAW_STD_DEG = 25.0
DEFAULT_MIN_HOLD_SECONDS = 1.0
DEFAULT_MIN_SAMPLE_FRACTION = 0.60
DEFAULT_MIN_SAMPLES_ABS = 4
DEFAULT_KILL_LOOKBACK_START_S = 1.5
DEFAULT_KILL_LOOKBACK_END_S = 0.1

# Analytics & heatmap defaults
GRID_SIZE = 256
DEFAULT_SIGMA_UNITS = 50.0
BAYESIAN_ALPHA = 3.0
SMOOTHING_PRIOR_KD = 0.5
DEFAULT_CONF_REF = 12.0
DEFAULT_CLUSTER_RADIUS_UNITS = 95.0
DEFAULT_SIGHTLINE_SEP_DEG = 65.0
DEFAULT_MIN_DUELS = 6
DEFAULT_TOP_N = 20
DEFAULT_MAX_DUELS_PER_POSITION = 200
