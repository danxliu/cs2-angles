"""Unit tests for Bayesian heatmap generation and Top-20 angle clustering."""

from __future__ import annotations

import base64
import io

import numpy as np
import pandas as pd
from PIL import Image

from app.analytics import AnalysisFilters, analyze_map, bayesian_win_rate, canonicalize_weapon
from app.coords import MapLayer, MapOverview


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
                        "user_X": x + 400.0,
                        "user_Y": y,
                        "user_Z": z,
                        "user_yaw": 180.0,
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
                        "attacker_X": x + 400.0,
                        "attacker_Y": y,
                        "attacker_Z": z,
                        "attacker_yaw": 180.0,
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


def test_heatmap_png_is_valid_rgba_256() -> None:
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
        img = _decode_data_url(res["heatmap"]["image_data_url"])
        assert img.mode == "RGBA"
        assert img.size == (256, 256)
        arr = np.asarray(img)
        assert arr[:, :, 3].max() > 0, f"{metric} heatmap should have visible pixels"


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
