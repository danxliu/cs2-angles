"""Unit tests for ADAD-resilient sliding-window hold detection."""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from app.coords import MapLayer, MapOverview
from app.hold_detector import (
    HoldDetectorConfig,
    circular_mean_deg,
    circular_std_deg,
    detect_holds,
    link_kills_to_holds,
)


def _make_overview() -> MapOverview:
    return MapOverview(
        name="de_test",
        display_name="Test",
        pos_x=-2000.0,
        pos_y=2000.0,
        scale=4.0,
        size=1024,
        image="/maps/de_test_bw.png",
        layers=[
            MapLayer(id="upper", label="Upper", image="/maps/de_test_bw.png", z_min=-495.0, z_max=None),
            MapLayer(id="lower", label="Lower", image="/maps/de_test_lower_bw.png", z_min=None, z_max=-495.0),
        ],
    )


def _make_trace(
    *,
    steamid: int = 1001,
    name: str = "zywoo",
    team: str = "CT",
    round_num: int = 1,
    n_samples: int = 40,
    dt: float = 0.125,
    x_fn=None,
    y_fn=None,
    z_fn=None,
    yaw_fn=None,
    vx_fn=None,
    weapon_class: str = "rifle",
    is_defusing: bool = False,
    is_planting: bool = False,
    is_active_round: bool = True,
    is_post_plant: bool = False,
) -> pd.DataFrame:
    rows = []
    for i in range(n_samples):
        t = i * dt
        rows.append(
            {
                "tick": i * 8,
                "round_num": round_num,
                "game_time": float(t),
                "steamid": steamid,
                "name": name,
                "team_name": team,
                "X": float(x_fn(i, t) if x_fn else 0.0),
                "Y": float(y_fn(i, t) if y_fn else 0.0),
                "Z": float(z_fn(i, t) if z_fn else 0.0),
                "yaw": float(yaw_fn(i, t) if yaw_fn else 0.0),
                "pitch": 0.0,
                "health": 100,
                "is_alive": True,
                "active_weapon_name": "weapon_m4a1_silencer" if weapon_class == "rifle" else f"weapon_{weapon_class}",
                "weapon_class": weapon_class,
                "velocity_X": float(vx_fn(i, t) if vx_fn else 0.0),
                "velocity_Y": 0.0,
                "in_crouch": False,
                "is_defusing": is_defusing,
                "is_planting": is_planting,
                "is_active_round": is_active_round,
                "is_post_plant": is_post_plant,
            }
        )
    return pd.DataFrame(rows)


def test_adad_strafing_detected_as_holding() -> None:
    """ADAD strafing (+/-55 units, steady yaw +/-10 deg, high velocity) MUST be holding."""
    ticks = _make_trace(
        n_samples=48,  # 6.0s at 8Hz
        dt=0.125,
        x_fn=lambda i, t: 55.0 * math.sin(2.0 * math.pi * t / 1.0),
        y_fn=lambda i, t: 8.0 * math.cos(2.0 * math.pi * t / 1.5),
        yaw_fn=lambda i, t: 10.0 * math.sin(2.0 * math.pi * t / 2.0),
        vx_fn=lambda i, t: 215.0 * math.cos(2.0 * math.pi * t / 1.0),  # NEVER 0 velocity
    )
    holds = detect_holds(ticks)
    assert not holds.empty
    late = holds.loc[holds["game_time"] >= 3.0]
    assert len(late) > 0
    assert late["is_holding"].all(), "ADAD strafer should stay continuously holding"
    assert float(late["hold_duration_s"].max()) >= 3.5
    assert float(late["r_p95"].max()) <= 120.0
    assert float(late["yaw_std_deg"].max()) <= 25.0


def test_rotating_400_units_not_holding() -> None:
    """Running 400 units during a rotation MUST NOT be classified as holding."""
    ticks = _make_trace(
        n_samples=40,  # 5.0s
        dt=0.125,
        x_fn=lambda i, t: t * 160.0,  # 400 units per 2.5s window (CS2 rifle run ~215 u/s)
        yaw_fn=lambda i, t: 0.0,
    )
    holds = detect_holds(ticks)
    assert not holds["is_holding"].any()


def test_spinning_140_deg_yaw_not_holding() -> None:
    """Sweeping / spinning 140 degrees MUST NOT be classified as holding."""
    ticks = _make_trace(
        n_samples=40,
        dt=0.125,
        x_fn=lambda i, t: 0.0,
        y_fn=lambda i, t: 0.0,
        # Linear sweep from -70 to +70 deg across every 2.5s
        yaw_fn=lambda i, t: -70.0 + ((t % 2.5) / 2.5) * 140.0,
    )
    holds = detect_holds(ticks)
    assert not holds["is_holding"].any()


def test_knife_and_utility_excluded_from_holding() -> None:
    """Holding knife or utility MUST NOT be classified as holding."""
    knife_ticks = _make_trace(n_samples=40, weapon_class="knife")
    util_ticks = _make_trace(n_samples=40, weapon_class="utility")
    assert detect_holds(knife_ticks).empty
    assert detect_holds(util_ticks).empty


def test_vertical_climb_excluded_from_holding() -> None:
    """Climbing a ladder / ramp (>45u Z span) MUST NOT be holding."""
    ticks = _make_trace(
        n_samples=40,
        dt=0.125,
        z_fn=lambda i, t: t * 30.0,  # 75u span in 2.5s window
    )
    holds = detect_holds(ticks)
    assert not holds["is_holding"].any()


def test_yaw_wraparound_near_180_is_holding() -> None:
    """Crosshair jitter across +180/-180 wraparound stays low circular std."""
    angles = np.array([172.0, -175.0, 178.0, -172.0, 176.0, -179.0])
    assert circular_std_deg(angles) < 10.0
    assert abs(abs(circular_mean_deg(angles)) - 180.0) < 10.0

    ticks = _make_trace(
        n_samples=40,
        dt=0.125,
        yaw_fn=lambda i, t: 175.0 if i % 2 == 0 else -175.0,
    )
    holds = detect_holds(ticks)
    assert holds.loc[holds["game_time"] >= 3.0, "is_holding"].all()


def test_kill_attribution_and_missing_assister() -> None:
    """Kills link attacker (holding), victim (moving), and assister (holding)."""
    ov = _make_overview()
    att = _make_trace(
        steamid=1, name="ropz", team="CT", n_samples=48, dt=0.125,
        x_fn=lambda i, t: 100.0 + 20.0 * math.sin(t * 4.0),
        y_fn=lambda i, t: 200.0,
        z_fn=lambda i, t: 50.0,  # upper layer
        yaw_fn=lambda i, t: 15.0,
        weapon_class="rifle",
    )
    vic = _make_trace(
        steamid=2, name="donk", team="T", n_samples=48, dt=0.125,
        x_fn=lambda i, t: 500.0 - t * 140.0,  # sprinting peek
        y_fn=lambda i, t: 200.0,
        z_fn=lambda i, t: 50.0,
        yaw_fn=lambda i, t: 180.0,
        weapon_class="rifle",
    )
    ass = _make_trace(
        steamid=3, name="karrigan", team="CT", n_samples=48, dt=0.125,
        x_fn=lambda i, t: 140.0,
        y_fn=lambda i, t: 320.0,
        z_fn=lambda i, t: 50.0,
        yaw_fn=lambda i, t: -45.0,
        weapon_class="rifle",
    )
    ticks = pd.concat([att, vic, ass], ignore_index=True)
    holds = detect_holds(ticks, config=HoldDetectorConfig(), overview=ov)

    kills = pd.DataFrame(
        [
            {
                "tick": 320,
                "round_num": 1,
                "game_time": 5.0,
                "is_post_plant": True,
                "attacker_steamid": 1,
                "attacker_name": "ropz",
                "attacker_team": "CT",
                "attacker_X": 105.0,
                "attacker_Y": 200.0,
                "attacker_Z": 50.0,
                "attacker_yaw": 12.0,
                "attacker_pitch": 0.0,
                "user_steamid": 2,
                "user_name": "donk",
                "user_team": "T",
                "user_X": -200.0,
                "user_Y": 200.0,
                "user_Z": 50.0,
                "user_yaw": 179.0,
                "user_pitch": 0.0,
                "assister_steamid": 3,
                "assister_name": "karrigan",
                "weapon": "m4a1_silencer",
                "weapon_class": "rifle",
                "headshot": True,
                "throughsmoke": False,
                "penetrated": False,
                "attackerblind": False,
                "assistedflash": False,
            },
            {
                "tick": 330,
                "round_num": 1,
                "game_time": 5.1,
                "is_post_plant": False,
                "attacker_steamid": 2,
                "attacker_name": "donk",
                "attacker_team": "T",
                "attacker_X": -200.0,
                "attacker_Y": 200.0,
                "attacker_Z": 50.0,
                "attacker_yaw": 0.0,
                "attacker_pitch": 0.0,
                "user_steamid": 1,
                "user_name": "ropz",
                "user_team": "CT",
                "user_X": 105.0,
                "user_Y": 200.0,
                "user_Z": 50.0,
                "user_yaw": 15.0,
                "user_pitch": 0.0,
                "assister_steamid": None,  # missing assister
                "assister_name": None,
                "weapon": "ak47",
                "weapon_class": "rifle",
                "headshot": False,
                "throughsmoke": True,
                "penetrated": True,
                "attackerblind": False,
                "assistedflash": False,
            },
        ]
    )

    duels = link_kills_to_holds(
        kills, holds, demo_id="demo1", match_label="FaZe vs Spirit", match_date="2026-03-01", overview=ov
    )
    assert len(duels) == 2

    k0 = duels.iloc[0]
    assert bool(k0["is_attacker_holding"]) is True
    assert bool(k0["is_victim_holding"]) is False
    assert bool(k0["is_assister_holding"]) is True
    assert k0["attacker_hold_duration_s"] >= 3.5
    assert k0["phase"] == "post_plant"
    assert k0["attacker_layer"] == "upper"
    assert k0["match_label"] == "FaZe vs Spirit"

    k1 = duels.iloc[1]
    assert bool(k1["is_attacker_holding"]) is False
    assert bool(k1["is_victim_holding"]) is True
    assert bool(k1["is_assister_holding"]) is False
    assert k1["phase"] == "pre_plant"
    assert bool(k1["throughsmoke"]) is True
    assert bool(k1["penetrated"]) is True


def test_sparse_ticks_handled_cleanly() -> None:
    """Empty or ultra-sparse tick streams should never raise."""
    empty_holds = detect_holds(pd.DataFrame())
    assert empty_holds.empty
    sparse = _make_trace(n_samples=2, dt=0.125)
    holds = detect_holds(sparse)
    assert not holds["is_holding"].any()
