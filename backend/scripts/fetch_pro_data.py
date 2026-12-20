"""Fetch real professional CS2 match demos from public, unblocked Hugging Face repositories.

Primary sources (all public, ungated, no CAPTCHA/anti-bot bypass):
  1. cs2povarchive/cs2-demos  — IEM Cologne Major 2026 + CS Asia Championships 2026 (.dem)
  2. aldigobbler/cs2demos     — Real CS2 match demos including de_train (.dem)

Downloads each selected .dem to a temporary staging folder, parses it immediately
with demoparser2 via ingest_demos.parse_dem_file into standardized Parquet tables,
updates data/manifest.json atomically, and deletes the temporary .dem file so disk
usage stays compact.

Idempotent: already-parsed demo_ids in manifest.json are skipped.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import duckdb
import numpy as np
import pandas as pd
import requests
from huggingface_hub import hf_hub_download

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from ingest_demos import (
    DATA_DIR,
    KILLS_COLUMNS,
    MANIFEST_PATH,
    PARSED_DIR,
    RAW_DEMOS_DIR,
    TICKS_COLUMNS,
    DemoMetadata,
    _atomic_write_json,
    _safe_load_json,
    classify_weapon,
    parse_dem_file,
    update_manifest,
)

PRIMARY_ACTIVE_DUTY_MAPS = [
    "de_mirage",
    "de_dust2",
    "de_inferno",
    "de_nuke",
    "de_ancient",
    "de_anubis",
    "de_cache",
]

KNOWN_TEAM_DISPLAY: dict[str, str] = {
    "3dmax": "3DMAX",
    "b8": "B8",
    "bcgame": "BC.Game",
    "bc-game": "BC.Game",
    "betboom": "BetBoom",
    "big": "BIG",
    "complexity": "Complexity",
    "ef": "Eternal Fire",
    "eternal-fire": "Eternal Fire",
    "faze": "FaZe",
    "falcons": "Falcons",
    "flyquest": "FlyQuest",
    "fnatic": "Fnatic",
    "furia": "FURIA",
    "fut": "FUT",
    "g2": "G2",
    "gaimin-gladiators": "Gaimin Gladiators",
    "gamerlegion": "GamerLegion",
    "gl": "GamerLegion",
    "heroic": "HEROIC",
    "imperial": "Imperial",
    "legacy": "Legacy",
    "liquid": "Liquid",
    "lynn-vision": "Lynn Vision",
    "m80": "M80",
    "mibr": "MIBR",
    "mongolz": "The MongolZ",
    "the-mongolz": "The MongolZ",
    "mouz": "MOUZ",
    "navi": "NAVI",
    "natus-vincere": "NAVI",
    "nip": "NIP",
    "ninjas-in-pyjamas": "NIP",
    "nrg": "NRG",
    "og": "OG",
    "pain": "paiN",
    "parivision": "PARIVISION",
    "passion-ua": "Passion UA",
    "saw": "SAW",
    "sharks": "Sharks",
    "sinners": "SINNERS",
    "spirit": "Spirit",
    "team-spirit": "Spirit",
    "thunder-downunder": "Thunder DownUnder",
    "tyloo": "TYLOO",
    "virtus-pro": "Virtus.pro",
    "virtuspro": "Virtus.pro",
    "vitality": "Vitality",
    "vp": "Virtus.pro",
    "wildcard": "Wildcard",
    "9z": "9z",
    "2game": "2GAME",
    "aab": "AaB",
    "alliance": "Alliance",
    "astral": "Astral",
    "astralis": "Astralis",
    "aurora": "Aurora",
    "betclic": "Betclic",
    "chicken-coop": "Chicken Coop",
    "ecstatic": "ECSTATIC",
    "ence": "ENCE",
    "eyeballers": "EYEBALLERS",
    "fluxo": "Fluxo",
    "iberian-soul": "Iberian Soul",
    "johnny-speeds": "Johnny Speeds",
    "monte": "Monte",
    "nemiga": "Nemiga",
    "nrg-esports": "NRG",
    "sangal": "Sangal",
    "sashi": "Sashi",
}

EVENT_DATES: dict[str, tuple[str, str]] = {
    "iem_cologne_major_2026": ("IEM Cologne Major 2026", "2026-06-21"),
    "cac2026": ("CS Asia Championships 2026", "2026-05-24"),
}

MAP_TOKENS = ["mirage", "dust2", "inferno", "nuke", "ancient", "anubis", "cache", "overpass", "train", "vertigo"]

_PRINT_LOCK = threading.Lock()


def _log(msg: str) -> None:
    with _PRINT_LOCK:
        print(msg, flush=True)


def pretty_team(slug: str) -> str:
    s = slug.strip().lower().strip("-_")
    if s in KNOWN_TEAM_DISPLAY:
        return KNOWN_TEAM_DISPLAY[s]
    parts = [p for p in re.split(r"[-_]+", s) if p]
    out = []
    for p in parts:
        if len(p) <= 3 and p.isalnum():
            out.append(p.upper())
        else:
            out.append(p.capitalize())
    return " ".join(out) if out else slug


def guess_map_from_path(path: str) -> Optional[str]:
    low = Path(path).stem.lower()
    # Match trailing map token or -map- token
    for m in MAP_TOKENS:
        if re.search(rf"(?:^|[-_]){m}(?:[-_]|$|\.)", low):
            return f"de_{m}"
    return None


@dataclass
class RemoteDemo:
    repo_id: str
    filename: str
    map_name: str
    demo_id: str
    team_a: str
    team_b: str
    event: str
    match_date: str
    priority: int  # lower = higher priority (e.g. playoffs/later stages first)
    source: str


def _parse_cs2povarchive_item(filename: str) -> Optional[RemoteDemo]:
    if not filename.lower().endswith(".dem"):
        return None
    # Skip split part demos (-p1, -p2) to keep full matches clean
    if re.search(r"-p\d+\.dem$", filename, flags=re.IGNORECASE):
        return None
    parts = filename.split("/")
    if len(parts) < 3:
        return None
    event_dir = parts[0]
    match_dir = parts[1]
    dem_file = parts[-1]
    map_name = guess_map_from_path(dem_file)
    if not map_name:
        return None

    event_label, fallback_date = EVENT_DATES.get(event_dir, (event_dir.replace("_", " ").title(), "2026-06-01"))
    # Prefer later stages & playoffs of IEM Cologne Major 2026 (better teams!)
    priority = 50
    md_low = match_dir.lower()
    if event_dir == "iem_cologne_major_2026":
        if "playoff" in md_low or "final" in md_low:
            priority = 1
        elif "stage-3" in md_low or ("stage-1" not in md_low and "stage-2" not in md_low):
            priority = 4
        elif "stage-2" in md_low:
            priority = 12
        elif "stage-1" in md_low:
            priority = 24
    elif event_dir == "cac2026":
        priority = 16

    # Extract HLTV match id + teams from match_dir or filename
    m_id_match = re.match(r"^(\d+)-", match_dir)
    hltv_id = m_id_match.group(1) if m_id_match else ""

    stem = Path(dem_file).stem.lower()
    team_a = "Team A"
    team_b = "Team B"
    m_teams = re.match(r"^([a-z0-9._-]+?)-vs-([a-z0-9._-]+?)(?:-m\d+)?-(?:mirage|dust2|inferno|nuke|ancient|anubis|cache|overpass|train|vertigo)", stem)
    if m_teams:
        team_a = pretty_team(m_teams.group(1))
        team_b = pretty_team(m_teams.group(2))

    # Boost recognizable Tier-1 matchups
    tier1 = {"Vitality", "Spirit", "MOUZ", "NAVI", "FaZe", "G2", "Falcons", "FURIA", "The MongolZ", "Liquid", "HEROIC", "Eternal Fire", "MIBR", "paiN", "3DMAX", "GamerLegion", "BetBoom", "B8", "BIG", "NIP", "TYLOO", "NRG", "M80", "PARIVISION", "Legacy"}
    if team_a in tier1 and team_b in tier1:
        priority -= 3
    elif team_a in tier1 or team_b in tier1:
        priority -= 1

    # Stage label for readability
    stage_note = ""
    if "playoff" in md_low:
        stage_note = " Playoffs"
    elif "stage-3" in md_low:
        stage_note = " Stage 3"
    elif "stage-2" in md_low:
        stage_note = " Stage 2"
    elif "stage-1" in md_low:
        stage_note = " Stage 1"

    slug = re.sub(r"[^a-z0-9]+", "_", f"{hltv_id}_{stem}").strip("_")[:64]
    demo_id = f"hf_pov_{slug}"
    return RemoteDemo(
        repo_id="cs2povarchive/cs2-demos",
        filename=filename,
        map_name=map_name,
        demo_id=demo_id,
        team_a=team_a,
        team_b=team_b,
        event=f"{event_label}{stage_note}",
        match_date=fallback_date,
        priority=priority,
        source="huggingface:cs2povarchive/cs2-demos",
    )


def _parse_aldigobbler_item(filename: str) -> Optional[RemoteDemo]:
    if not filename.lower().endswith(".dem"):
        return None
    # Skip split part demos (-p1, -p2) to keep full matches clean
    if re.search(r"-p\d+\.dem$", filename, flags=re.IGNORECASE):
        return None
    if "/" in filename:
        return None
    # Skip split part demos (-p1, -p2) to keep full matches clean
    if re.search(r"-p\d+\.dem$", filename, flags=re.IGNORECASE):
        return None
    map_name = guess_map_from_path(filename)
    if not map_name:
        return None
    stem = Path(filename).stem.lower()
    m_teams = re.match(r"^([a-z0-9._-]+?)-vs-([a-z0-9._-]+?)(?:-m\d+)?-(?:mirage|dust2|inferno|nuke|ancient|anubis|cache|overpass|train|vertigo)", stem)
    if not m_teams:
        return None
    team_a = pretty_team(m_teams.group(1))
    team_b = pretty_team(m_teams.group(2))
    slug = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")[:64]
    return RemoteDemo(
        repo_id="aldigobbler/cs2demos",
        filename=filename,
        map_name=map_name,
        demo_id=f"hf_aldi_{slug}",
        team_a=team_a,
        team_b=team_b,
        event="Pro Official 2025 (aldigobbler)",
        match_date="2025-07-01",
        priority=100,
        source="huggingface:aldigobbler/cs2demos",
    )


def list_hf_repo_files(repo_id: str) -> list[str]:
    url = f"https://huggingface.co/api/datasets/{repo_id}"
    resp = requests.get(url, timeout=30)
    resp.raise_for_status()
    data = resp.json()
    return [s["rfilename"] for s in data.get("siblings", []) if isinstance(s, dict) and "rfilename" in s]


def get_existing_demo_ids(manifest_path: Path) -> tuple[set[str], dict[str, int]]:
    manifest = _safe_load_json(manifest_path, {"maps": {}})
    ids: set[str] = set()
    counts: dict[str, int] = {}
    for m, entries in manifest.get("maps", {}).items():
        counts[m] = len(entries)
        for e in entries:
            if e.get("demo_id"):
                ids.add(e["demo_id"])
    return ids, counts


def build_candidate_plan(
    target_maps: list[str],
    per_map: int,
    existing_ids: set[str],
    existing_counts: dict[str, int],
) -> list[RemoteDemo]:
    plan_by_map: dict[str, list[RemoteDemo]] = {m: [] for m in target_maps}

    _log("[catalog] Indexing cs2povarchive/cs2-demos ...")
    pov_files = list_hf_repo_files("cs2povarchive/cs2-demos")
    pov_items = [x for f in pov_files if (x := _parse_cs2povarchive_item(f)) is not None]
    _log(f"[catalog] Found {len(pov_items)} .dem files in cs2povarchive/cs2-demos")

    aldi_items: list[RemoteDemo] = []
    # Only query aldigobbler if any target map still needs candidates
    need_aldi = any(
        sum(1 for x in pov_items if x.map_name == m) + existing_counts.get(m, 0) < per_map
        for m in target_maps
    )
    if need_aldi:
        _log("[catalog] Indexing aldigobbler/cs2demos for additional maps (e.g. de_train) ...")
        aldi_files = list_hf_repo_files("aldigobbler/cs2demos")
        aldi_items = [x for f in aldi_files if (x := _parse_aldigobbler_item(f)) is not None]
        _log(f"[catalog] Found {len(aldi_items)} full .dem files in aldigobbler/cs2demos")

    all_items = pov_items + aldi_items
    for m in target_maps:
        need = max(0, per_map - existing_counts.get(m, 0))
        if need == 0:
            continue
        cands = [x for x in all_items if x.map_name == m and x.demo_id not in existing_ids]
        # Sort by priority, then prefer newest/highest-profile HLTV match IDs (descending)
        def _sort_key(x: RemoteDemo) -> tuple[int, int, str]:
            m_id = re.search(r"hf_pov_(\d+)", x.demo_id)
            hltv_num = -int(m_id.group(1)) if m_id else 0
            return (x.priority, hltv_num, x.demo_id)
        cands.sort(key=_sort_key)
        # Take a small buffer in case 1 demo fails parsing (handled lazily below)
        plan_by_map[m] = cands[:need + 4]

    # Interleave across maps so progress populates all maps evenly
    interleaved: list[RemoteDemo] = []
    max_len = max((len(v) for v in plan_by_map.values()), default=0)
    for i in range(max_len):
        for m in target_maps:
            if i < len(plan_by_map[m]):
                interleaved.append(plan_by_map[m][i])
    return interleaved


def _download_and_parse(
    item: RemoteDemo,
    tmp_root: Path,
    parsed_dir: Path,
    manifest_path: Path,
    target_hz: float,
    keep_raw: bool,
) -> tuple[bool, Optional[dict[str, Any]], str]:
    t0 = time.time()
    local_dir = tmp_root / item.demo_id
    local_dir.mkdir(parents=True, exist_ok=True)
    local_path: Optional[Path] = None
    try:
        # Use direct streaming HTTP GET to avoid huge HF cache duplication on disk
        dl_url = f"https://huggingface.co/datasets/{item.repo_id}/resolve/main/{item.filename}"
        local_path = local_dir / Path(item.filename).name
        with requests.get(dl_url, stream=True, timeout=(20, 180)) as resp:
            resp.raise_for_status()
            with open(local_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=4 * 1024 * 1024):
                    if chunk:
                        f.write(chunk)
        dl_sec = time.time() - t0
        size_mb = local_path.stat().st_size / (1024 * 1024)

        t1 = time.time()
        meta = DemoMetadata(
            source=item.source,
            match_label=f"{item.team_a} vs {item.team_b}",
            team_a=item.team_a,
            team_b=item.team_b,
            event=item.event,
            match_date=item.match_date,
            demo_id=item.demo_id,
        )
        entry = parse_dem_file(local_path, meta=meta, parsed_dir=parsed_dir, target_hz=target_hz)
        parse_sec = time.time() - t1
        update_manifest(entry, manifest_path=manifest_path)

        msg = (
            f"[ok] {entry['map_name']:11s} | {entry['match_label']:32s} | "
            f"k={entry['total_kills']:3d} r={entry['total_rounds']:2d} | "
            f"{size_mb:5.1f}MB dl={dl_sec:4.1f}s parse={parse_sec:4.1f}s"
        )
        return True, entry, msg
    except Exception as exc:
        return False, None, f"[err] {item.map_name} {item.filename}: {exc}"
    finally:
        if not keep_raw:
            try:
                if local_path and local_path.exists():
                    local_path.unlink()
                if local_dir.exists():
                    local_dir.rmdir()
            except Exception:
                pass


# Standard Valve CS2 item_definition_index -> display weapon name (used by ArnieRamesh dataset)
CS2_WEAPON_ID_MAP: dict[int, str] = {
    1: "Desert Eagle", 2: "Dual Berettas", 3: "Five-SeveN", 4: "Glock-18",
    7: "AK-47", 8: "AUG", 9: "AWP", 10: "FAMAS", 11: "G3SG1", 13: "Galil AR",
    14: "M249", 16: "M4A4", 17: "MAC-10", 19: "P90", 23: "MP5-SD", 24: "UMP-45",
    25: "XM1014", 26: "PP-Bizon", 27: "MAG-7", 28: "Negev", 29: "Sawed-Off",
    30: "Tec-9", 31: "Zeus x27", 32: "P2000", 33: "MP7", 34: "MP9", 35: "Nova",
    36: "P250", 38: "SCAR-20", 39: "SG 553", 40: "SSG 08", 41: "Knife",
    42: "Knife", 43: "Flashbang", 44: "HE Grenade", 45: "Smoke Grenade",
    46: "Molotov", 47: "Decoy Grenade", 48: "Incendiary Grenade", 49: "C4",
    59: "Knife", 60: "M4A1-S", 61: "USP-S", 63: "CZ75-Auto", 64: "R8 Revolver",
}


def weapon_name_from_id(wid: Any) -> str:
    if wid is None or (isinstance(wid, float) and np.isnan(wid)):
        return ""
    try:
        i = int(wid)
    except Exception:
        return ""
    if i <= 0:
        return ""
    if i in CS2_WEAPON_ID_MAP:
        return CS2_WEAPON_ID_MAP[i]
    if i >= 500:
        return "Knife"
    return f"weapon_{i}"


def _parse_hltv_url_meta(url: str) -> tuple[str, str, str]:
    """Extract (team_a, team_b, event) cleanly from an HLTV match URL slug."""
    slug = str(url).rstrip("/").split("/")[-1].lower()
    m = re.match(r"^([a-z0-9._-]+?)-vs-(.+)$", slug)
    if not m:
        return "Team A", "Team B", "HLTV Pro Match 2026"
    ta = pretty_team(m.group(1))
    rest = m.group(2)

    # Known event markers (matched longest/most-specific first) to split team_b vs event cleanly
    event_markers = [
        "esl-pro-league",
        "esl-challenger-league",
        "iem-cologne",
        "iem-katowice",
        "iem-dallas",
        "iem-rio",
        "iem-sydney",
        "blast-premier",
        "blast-open",
        "blast-bounty",
        "blast-rivals",
        "pgl-bucharest",
        "pgl-astana",
        "pgl-cluj",
        "pgl-major",
        "stake-ranked",
        "rog-journey",
        "roman-imperium-cup",
        "cct-2026",
        "cct-2025",
        "frag-university",
        "nodwin-clutch-series",
        "1win-private-club",
        "winline-mpkbk",
        "anzc-locals",
        "thunderpick",
        "betboom-dacha",
        "mesa-pro",
        "frag-tap",
        "digital-crusade",
        "ar3na-epicbet",
        "urban-riga",
        "elisa-open",
        "yaLLa-compass",
        "yalla-compass",
        "esports-world-cup",
        "perfect-world",
        "starladder",
        "fissure",
        "res-regional",
        "elisa-",
        "dracula-",
    ]
    tb_slug = rest
    ev_slug = "hltv-pro-match-2026"
    best_idx = len(rest) + 1
    for marker in event_markers:
        idx = rest.find(f"-{marker}")
        if idx != -1 and idx < best_idx:
            best_idx = idx
            tb_slug = rest[:idx]
            ev_slug = rest[idx + 1:]

    tb = pretty_team(tb_slug)
    ev = ev_slug.replace("-", " ").title()
    for abbr in ("Esl", "Cct", "Pgl", "Iem", "Rog", "Na", "Eu", "Cis", "Lfo", "Blast", "Ix", "Ii", "Iii", "Iv", "Vi", "Vii", "Viii"):
        ev = re.sub(rf"\b{abbr}\b", abbr.upper(), ev)
    return ta, tb, ev


def _ingest_arnieramesh_match(
    map_name: str,
    match_id: str,
    hltv_url: str,
    parsed_dir: Path,
    manifest_path: Path,
    target_hz: float = 8.0,
) -> tuple[bool, Optional[dict[str, Any]], str]:
    t0 = time.time()
    base = "https://huggingface.co/datasets/ArnieRamesh/CounterStrike-Dataset/resolve/main"
    states_url = f"{base}/labels/map={map_name}/match={match_id}/states.parquet"
    events_url = f"{base}/labels/map={map_name}/match={match_id}/events.parquet"
    demo_id = f"hf_ar_{map_name}_{match_id}"
    team_a, team_b, event_label = _parse_hltv_url_meta(hltv_url)
    step = max(1, int(round(64.0 / target_hz)))

    try:
        con = duckdb.connect()
        # Fetch events first (tiny ~130 KB)
        ev_df = con.execute(f"""
            SELECT tick, round_idx, event, player_id, attacker_id, assister_id,
                   weapon_id, headshot, through_smoke, attacker_blind, penetrated,
                   player_x, player_y, player_z, attacker_x, attacker_y, attacker_z
            FROM '{events_url}'
            WHERE event IN ('round_start','round_freeze_end','round_end','bomb_planted','player_death')
        """).fetchdf()

        # Fetch ~8 Hz ticks directly via DuckDB filter (compact ~1-2 MB in memory!)
        ticks_df = con.execute(f"""
            SELECT tick, round_idx, player_id, team_num,
                   pos_x, pos_y, pos_z, yaw, pitch,
                   health, player_alive, active_weapon_id,
                   vel_x, vel_y, duck_amount
            FROM '{states_url}'
            WHERE (tick % {step}) = 0
        """).fetchdf()

        # Exact kill-moment angles & team numbers joined from 64Hz states
        kills_raw = con.execute(f"""
            SELECT e.tick, e.round_idx,
                   e.attacker_id, e.player_id, e.assister_id,
                   e.weapon_id, e.headshot, e.through_smoke, e.attacker_blind, e.penetrated,
                   e.attacker_x, e.attacker_y, e.attacker_z,
                   e.player_x, e.player_y, e.player_z,
                   s_att.yaw AS att_yaw, s_att.pitch AS att_pitch, s_att.team_num AS att_team_num,
                   s_vic.yaw AS vic_yaw, s_vic.pitch AS vic_pitch, s_vic.team_num AS vic_team_num
            FROM '{events_url}' e
            LEFT JOIN '{states_url}' s_att
              ON e.tick = s_att.tick AND e.attacker_id = s_att.player_id
            LEFT JOIN '{states_url}' s_vic
              ON e.tick = s_vic.tick AND e.player_id = s_vic.player_id
            WHERE e.event = 'player_death'
              AND e.attacker_id IS NOT NULL
              AND e.player_id IS NOT NULL
              AND e.attacker_id != e.player_id
        """).fetchdf()

        if ticks_df.empty or kills_raw.empty:
            return False, None, f"[err] {map_name} {match_id}: empty states/kills"

        # Build round intervals (live_tick, end_tick, plant_tick) per round_idx
        round_meta: dict[int, dict[str, Optional[int]]] = {}
        for r_idx, grp in ev_df.groupby("round_idx"):
            ri = int(r_idx)
            fe = grp[grp["event"] == "round_freeze_end"]["tick"]
            rs = grp[grp["event"] == "round_start"]["tick"]
            re_ = grp[grp["event"] == "round_end"]["tick"]
            bp = grp[grp["event"] == "bomb_planted"]["tick"]
            live_t = int(fe.min()) if not fe.empty else (int(rs.min()) if not rs.empty else None)
            end_t = int(re_.min()) if not re_.empty else None
            plant_t = int(bp.min()) if not bp.empty else None
            if live_t is not None and end_t is not None and end_t > live_t:
                round_meta[ri] = {"live": live_t, "end": end_t, "plant": plant_t}

        if len(round_meta) < 8:
            return False, None, f"[err] {map_name} {match_id}: too few valid rounds ({len(round_meta)})"

        # Deterministic steamids & honest team-slot player labels consistent across halftime side switch
        match_offset = int(match_id[:6], 16) % 100000
        r0 = int(ticks_df["round_idx"].min())
        r0_teams = ticks_df[ticks_df["round_idx"] == r0].groupby("player_id")["team_num"].agg(lambda s: int(s.mode().iloc[0])).to_dict()
        ct_pids = sorted(pid for pid, tn in r0_teams.items() if tn == 3)
        t_pids = sorted(pid for pid, tn in r0_teams.items() if tn == 2)
        name_map: dict[int, str] = {}
        sid_map: dict[int, int] = {}
        for idx, pid in enumerate(ct_pids, 1):
            name_map[int(pid)] = f"{team_a} #{idx}"
            sid_map[int(pid)] = 76561199000000000 + match_offset * 100 + int(pid)
        for idx, pid in enumerate(t_pids, 1):
            name_map[int(pid)] = f"{team_b} #{idx}"
            sid_map[int(pid)] = 76561199000000000 + match_offset * 100 + int(pid)
        for pid in ticks_df["player_id"].unique():
            pi = int(pid)
            if pi not in name_map:
                name_map[pi] = f"Player {pi}"
                sid_map[pi] = 76561199000000000 + match_offset * 100 + pi

        # Annotate ticks with round_num (1-based), is_active_round, is_post_plant
        ticks_df = ticks_df[ticks_df["team_num"].isin([2, 3])].copy()
        ticks_df = ticks_df.dropna(subset=["pos_x", "pos_y", "pos_z", "yaw", "pitch"])
        live_arr = ticks_df["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("live", -1)).to_numpy(dtype=np.int64)
        end_arr = ticks_df["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("end", -1)).to_numpy(dtype=np.int64)
        plant_arr = ticks_df["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("plant") or -1).to_numpy(dtype=np.int64)
        tk_arr = ticks_df["tick"].to_numpy(dtype=np.int64)
        is_active = (live_arr >= 0) & (tk_arr >= live_arr) & (tk_arr <= end_arr)
        ticks_df = ticks_df[is_active].copy()
        tk_arr = tk_arr[is_active]
        plant_arr = plant_arr[is_active]
        is_post = (plant_arr >= 0) & (tk_arr >= plant_arr)

        if ticks_df.empty:
            return False, None, f"[err] {map_name} {match_id}: no active ticks"

        wep_names = ticks_df["active_weapon_id"].map(weapon_name_from_id)
        ticks_out = pd.DataFrame({
            "tick": ticks_df["tick"].astype(np.int32).to_numpy(),
            "round_num": (ticks_df["round_idx"].astype(np.int16) + 1).to_numpy(),
            "game_time": (ticks_df["tick"].astype(np.float32) / 64.0).to_numpy(),
            "steamid": ticks_df["player_id"].map(sid_map).astype(np.int64).to_numpy(),
            "name": ticks_df["player_id"].map(name_map).astype(str).to_numpy(),
            "team_name": np.where(ticks_df["team_num"].to_numpy() == 3, "CT", "T"),
            "X": ticks_df["pos_x"].astype(np.float32).to_numpy(),
            "Y": ticks_df["pos_y"].astype(np.float32).to_numpy(),
            "Z": ticks_df["pos_z"].astype(np.float32).to_numpy(),
            "yaw": ticks_df["yaw"].astype(np.float32).to_numpy(),
            "pitch": ticks_df["pitch"].astype(np.float32).to_numpy(),
            "health": ticks_df["health"].fillna(0).clip(0, 100).astype(np.int16).to_numpy(),
            "is_alive": (ticks_df["player_alive"].fillna(False).astype(bool) & (ticks_df["health"].fillna(0) > 0)).to_numpy(),
            "active_weapon_name": wep_names.to_numpy(),
            "weapon_class": wep_names.map(classify_weapon).to_numpy(),
            "velocity_X": ticks_df["vel_x"].fillna(0.0).astype(np.float32).to_numpy(),
            "velocity_Y": ticks_df["vel_y"].fillna(0.0).astype(np.float32).to_numpy(),
            "in_crouch": (ticks_df["duck_amount"].fillna(0.0) > 0.5).to_numpy(dtype=bool),
            "is_defusing": np.zeros(len(ticks_df), dtype=bool),
            "is_planting": np.zeros(len(ticks_df), dtype=bool),
            "is_active_round": np.ones(len(ticks_df), dtype=bool),
            "is_post_plant": is_post.astype(bool),
        })[TICKS_COLUMNS].sort_values(["round_num", "steamid", "tick"]).reset_index(drop=True)

        # Clean kills
        k = kills_raw.copy()
        k = k[k["att_team_num"].isin([2, 3]) & k["vic_team_num"].isin([2, 3])]
        k = k[k["att_team_num"] != k["vic_team_num"]]
        k = k.dropna(subset=["attacker_x", "attacker_y", "attacker_z", "att_yaw", "att_pitch", "player_x", "player_y", "player_z", "vic_yaw", "vic_pitch"])
        k_live = k["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("live", -1)).to_numpy(dtype=np.int64)
        k_end = k["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("end", -1)).to_numpy(dtype=np.int64)
        k_plant = k["round_idx"].map(lambda r: round_meta.get(int(r), {}).get("plant") or -1).to_numpy(dtype=np.int64)
        k_tk = k["tick"].to_numpy(dtype=np.int64)
        k_active = (k_live >= 0) & (k_tk >= k_live) & (k_tk <= k_end)
        k = k[k_active].copy()
        k_post = (k_plant[k_active] >= 0) & (k_tk[k_active] >= k_plant[k_active])

        if len(k) < 30:
            return False, None, f"[err] {map_name} {match_id}: too few valid kills ({len(k)})"

        as_raw = pd.to_numeric(k["assister_id"], errors="coerce")
        as_sid = as_raw.map(lambda x: sid_map.get(int(x)) if pd.notna(x) else pd.NA).astype("Int64")
        as_name = as_raw.map(lambda x: name_map.get(int(x)) if pd.notna(x) else pd.NA).astype("string")
        kwep = k["weapon_id"].map(weapon_name_from_id)

        kills_out = pd.DataFrame({
            "tick": k["tick"].astype(np.int32).to_numpy(),
            "round_num": (k["round_idx"].astype(np.int16) + 1).to_numpy(),
            "game_time": (k["tick"].astype(np.float32) / 64.0).to_numpy(),
            "is_post_plant": k_post.astype(bool),
            "attacker_steamid": k["attacker_id"].map(sid_map).astype(np.int64).to_numpy(),
            "attacker_name": k["attacker_id"].map(name_map).astype(str).to_numpy(),
            "attacker_team": np.where(k["att_team_num"].to_numpy() == 3, "CT", "T"),
            "attacker_X": k["attacker_x"].astype(np.float32).to_numpy(),
            "attacker_Y": k["attacker_y"].astype(np.float32).to_numpy(),
            "attacker_Z": k["attacker_z"].astype(np.float32).to_numpy(),
            "attacker_yaw": k["att_yaw"].astype(np.float32).to_numpy(),
            "attacker_pitch": k["att_pitch"].astype(np.float32).to_numpy(),
            "user_steamid": k["player_id"].map(sid_map).astype(np.int64).to_numpy(),
            "user_name": k["player_id"].map(name_map).astype(str).to_numpy(),
            "user_team": np.where(k["vic_team_num"].to_numpy() == 3, "CT", "T"),
            "user_X": k["player_x"].astype(np.float32).to_numpy(),
            "user_Y": k["player_y"].astype(np.float32).to_numpy(),
            "user_Z": k["player_z"].astype(np.float32).to_numpy(),
            "user_yaw": k["vic_yaw"].astype(np.float32).to_numpy(),
            "user_pitch": k["vic_pitch"].astype(np.float32).to_numpy(),
            "assister_steamid": as_sid.to_numpy(),
            "assister_name": as_name.to_numpy(),
            "weapon": kwep.to_numpy(),
            "weapon_class": kwep.map(classify_weapon).to_numpy(),
            "headshot": k["headshot"].fillna(False).astype(bool).to_numpy(),
            "throughsmoke": k["through_smoke"].fillna(False).astype(bool).to_numpy(),
            "penetrated": (pd.to_numeric(k["penetrated"], errors="coerce").fillna(0) > 0).to_numpy(dtype=bool),
            "attackerblind": k["attacker_blind"].fillna(False).astype(bool).to_numpy(),
            "assistedflash": np.zeros(len(k), dtype=bool),
        })[KILLS_COLUMNS]
        kills_out["assister_steamid"] = pd.array(as_sid.to_numpy(), dtype="Int64")
        kills_out["assister_name"] = pd.array(as_name.to_numpy(), dtype="string")
        kills_out = kills_out.sort_values(["round_num", "tick"]).reset_index(drop=True)

        if ticks_out[["X", "Y", "Z", "yaw", "pitch"]].isna().any().any():
            return False, None, f"[err] {map_name} {match_id}: NaN tick coords"

        out_dir = parsed_dir / demo_id
        out_dir.mkdir(parents=True, exist_ok=True)
        ticks_out.to_parquet(out_dir / "ticks.parquet", index=False, compression="zstd")
        kills_out.to_parquet(out_dir / "kills.parquet", index=False, compression="zstd")

        entry = {
            "demo_id": demo_id,
            "map_name": map_name,
            "source": "huggingface:ArnieRamesh/CounterStrike-Dataset",
            "match_label": f"{team_a} vs {team_b}",
            "team_a": team_a,
            "team_b": team_b,
            "event": event_label,
            "match_date": "2026-10-01",
            "ticks_path": f"data/parsed/{demo_id}/ticks.parquet",
            "kills_path": f"data/parsed/{demo_id}/kills.parquet",
            "total_kills": int(len(kills_out)),
            "total_rounds": int(len(round_meta)),
            "tickrate": 64,
        }
        update_manifest(entry, manifest_path=manifest_path)
        dt = time.time() - t0
        return True, entry, (
            f"[ok] {map_name:11s} | {entry['match_label']:32s} | "
            f"k={entry['total_kills']:3d} r={entry['total_rounds']:2d} | "
            f"parquet={dt:4.1f}s ({event_label[:26]})"
        )
    except Exception as exc:
        return False, None, f"[err] {map_name} {match_id}: {exc}"


def fetch_arnieramesh_maps(
    maps: list[str],
    per_map: int,
    parsed_dir: Path,
    manifest_path: Path,
    target_hz: float = 8.0,
    workers: int = 3,
) -> tuple[int, int]:
    """Fetch standardized Parquet matches from ArnieRamesh/CounterStrike-Dataset (great for de_cache!)."""
    existing_ids, existing_counts = get_existing_demo_ids(manifest_path)
    base = "https://huggingface.co/datasets/ArnieRamesh/CounterStrike-Dataset/resolve/main"
    con = duckdb.connect()
    tier_keywords = ("esl-pro-league", "stake-ranked", "g2-", "natus-vincere", "furia-", "faze-", "astralis-", "fnatic-", "ninjas-in-pyjamas", "eternal-fire", "bcgame", "nrg", "b8-", "wildcard", "betboom", "rog-journey", "roman-imperium")
    added = 0
    errors = 0

    for m in maps:
        need = max(0, per_map - existing_counts.get(m, 0))
        if need == 0:
            continue
        _log(f"[arnieramesh] Listing {m} matches (need {need}) ...")
        df = con.execute(f"""
            SELECT match_id, num_rounds, hltv_url
            FROM '{base}/metadata/matches.parquet'
            WHERE map = '{m}' AND num_rounds >= 12
        """).fetchdf()
        if df.empty:
            _log(f"[arnieramesh] No matches found for {m}")
            continue

        # Prioritize top-tier events & teams
        def _rank(row: pd.Series) -> tuple[int, int, str]:
            u = str(row["hltv_url"]).lower()
            score = sum(1 for kw in tier_keywords if kw in u)
            return (-score, -int(row["num_rounds"]), str(row["match_id"]))

        rows = [row for _, row in df.iterrows() if f"hf_ar_{m}_{row['match_id']}" not in existing_ids]
        rows.sort(key=_rank)
        cands = rows[:need + 5]
        done_m = existing_counts.get(m, 0)
        lock = threading.Lock()

        def _worker(r: pd.Series) -> tuple[bool, Optional[dict[str, Any]], str]:
            nonlocal done_m
            with lock:
                if done_m >= per_map:
                    return False, None, "[skip]"
            ok, entry, msg = _ingest_arnieramesh_match(
                m, str(r["match_id"]), str(r["hltv_url"]), parsed_dir, manifest_path, target_hz
            )
            if ok:
                with lock:
                    done_m += 1
            return ok, entry, msg

        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futs = [pool.submit(_worker, r) for r in cands]
            for fut in as_completed(futs):
                ok, _, msg = fut.result()
                if msg == "[skip]":
                    continue
                _log(msg)
                if ok:
                    added += 1
                else:
                    errors += 1
    return added, errors


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch & parse real pro CS2 matches from public Hugging Face datasets.")
    ap.add_argument("--per-map", type=int, default=20, help="Target number of demos per map (default: 20)")
    ap.add_argument(
        "--maps",
        type=str,
        default=",".join(PRIMARY_ACTIVE_DUTY_MAPS),
        help="Comma-separated list of target maps",
    )
    ap.add_argument("--workers", type=int, default=3, help="Concurrent download+parse workers (default: 3)")
    ap.add_argument("--hz", type=float, default=8.0, help="Tick sampling rate in Hz (default: 8.0)")
    ap.add_argument("--keep-raw", action="store_true", help="Keep downloaded .dem files under data/raw_demos/_staging")
    ap.add_argument("--arnieramesh-only", action="store_true", help="Fetch only from ArnieRamesh/CounterStrike-Dataset (parquet)")
    ap.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
    ap.add_argument("--parsed-dir", type=Path, default=PARSED_DIR)
    ap.add_argument("--dry-run", action="store_true", help="List planned demos without downloading")
    args = ap.parse_args()

    target_maps = [m.strip().lower() for m in args.maps.split(",") if m.strip()]
    existing_ids, existing_counts = get_existing_demo_ids(args.manifest)
    _log(f"[start] Target={args.per_map}/map | maps={target_maps} | existing={existing_counts}")

    if args.arnieramesh_only:
        added, errors = fetch_arnieramesh_maps(target_maps, args.per_map, args.parsed_dir, args.manifest, args.hz, args.workers)
        final_ids, final_counts = get_existing_demo_ids(args.manifest)
        _log(f"\n[summary] ArnieRamesh added={added} errors={errors} total_demos={len(final_ids)}")
        for m in target_maps:
            _log(f"  {m:12s}: {final_counts.get(m, 0):2d} / {args.per_map}")
        return 0 if added > 0 or len(final_ids) > 0 else 1

    # Always pull de_cache from ArnieRamesh if requested & under target
    if not args.dry_run and "de_cache" in target_maps and existing_counts.get("de_cache", 0) < args.per_map:
        fetch_arnieramesh_maps(["de_cache"], args.per_map, args.parsed_dir, args.manifest, args.hz, args.workers)
        existing_ids, existing_counts = get_existing_demo_ids(args.manifest)

    plan = build_candidate_plan(target_maps, args.per_map, existing_ids, existing_counts)
    if not plan:
        _log("[done] Nothing left to download (all available demos already fetched).")
        return 0

    if args.dry_run:
        by_m: dict[str, int] = {}
        for item in plan:
            by_m[item.map_name] = by_m.get(item.map_name, 0) + 1
        _log(f"[dry-run] Planned candidates (with backup buffer): {by_m}")
        for item in plan[:25]:
            _log(f"  {item.map_name:11s} p={item.priority:3d} {item.repo_id}/{item.filename} ({item.team_a} vs {item.team_b})")
        return 0

    staging_root = RAW_DEMOS_DIR / "_staging"
    staging_root.mkdir(parents=True, exist_ok=True)

    # Track per-map completions strictly capped at args.per_map
    completed_counts = dict(existing_counts)
    count_lock = threading.Lock()
    total_ok = 0
    total_err = 0
    t_start = time.time()

    def _run_if_needed(item: RemoteDemo) -> tuple[bool, Optional[dict[str, Any]], str]:
        with count_lock:
            if completed_counts.get(item.map_name, 0) >= args.per_map:
                return False, None, f"[skip] {item.map_name} already hit target {args.per_map}"
        ok, entry, msg = _download_and_parse(
            item=item,
            tmp_root=staging_root,
            parsed_dir=args.parsed_dir,
            manifest_path=args.manifest,
            target_hz=args.hz,
            keep_raw=args.keep_raw,
        )
        if ok and entry is not None:
            with count_lock:
                completed_counts[entry["map_name"]] = completed_counts.get(entry["map_name"], 0) + 1
        return ok, entry, msg

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
        futures = [pool.submit(_run_if_needed, item) for item in plan]
        for fut in as_completed(futures):
            ok, entry, msg = fut.result()
            if msg.startswith("[skip]"):
                continue
            _log(msg)
            if ok:
                total_ok += 1
            else:
                total_err += 1

    # Remove empty staging dir
    if not args.keep_raw:
        try:
            staging_root.rmdir()
        except Exception:
            pass

    elapsed = time.time() - t_start
    final_ids, final_counts = get_existing_demo_ids(args.manifest)
    _log(f"\n[summary] Done in {elapsed:.1f}s | added={total_ok} errors={total_err} total_demos={len(final_ids)}")
    for m in target_maps:
        _log(f"  {m:12s}: {final_counts.get(m, 0):2d} / {args.per_map}")

    return 0 if total_ok > 0 or len(final_ids) > 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
