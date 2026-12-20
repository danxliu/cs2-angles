"""Tests for CS2 map overview loading, coordinate transforms, and layer splitting."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from PIL import Image

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_DIR = REPO_ROOT / "backend"
MAPS_DIR = REPO_ROOT / "web" / "public" / "maps"

if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.coords import (  # noqa: E402
    get_layer,
    load_maps_meta,
    radar_to_world,
    units_to_radar_px,
    world_to_radar,
)

ACTIVE_DUTY_MAPS = [
    "de_mirage",
    "de_dust2",
    "de_inferno",
    "de_nuke",
    "de_ancient",
    "de_anubis",
    "de_cache",
]

# Known approximate CS2 landmark world coordinates (x, y) per map
KNOWN_LANDMARKS: dict[str, dict[str, tuple[float, float]]] = {
    "de_mirage": {
        "ct_spawn": (-1650.0, -1800.0),
        "t_spawn": (1200.0, -150.0),
        "a_site": (-500.0, -2100.0),
        "b_site": (-2000.0, 300.0),
        "mid": (-400.0, -600.0),
    },
    "de_dust2": {
        "ct_spawn": (240.0, 2300.0),
        "t_spawn": (-600.0, -700.0),
        "a_site": (1150.0, 2450.0),
        "b_site": (-1500.0, 2600.0),
        "mid": (-400.0, 1200.0),
    },
    "de_inferno": {
        "ct_spawn": (2400.0, 2050.0),
        "t_spawn": (-1548.0, 401.0),
        "a_site": (2000.0, 500.0),
        "b_site": (500.0, 2900.0),
    },
    "de_nuke": {
        "t_spawn": (-1800.0, -1000.0),
        "outside": (100.0, -1400.0),
        "a_site": (600.0, -1000.0),
        "b_site": (650.0, -1000.0),
    },
    "de_ancient": {
        "t_spawn": (-450.0, -2200.0),
        "ct_spawn": (-400.0, 1650.0),
        "a_site": (-1800.0, 700.0),
        "b_site": (947.0, 189.0),
    },
    "de_anubis": {
        "t_spawn": (-300.0, -1350.0),
        "ct_spawn": (-300.0, 2100.0),
        "a_site": (1250.0, 2075.0),
        "b_site": (-1230.0, 718.0),
    },
    "de_cache": {
        "t_spawn": (2000.0, 250.0),
        "ct_spawn": (-1400.0, 500.0),
        "a_site": (100.0, 1800.0),
        "b_site": (150.0, -800.0),
    },
}


@pytest.fixture(scope="module")
def maps_meta():
    return load_maps_meta()


def test_active_duty_maps_and_images_present(maps_meta):
    assert set(maps_meta.keys()) == set(ACTIVE_DUTY_MAPS)
    for map_name in ACTIVE_DUTY_MAPS:
        assert map_name in maps_meta, f"Missing active duty map: {map_name}"
        ov = maps_meta[map_name]
        assert ov.size == 1024
        assert ov.scale > 0
        assert ov.image.startswith("/maps/")
        assert len(ov.layers) >= 1

        for layer in ov.layers:
            img_path = MAPS_DIR / Path(layer.image).name
            assert img_path.exists(), f"Missing map asset: {img_path}"
            if img_path.suffix.lower() == ".svg":
                svg_text = img_path.read_text(encoding="utf-8")
                assert 'viewBox="0 0 1024 1024"' in svg_text, (
                    f"Unexpected viewBox in {img_path}"
                )
            else:
                with Image.open(img_path) as im:
                    assert im.size in {(1024, 1024), (2048, 2048)}, (
                        f"Unexpected size for {img_path}: {im.size}"
                    )


def test_world_to_radar_formula_and_roundtrip(maps_meta):
    sample_points = [
        (0.0, 0.0),
        (-500.0, 250.0),
        (1234.5, -678.25),
        (-1800.0, -1200.0),
    ]
    for ov in maps_meta.values():
        for wx, wy in sample_points:
            px, py = world_to_radar(wx, wy, ov)
            assert px == pytest.approx((wx - ov.pos_x) / ov.scale, abs=1e-9)
            assert py == pytest.approx((ov.pos_y - wy) / ov.scale, abs=1e-9)

            rx, ry = radar_to_world(px, py, ov)
            assert rx == pytest.approx(wx, abs=1e-6)
            assert ry == pytest.approx(wy, abs=1e-6)


def test_units_to_radar_px(maps_meta):
    for ov in maps_meta.values():
        px_100 = units_to_radar_px(100.0, ov)
        assert px_100 == pytest.approx(100.0 / ov.scale, abs=1e-9)
        p0 = world_to_radar(0.0, 0.0, ov)
        p1 = world_to_radar(100.0, 0.0, ov)
        assert (p1[0] - p0[0]) == pytest.approx(px_100, abs=1e-9)


def test_nuke_layer_splitting(maps_meta):
    nuke = maps_meta["de_nuke"]
    layer_ids = [layer.id for layer in nuke.layers]
    assert layer_ids == ["upper", "lower"]

    upper = next(layer for layer in nuke.layers if layer.id == "upper")
    lower = next(layer for layer in nuke.layers if layer.id == "lower")
    assert upper.z_min is not None
    assert lower.z_max == upper.z_min

    threshold = upper.z_min
    assert get_layer(-416.0, nuke) == "upper"
    assert get_layer(0.0, nuke) == "upper"
    assert get_layer(threshold, nuke) == "upper"
    assert get_layer(threshold - 0.1, nuke) == "lower"
    assert get_layer(-767.0, nuke) == "lower"


def test_single_layer_maps_always_upper(maps_meta):
    for map_name in ("de_mirage", "de_dust2", "de_inferno", "de_ancient", "de_anubis", "de_cache"):
        ov = maps_meta[map_name]
        assert len(ov.layers) == 1
        assert get_layer(-1000.0, ov) == "upper"
        assert get_layer(1000.0, ov) == "upper"


def test_known_landmarks_inside_radar_bounds(maps_meta):
    import numpy as np

    bg = np.array([9, 9, 11], dtype=np.int16)
    for map_name, landmarks in KNOWN_LANDMARKS.items():
        ov = maps_meta[map_name]
        png_fallback = MAPS_DIR / f"{map_name}_bw.png"
        img_path = MAPS_DIR / Path(ov.image).name
        if img_path.suffix.lower() == ".svg" and png_fallback.exists():
            img = np.asarray(Image.open(png_fallback), dtype=np.int16)
        elif img_path.suffix.lower() != ".svg":
            img = np.asarray(Image.open(img_path), dtype=np.int16)
        else:
            img = None
        scale_factor = (img.shape[0] / float(ov.size)) if img is not None else 1.0
        for landmark_name, (wx, wy) in landmarks.items():
            px, py = world_to_radar(wx, wy, ov)
            assert 100.0 <= px <= 924.0, (
                f"{map_name}.{landmark_name} px={px:.1f} out of [100, 924]"
            )
            assert 100.0 <= py <= 924.0, (
                f"{map_name}.{landmark_name} py={py:.1f} out of [100, 924]"
            )
            if img is not None:
                sx = min(img.shape[1] - 1, max(0, int(round(px * scale_factor))))
                sy = min(img.shape[0] - 1, max(0, int(round(py * scale_factor))))
                dist_from_bg = int(np.abs(img[sy, sx] - bg).sum())
                assert dist_from_bg > 15, (
                    f"{map_name}.{landmark_name} landed on empty background at ({px:.1f}, {py:.1f})"
                )


def test_landmark_orientations_not_inverted(maps_meta):
    # Mirage: T Spawn is east (+X -> larger px) of A Site; B Site is north (+Y -> smaller py) of A Site
    mirage = maps_meta["de_mirage"]
    t_px, _ = world_to_radar(*KNOWN_LANDMARKS["de_mirage"]["t_spawn"], mirage)
    a_px, a_py = world_to_radar(*KNOWN_LANDMARKS["de_mirage"]["a_site"], mirage)
    _, b_py = world_to_radar(*KNOWN_LANDMARKS["de_mirage"]["b_site"], mirage)
    assert t_px > a_px
    assert b_py < a_py

    # Dust2: B Site is west (smaller px) of A Site; CT Spawn is north (smaller py) of T Spawn
    d2 = maps_meta["de_dust2"]
    b_px, _ = world_to_radar(*KNOWN_LANDMARKS["de_dust2"]["b_site"], d2)
    a_px, _ = world_to_radar(*KNOWN_LANDMARKS["de_dust2"]["a_site"], d2)
    _, ct_py = world_to_radar(*KNOWN_LANDMARKS["de_dust2"]["ct_spawn"], d2)
    _, t_py = world_to_radar(*KNOWN_LANDMARKS["de_dust2"]["t_spawn"], d2)
    assert b_px < a_px
    assert ct_py < t_py

    # Inferno: B Site is north (smaller py) of A Site; CT Spawn is east (larger px) of T Spawn
    inf = maps_meta["de_inferno"]
    _, a_py = world_to_radar(*KNOWN_LANDMARKS["de_inferno"]["a_site"], inf)
    _, b_py = world_to_radar(*KNOWN_LANDMARKS["de_inferno"]["b_site"], inf)
    ct_px, _ = world_to_radar(*KNOWN_LANDMARKS["de_inferno"]["ct_spawn"], inf)
    t_px, _ = world_to_radar(*KNOWN_LANDMARKS["de_inferno"]["t_spawn"], inf)
    assert b_py < a_py
    assert ct_px > t_px
