"""Ingest raw CS2 demo files (.dem, .rar, .zip, .bz2, .gz) into standardized Parquet tables.

Output contract per demo under <out_dir>/<demo_id>/:
  - ticks.parquet (~8 Hz)
  - kills.parquet (valid kills only: no suicides, world deaths, or teamkills)

Updates <data_dir>/manifest.json atomically and deduplicates demos by SHA-256.
Uses 7z.exe for .rar/.zip/.7z archives and demoparser2 for CS2 demo parsing.
"""

from __future__ import annotations

import argparse
import bz2
import gzip
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd

try:
    from demoparser2 import DemoParser
except ImportError:
    DemoParser = None  # type: ignore[assignment]

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
RAW_DEMOS_DIR = DATA_DIR / "raw_demos"
PARSED_DIR = DATA_DIR / "parsed"
MANIFEST_PATH = DATA_DIR / "manifest.json"
CACHE_DIR = DATA_DIR / "cache"
HASH_INDEX_PATH = CACHE_DIR / "ingested_hashes.json"

TARGET_HZ = 8.0
DEFAULT_SEVEN_ZIP_CANDIDATES = [
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\7-Zip\7z.exe"),
    r"C:\Program Files\7-Zip\7z.exe",
    r"C:\Program Files (x86)\7-Zip\7z.exe",
]

# Weapon classification covering both internal CS2 names and display names.
_SNIPER_TOKENS = {
    "awp", "ssg08", "ssg 08", "scar20", "scar-20", "g3sg1",
}
_RIFLE_TOKENS = {
    "ak47", "ak-47", "m4a1", "m4a4", "m4a1_silencer", "m4a1-s",
    "famas", "galilar", "galil ar", "galil", "aug", "sg556", "sg553", "sg 553",
}
_SMG_TOKENS = {
    "mac10", "mac-10", "mp9", "mp7", "mp5sd", "mp5-sd", "ump45", "ump-45",
    "p90", "bizon", "pp-bizon",
}
_PISTOL_TOKENS = {
    "glock", "glock-18", "usp_silencer", "usp-s", "usp", "hkp2000", "p2000",
    "p250", "fiveseven", "five-seven", "tec9", "tec-9", "cz75a", "cz75-auto",
    "deagle", "desert eagle", "elite", "dual berettas", "revolver", "r8 revolver",
}
_HEAVY_TOKENS = {
    "nova", "xm1014", "mag7", "mag-7", "sawedoff", "sawed-off", "m249", "negev",
}
_UTILITY_TOKENS = {
    "hegrenade", "he grenade", "flashbang", "smokegrenade", "smoke grenade",
    "molotov", "incgrenade", "incendiary grenade", "decoy", "decoy grenade",
    "inferno", "healthshot", "tagrenade", "taser", "zeus x27",
}
_C4_TOKENS = {
    "c4", "planted_c4", "c4 explosive",
}

TICKS_COLUMNS = [
    "tick", "round_num", "game_time", "steamid", "name", "team_name",
    "X", "Y", "Z", "yaw", "pitch", "health", "is_alive",
    "active_weapon_name", "weapon_class", "velocity_X", "velocity_Y",
    "in_crouch", "is_defusing", "is_planting", "is_active_round", "is_post_plant",
]

KILLS_COLUMNS = [
    "tick", "round_num", "game_time", "is_post_plant",
    "attacker_steamid", "attacker_name", "attacker_team",
    "attacker_X", "attacker_Y", "attacker_Z", "attacker_yaw", "attacker_pitch",
    "user_steamid", "user_name", "user_team",
    "user_X", "user_Y", "user_Z", "user_yaw", "user_pitch",
    "assister_steamid", "assister_name",
    "weapon", "weapon_class",
    "headshot", "throughsmoke", "penetrated", "attackerblind", "assistedflash",
]

_MANIFEST_LOCK = threading.Lock()


@dataclass
class DemoMetadata:
    source: str = "local_raw_demos"
    match_label: str = ""
    team_a: str = ""
    team_b: str = ""
    event: str = ""
    match_date: str = ""
    demo_id: str = ""


def classify_weapon(weapon_name: Any) -> str:
    """Map CS2 weapon name to standardized weapon_class enum."""
    if weapon_name is None or (isinstance(weapon_name, float) and np.isnan(weapon_name)):
        return "knife"
    w = str(weapon_name).strip().lower()
    if not w:
        return "knife"
    w_clean = re.sub(r"^weapon_", "", w)
    w_clean = w_clean.replace("item_", "").strip()
    if w_clean in _C4_TOKENS or "c4" == w_clean:
        return "c4"
    if w_clean in _SNIPER_TOKENS or any(tok in w_clean for tok in ("awp", "ssg08", "ssg 08", "scar20", "scar-20", "g3sg1")):
        return "sniper"
    if w_clean in _RIFLE_TOKENS or any(tok in w_clean for tok in ("ak47", "ak-47", "m4a1", "m4a4", "famas", "galil", "sg55", "sg 55", "aug")):
        return "rifle"
    if w_clean in _SMG_TOKENS or any(tok in w_clean for tok in ("mac10", "mac-10", "mp9", "mp7", "mp5", "ump", "p90", "bizon")):
        return "smg"
    if w_clean in _PISTOL_TOKENS or any(tok in w_clean for tok in ("glock", "usp", "p2000", "hkp2000", "p250", "five", "tec9", "tec-9", "cz75", "deagle", "desert eagle", "elite", "beretta", "revolver")):
        return "pistol"
    if w_clean in _HEAVY_TOKENS or any(tok in w_clean for tok in ("nova", "xm1014", "mag7", "mag-7", "sawedoff", "sawed-off", "m249", "negev")):
        return "heavy"
    if w_clean in _UTILITY_TOKENS or any(tok in w_clean for tok in ("grenade", "flashbang", "molotov", "inferno", "decoy", "smoke", "incendiary", "taser", "zeus")):
        return "utility"
    if "knife" in w_clean or "bayonet" in w_clean or "karambit" in w_clean or "dagger" in w_clean or "fist" in w_clean:
        return "knife"
    return "knife"


def normalize_team(val: Any) -> Optional[str]:
    """Normalize team representation to 'CT' or 'T', else None."""
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return None
    if isinstance(val, (int, np.integer)):
        if val == 3:
            return "CT"
        if val == 2:
            return "T"
        return None
    s = str(val).strip().upper()
    if s in ("CT", "COUNTERTERRORIST", "COUNTER-TERRORIST", "COUNTER_TERRORIST", "3"):
        return "CT"
    if s in ("T", "TERRORIST", "TERRORISTS", "2"):
        return "T"
    return None


def find_7z(explicit: Optional[str] = None) -> Optional[str]:
    if explicit and Path(explicit).exists():
        return explicit
    which = shutil.which("7z") or shutil.which("7z.exe")
    if which:
        return which
    for cand in DEFAULT_SEVEN_ZIP_CANDIDATES:
        if Path(cand).exists():
            return cand
    return None


def sha256_file(path: Path, chunk_size: int = 4 * 1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _safe_load_json(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.remove(tmp_name)
        raise


def _parse_metadata_from_filename(filename: str) -> DemoMetadata:
    stem = Path(filename).stem
    # Strip double extensions if present
    stem = re.sub(r"\.(dem|tar)$", "", stem, flags=re.IGNORECASE)
    meta = DemoMetadata()
    # Try "teamA-vs-teamB-m1-mirage" or "teamA-vs-teamB-mirage"
    m = re.match(
        r"^(?:\d+-)?([a-z0-9._-]+?)-vs-([a-z0-9._-]+?)(?:-m\d+)?-(?:de_)?(mirage|dust2|inferno|nuke|ancient|anubis|cache|overpass|train|vertigo)(?:-p\d+)?$",
        stem,
        flags=re.IGNORECASE,
    )
    if m:
        meta.team_a = m.group(1).replace("-", " ").title()
        meta.team_b = m.group(2).replace("-", " ").title()
        meta.match_label = f"{meta.team_a} vs {meta.team_b}"
    else:
        clean = re.sub(r"[_-]+", " ", stem).strip()
        meta.match_label = clean
    return meta


def _safe_parse_event(parser: Any, event_name: str, player: Optional[list[str]] = None, other: Optional[list[str]] = None) -> pd.DataFrame:
    try:
        kwargs: dict[str, Any] = {}
        if player is not None:
            kwargs["player"] = player
        if other is not None:
            kwargs["other"] = other
        df = parser.parse_event(event_name, **kwargs)
        if df is None:
            return pd.DataFrame()
        return pd.DataFrame(df)
    except Exception:
        return pd.DataFrame()


def _detect_tickrate(parser: Any, header: dict[str, Any], round_starts: pd.DataFrame) -> int:
    # Try header fields first
    for key in ("tickrate", "tick_rate"):
        if key in header and header[key]:
            try:
                val = int(round(float(header[key])))
                if val in (32, 64, 128):
                    return val
            except Exception:
                pass
    # Infer from demo game_time vs tick delta
    try:
        sample_ticks = [1000, 1064, 5000, 5064]
        if not round_starts.empty and "tick" in round_starts.columns:
            t0 = int(round_starts["tick"].iloc[min(len(round_starts) - 1, 1)])
            sample_ticks = [t0, t0 + 64, t0 + 640]
        df = parser.parse_ticks(["game_time"], ticks=sample_ticks)
        if df is not None and len(df) > 0 and "game_time" in df.columns:
            g = df.drop_duplicates("tick").sort_values("tick")
            if len(g) >= 2:
                dt_tick = float(g["tick"].iloc[-1] - g["tick"].iloc[0])
                dt_sec = float(g["game_time"].iloc[-1] - g["game_time"].iloc[0])
                if dt_sec > 0.1:
                    est = dt_tick / dt_sec
                    if abs(est - 128.0) < 12.0:
                        return 128
                    if abs(est - 64.0) < 8.0:
                        return 64
    except Exception:
        pass
    return 64


def _build_round_timeline(parser: Any, max_tick: int) -> tuple[list[dict[str, Any]], int]:
    """Construct clean live round intervals (start_tick, live_tick, end_tick, plant_tick, round_num)."""
    match_starts = _safe_parse_event(parser, "round_announce_match_start")
    if match_starts.empty:
        match_starts = _safe_parse_event(parser, "begin_new_match")

    round_starts = _safe_parse_event(parser, "round_start")
    freeze_ends = _safe_parse_event(parser, "round_freeze_end")
    round_ends = _safe_parse_event(parser, "round_end")
    bomb_planted = _safe_parse_event(parser, "bomb_planted")

    live_after_tick = 0
    if not match_starts.empty and "tick" in match_starts.columns:
        ms_ticks = sorted(int(t) for t in match_starts["tick"].dropna().tolist())
        # Usually the last match start precedes the live match (ignoring warmup/knife restarts),
        # unless there is a late halftime announcement (rare). Use the one with most round_ends after it
        # where count is realistic (>6 rounds); if multiple, pick the latest that still leaves >=12 rounds.
        if not round_ends.empty and "tick" in round_ends.columns:
            re_ticks_all = sorted(int(t) for t in round_ends["tick"].dropna().tolist())
            best = ms_ticks[0]
            for mt in ms_ticks:
                remaining = sum(1 for rt in re_ticks_all if rt > mt)
                if remaining >= 12:
                    best = mt
            live_after_tick = best
        else:
            live_after_tick = ms_ticks[-1]

    # Collect sorted tick arrays
    rs_ticks = sorted(int(t) for t in round_starts["tick"].dropna().tolist()) if not round_starts.empty and "tick" in round_starts.columns else []
    fe_ticks = sorted(int(t) for t in freeze_ends["tick"].dropna().tolist()) if not freeze_ends.empty and "tick" in freeze_ends.columns else []
    re_ticks = sorted(int(t) for t in round_ends["tick"].dropna().tolist()) if not round_ends.empty and "tick" in round_ends.columns else []
    bp_ticks = sorted(int(t) for t in bomb_planted["tick"].dropna().tolist()) if not bomb_planted.empty and "tick" in bomb_planted.columns else []

    # Fallback if round_start events are missing
    if not rs_ticks and fe_ticks:
        rs_ticks = list(fe_ticks)
    if not rs_ticks:
        return [], 0

    # Filter to rounds starting at or after match start (allow small tolerance of 64 ticks)
    rs_live = [t for t in rs_ticks if t >= live_after_tick - 64]
    if not rs_live:
        rs_live = rs_ticks

    # Deduplicate consecutive round_start events within 128 ticks (keep latest)
    dedup_rs: list[int] = []
    for t in rs_live:
        if dedup_rs and (t - dedup_rs[-1]) < 128:
            dedup_rs[-1] = t
        else:
            dedup_rs.append(t)

    rounds: list[dict[str, Any]] = []
    rnum = 0
    for idx, r_start in enumerate(dedup_rs):
        next_start = dedup_rs[idx + 1] if idx + 1 < len(dedup_rs) else max_tick + 1
        # Find freeze_end inside [r_start, next_start)
        fe_in = [t for t in fe_ticks if r_start <= t < next_start]
        live_tick = fe_in[0] if fe_in else r_start
        # Find round_end inside (live_tick, next_start)
        re_in = [t for t in re_ticks if live_tick < t < next_start]
        end_tick = re_in[0] if re_in else (next_start - 1)
        # Skip ultra-short aborted rounds (< 128 ticks)
        if end_tick - live_tick < 128:
            continue
        # First bomb plant inside [live_tick, end_tick]
        bp_in = [t for t in bp_ticks if live_tick <= t <= end_tick]
        plant_tick = bp_in[0] if bp_in else None
        rnum += 1
        rounds.append({
            "round_num": rnum,
            "start_tick": r_start,
            "live_tick": live_tick,
            "end_tick": end_tick,
            "next_start": next_start,
            "plant_tick": plant_tick,
        })

    return rounds, rnum


def _annotate_round_arrays(ticks_arr: np.ndarray, rounds: list[dict[str, Any]]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized mapping of ticks -> (round_num, is_active_round, is_post_plant)."""
    n = len(ticks_arr)
    round_num = np.zeros(n, dtype=np.int16)
    is_active = np.zeros(n, dtype=bool)
    is_post_plant = np.zeros(n, dtype=bool)
    if not rounds or n == 0:
        return round_num, is_active, is_post_plant

    starts = np.array([r["start_tick"] for r in rounds], dtype=np.int64)
    lives = np.array([r["live_tick"] for r in rounds], dtype=np.int64)
    ends = np.array([r["end_tick"] for r in rounds], dtype=np.int64)
    nexts = np.array([r["next_start"] for r in rounds], dtype=np.int64)
    plants = np.array([r["plant_tick"] if r["plant_tick"] is not None else -1 for r in rounds], dtype=np.int64)
    rnums = np.array([r["round_num"] for r in rounds], dtype=np.int16)

    idx = np.searchsorted(starts, ticks_arr, side="right") - 1
    valid = idx >= 0
    vi = np.clip(idx, 0, len(rounds) - 1)
    in_bounds = valid & (ticks_arr < nexts[vi])
    round_num = np.where(in_bounds, rnums[vi], np.int16(0)).astype(np.int16)
    is_active = in_bounds & (ticks_arr >= lives[vi]) & (ticks_arr <= ends[vi])
    has_plant = plants[vi] >= 0
    is_post_plant = is_active & has_plant & (ticks_arr >= plants[vi])
    return round_num, is_active, is_post_plant


def _safe_parse_ticks_with_fallback(parser: Any, wanted_props: list[str], ticks: list[int]) -> pd.DataFrame:
    """Call parser.parse_ticks dropping any optional property unsupported by this demoparser2 version."""
    required = ["X", "Y", "Z", "yaw", "pitch", "health", "team_name"]
    optional = [p for p in wanted_props if p not in required]
    try:
        return pd.DataFrame(parser.parse_ticks(required + optional, ticks=ticks))
    except Exception:
        working = list(required)
        for p in optional:
            try:
                _ = parser.parse_ticks([p], ticks=ticks[:2] if len(ticks) >= 2 else ticks)
                working.append(p)
            except Exception:
                continue
        return pd.DataFrame(parser.parse_ticks(working, ticks=ticks))


def _bool_series(df: pd.DataFrame, col: str, default: bool = False) -> pd.Series:
    if col not in df.columns:
        return pd.Series(default, index=df.index, dtype=bool)
    s = df[col]
    if s.dtype == bool:
        return s.fillna(default)
    num = pd.to_numeric(s, errors="coerce")
    if num.notna().any():
        return (num.fillna(0) != 0).astype(bool)
    return s.astype(str).str.lower().isin(("true", "1", "yes"))


def _infer_teams_from_kills(kills_df: pd.DataFrame, ticks_df: pd.DataFrame) -> tuple[str, str]:
    """Return fallback team labels if metadata didn't specify them."""
    return "Team CT", "Team T"


def parse_dem_file(
    dem_path: Path,
    meta: Optional[DemoMetadata] = None,
    parsed_dir: Path = PARSED_DIR,
    target_hz: float = TARGET_HZ,
) -> dict[str, Any]:
    """Parse a single CS2 .dem file into ticks.parquet + kills.parquet and return manifest entry."""
    if DemoParser is None:
        raise RuntimeError("demoparser2 is not installed in the active Python environment.")

    dem_path = Path(dem_path)
    if not dem_path.exists():
        raise FileNotFoundError(f"Demo not found: {dem_path}")

    meta = meta or _parse_metadata_from_filename(dem_path.name)
    file_hash = sha256_file(dem_path)
    short_hash = file_hash[:10]

    parser = DemoParser(str(dem_path))
    header = parser.parse_header() or {}
    raw_map = str(header.get("map_name", "")).strip().lower()
    if not raw_map or not raw_map.startswith("de_"):
        # Sometimes map_name comes without prefix or from workshop path
        m_map = re.search(r"(de_[a-z0-9_]+)", raw_map)
        if m_map:
            raw_map = m_map.group(1)
        elif raw_map in ("mirage", "dust2", "inferno", "nuke", "ancient", "anubis", "cache", "overpass", "train", "vertigo"):
            raw_map = f"de_{raw_map}"
    if not raw_map:
        raise ValueError(f"Could not determine map_name for {dem_path.name} (header={header})")

    # Build round timeline
    round_starts_raw = _safe_parse_event(parser, "round_start")
    deaths_raw = _safe_parse_event(
        parser,
        "player_death",
        player=["X", "Y", "Z", "yaw", "pitch", "team_name", "team_num"],
        other=["game_time", "is_warmup_period"],
    )
    if deaths_raw.empty:
        raise ValueError(f"No player_death events in {dem_path.name}")

    max_tick = int(pd.to_numeric(deaths_raw["tick"], errors="coerce").dropna().max())
    tickrate = _detect_tickrate(parser, header, round_starts_raw)
    rounds, total_rounds = _build_round_timeline(parser, max_tick)
    if not rounds:
        raise ValueError(f"No valid rounds found in {dem_path.name}")

    # Subsample ticks at ~target_hz strictly across live round range
    step = max(1, int(round(tickrate / target_hz)))
    first_live = rounds[0]["live_tick"]
    last_end = rounds[-1]["end_tick"]
    sample_ticks: list[int] = []
    for r in rounds:
        t_start = max(first_live, int(r["live_tick"]))
        t_end = min(last_end, int(r["end_tick"]))
        if t_end > t_start:
            sample_ticks.extend(range(t_start, t_end + 1, step))
    sample_ticks = sorted(set(sample_ticks))
    if not sample_ticks:
        raise ValueError(f"No sample ticks generated for {dem_path.name}")

    wanted_props = [
        "X", "Y", "Z", "yaw", "pitch", "health", "is_alive",
        "team_name", "team_num", "active_weapon_name",
        "velocity_X", "velocity_Y", "duck_amount",
        "is_defusing", "is_planting", "game_time",
    ]
    raw_ticks = _safe_parse_ticks_with_fallback(parser, wanted_props, sample_ticks)
    if raw_ticks.empty:
        raise ValueError(f"parse_ticks returned empty DataFrame for {dem_path.name}")

    # Normalize team
    if "team_name" in raw_ticks.columns:
        team_s = raw_ticks["team_name"].map(normalize_team)
    else:
        team_s = pd.Series([None] * len(raw_ticks), index=raw_ticks.index)
    if "team_num" in raw_ticks.columns:
        missing_team = team_s.isna()
        if missing_team.any():
            team_s.loc[missing_team] = raw_ticks.loc[missing_team, "team_num"].map(normalize_team)
    raw_ticks = raw_ticks.copy()
    raw_ticks["_team"] = team_s
    raw_ticks = raw_ticks[raw_ticks["_team"].isin(("CT", "T"))]

    # Drop invalid coordinates / missing steamid
    raw_ticks["tick"] = pd.to_numeric(raw_ticks["tick"], errors="coerce")
    raw_ticks["steamid"] = pd.to_numeric(raw_ticks["steamid"], errors="coerce")
    for coord in ("X", "Y", "Z", "yaw", "pitch"):
        raw_ticks[coord] = pd.to_numeric(raw_ticks[coord], errors="coerce")
    raw_ticks = raw_ticks.dropna(subset=["tick", "steamid", "X", "Y", "Z", "yaw", "pitch"])
    raw_ticks = raw_ticks[np.isfinite(raw_ticks["X"]) & np.isfinite(raw_ticks["Y"]) & np.isfinite(raw_ticks["Z"])]

    tick_arr = raw_ticks["tick"].to_numpy(dtype=np.int64)
    round_num_arr, is_active_arr, is_post_plant_arr = _annotate_round_arrays(tick_arr, rounds)

    # Filter strictly to active rounds
    raw_ticks = raw_ticks[is_active_arr].copy()
    round_num_arr = round_num_arr[is_active_arr]
    is_active_arr = is_active_arr[is_active_arr]
    is_post_plant_arr = is_post_plant_arr[is_active_arr]

    if raw_ticks.empty:
        raise ValueError(f"No active-round ticks remained for {dem_path.name}")

    # Game time: prefer demo game_time if finite & positive, else tick/tickrate
    if "game_time" in raw_ticks.columns:
        gt = pd.to_numeric(raw_ticks["game_time"], errors="coerce")
        gt = gt.where(np.isfinite(gt) & (gt >= 0), raw_ticks["tick"] / float(tickrate))
    else:
        gt = raw_ticks["tick"] / float(tickrate)

    health_num = pd.to_numeric(raw_ticks.get("health", 0), errors="coerce").fillna(0).clip(0, 100).astype(np.int16)
    if "is_alive" in raw_ticks.columns:
        is_alive_s = _bool_series(raw_ticks, "is_alive", default=False) & (health_num > 0)
    else:
        is_alive_s = health_num > 0

    wep_name_s = raw_ticks["active_weapon_name"].fillna("").astype(str) if "active_weapon_name" in raw_ticks.columns else pd.Series("", index=raw_ticks.index)
    wep_class_s = wep_name_s.map(classify_weapon)

    vx = pd.to_numeric(raw_ticks["velocity_X"], errors="coerce").fillna(0.0) if "velocity_X" in raw_ticks.columns else 0.0
    vy = pd.to_numeric(raw_ticks["velocity_Y"], errors="coerce").fillna(0.0) if "velocity_Y" in raw_ticks.columns else 0.0

    if "duck_amount" in raw_ticks.columns:
        in_crouch_s = pd.to_numeric(raw_ticks["duck_amount"], errors="coerce").fillna(0.0) > 0.5
    else:
        in_crouch_s = _bool_series(raw_ticks, "is_ducking", default=False)

    is_defusing_s = _bool_series(raw_ticks, "is_defusing", default=False)
    is_planting_s = _bool_series(raw_ticks, "is_planting", default=False)

    # Supplement is_planting using bomb_beginplant / bomb_abortplant / bomb_planted events
    # because CS2 demoparser2 tracks arming on the C4 entity rather than the player pawn.
    if not is_planting_s.any():
        try:
            bp_start = _safe_parse_event(parser, "bomb_beginplant")
            bp_abort = _safe_parse_event(parser, "bomb_abortplant")
            bp_done = _safe_parse_event(parser, "bomb_planted")
            if not bp_start.empty and "tick" in bp_start.columns and "user_steamid" in bp_start.columns:
                end_events: list[tuple[int, int]] = []
                for edf in (bp_abort, bp_done):
                    if not edf.empty and "tick" in edf.columns and "user_steamid" in edf.columns:
                        for t_e, s_e in zip(
                            pd.to_numeric(edf["tick"], errors="coerce"),
                            pd.to_numeric(edf["user_steamid"], errors="coerce"),
                        ):
                            if pd.notna(t_e) and pd.notna(s_e):
                                end_events.append((int(t_e), int(s_e)))
                by_player_ends: dict[int, list[int]] = {}
                for t_e, s_e in end_events:
                    by_player_ends.setdefault(s_e, []).append(t_e)
                for lst in by_player_ends.values():
                    lst.sort()

                t_vals = raw_ticks["tick"].to_numpy(dtype=np.int64)
                s_vals = raw_ticks["steamid"].to_numpy(dtype=np.int64)
                planting_mask = np.zeros(len(raw_ticks), dtype=bool)
                max_plant_ticks = int(round(3.5 * tickrate))
                for t_s, s_s in zip(
                    pd.to_numeric(bp_start["tick"], errors="coerce"),
                    pd.to_numeric(bp_start["user_steamid"], errors="coerce"),
                ):
                    if pd.isna(t_s) or pd.isna(s_s):
                        continue
                    ts_i = int(t_s)
                    ss_i = int(s_s)
                    ends_p = by_player_ends.get(ss_i, [])
                    after = [te for te in ends_p if ts_i <= te <= ts_i + max_plant_ticks + tickrate]
                    te_i = after[0] if after else ts_i + max_plant_ticks
                    planting_mask |= (s_vals == ss_i) & (t_vals >= ts_i) & (t_vals <= te_i)
                is_planting_s = pd.Series(planting_mask, index=raw_ticks.index, dtype=bool)
        except Exception:
            pass

    ticks_out = pd.DataFrame({
        "tick": raw_ticks["tick"].astype(np.int32).to_numpy(),
        "round_num": round_num_arr.astype(np.int16),
        "game_time": gt.astype(np.float32).to_numpy(),
        "steamid": raw_ticks["steamid"].astype(np.int64).to_numpy(),
        "name": raw_ticks["name"].fillna("").astype(str).to_numpy(),
        "team_name": raw_ticks["_team"].astype(str).to_numpy(),
        "X": raw_ticks["X"].astype(np.float32).to_numpy(),
        "Y": raw_ticks["Y"].astype(np.float32).to_numpy(),
        "Z": raw_ticks["Z"].astype(np.float32).to_numpy(),
        "yaw": raw_ticks["yaw"].astype(np.float32).to_numpy(),
        "pitch": raw_ticks["pitch"].astype(np.float32).to_numpy(),
        "health": health_num.to_numpy(dtype=np.int16),
        "is_alive": is_alive_s.to_numpy(dtype=bool),
        "active_weapon_name": wep_name_s.to_numpy(),
        "weapon_class": wep_class_s.to_numpy(),
        "velocity_X": np.asarray(vx, dtype=np.float32),
        "velocity_Y": np.asarray(vy, dtype=np.float32),
        "in_crouch": in_crouch_s.to_numpy(dtype=bool),
        "is_defusing": is_defusing_s.to_numpy(dtype=bool),
        "is_planting": is_planting_s.to_numpy(dtype=bool),
        "is_active_round": is_active_arr.astype(bool),
        "is_post_plant": is_post_plant_arr.astype(bool),
    })[TICKS_COLUMNS]

    # Sort cleanly for fast sliding-window analytics & accurate finite-difference velocity
    ticks_out = ticks_out.sort_values(["round_num", "steamid", "tick"]).reset_index(drop=True)

    # Fix demoparser2 0.42.x subsampled velocity scaling (where velocity ~= dX * tickrate
    # instead of dX / dt when passing sparse `ticks=`). Recompute cleanly from world coords
    # per (round_num, steamid), zeroing round-start rows and respawn/teleport spikes (>600 u/s).
    grp = ticks_out.groupby(["round_num", "steamid"], sort=False)
    dt = grp["game_time"].diff().to_numpy(dtype=np.float32)
    dx = grp["X"].diff().to_numpy(dtype=np.float32)
    dy = grp["Y"].diff().to_numpy(dtype=np.float32)
    valid_dt = np.isfinite(dt) & (dt > 0.01) & (dt < 2.0)
    comp_vx = np.where(valid_dt, dx / np.where(valid_dt, dt, 1.0), 0.0)
    comp_vy = np.where(valid_dt, dy / np.where(valid_dt, dt, 1.0), 0.0)
    comp_spd = np.hypot(comp_vx, comp_vy)
    good_v = np.isfinite(comp_spd) & (comp_spd <= 600.0)
    ticks_out["velocity_X"] = np.where(good_v, comp_vx, 0.0).astype(np.float32)
    ticks_out["velocity_Y"] = np.where(good_v, comp_vy, 0.0).astype(np.float32)

    # --- Process kills ---
    k = deaths_raw.copy()
    k["tick"] = pd.to_numeric(k["tick"], errors="coerce")
    k = k.dropna(subset=["tick"])
    k_ticks_i64 = k["tick"].to_numpy(dtype=np.int64)
    k_rnum, k_active, k_post = _annotate_round_arrays(k_ticks_i64, rounds)
    k["round_num"] = k_rnum
    k["_is_active"] = k_active
    k["is_post_plant"] = k_post

    # Active round kills only (drop warmup/knife/after-round-end)
    k = k[k["_is_active"]].copy()
    if "is_warmup_period" in k.columns:
        k = k[~_bool_series(k, "is_warmup_period", default=False)]

    # Valid attacker and victim steamids (no world, no suicide)
    k["attacker_steamid"] = pd.to_numeric(k.get("attacker_steamid"), errors="coerce")
    k["user_steamid"] = pd.to_numeric(k.get("user_steamid"), errors="coerce")
    k = k.dropna(subset=["attacker_steamid", "user_steamid"])
    k = k[(k["attacker_steamid"] > 0) & (k["user_steamid"] > 0)]
    k = k[k["attacker_steamid"] != k["user_steamid"]]

    # Teams (normalize & drop teamkills)
    def _col_team(df: pd.DataFrame, name_col: str, num_col: str) -> pd.Series:
        s = df[name_col].map(normalize_team) if name_col in df.columns else pd.Series([None] * len(df), index=df.index)
        if num_col in df.columns:
            miss = s.isna()
            if miss.any():
                s.loc[miss] = df.loc[miss, num_col].map(normalize_team)
        return s

    k["attacker_team"] = _col_team(k, "attacker_team_name", "attacker_team_num")
    k["user_team"] = _col_team(k, "user_team_name", "user_team_num")
    k = k[k["attacker_team"].isin(("CT", "T")) & k["user_team"].isin(("CT", "T"))]
    k = k[k["attacker_team"] != k["user_team"]]

    # Require finite attacker & victim coordinates
    coord_cols = [
        "attacker_X", "attacker_Y", "attacker_Z", "attacker_yaw", "attacker_pitch",
        "user_X", "user_Y", "user_Z", "user_yaw", "user_pitch",
    ]
    for cc in coord_cols:
        if cc not in k.columns:
            k[cc] = np.nan
        k[cc] = pd.to_numeric(k[cc], errors="coerce")
    k = k.dropna(subset=coord_cols)
    for cc in coord_cols:
        k = k[np.isfinite(k[cc])]

    if k.empty:
        raise ValueError(f"Zero valid kills parsed from {dem_path.name}")

    # Kill game_time aligned with ticks_out
    if "game_time" in k.columns:
        k_gt = pd.to_numeric(k["game_time"], errors="coerce")
        k_gt = k_gt.where(np.isfinite(k_gt) & (k_gt >= 0), k["tick"] / float(tickrate))
    else:
        k_gt = k["tick"] / float(tickrate)

    # Nullable assister
    if "assister_steamid" in k.columns:
        as_sid = pd.to_numeric(k["assister_steamid"], errors="coerce")
        as_sid = as_sid.where(as_sid > 0, pd.NA).astype("Int64")
    else:
        as_sid = pd.Series([pd.NA] * len(k), index=k.index, dtype="Int64")
    if "assister_name" in k.columns:
        as_name = k["assister_name"].astype("string").where(as_sid.notna(), pd.NA)
    else:
        as_name = pd.Series([pd.NA] * len(k), index=k.index, dtype="string")

    wep_kill = k["weapon"].fillna("").astype(str) if "weapon" in k.columns else pd.Series("", index=k.index)
    wep_kill_class = wep_kill.map(classify_weapon)

    kills_out = pd.DataFrame({
        "tick": k["tick"].astype(np.int32).to_numpy(),
        "round_num": k["round_num"].astype(np.int16).to_numpy(),
        "game_time": k_gt.astype(np.float32).to_numpy(),
        "is_post_plant": k["is_post_plant"].astype(bool).to_numpy(),
        "attacker_steamid": k["attacker_steamid"].astype(np.int64).to_numpy(),
        "attacker_name": k["attacker_name"].fillna("").astype(str).to_numpy() if "attacker_name" in k.columns else np.array([""] * len(k)),
        "attacker_team": k["attacker_team"].astype(str).to_numpy(),
        "attacker_X": k["attacker_X"].astype(np.float32).to_numpy(),
        "attacker_Y": k["attacker_Y"].astype(np.float32).to_numpy(),
        "attacker_Z": k["attacker_Z"].astype(np.float32).to_numpy(),
        "attacker_yaw": k["attacker_yaw"].astype(np.float32).to_numpy(),
        "attacker_pitch": k["attacker_pitch"].astype(np.float32).to_numpy(),
        "user_steamid": k["user_steamid"].astype(np.int64).to_numpy(),
        "user_name": k["user_name"].fillna("").astype(str).to_numpy() if "user_name" in k.columns else np.array([""] * len(k)),
        "user_team": k["user_team"].astype(str).to_numpy(),
        "user_X": k["user_X"].astype(np.float32).to_numpy(),
        "user_Y": k["user_Y"].astype(np.float32).to_numpy(),
        "user_Z": k["user_Z"].astype(np.float32).to_numpy(),
        "user_yaw": k["user_yaw"].astype(np.float32).to_numpy(),
        "user_pitch": k["user_pitch"].astype(np.float32).to_numpy(),
        "assister_steamid": as_sid.to_numpy(),
        "assister_name": as_name.to_numpy(),
        "weapon": wep_kill.to_numpy(),
        "weapon_class": wep_kill_class.to_numpy(),
        "headshot": _bool_series(k, "headshot").to_numpy(dtype=bool),
        "throughsmoke": _bool_series(k, "throughsmoke").to_numpy(dtype=bool),
        "penetrated": _bool_series(k, "penetrated").to_numpy(dtype=bool),
        "attackerblind": _bool_series(k, "attackerblind").to_numpy(dtype=bool),
        "assistedflash": _bool_series(k, "assistedflash").to_numpy(dtype=bool),
    })[KILLS_COLUMNS]
    kills_out["assister_steamid"] = pd.array(as_sid.to_numpy(), dtype="Int64")
    kills_out["assister_name"] = pd.array(as_name.to_numpy(), dtype="string")
    kills_out = kills_out.sort_values(["round_num", "tick"]).reset_index(drop=True)

    # Validate parsed demo sanity (realistic pro match!)
    if len(kills_out) < 30 or total_rounds < 8:
        raise ValueError(
            f"Demo failed sanity check ({dem_path.name}): kills={len(kills_out)}, rounds={total_rounds}"
        )
    if ticks_out[["X", "Y", "Z", "yaw", "pitch"]].isna().any().any():
        raise ValueError(f"NaN coordinates found in ticks for {dem_path.name}")
    if kills_out[coord_cols].isna().any().any():
        raise ValueError(f"NaN coordinates found in kills for {dem_path.name}")

    # Determine unique demo_id
    if meta.demo_id:
        demo_id = re.sub(r"[^a-zA-Z0-9._-]+", "_", meta.demo_id).strip("_")
    else:
        slug = re.sub(r"[^a-zA-Z0-9]+", "_", dem_path.stem).strip("_").lower()[:48]
        demo_id = f"{raw_map}_{slug}_{short_hash}"

    out_dir = parsed_dir / demo_id
    out_dir.mkdir(parents=True, exist_ok=True)
    ticks_file = out_dir / "ticks.parquet"
    kills_file = out_dir / "kills.parquet"

    # Write with zstd compression for compact size & fast reads
    ticks_out.to_parquet(ticks_file, index=False, compression="zstd")
    kills_out.to_parquet(kills_file, index=False, compression="zstd")

    team_a = meta.team_a
    team_b = meta.team_b
    if not team_a or not team_b:
        ta, tb = _infer_teams_from_kills(kills_out, ticks_out)
        team_a = team_a or ta
        team_b = team_b or tb
    match_label = meta.match_label or f"{team_a} vs {team_b}"

    entry = {
        "demo_id": demo_id,
        "map_name": raw_map,
        "source": meta.source,
        "match_label": match_label,
        "team_a": team_a,
        "team_b": team_b,
        "event": meta.event or "Local Demo",
        "match_date": meta.match_date or "",
        "ticks_path": f"data/parsed/{demo_id}/ticks.parquet",
        "kills_path": f"data/parsed/{demo_id}/kills.parquet",
        "total_kills": int(len(kills_out)),
        "total_rounds": int(total_rounds),
        "tickrate": int(tickrate),
        "sha256": file_hash,
    }
    return entry


def update_manifest(entry: dict[str, Any], manifest_path: Path = MANIFEST_PATH, hash_index_path: Path = HASH_INDEX_PATH) -> None:
    """Thread-safe atomic upsert of a parsed demo entry into manifest.json and hash index."""
    with _MANIFEST_LOCK:
        manifest = _safe_load_json(manifest_path, {"maps": {}})
        manifest.setdefault("maps", {})
        map_name = entry["map_name"]
        entries = manifest["maps"].setdefault(map_name, [])

        sha = entry.pop("sha256", None)
        demo_id = entry["demo_id"]

        # Replace existing entry with same demo_id
        manifest["maps"][map_name] = [e for e in entries if e.get("demo_id") != demo_id]
        manifest["maps"][map_name].append(entry)
        # Keep deterministic order (newest match_date first, then demo_id)
        manifest["maps"][map_name].sort(key=lambda e: (e.get("match_date", ""), e.get("demo_id", "")), reverse=True)

        _atomic_write_json(manifest_path, manifest)

        if sha:
            hashes = _safe_load_json(hash_index_path, {})
            hashes[sha] = {"demo_id": demo_id, "map_name": map_name}
            _atomic_write_json(hash_index_path, hashes)


def is_hash_ingested(sha: str, hash_index_path: Path = HASH_INDEX_PATH) -> bool:
    hashes = _safe_load_json(hash_index_path, {})
    return sha in hashes


def extract_archive(archive_path: Path, dest_dir: Path, seven_zip: Optional[str]) -> list[Path]:
    """Extract .rar, .zip, .7z, .bz2, or .gz archive and return extracted .dem paths."""
    suffix = archive_path.suffix.lower()
    extracted: list[Path] = []
    dest_dir.mkdir(parents=True, exist_ok=True)

    if suffix == ".dem":
        return [archive_path]

    if suffix == ".bz2":
        out_name = archive_path.name[:-4] if archive_path.name.lower().endswith(".bz2") else archive_path.stem + ".dem"
        out_path = dest_dir / out_name
        with bz2.open(archive_path, "rb") as src, open(out_path, "wb") as dst:
            shutil.copyfileobj(src, dst, length=4 * 1024 * 1024)
        if out_path.suffix.lower() == ".dem":
            extracted.append(out_path)
        return extracted

    if suffix == ".gz":
        out_name = archive_path.name[:-3] if archive_path.name.lower().endswith(".gz") else archive_path.stem + ".dem"
        out_path = dest_dir / out_name
        with gzip.open(archive_path, "rb") as src, open(out_path, "wb") as dst:
            shutil.copyfileobj(src, dst, length=4 * 1024 * 1024)
        if out_path.suffix.lower() == ".dem":
            extracted.append(out_path)
        return extracted

    if suffix == ".zip":
        try:
            with zipfile.ZipFile(archive_path, "r") as zf:
                zf.extractall(dest_dir)
            return sorted(dest_dir.rglob("*.dem"))
        except Exception:
            pass

    if suffix in (".rar", ".7z", ".zip"):
        if not seven_zip:
            raise RuntimeError(f"7z.exe is required to extract {archive_path.name}, but was not found.")
        cmd = [seven_zip, "x", "-y", f"-o{dest_dir}", str(archive_path)]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"7z extraction failed for {archive_path.name}: {res.stderr.strip() or res.stdout.strip()}")
        return sorted(dest_dir.rglob("*.dem"))

    return extracted


def ingest_raw_dir(
    raw_dir: Path = RAW_DEMOS_DIR,
    parsed_dir: Path = PARSED_DIR,
    manifest_path: Path = MANIFEST_PATH,
    seven_zip: Optional[str] = None,
    delete_raw: bool = False,
    target_hz: float = TARGET_HZ,
) -> tuple[int, int, int]:
    """Scan raw_dir for .dem/.rar/.zip/.7z/.bz2/.gz files, deduplicate by SHA256, parse, and update manifest."""
    seven_zip = find_7z(seven_zip)
    raw_dir = Path(raw_dir)
    if not raw_dir.exists():
        print(f"Raw directory does not exist: {raw_dir}")
        return 0, 0, 0

    candidates = sorted(
        p for p in raw_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in (".dem", ".rar", ".zip", ".7z", ".bz2", ".gz")
    )
    if not candidates:
        print(f"No demo/archive files found in {raw_dir}")
        return 0, 0, 0

    ingested = 0
    skipped = 0
    failed = 0

    for item in candidates:
        print(f"[ingest] Processing {item.name} ...")
        tmp_dir_obj = None
        try:
            if item.suffix.lower() == ".dem":
                dem_files = [item]
            else:
                tmp_dir_obj = tempfile.TemporaryDirectory(prefix="cs2_extract_")
                dem_files = extract_archive(item, Path(tmp_dir_obj.name), seven_zip)
                if not dem_files:
                    print(f"  [warn] No .dem files found inside {item.name}")
                    skipped += 1
                    continue

            all_ok = True
            for dem in dem_files:
                h = sha256_file(dem)
                if is_hash_ingested(h):
                    print(f"  [skip] Already ingested (sha256={h[:10]}): {dem.name}")
                    skipped += 1
                    continue
                meta = _parse_metadata_from_filename(dem.name)
                entry = parse_dem_file(dem, meta=meta, parsed_dir=parsed_dir, target_hz=target_hz)
                update_manifest(entry, manifest_path=manifest_path)
                print(
                    f"  [ok] {entry['map_name']} | {entry['match_label']} | "
                    f"kills={entry['total_kills']} rounds={entry['total_rounds']} -> {entry['demo_id']}"
                )
                ingested += 1

            if delete_raw and all_ok:
                item.unlink(missing_ok=True)
                print(f"  [cleanup] Deleted raw file: {item.name}")
        except Exception as exc:
            print(f"  [err] Failed on {item.name}: {exc}")
            failed += 1
        finally:
            if tmp_dir_obj is not None:
                tmp_dir_obj.cleanup()

    return ingested, skipped, failed


def main() -> int:
    ap = argparse.ArgumentParser(description="Ingest raw CS2 .dem/.rar/.zip/.bz2 demos into standardized Parquet.")
    ap.add_argument("--raw-dir", type=Path, default=RAW_DEMOS_DIR, help="Directory containing raw demo files or archives")
    ap.add_argument("--parsed-dir", type=Path, default=PARSED_DIR, help="Output directory for parsed demo Parquet folders")
    ap.add_argument("--manifest", type=Path, default=MANIFEST_PATH, help="Path to manifest.json")
    ap.add_argument("--7z", dest="seven_zip", type=str, default=None, help="Explicit path to 7z.exe")
    ap.add_argument("--hz", type=float, default=TARGET_HZ, help="Target tick sampling rate in Hz (default: 8.0)")
    ap.add_argument("--delete-raw", action="store_true", help="Delete raw input files after successful ingestion")
    args = ap.parse_args()

    ingested, skipped, failed = ingest_raw_dir(
        raw_dir=args.raw_dir,
        parsed_dir=args.parsed_dir,
        manifest_path=args.manifest,
        seven_zip=args.seven_zip,
        delete_raw=args.delete_raw,
        target_hz=args.hz,
    )
    print(f"Done. ingested={ingested} skipped={skipped} failed={failed}")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
