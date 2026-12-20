"""Fetch official CS2 radar PNGs + overview metadata and generate crisp
high-contrast Leetify-style monochrome radar images (1024x1024).

Source: https://raw.githubusercontent.com/MurkyYT/cs2-map-icons/main/data/available.json
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import requests
from PIL import Image, ImageFilter

REPO_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = REPO_ROOT / "data" / "cache" / "maps_raw"
OUT_DIR = REPO_ROOT / "frontend" / "public" / "maps"
META_PATH = OUT_DIR / "maps_meta.json"

AVAILABLE_JSON_URL = (
    "https://raw.githubusercontent.com/MurkyYT/cs2-map-icons/main/data/available.json"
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
TARGET_MAPS = ACTIVE_DUTY_MAPS

# Dark slate background matching the frontend theme (#0f172a)
BG_RGB = np.array([15, 23, 42], dtype=np.float32)
TARGET_SIZE = 1024


def download_file(url: str, dest: Path, timeout: int = 30) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    resp = requests.get(url, timeout=timeout)
    resp.raise_for_status()
    dest.write_bytes(resp.content)
    return dest


def pick_radar_url(radar_paths: list[str], map_name: str, lower: bool = False) -> str | None:
    """Pick the cleanest official radar PNG URL from available radar_paths."""
    if lower:
        candidates = [p for p in radar_paths if "_lower_radar" in p.lower()]
    else:
        candidates = [
            p
            for p in radar_paths
            if "_lower_radar" not in p.lower()
            and "_higher_radar" not in p.lower()
            and "_v1_radar" not in p.lower()
            and "_radar_" in p.lower()
        ]
    if not candidates:
        return None
    # Prefer _radar_psd.png over _radar_tga.png or others
    for p in candidates:
        if p.lower().endswith("_radar_psd.png"):
            return p
    return candidates[0]


def stylize_radar_bw(src_path: Path, dst_path: Path, size: int = TARGET_SIZE) -> dict[str, Any]:
    """Convert an official CS2 RGBA radar PNG into a crisp monochrome radar.

    Produces a high-contrast dark-slate background (#0f172a) with clean cool-gray
    walkable floors, dark structural walls, and subtle crisp white-gray outlines
    so red/amber/green heatmaps remain vivid and legible.
    """
    img = Image.open(src_path).convert("RGBA")
    if img.size != (size, size):
        img = img.resize((size, size), Image.Resampling.LANCZOS)

    arr = np.asarray(img, dtype=np.float32)
    rgb = arr[..., :3]
    alpha = arr[..., 3] / 255.0

    # Perceptual luminance of the raw radar
    lum = 0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]

    # Identify playable/geometry mask via alpha channel
    mask = alpha > 0.08
    if int(mask.sum()) < 1000:
        # Fallback if a radar image happens to be opaque with a solid dark background
        bg_sample = np.median(
            np.concatenate([lum[:16, :].ravel(), lum[-16:, :].ravel(), lum[:, :16].ravel(), lum[:, -16:].ravel()])
        )
        alpha = np.clip((np.abs(lum - bg_sample) - 4.0) / 14.0, 0.0, 1.0)
        mask = alpha > 0.08

    # Compute robust luminance range inside the map footprint
    valid_lum = lum[mask]
    p2, p50, p98 = np.percentile(valid_lum, [2, 50, 98])
    denom = max(float(p98 - p2), 1.0)
    norm = np.clip((lum - p2) / denom, 0.0, 1.0)

    # Slight contrast S-curve to separate walls/ledges from walkable floors crisply
    # Floors sit around cool mid-light gray (#5a6778 - #8fa0b5) while walls sit dark (#1e2736)
    curved = np.power(norm, 0.85)
    curved = np.clip((curved - 0.06) / 0.90, 0.0, 1.0)

    # Map normalized luminance to a subtle cool-slate monochrome ramp
    # Low (walls/shadows/borders): [24, 32, 46]
    # Mid (structures/ramps):      [66, 77, 94]
    # High (walkable floor/sites): [138, 151, 168]
    c_low = np.array([24.0, 32.0, 46.0], dtype=np.float32)
    c_mid = np.array([68.0, 79.0, 96.0], dtype=np.float32)
    c_high = np.array([150.0, 162.0, 178.0], dtype=np.float32)

    low_t = np.clip(curved * 2.0, 0.0, 1.0)[..., None]
    high_t = np.clip((curved - 0.5) * 2.0, 0.0, 1.0)[..., None]
    mapped = np.where(
        curved[..., None] < 0.5,
        c_low + (c_mid - c_low) * low_t,
        c_mid + (c_high - c_mid) * high_t,
    )

    # Detect crisp internal/outer edges via Sobel-like gradient magnitude for sharp walls
    gx = np.zeros_like(norm)
    gy = np.zeros_like(norm)
    gx[:, 1:-1] = norm[:, 2:] - norm[:, :-2]
    gy[1:-1, :] = norm[2:, :] - norm[:-2, :]
    grad = np.hypot(gx, gy)
    edge = np.clip((grad - 0.10) / 0.35, 0.0, 1.0)

    # Gently brighten sharp wall edges for crisp Leetify-style linework
    mapped = mapped + (edge[..., None] * 28.0)

    # Alpha-composite map over dark slate background (#0f172a)
    soft_alpha = np.clip(alpha, 0.0, 1.0)[..., None]
    comp = BG_RGB * (1.0 - soft_alpha) + np.clip(mapped, 0, 255) * soft_alpha

    out_img = Image.fromarray(np.clip(comp, 0, 255).astype(np.uint8), mode="RGB")
    out_img = out_img.filter(ImageFilter.UnsharpMask(radius=0.8, percent=70, threshold=3))

    dst_path.parent.mkdir(parents=True, exist_ok=True)
    out_img.save(dst_path, format="PNG", optimize=True)

    out_arr = np.asarray(out_img)
    return {
        "width": out_img.width,
        "height": out_img.height,
        "raw_alpha_coverage": round(float(mask.mean()), 4),
        "raw_lum_p2_p50_p98": [round(float(p2), 1), round(float(p50), 1), round(float(p98), 1)],
        "out_mean_rgb": [round(float(out_arr[..., i].mean()), 1) for i in range(3)],
        "out_max_rgb": [int(out_arr[..., i].max()) for i in range(3)],
    }


def extract_layers_from_info(
    map_name: str,
    radar_info: dict[str, Any],
    has_lower_radar: bool,
) -> list[dict[str, Any]]:
    main_image = f"/maps/{map_name}_bw.png"
    lower_image = f"/maps/{map_name}_lower_bw.png"
    vsec = radar_info.get("verticalsections")

    if has_lower_radar and isinstance(vsec, dict) and "lower" in vsec and "default" in vsec:
        default_sec = vsec["default"]
        lower_sec = vsec["lower"]
        split_z = float(default_sec.get("AltitudeMin", lower_sec.get("AltitudeMax", -495.0)))
        return [
            {
                "id": "upper",
                "label": "Upper",
                "image": main_image,
                "z_min": split_z,
                "z_max": None,
            },
            {
                "id": "lower",
                "label": "Lower",
                "image": lower_image,
                "z_min": None,
                "z_max": split_z,
            },
        ]

    return [
        {
            "id": "upper",
            "label": "Main",
            "image": main_image,
            "z_min": None,
            "z_max": None,
        }
    ]


def main() -> int:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    print(f"Fetching map index from {AVAILABLE_JSON_URL} ...")
    resp = requests.get(AVAILABLE_JSON_URL, timeout=30)
    resp.raise_for_status()
    catalog = resp.json()
    maps_data: dict[str, Any] = catalog.get("maps", {})
    print(f"Catalog contains {len(maps_data)} maps.")

    maps_meta: dict[str, Any] = {}
    missing: list[str] = []

    for map_name in TARGET_MAPS:
        entry = maps_data.get(map_name)
        if not entry:
            print(f"[WARN] {map_name} not found in catalog!")
            missing.append(map_name)
            continue

        radar_info = entry.get("radar_info") or {}
        radar_paths = entry.get("radar_paths") or []
        main_url = pick_radar_url(radar_paths, map_name, lower=False)
        lower_url = pick_radar_url(radar_paths, map_name, lower=True)

        if not main_url or not all(k in radar_info for k in ("pos_x", "pos_y", "scale")):
            print(f"[WARN] {map_name} missing radar PNG or overview coords!")
            missing.append(map_name)
            continue

        # Download raw main radar
        raw_main_path = RAW_DIR / f"{map_name}_radar_raw.png"
        download_file(main_url, raw_main_path)
        out_main_path = OUT_DIR / f"{map_name}_bw.png"
        stats_main = stylize_radar_bw(raw_main_path, out_main_path)
        print(
            f"[OK] {map_name:12s} main  <- {main_url.split('/')[-1]:30s} "
            f"cov={stats_main['raw_alpha_coverage']:.2%} "
            f"out_mean={stats_main['out_mean_rgb']} "
            f"out_max={stats_main['out_max_rgb']}"
        )

        # Download & stylize lower radar if present AND verticalsections defines a split
        has_lower = False
        vsec = radar_info.get("verticalsections")
        if lower_url and isinstance(vsec, dict) and "lower" in vsec and "default" in vsec:
            raw_lower_path = RAW_DIR / f"{map_name}_lower_radar_raw.png"
            download_file(lower_url, raw_lower_path)
            out_lower_path = OUT_DIR / f"{map_name}_lower_bw.png"
            stats_lower = stylize_radar_bw(raw_lower_path, out_lower_path)
            has_lower = True
            print(
                f"[OK] {map_name:12s} lower <- {lower_url.split('/')[-1]:30s} "
                f"cov={stats_lower['raw_alpha_coverage']:.2%} "
                f"out_mean={stats_lower['out_mean_rgb']} "
                f"out_max={stats_lower['out_max_rgb']}"
            )

        # Clean display name (keep standard Valve naming)
        display_name = str(entry.get("display_name", map_name))
        layers = extract_layers_from_info(map_name, radar_info, has_lower_radar=has_lower)

        maps_meta[map_name] = {
            "name": map_name,
            "display_name": display_name,
            "pos_x": float(radar_info["pos_x"]),
            "pos_y": float(radar_info["pos_y"]),
            "scale": float(radar_info["scale"]),
            "size": TARGET_SIZE,
            "image": f"/maps/{map_name}_bw.png",
            "layers": layers,
        }

    META_PATH.write_text(json.dumps(maps_meta, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote {len(maps_meta)} maps to {META_PATH}")
    if missing:
        print(f"Missing maps: {missing}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
