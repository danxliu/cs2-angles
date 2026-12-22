"""Render first-person CS2 screenshots for all duels in the static export.

Reads unique duel IDs from web/public/data/*/*/*.json, resolves each holder's
3D pose (X, Y, Z, yaw, pitch, crouch, active weapon) from the parsed
duels/ticks Parquet tables, and invokes cs2shot.exe batch to render WebP
screenshots into web/public/screenshots/<map_name>/<duel_id>.webp.

ticks.parquet is sampled every few ticks (typically every 8) and the duel row's
kill tick is often not a sampled tick. For each duel holder we therefore look
up the holder's own sorted tick series and use the last sampled tick at or
before the kill tick where ``is_alive`` is true. This is also required for
victim duels: at the exact death tick the victim is already dead with an empty
``active_weapon_name``, so stepping back recovers their last held weapon,
pitch, and stance.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import subprocess
import sys
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
STATIC_DATA_DIR = PROJECT_ROOT / "web" / "public" / "data"
DEFAULT_OUT_DIR = PROJECT_ROOT / "web" / "public" / "screenshots"
DEFAULT_CS2SHOT = Path(r"c:\dev\cs2-screenshot\dist\cs2shot.exe")

# Weapons supported by Cs2Shot DefaultWeaponAppearanceProvider
# (src/Cs2Shot.Core/Abstractions/IWeaponAppearanceProvider.cs WeaponModelMap).
SUPPORTED_VIEWMODELS = {
    "weapon_ak47",
    "weapon_aug",
    "weapon_m4a1",
    "weapon_m4a1_silencer",
    "weapon_awp",
    "weapon_ssg08",
    "weapon_g3sg1",
    "weapon_scar20",
    "weapon_sg556",
    "weapon_deagle",
    "weapon_usp_silencer",
    "weapon_glock",
    "weapon_p250",
    "weapon_hkp2000",
    "weapon_fiveseven",
    "weapon_elite",
    "weapon_cz75a",
    "weapon_revolver",
    "weapon_taser",
    "weapon_tec9",
    "weapon_mp9",
    "weapon_mp7",
    "weapon_mp5sd",
    "weapon_mac10",
    "weapon_ump45",
    "weapon_p90",
    "weapon_bizon",
    "weapon_m249",
    "weapon_negev",
    "weapon_mag7",
    "weapon_nova",
    "weapon_sawedoff",
    "weapon_xm1014",
    "weapon_galilar",
    "weapon_famas",
    "weapon_smokegrenade",
    "weapon_flashbang",
    "weapon_hegrenade",
    "weapon_molotov",
    "weapon_incgrenade",
    "weapon_decoy",
    "weapon_c4",
    "weapon_knife",
    "weapon_knife_t",
}

WEAPON_NAME_MAP = {
    "ak-47": "weapon_ak47",
    "ak47": "weapon_ak47",
    "aug": "weapon_aug",
    "m4a4": "weapon_m4a1",
    "m4a1": "weapon_m4a1",
    "m4a1-s": "weapon_m4a1_silencer",
    "m4a1_silencer": "weapon_m4a1_silencer",
    "awp": "weapon_awp",
    "ssg 08": "weapon_ssg08",
    "ssg08": "weapon_ssg08",
    "g3sg1": "weapon_g3sg1",
    "scar-20": "weapon_scar20",
    "scar20": "weapon_scar20",
    "sg 553": "weapon_sg556",
    "sg553": "weapon_sg556",
    "sg556": "weapon_sg556",
    "desert eagle": "weapon_deagle",
    "deagle": "weapon_deagle",
    "usp-s": "weapon_usp_silencer",
    "usp_silencer": "weapon_usp_silencer",
    "glock-18": "weapon_glock",
    "glock": "weapon_glock",
    "p250": "weapon_p250",
    "p2000": "weapon_hkp2000",
    "hkp2000": "weapon_hkp2000",
    "five-seven": "weapon_fiveseven",
    "fiveseven": "weapon_fiveseven",
    "dual berettas": "weapon_elite",
    "dualberettas": "weapon_elite",
    "elite": "weapon_elite",
    "cz75-auto": "weapon_cz75a",
    "cz75a": "weapon_cz75a",
    "cz75": "weapon_cz75a",
    "r8 revolver": "weapon_revolver",
    "revolver": "weapon_revolver",
    "zeus x27": "weapon_taser",
    "zeus": "weapon_taser",
    "taser": "weapon_taser",
    "tec-9": "weapon_tec9",
    "tec9": "weapon_tec9",
    "mp9": "weapon_mp9",
    "mp7": "weapon_mp7",
    "mp5-sd": "weapon_mp5sd",
    "mp5sd": "weapon_mp5sd",
    "mac-10": "weapon_mac10",
    "mac10": "weapon_mac10",
    "ump-45": "weapon_ump45",
    "ump45": "weapon_ump45",
    "p90": "weapon_p90",
    "pp-bizon": "weapon_bizon",
    "bizon": "weapon_bizon",
    "m249": "weapon_m249",
    "negev": "weapon_negev",
    "mag-7": "weapon_mag7",
    "mag7": "weapon_mag7",
    "nova": "weapon_nova",
    "sawed-off": "weapon_sawedoff",
    "sawedoff": "weapon_sawedoff",
    "xm1014": "weapon_xm1014",
    "galil ar": "weapon_galilar",
    "galilar": "weapon_galilar",
    "famas": "weapon_famas",
    "smoke grenade": "weapon_smokegrenade",
    "smokegrenade": "weapon_smokegrenade",
    "flashbang": "weapon_flashbang",
    "flash grenade": "weapon_flashbang",
    "he grenade": "weapon_hegrenade",
    "high explosive grenade": "weapon_hegrenade",
    "hegrenade": "weapon_hegrenade",
    "molotov": "weapon_molotov",
    "incendiary grenade": "weapon_incgrenade",
    "incgrenade": "weapon_incgrenade",
    "decoy grenade": "weapon_decoy",
    "decoy": "weapon_decoy",
    "c4 explosive": "weapon_c4",
    "c4": "weapon_c4",
}

KNIFE_KEYWORDS = (
    "knife",
    "karambit",
    "bayonet",
    "m9",
    "talon",
    "stiletto",
    "butterfly",
    "skeleton",
    "ursus",
    "nomad",
    "paracord",
    "survival",
    "navaja",
    "falchion",
    "bowie",
    "huntsman",
    "gut",
    "flip",
    "shadow daggers",
    "daggers",
    "kukri",
    "classic",
)

SCOPED_RIFLES = {"weapon_awp", "weapon_ssg08"}

# The packaged dist/cs2shot.exe predates some newer entries in the tool source's
# WeaponModelMap and rejects these IDs ("Unknown default weapon item"). Use
# stable same-class proxies supported by that executable instead of leaving the
# player without a viewmodel.
WEAPON_PROXY_FALLBACKS: dict[str, str | dict[str, str]] = {
    "weapon_aug": "weapon_m4a1",
    "weapon_cz75a": {"CT": "weapon_p250", "T": "weapon_tec9"},
    "weapon_elite": {"CT": "weapon_p250", "T": "weapon_glock"},
    "weapon_hkp2000": {"CT": "weapon_usp_silencer", "T": "weapon_glock"},
    "weapon_mag7": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_mp5sd": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_mp7": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_nova": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_revolver": "weapon_deagle",
    "weapon_sawedoff": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_ump45": {"CT": "weapon_mp9", "T": "weapon_mac10"},
    "weapon_xm1014": {"CT": "weapon_mp9", "T": "weapon_mac10"},
}


def resolve_weapon_proxy(item: str, team: str) -> str | None:
    proxy = WEAPON_PROXY_FALLBACKS.get(item)
    if proxy is None:
        return None
    if isinstance(proxy, str):
        return proxy
    return proxy.get(team.upper()) or proxy.get("CT")

# ticks.parquet is sampled roughly every 8 ticks. Accept an alive sample at or
# before the kill tick within this many ticks; if none exists, accept the
# nearest alive sample (including slightly after the kill tick) within the
# tighter tolerance. Otherwise fall back to geometric aim and warn.
MAX_ALIVE_TICK_GAP = 64
NEAREST_ALIVE_TOLERANCE = 32
TICK_LOOKBACK = max(MAX_ALIVE_TICK_GAP, NEAREST_ALIVE_TOLERANCE)

# Eye heights used by cs2shot for Feet-origin cameras, used only for the
# geometric aim pitch fallback when no usable tick sample exists.
STANDING_EYE_HEIGHT = 64.0
CROUCHING_EYE_HEIGHT = 46.0


def team_knife(team: str) -> str:
    return "weapon_knife" if team.upper() == "CT" else "weapon_knife_t"


def _match_viewmodel_item(raw_name: str | None, team: str) -> tuple[str, str | None]:
    """Return (cs2shot item, warning). Empty input resolves to "none"."""
    if not raw_name:
        return "none", None
    s = raw_name.strip().lower()
    if not s:
        return "none", None
    if s in WEAPON_NAME_MAP:
        return WEAPON_NAME_MAP[s], None
    if any(keyword in s for keyword in KNIFE_KEYWORDS):
        return team_knife(team), None
    if s in SUPPORTED_VIEWMODELS:
        return s, None
    if f"weapon_{s}" in SUPPORTED_VIEWMODELS:
        return f"weapon_{s}", None
    fallback = team_knife(team)
    return fallback, f"unsupported weapon '{raw_name.strip()}' -> fallback {fallback}"


def normalize_viewmodel_item(raw_name: str | None, team: str) -> str:
    return _match_viewmodel_item(raw_name, team)[0]


def collect_static_duels() -> dict[str, set[str]]:
    """Return {map_name: set_of_duel_ids} across all static JSON bundles."""
    by_map: dict[str, set[str]] = defaultdict(set)
    for jp in sorted(STATIC_DATA_DIR.glob("*/*/*.json")):
        data = json.loads(jp.read_text(encoding="utf-8"))
        map_name = data["map_name"]
        for pos_list in data.get("positions", {}).values():
            for pos in pos_list:
                for d in pos.get("duels_list", []):
                    did = d.get("id")
                    if did:
                        by_map[map_name].add(did)
    return by_map


def resolve_alive_sample(
    series_entry: tuple[list[int], list[tuple[int, Any, bool, str | None]]] | None,
    kill_tick: int,
) -> tuple[tuple[int, Any, bool, str | None] | None, int | None, str]:
    """Pick the holder's alive sample nearest to (but preferably at/before) kill_tick.

    Returns (sample, tick_delta_abs, reason) where reason is one of
    "before", "nearest", "too_far", or "missing". ``sample`` is
    (tick, pitch, in_crouch, active_weapon_name).
    """
    if not series_entry:
        return None, None, "missing"
    ticks, records = series_entry
    if not ticks:
        return None, None, "missing"

    idx = bisect.bisect_right(ticks, kill_tick) - 1
    if idx >= 0:
        gap = kill_tick - ticks[idx]
        if gap <= MAX_ALIVE_TICK_GAP:
            return records[idx], gap, "before"

    candidates: list[int] = []
    if idx >= 0:
        candidates.append(idx)
    if idx + 1 < len(ticks):
        candidates.append(idx + 1)
    if not candidates:
        return None, None, "missing"

    best = min(candidates, key=lambda i: abs(ticks[i] - kill_tick))
    gap = abs(ticks[best] - kill_tick)
    if gap <= NEAREST_ALIVE_TOLERANCE:
        return records[best], gap, "nearest"
    return None, gap, "too_far"


def geometric_aim_pitch(
    holder_xyz: tuple[float, float, float],
    enemy_xyz: tuple[float, float, float],
    holder_crouching: bool,
    enemy_crouching: bool = False,
) -> float:
    """Pitch (CS2 convention: positive looks down) from holder eyes to enemy eyes."""
    hx, hy, hz = (float(v) for v in holder_xyz)
    ex, ey, ez = (float(v) for v in enemy_xyz)
    dist = math.hypot(ex - hx, ey - hy)
    if dist < 1e-6:
        return 0.0
    holder_eye = hz + (CROUCHING_EYE_HEIGHT if holder_crouching else STANDING_EYE_HEIGHT)
    enemy_eye = ez + (CROUCHING_EYE_HEIGHT if enemy_crouching else STANDING_EYE_HEIGHT)
    return -math.degrees(math.atan2(enemy_eye - holder_eye, dist))


def build_requests(
    by_map: dict[str, set[str]],
    out_dir: Path,
    width: int,
    height: int,
    quality: int,
    overwrite: bool,
) -> tuple[list[dict[str, Any]], int]:
    requests: list[dict[str, Any]] = []
    skipped = 0

    stats: Counter[str] = Counter()
    unsupported_weapons: Counter[tuple[str, str]] = Counter()
    missing_tick_examples: list[str] = []
    too_far_tick_examples: list[str] = []
    nearest_tick_examples: list[str] = []
    pitch_fallback_examples: list[str] = []
    missing_ticks_demos: list[str] = []

    for map_name, duel_ids in sorted(by_map.items()):
        duel_pq = DATA_DIR / "cache" / "holds" / f"{map_name}_r65.0_w2.5_duels.parquet"
        if not duel_pq.exists():
            print(f"[warn] Missing duels parquet for {map_name}: {duel_pq}", file=sys.stderr)
            continue

        # Filter to duels that still need rendering
        pending_by_kill_id: dict[str, list[str]] = defaultdict(list)
        for did in sorted(duel_ids):
            rel_out = Path(map_name) / f"{did}.webp"
            if not overwrite and (out_dir / rel_out).exists():
                skipped += 1
                continue
            kill_id = did.rsplit("_", 1)[0]
            pending_by_kill_id[kill_id].append(did)

        if not pending_by_kill_id:
            continue

        cols = [
            "kill_id", "demo_id", "tick", "weapon",
            "attacker_steamid", "attacker_team", "attacker_X", "attacker_Y", "attacker_Z", "attacker_yaw",
            "user_steamid", "user_team", "user_X", "user_Y", "user_Z", "user_yaw",
        ]
        table = pq.read_table(duel_pq, columns=cols)
        rows_by_kill: dict[str, dict[str, Any]] = {}
        for row in table.to_pylist():
            kid = row["kill_id"]
            if kid in pending_by_kill_id:
                rows_by_kill[kid] = row

        duels_by_demo: dict[str, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)
        for kid, dids in pending_by_kill_id.items():
            row = rows_by_kill.get(kid)
            if not row:
                stats["missing_duel_row"] += len(dids)
                continue
            for did in dids:
                duels_by_demo[str(row["demo_id"])].append((kid, did, row))

        for demo_id, items in duels_by_demo.items():
            needed_sids: set[int] = set()
            kill_ticks: list[int] = []
            for _kid, did, row in items:
                is_att = did.endswith("_att")
                sid = int(row["attacker_steamid"] if is_att else row["user_steamid"])
                needed_sids.add(sid)
                kill_ticks.append(int(row["tick"]))

            min_tick = min(kill_ticks)
            max_tick = max(kill_ticks)

            # Per-(demo, steamid) sorted alive-tick series for holders only.
            alive_series: dict[int, tuple[list[int], list[tuple[int, Any, bool, str | None]]]] = {}
            ticks_pq = DATA_DIR / "parsed" / demo_id / "ticks.parquet"
            if ticks_pq.exists():
                tt = pq.read_table(
                    ticks_pq,
                    columns=["tick", "steamid", "is_alive", "pitch", "in_crouch", "active_weapon_name"],
                    filters=[
                        ("steamid", "in", sorted(needed_sids)),
                        ("tick", ">=", min_tick - TICK_LOOKBACK),
                        ("tick", "<=", max_tick + NEAREST_ALIVE_TOLERANCE),
                    ],
                )
                by_sid: dict[int, list[tuple[int, Any, bool, str | None]]] = defaultdict(list)
                for tk, sd, alive, p, crouch, active_wep in zip(
                    tt["tick"].to_pylist(),
                    tt["steamid"].to_pylist(),
                    tt["is_alive"].to_pylist(),
                    tt["pitch"].to_pylist(),
                    tt["in_crouch"].to_pylist(),
                    tt["active_weapon_name"].to_pylist(),
                ):
                    if not alive:
                        continue
                    sid = int(sd)
                    if sid not in needed_sids:
                        continue
                    by_sid[sid].append((int(tk), p, bool(crouch), active_wep))
                for sid, records in by_sid.items():
                    records.sort(key=lambda r: r[0])
                    alive_series[sid] = ([r[0] for r in records], records)
            else:
                stats["missing_ticks_parquet"] += len(items)
                if len(missing_ticks_demos) < 20:
                    missing_ticks_demos.append(demo_id)

            for _kid, did, row in items:
                is_att = did.endswith("_att")
                tick = int(row["tick"])
                if is_att:
                    sid = int(row["attacker_steamid"])
                    team = str(row["attacker_team"] or "CT")
                    x, y, z, yaw = row["attacker_X"], row["attacker_Y"], row["attacker_Z"], row["attacker_yaw"]
                    enemy_xyz = (row["user_X"], row["user_Y"], row["user_Z"])
                else:
                    sid = int(row["user_steamid"])
                    team = str(row["user_team"] or "CT")
                    x, y, z, yaw = row["user_X"], row["user_Y"], row["user_Z"], row["user_yaw"]
                    enemy_xyz = (row["attacker_X"], row["attacker_Y"], row["attacker_Z"])

                sample, gap, reason = resolve_alive_sample(alive_series.get(sid), tick)
                if sample is None:
                    in_crouch = False
                    sample_pitch: Any = None
                    active_wep: str | None = None
                    stats[f"tick_{reason}"] += 1
                    if reason == "too_far":
                        if len(too_far_tick_examples) < 20:
                            too_far_tick_examples.append(
                                f"{map_name}/{did} (demo={demo_id}, tick={tick}, last_alive_gap={gap})"
                            )
                    elif len(missing_tick_examples) < 20:
                        missing_tick_examples.append(
                            f"{map_name}/{did} (demo={demo_id}, tick={tick}, sid={sid})"
                        )
                else:
                    sample_tick, sample_pitch, in_crouch, active_wep = sample
                    stats["tick_resolved"] += 1
                    if reason == "nearest":
                        stats["tick_nearest_alive"] += 1
                        if len(nearest_tick_examples) < 20:
                            nearest_tick_examples.append(
                                f"{map_name}/{did} (sample_tick={sample_tick}, kill_tick={tick}, delta={gap})"
                            )
                    if sample_pitch is None or not math.isfinite(float(sample_pitch)):
                        sample_pitch = None

                if sample_pitch is None:
                    try:
                        pitch = geometric_aim_pitch((x, y, z), enemy_xyz, in_crouch)
                    except (TypeError, ValueError):
                        pitch = 0.0
                    stats["pitch_geometric_fallback"] += 1
                    if len(pitch_fallback_examples) < 20:
                        pitch_fallback_examples.append(
                            f"{map_name}/{did} (tick={tick}, pitch={pitch:.2f}, reason={reason})"
                        )
                else:
                    pitch = float(sample_pitch)

                if is_att:
                    wep_raw = active_wep if (active_wep and active_wep.strip()) else row["weapon"]
                else:
                    # Never use row["weapon"] for victims: that is the killer's weapon.
                    wep_raw = active_wep if (active_wep and active_wep.strip()) else None

                item, wep_warning = _match_viewmodel_item(wep_raw, team)
                if item == "none":
                    item = team_knife(team)
                    stats["weapon_empty_fallback"] += 1
                    unsupported_weapons[("<empty>", item)] += 1
                elif wep_warning:
                    stats["weapon_fallback"] += 1
                    unsupported_weapons[(str(wep_raw).strip(), item)] += 1
                else:
                    proxy = resolve_weapon_proxy(item, team)
                    if proxy is not None:
                        stats["weapon_proxy"] += 1
                        unsupported_weapons[(f"{item} (proxy)", proxy)] += 1
                        item = proxy

                requests.append({
                    "Map": map_name,
                    "Camera": {
                        "Position": {"X": float(x), "Y": float(y), "Z": float(z)},
                        "Origin": "Feet",
                        "Stance": "Crouching" if in_crouch else "Standing",
                        "Pitch": pitch,
                        "Yaw": float(yaw),
                        "Roll": 0.0,
                    },
                    "Viewmodel": {
                        "Item": item,
                        "Team": "Ct" if team.upper() == "CT" else "T",
                        # Approximation: ticks.parquet has no zoom state and no raw
                        # demos exist. Scoped rifles stay zoomed so cs2shot draws the
                        # scope overlay and hides the viewmodel/arms (no "gun in scope").
                        "ZoomLevel": 1 if item in SCOPED_RIFLES else 0,
                    },
                    "Layers": {
                        "ShowViewmodel": True,
                        "ShowCrosshair": True,
                        "ShowHud": False,
                    },
                    "Output": {
                        "Path": f"{map_name}/{did}.webp",
                        "Width": width,
                        "Height": height,
                        "Format": "Webp",
                        "Quality": quality,
                    },
                })

    # Sort by (Map, Viewmodel.Item) to keep each map warm and minimize viewmodel reloads
    requests.sort(key=lambda r: (r["Map"], r["Viewmodel"]["Item"]))

    if stats["tick_nearest_alive"]:
        print(
            f"[warn] {stats['tick_nearest_alive']} request(s) used nearest alive tick outside "
            f"at/before window (tolerance {NEAREST_ALIVE_TOLERANCE}): "
            + "; ".join(nearest_tick_examples),
            file=sys.stderr,
        )
    if stats["tick_too_far"] or stats["tick_missing"]:
        print(
            f"[warn] {stats['tick_too_far'] + stats['tick_missing']} request(s) had no usable alive "
            f"tick sample (max gap {MAX_ALIVE_TICK_GAP}); used geometric aim pitch fallback. "
            + "; ".join(too_far_tick_examples + missing_tick_examples),
            file=sys.stderr,
        )
    if stats["missing_ticks_parquet"]:
        print(
            f"[warn] {stats['missing_ticks_parquet']} request(s) had missing ticks.parquet "
            f"(demos: {', '.join(missing_ticks_demos)}).",
            file=sys.stderr,
        )
    if stats["missing_duel_row"]:
        print(
            f"[warn] {stats['missing_duel_row']} request(s) had no matching duel row in parquet.",
            file=sys.stderr,
        )
    if stats["pitch_geometric_fallback"]:
        print(
            f"[warn] {stats['pitch_geometric_fallback']} request(s) used geometric aim pitch fallback: "
            + "; ".join(pitch_fallback_examples),
            file=sys.stderr,
        )
    if stats["weapon_empty_fallback"]:
        print(
            f"[warn] {stats['weapon_empty_fallback']} request(s) had no active weapon; used team knife fallback.",
            file=sys.stderr,
        )
    if stats["weapon_proxy"]:
        print(
            f"[warn] {stats['weapon_proxy']} request(s) used proxy viewmodels not supported by this cs2shot build.",
            file=sys.stderr,
        )
    for (raw, item), count in unsupported_weapons.most_common():
        print(
            f"[warn] weapon '{raw}' unresolved/unsupported -> fallback {item} ({count} request(s))",
            file=sys.stderr,
        )
    if requests:
        print(
            f"[info] Tick resolution: {stats['tick_resolved']} from alive sample "
            f"({stats['tick_nearest_alive']} nearest), {stats['tick_too_far'] + stats['tick_missing']} fallback.",
            file=sys.stderr,
        )

    return requests, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description="Render CS2 duel screenshots via cs2shot batch.")
    parser.add_argument("--cs2shot", type=Path, default=DEFAULT_CS2SHOT)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--width", type=int, default=1280)
    parser.add_argument("--height", type=int, default=720)
    parser.add_argument("--quality", type=int, default=85)
    parser.add_argument("--overwrite", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="Optional limit for testing")
    args = parser.parse_args()

    if not args.cs2shot.exists():
        print(f"cs2shot.exe not found at {args.cs2shot}", file=sys.stderr)
        return 1

    t0 = time.time()
    by_map = collect_static_duels()
    total_unique = sum(len(v) for v in by_map.values())
    print(f"Found {total_unique} unique duels across {len(by_map)} maps.")

    requests, skipped = build_requests(
        by_map,
        args.out_dir,
        width=args.width,
        height=args.height,
        quality=args.quality,
        overwrite=args.overwrite,
    )
    if args.limit > 0:
        requests = requests[: args.limit]

    print(f"Prepared {len(requests)} render requests (skipped {skipped} existing) in {time.time() - t0:.1f}s.")
    if not requests:
        return 0

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for map_name in by_map:
        (args.out_dir / map_name).mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False, encoding="utf-8") as tf:
        for req in requests:
            tf.write(json.dumps(req) + "\n")
        jsonl_path = Path(tf.name)

    try:
        cmd = [str(args.cs2shot), "batch", "-i", str(jsonl_path), "-o", str(args.out_dir)]
        print("Running:", " ".join(cmd))
        proc = subprocess.run(cmd, check=False)
        print(f"Finished in {time.time() - t0:.1f}s (exit code {proc.returncode}).")
        return proc.returncode
    finally:
        jsonl_path.unlink(missing_ok=True)


if __name__ == "__main__":
    raise SystemExit(main())
