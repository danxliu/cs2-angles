"""Unit tests for Bayesian heatmap generation and Top-20 angle clustering."""

from __future__ import annotations

import base64
import io
import math
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from PIL import Image

from app.analytics import AnalysisFilters, analyze_map, bayesian_win_rate, canonicalize_weapon
from app.coords import MapLayer, MapOverview, load_maps_meta
from app.hold_detector import angular_diff_deg


def _make_nuke_overview() -> MapOverview:
    return MapOverview(
        name="de_nuke",
        display_name="Nuke",
        pos_x=-3453.0,
        pos_y=2887.0,
        scale=7.0,
        size=1024,
        image="/maps/de_nuke_bw.png",
        layers=[
            MapLayer(id="upper", label="Upper", image="/maps/de_nuke_bw.png", z_min=-495.0, z_max=None),
            MapLayer(id="lower", label="Lower", image="/maps/de_nuke_lower_bw.png", z_min=None, z_max=-495.0),
        ],
    )


def _decode_data_url(url: str) -> Image.Image:
    assert url.startswith("data:image/png;base64,")
    raw = base64.b64decode(url.split(",", 1)[1])
    return Image.open(io.BytesIO(raw))


def _make_synthetic_duels() -> tuple[pd.DataFrame, pd.DataFrame]:
    """Create 3 distinct angle clusters + 1 tiny 1-0 noise point + 1 lower-layer cluster."""
    duel_rows = []
    tick_rows = []

    def add_cluster(
        prefix: str,
        x: float,
        y: float,
        z: float,
        yaw: float,
        wins: int,
        losses: int,
        layer: str,
        side: str = "CT",
    ) -> None:
        total = wins + losses
        rad = math.radians(yaw)
        ex = x + 400.0 * math.cos(rad)
        ey = y + 400.0 * math.sin(rad)
        enemy_yaw = ((yaw + 180.0 + 180.0) % 360.0) - 180.0
        for i in range(total):
            won = i < wins
            if won:
                duel_rows.append(
                    {
                        "kill_id": f"{prefix}_{i}",
                        "demo_id": "d1",
                        "match_label": "Vitality vs NAVI",
                        "match_date": "2026-04-01",
                        "round_num": i + 1,
                        "tick": 100 + i * 10,
                        "game_time": 10.0 + i,
                        "phase": "pre_plant",
                        "weapon": "m4a1_silencer",
                        "weapon_class": "rifle",
                        "headshot": i % 2 == 0,
                        "throughsmoke": False,
                        "penetrated": False,
                        "attackerblind": False,
                        "attacker_steamid": 1,
                        "attacker_name": "ZywOo",
                        "attacker_team": side,
                        "attacker_X": x,
                        "attacker_Y": y,
                        "attacker_Z": z,
                        "attacker_yaw": yaw,
                        "is_attacker_holding": True,
                        "attacker_anchor_X": x + (i % 3) * 4.0,
                        "attacker_anchor_Y": y,
                        "attacker_anchor_Z": z,
                        "attacker_anchor_yaw": yaw,
                        "attacker_hold_duration_s": 3.2,
                        "attacker_layer": layer,
                        "user_steamid": 2,
                        "user_name": "b1t",
                        "user_team": "T" if side == "CT" else "CT",
                        "user_X": ex,
                        "user_Y": ey,
                        "user_Z": z,
                        "user_yaw": enemy_yaw,
                        "is_victim_holding": False,
                        "victim_anchor_X": float("nan"),
                        "victim_anchor_Y": float("nan"),
                        "victim_anchor_Z": float("nan"),
                        "victim_anchor_yaw": float("nan"),
                        "victim_hold_duration_s": 0.0,
                        "victim_layer": layer,
                        "assister_steamid": None,
                        "assister_name": None,
                        "assister_team": "",
                        "is_assister_holding": False,
                        "assister_anchor_X": float("nan"),
                        "assister_anchor_Y": float("nan"),
                        "assister_anchor_Z": float("nan"),
                        "assister_anchor_yaw": float("nan"),
                        "assister_hold_duration_s": 0.0,
                        "assister_layer": "",
                    }
                )
            else:
                duel_rows.append(
                    {
                        "kill_id": f"{prefix}_{i}",
                        "demo_id": "d1",
                        "match_label": "Vitality vs NAVI",
                        "match_date": "2026-04-01",
                        "round_num": i + 1,
                        "tick": 100 + i * 10,
                        "game_time": 10.0 + i,
                        "phase": "pre_plant",
                        "weapon": "ak47",
                        "weapon_class": "rifle",
                        "headshot": False,
                        "throughsmoke": False,
                        "penetrated": False,
                        "attackerblind": False,
                        "attacker_steamid": 2,
                        "attacker_name": "b1t",
                        "attacker_team": "T" if side == "CT" else "CT",
                        "attacker_X": ex,
                        "attacker_Y": ey,
                        "attacker_Z": z,
                        "attacker_yaw": enemy_yaw,
                        "is_attacker_holding": False,
                        "attacker_anchor_X": float("nan"),
                        "attacker_anchor_Y": float("nan"),
                        "attacker_anchor_Z": float("nan"),
                        "attacker_anchor_yaw": float("nan"),
                        "attacker_hold_duration_s": 0.0,
                        "attacker_layer": layer,
                        "user_steamid": 1,
                        "user_name": "ZywOo",
                        "user_team": side,
                        "user_X": x,
                        "user_Y": y,
                        "user_Z": z,
                        "user_yaw": yaw,
                        "is_victim_holding": True,
                        "victim_anchor_X": x + (i % 3) * 4.0,
                        "victim_anchor_Y": y,
                        "victim_anchor_Z": z,
                        "victim_anchor_yaw": yaw,
                        "victim_hold_duration_s": 2.8,
                        "victim_layer": layer,
                        "assister_steamid": None,
                        "assister_name": None,
                        "assister_team": "",
                        "is_assister_holding": False,
                        "assister_anchor_X": float("nan"),
                        "assister_anchor_Y": float("nan"),
                        "assister_anchor_Z": float("nan"),
                        "assister_anchor_yaw": float("nan"),
                        "assister_hold_duration_s": 0.0,
                        "assister_layer": "",
                    }
                )
        for j in range(10):
            tick_rows.append(
                {
                    "anchor_x": x,
                    "anchor_y": y,
                    "anchor_yaw": yaw,
                    "dt_s": 0.5,
                    "hold_duration_s": 3.0,
                    "is_holding": True,
                    "layer": layer,
                    "phase": "pre_plant",
                    "team_norm": side,
                    "weapon_class_norm": "rifle",
                }
            )

    # Strong upper angle (30-10)
    add_cluster("strong", 0.0, 0.0, -300.0, 0.0, wins=30, losses=10, layer="upper")
    # Opposite sightline at the SAME pillar (yaw = 180 deg) -> MUST stay separate cluster!
    add_cluster("opp", 10.0, 0.0, -300.0, 180.0, wins=4, losses=6, layer="upper")
    # Far 1-0 noise angle (should be filtered by min_duels=6)
    add_cluster("noise", -1200.0, 800.0, -300.0, 45.0, wins=1, losses=0, layer="upper")
    # Lower layer cluster (should NOT appear when layer="upper")
    add_cluster("lower_b", 500.0, -500.0, -700.0, 90.0, wins=8, losses=2, layer="lower")

    return pd.DataFrame(tick_rows), pd.DataFrame(duel_rows)


def test_bayesian_smoothing_prevents_one_zero_noise() -> None:
    wr_1_0 = bayesian_win_rate(1.0, 0.0, alpha=3.0)
    wr_30_10 = bayesian_win_rate(30.0, 10.0, alpha=3.0)
    assert wr_30_10 > wr_1_0
    assert abs(wr_1_0 - 0.625) < 1e-6
    assert wr_30_10 > 0.72


def test_heatmap_png_is_valid_rgba_512() -> None:
    ov = _make_nuke_overview()
    holds_df, duels_df = _make_synthetic_duels()
    for metric in ("kd", "kda", "win_rate", "held"):
        res = analyze_map(
            "de_nuke",
            ov,
            holds_df,
            duels_df,
            demo_count=1,
            total_kills=len(duels_df),
            filters=AnalysisFilters(layer="upper", metric=metric),
        )
        assert res["grid_size"] == 512
        img = _decode_data_url(res["heatmap"]["image_data_url"])
        assert img.mode == "RGBA"
        assert img.size == (512, 512)
        arr = np.asarray(img)
        alpha = arr[:, :, 3]
        assert alpha.max() > 0, f"{metric} heatmap should have visible pixels"
        nz_alpha = alpha[alpha > 0]
        assert nz_alpha.min() <= 3, f"{metric} smoothstep fade should reach near-zero smoothly"
        assert np.all(arr[alpha == 0, :3] == 0), "Transparent void should have zeroed RGB"


def test_clustering_min_duels_sightline_and_layer_split() -> None:
    ov = _make_nuke_overview()
    holds_df, duels_df = _make_synthetic_duels()

    res_upper = analyze_map(
        "de_nuke",
        ov,
        holds_df,
        duels_df,
        demo_count=1,
        total_kills=len(duels_df),
        filters=AnalysisFilters(layer="upper", min_duels=6),
    )
    positions = res_upper["positions"]
    # Expect strong (40 duels, yaw=0) and opp (10 duels, yaw=180), NOT noise (1 duel) or lower (lower layer)
    assert len(positions) == 2
    assert positions[0]["duels"] == 40
    assert positions[0]["kills"] == 30
    assert positions[0]["deaths"] == 10
    assert positions[1]["duels"] == 10

    # Verify duel holder_won matches attacker vs victim perspective
    required_keys = {
        "id",
        "holder_px",
        "holder_py",
        "enemy_px",
        "enemy_py",
        "holder_yaw",
        "enemy_yaw",
        "duel_yaw",
        "holder_won",
        "holder_side",
        "holder_name",
        "enemy_name",
        "weapon",
        "weapon_class",
        "headshot",
        "throughsmoke",
        "wallbang",
        "attackerblind",
        "hold_duration_s",
        "distance_units",
        "round_num",
        "phase",
        "match_label",
        "match_date",
    }
    p0_duels = positions[0]["duels_list"]
    assert len(p0_duels) == 40
    assert required_keys.issubset(p0_duels[0].keys())
    assert sum(1 for d in p0_duels if d["holder_won"]) == 30
    assert sum(1 for d in p0_duels if not d["holder_won"]) == 10

    # Verify lower layer returns ONLY the lower cluster
    res_lower = analyze_map(
        "de_nuke",
        ov,
        holds_df,
        duels_df,
        demo_count=1,
        total_kills=len(duels_df),
        filters=AnalysisFilters(layer="lower", min_duels=6),
    )
    assert len(res_lower["positions"]) == 1
    assert res_lower["positions"][0]["layer"] == "lower"
    assert res_lower["positions"][0]["duels"] == 10


def test_weapon_canonicalization_deduplicates_top_weapons() -> None:
    assert canonicalize_weapon("weapon_ak47") == "ak47"
    assert canonicalize_weapon("AK-47") == "ak47"
    assert canonicalize_weapon("Ak-47") == "ak47"
    assert canonicalize_weapon("AWP") == "awp"
    assert canonicalize_weapon("weapon_awp") == "awp"
    assert canonicalize_weapon("M4A1-S") == "m4a1_silencer"
    assert canonicalize_weapon("m4a1_silencer_off") == "m4a1_silencer"
    assert canonicalize_weapon("M4A4") == "m4a1"
    assert canonicalize_weapon("Desert Eagle") == "deagle"

    ov = _make_nuke_overview()
    holds_df, duels_df = _make_synthetic_duels()
    # Mix casing & display/internal weapon names in the 40-duel upper cluster
    mask = duels_df["kill_id"].str.startswith("strong_")
    mixed_weapons = ["AK-47", "ak47", "weapon_ak47", "AWP", "awp", "M4A1-S", "m4a1_silencer"]
    duels_df.loc[mask, "weapon"] = [mixed_weapons[i % len(mixed_weapons)] for i in range(int(mask.sum()))]

    res = analyze_map(
        "de_nuke",
        ov,
        holds_df,
        duels_df,
        demo_count=1,
        total_kills=len(duels_df),
        filters=AnalysisFilters(layer="upper", min_duels=6),
    )
    top_weapons = res["positions"][0]["top_weapons"]
    assert len(top_weapons) == len(set(top_weapons)), f"Duplicate weapons in {top_weapons}"
    assert top_weapons == ["ak47", "awp", "m4a1_silencer"]


def test_opposite_kill_angles_at_exact_same_spot_separate_cleanly() -> None:
    """10 duels facing 0 deg and 10 duels facing 180 deg at the exact same (x, y)
    must form 2 separate clusters, even if pre-kill anchor_yaw is identical."""
    ov = _make_nuke_overview()
    duel_rows = []
    tick_rows = []
    hx, hy, hz = -300.0, 200.0, -250.0

    for idx, (ex, ey, won) in enumerate(
        [(hx + 450.0, hy, i < 8) for i in range(10)]
        + [(hx - 450.0, hy, i < 3) for i in range(10)]
    ):
        if won:
            duel_rows.append(
                {
                    "kill_id": f"same_{idx}",
                    "demo_id": "d1",
                    "match_label": "G2 vs Vitality",
                    "match_date": "2026-04-05",
                    "round_num": idx + 1,
                    "tick": 200 + idx * 10,
                    "game_time": 12.0 + idx,
                    "phase": "pre_plant",
                    "weapon": "m4a1_silencer",
                    "weapon_class": "rifle",
                    "headshot": True,
                    "throughsmoke": False,
                    "penetrated": False,
                    "attackerblind": False,
                    "attacker_steamid": 1,
                    "attacker_name": "NiKo",
                    "attacker_team": "CT",
                    "attacker_X": hx,
                    "attacker_Y": hy,
                    "attacker_Z": hz,
                    "attacker_yaw": 0.0,
                    "is_attacker_holding": True,
                    "attacker_anchor_X": hx,
                    "attacker_anchor_Y": hy,
                    "attacker_anchor_Z": hz,
                    "attacker_anchor_yaw": 0.0,  # Intentionally identical pre-kill yaw
                    "attacker_hold_duration_s": 3.0,
                    "attacker_layer": "upper",
                    "user_steamid": 2,
                    "user_name": "ropz",
                    "user_team": "T",
                    "user_X": ex,
                    "user_Y": ey,
                    "user_Z": hz,
                    "user_yaw": 180.0,
                    "is_victim_holding": False,
                    "victim_anchor_X": float("nan"),
                    "victim_anchor_Y": float("nan"),
                    "victim_anchor_Z": float("nan"),
                    "victim_anchor_yaw": float("nan"),
                    "victim_hold_duration_s": 0.0,
                    "victim_layer": "upper",
                    "assister_steamid": None,
                    "assister_name": None,
                    "assister_team": "",
                    "is_assister_holding": False,
                    "assister_anchor_X": float("nan"),
                    "assister_anchor_Y": float("nan"),
                    "assister_anchor_Z": float("nan"),
                    "assister_anchor_yaw": float("nan"),
                    "assister_hold_duration_s": 0.0,
                    "assister_layer": "",
                }
            )
        else:
            duel_rows.append(
                {
                    "kill_id": f"same_{idx}",
                    "demo_id": "d1",
                    "match_label": "G2 vs Vitality",
                    "match_date": "2026-04-05",
                    "round_num": idx + 1,
                    "tick": 200 + idx * 10,
                    "game_time": 12.0 + idx,
                    "phase": "pre_plant",
                    "weapon": "ak47",
                    "weapon_class": "rifle",
                    "headshot": False,
                    "throughsmoke": False,
                    "penetrated": False,
                    "attackerblind": False,
                    "attacker_steamid": 2,
                    "attacker_name": "ropz",
                    "attacker_team": "T",
                    "attacker_X": ex,
                    "attacker_Y": ey,
                    "attacker_Z": hz,
                    "attacker_yaw": 0.0,
                    "is_attacker_holding": False,
                    "attacker_anchor_X": float("nan"),
                    "attacker_anchor_Y": float("nan"),
                    "attacker_anchor_Z": float("nan"),
                    "attacker_anchor_yaw": float("nan"),
                    "attacker_hold_duration_s": 0.0,
                    "attacker_layer": "upper",
                    "user_steamid": 1,
                    "user_name": "NiKo",
                    "user_team": "CT",
                    "user_X": hx,
                    "user_Y": hy,
                    "user_Z": hz,
                    "user_yaw": 0.0,
                    "is_victim_holding": True,
                    "victim_anchor_X": hx,
                    "victim_anchor_Y": hy,
                    "victim_anchor_Z": hz,
                    "victim_anchor_yaw": 0.0,  # Intentionally identical pre-kill yaw
                    "victim_hold_duration_s": 2.5,
                    "victim_layer": "upper",
                    "assister_steamid": None,
                    "assister_name": None,
                    "assister_team": "",
                    "is_assister_holding": False,
                    "assister_anchor_X": float("nan"),
                    "assister_anchor_Y": float("nan"),
                    "assister_anchor_Z": float("nan"),
                    "assister_anchor_yaw": float("nan"),
                    "assister_hold_duration_s": 0.0,
                    "assister_layer": "",
                }
            )

    holds_df = pd.DataFrame(tick_rows)
    duels_df = pd.DataFrame(duel_rows)

    res = analyze_map(
        "de_nuke",
        ov,
        holds_df,
        duels_df,
        demo_count=1,
        total_kills=len(duels_df),
        filters=AnalysisFilters(layer="upper", metric="win_rate", rank_by="win_rate", min_duels=6),
    )
    positions = res["positions"]
    assert len(positions) == 2
    assert positions[0]["duels"] == 10
    assert positions[1]["duels"] == 10
    # Ranked by win_rate descending: 8-2 (0.731) before 3-7 (0.346)
    assert positions[0]["win_rate"] > positions[1]["win_rate"]
    for pos in positions:
        max_dev = max(angular_diff_deg(d["duel_yaw"], pos["dominant_yaw"]) for d in pos["duels_list"])
        assert max_dev <= 50.0, f"Position {pos['id']} had max_dev={max_dev:.1f} > 50 deg"


def test_real_mirage_cache_zero_angular_outliers() -> None:
    """Real-data invariant: across all Top-20 positions on de_mirage, 0 duels deviate > 52 deg."""
    repo_root = Path(__file__).resolve().parents[2]
    duels_path = repo_root / "data" / "cache" / "holds" / "de_mirage_r120.0_w2.5_duels.parquet"
    holds_path = repo_root / "data" / "cache" / "holds" / "de_mirage_r120.0_w2.5_holds.parquet"
    if not duels_path.exists() or not holds_path.exists():
        pytest.skip("de_mirage parquet cache not present")

    maps_meta = load_maps_meta()
    ov = maps_meta["de_mirage"]
    duels_df = pd.read_parquet(duels_path)
    holds_df = pd.read_parquet(holds_path)

    res = analyze_map(
        "de_mirage",
        ov,
        holds_df,
        duels_df,
        demo_count=1,
        total_kills=len(duels_df),
        filters=AnalysisFilters(layer="upper", metric="win_rate", rank_by="win_rate"),
    )
    positions = res["positions"]
    assert len(positions) == 20
    # Verify non-increasing win_rate ranking
    win_rates = [p["win_rate"] for p in positions]
    assert win_rates == sorted(win_rates, reverse=True)
    for pos in positions:
        for d in pos["duels_list"]:
            dev = angular_diff_deg(d["duel_yaw"], pos["dominant_yaw"])
            assert dev <= 52.0, (
                f"de_mirage {pos['id']} duel {d['id']} deviated {dev:.1f} deg from {pos['dominant_yaw']}"
            )
