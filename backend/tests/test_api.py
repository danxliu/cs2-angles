"""FastAPI integration tests for CS2 Angle Advantage Visualizer backend."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd
from fastapi.testclient import TestClient

from app import main as main_module
from app.main import DataStore, app


def _seed_temp_store(tmp_path: Path) -> DataStore:
    maps_meta = {
        "de_mirage": {
            "name": "de_mirage",
            "display_name": "Mirage",
            "pos_x": -3230.0,
            "pos_y": 1713.0,
            "scale": 5.0,
            "size": 1024,
            "image": "/maps/de_mirage_bw.png",
            "layers": [
                {
                    "id": "upper",
                    "label": "Main",
                    "image": "/maps/de_mirage_bw.png",
                    "z_min": None,
                    "z_max": None,
                }
            ],
        },
        "de_cache": {
            "name": "de_cache",
            "display_name": "Cache",
            "pos_x": -2000.0,
            "pos_y": 3250.0,
            "scale": 5.5,
            "size": 1024,
            "image": "/maps/de_cache_bw.png",
            "layers": [
                {
                    "id": "upper",
                    "label": "Main",
                    "image": "/maps/de_cache_bw.png",
                    "z_min": None,
                    "z_max": None,
                }
            ],
        },
    }
    meta_path = tmp_path / "maps_meta.json"
    meta_path.write_text(json.dumps(maps_meta), encoding="utf-8")

    # Build a small synthetic parsed demo for API contract testing ONLY (isolated tmp_path)
    demo_dir = tmp_path / "parsed" / "sample_mirage_1"
    demo_dir.mkdir(parents=True, exist_ok=True)
    tick_rows = []
    kill_rows = []
    for r in range(1, 5):
        for i in range(40):
            t = i * 0.125
            tick_rows.append(
                {
                    "tick": i * 8,
                    "round_num": r,
                    "game_time": t,
                    "steamid": 101,
                    "name": "m0NESY",
                    "team_name": "CT",
                    "X": 200.0 + 18.0 * math.sin(t * 4.0),
                    "Y": -500.0,
                    "Z": 0.0,
                    "yaw": 30.0,
                    "pitch": 0.0,
                    "health": 100,
                    "is_alive": True,
                    "active_weapon_name": "weapon_awp",
                    "weapon_class": "sniper",
                    "velocity_X": 120.0,
                    "velocity_Y": 0.0,
                    "in_crouch": False,
                    "is_defusing": False,
                    "is_planting": False,
                    "is_active_round": True,
                    "is_post_plant": False,
                }
            )
        kill_rows.append(
            {
                "tick": 320,
                "round_num": r,
                "game_time": 4.5,
                "is_post_plant": False,
                "attacker_steamid": 101,
                "attacker_name": "m0NESY",
                "attacker_team": "CT",
                "attacker_X": 205.0,
                "attacker_Y": -500.0,
                "attacker_Z": 0.0,
                "attacker_yaw": 30.0,
                "attacker_pitch": 0.0,
                "user_steamid": 202,
                "user_name": "NiKo",
                "user_team": "T",
                "user_X": 900.0,
                "user_Y": -200.0,
                "user_Z": 0.0,
                "user_yaw": -150.0,
                "user_pitch": 0.0,
                "assister_steamid": None,
                "assister_name": None,
                "weapon": "awp",
                "weapon_class": "sniper",
                "headshot": False,
                "throughsmoke": False,
                "penetrated": False,
                "attackerblind": False,
                "assistedflash": False,
            }
        )
    ticks_path = demo_dir / "ticks.parquet"
    kills_path = demo_dir / "kills.parquet"
    pd.DataFrame(tick_rows).to_parquet(ticks_path, index=False)
    pd.DataFrame(kill_rows).to_parquet(kills_path, index=False)

    manifest = {
        "maps": {
            "de_mirage": [
                {
                    "demo_id": "sample_mirage_1",
                    "map_name": "de_mirage",
                    "source": "test",
                    "match_label": "G2 vs Falcons",
                    "team_a": "G2",
                    "team_b": "Falcons",
                    "event": "Test",
                    "match_date": "2026-04-10",
                    "ticks_path": str(ticks_path),
                    "kills_path": str(kills_path),
                    "total_kills": len(kill_rows),
                    "total_rounds": 4,
                    "tickrate": 64,
                }
            ]
        }
    }
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    return DataStore(
        manifest_path=manifest_path,
        maps_meta_path=meta_path,
        summary_cache_path=tmp_path / "maps_summary.json",
    )


def test_api_endpoints_and_404(tmp_path: Path, monkeypatch) -> None:
    test_store = _seed_temp_store(tmp_path)
    monkeypatch.setattr(main_module, "store", test_store)

    client = TestClient(app)

    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["status"] == "ok"

    r_maps = client.get("/api/maps")
    assert r_maps.status_code == 200
    maps_list = r_maps.json()
    assert any(m["name"] == "de_mirage" and m["demo_count"] == 1 for m in maps_list)
    assert any(m["name"] == "de_cache" and m["demo_count"] == 0 for m in maps_list)

    r_analysis = client.get("/api/maps/de_mirage/analysis?metric=win_rate&rank_by=win_rate&min_duels=2")
    assert r_analysis.status_code == 200
    body = r_analysis.json()
    assert body["map_name"] == "de_mirage"
    assert body["grid_size"] == 512
    assert body["heatmap"]["metric"] == "win_rate"
    assert body["heatmap"]["image_data_url"].startswith("data:image/png;base64,")
    assert body["summary"]["total_hold_duels"] == 4
    assert len(body["positions"]) == 1

    pos = body["positions"][0]
    assert "duel_yaw" in pos["duels_list"][0]
    assert len(pos["duels_list"]) == 4

    r_duels = client.get(
        f"/api/maps/de_mirage/positions/{pos['id']}/duels?metric=win_rate&rank_by=win_rate&min_duels=2"
    )
    assert r_duels.status_code == 200
    assert r_duels.json()["count"] == 4

    # 0-demo map returns clean empty analysis (never 500)
    r_empty = client.get("/api/maps/de_cache/analysis")
    assert r_empty.status_code == 200
    assert r_empty.json()["positions"] == []
    assert r_empty.json()["summary"]["demo_count"] == 0

    # Invalid map returns 404
    r_404 = client.get("/api/maps/de_nonexistent/analysis")
    assert r_404.status_code == 404
