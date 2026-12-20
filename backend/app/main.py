"""FastAPI backend serving CS2 angle-holding heatmaps, positions, and duels."""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd
import polars as pl
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from app.analytics import AnalysisFilters, analyze_map
from app.config import (
    ACTIVE_DUTY_MAPS,
    CACHE_DIR,
    DEFAULT_CLUSTER_RADIUS_UNITS,
    DEFAULT_MAX_HOLD_RADIUS,
    DEFAULT_MIN_DUELS,
    DEFAULT_MIN_HOLD_SECONDS,
    DEFAULT_SIGMA_UNITS,
    DEFAULT_TOP_N,
    DEFAULT_WINDOW_SECONDS,
    MANIFEST_PATH,
    MAPS_META_PATH,
    PROJECT_ROOT,
    TARGET_DEMOS_PER_MAP,
)
from app.coords import MapOverview, load_maps_meta
from app.hold_detector import HoldDetectorConfig, process_demo_holds

MAPS_SUMMARY_CACHE = CACHE_DIR / "maps_summary.json"


@dataclass
class _CachedMapData:
    map_name: str
    manifest_mtime: float
    demo_count: int
    total_kills: int
    holds_df: pd.DataFrame
    duels_df: pd.DataFrame


class DataStore:
    """Thread-safe in-memory cache of manifest, map metadata, and hold states."""

    def __init__(
        self,
        manifest_path: Path = MANIFEST_PATH,
        maps_meta_path: Path = MAPS_META_PATH,
        summary_cache_path: Path = MAPS_SUMMARY_CACHE,
    ) -> None:
        self.manifest_path = manifest_path
        self.maps_meta_path = maps_meta_path
        self.summary_cache_path = summary_cache_path
        self._lock = threading.Lock()
        self._maps_meta: dict[str, MapOverview] | None = None
        self._manifest_mtime: float = -1.0
        self._manifest: dict[str, Any] = {"maps": {}}
        self._map_cache: dict[tuple[str, float, float], _CachedMapData] = {}
        self._analysis_cache: OrderedDict[tuple[Any, ...], dict[str, Any]] = OrderedDict()
        self._summary_cache: dict[str, dict[str, Any]] = {}
        self._load_summary_cache()

    def _load_summary_cache(self) -> None:
        if self.summary_cache_path.exists():
            try:
                self._summary_cache = json.loads(
                    self.summary_cache_path.read_text(encoding="utf-8")
                )
            except Exception:
                self._summary_cache = {}

    def _save_summary_cache(self) -> None:
        try:
            self.summary_cache_path.parent.mkdir(parents=True, exist_ok=True)
            self.summary_cache_path.write_text(
                json.dumps(self._summary_cache, indent=2), encoding="utf-8"
            )
        except Exception:
            pass

    def get_maps_meta(self) -> dict[str, MapOverview]:
        with self._lock:
            if self._maps_meta is None:
                self._maps_meta = load_maps_meta(self.maps_meta_path)
            return self._maps_meta

    def get_manifest(self) -> tuple[dict[str, Any], float]:
        with self._lock:
            if not self.manifest_path.exists():
                self._manifest = {"maps": {}}
                self._manifest_mtime = -1.0
                return self._manifest, self._manifest_mtime
            mtime = self.manifest_path.stat().st_mtime
            if mtime != self._manifest_mtime:
                try:
                    self._manifest = json.loads(
                        self.manifest_path.read_text(encoding="utf-8")
                    )
                except Exception:
                    self._manifest = {"maps": {}}
                self._manifest_mtime = mtime
                # Invalidate computed hold/analysis cache whenever manifest updates
                self._map_cache.clear()
                self._analysis_cache.clear()
            return self._manifest, self._manifest_mtime

    def _resolve_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        if p.is_absolute():
            return p
        return PROJECT_ROOT / p

    def _disk_cache_paths(
        self, map_name: str, max_hold_radius: float, window_seconds: float
    ) -> tuple[Path, Path, Path]:
        cache_dir = self.summary_cache_path.parent / "holds"
        stem = f"{map_name}_r{round(float(max_hold_radius), 1)}_w{round(float(window_seconds), 2)}"
        return (
            cache_dir / f"{stem}.meta.json",
            cache_dir / f"{stem}_holds.parquet",
            cache_dir / f"{stem}_duels.parquet",
        )

    @staticmethod
    def _entries_fingerprint(
        entries: list[dict[str, Any]], max_hold_radius: float, window_seconds: float
    ) -> str:
        payload = {
            "r": round(float(max_hold_radius), 1),
            "w": round(float(window_seconds), 2),
            "demos": sorted(
                f"{e.get('demo_id','')}:{e.get('total_kills',0)}:{e.get('ticks_path','')}"
                for e in entries
            ),
        }
        return hashlib.sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()[:16]

    def _update_summary_cache(
        self,
        map_name: str,
        all_duels: pd.DataFrame,
        loaded_demos: int,
        total_kills: int,
        max_hold_radius: float,
        window_seconds: float,
    ) -> None:
        if (
            abs(max_hold_radius - DEFAULT_MAX_HOLD_RADIUS) >= 0.5
            or abs(window_seconds - DEFAULT_WINDOW_SECONDS) >= 0.1
        ):
            return
        hold_duels_count = 0
        if not all_duels.empty:
            hold_duels_count = int(
                all_duels["is_attacker_holding"].sum()
                + all_duels["is_victim_holding"].sum()
            )
        with self._lock:
            existing = self._summary_cache.get(map_name)
            if (
                existing
                and existing.get("demo_count") == loaded_demos
                and existing.get("total_kills") == total_kills
                and existing.get("total_duels") == hold_duels_count
            ):
                return
            self._summary_cache[map_name] = {
                "total_duels": hold_duels_count,
                "demo_count": loaded_demos,
                "total_kills": total_kills,
            }
            self._save_summary_cache()

    def load_map_holds(
        self,
        map_name: str,
        *,
        max_hold_radius: float = DEFAULT_MAX_HOLD_RADIUS,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
    ) -> _CachedMapData:
        maps_meta = self.get_maps_meta()
        if map_name not in maps_meta:
            raise KeyError(f"Unknown map: {map_name}")
        overview = maps_meta[map_name]

        manifest, mtime = self.get_manifest()
        key = (map_name, round(float(max_hold_radius), 1), round(float(window_seconds), 2))
        with self._lock:
            cached = self._map_cache.get(key)
            if cached is not None and cached.manifest_mtime == mtime:
                return cached

        entries = manifest.get("maps", {}).get(map_name, []) or []
        if not entries:
            empty = _CachedMapData(
                map_name=map_name,
                manifest_mtime=mtime,
                demo_count=0,
                total_kills=0,
                holds_df=pd.DataFrame(),
                duels_df=pd.DataFrame(),
            )
            with self._lock:
                self._map_cache[key] = empty
            return empty

        # Try loading precomputed Parquet hold cache from disk (auto-invalidated by fingerprint)
        fingerprint = self._entries_fingerprint(entries, max_hold_radius, window_seconds)
        meta_path, holds_path, duels_path = self._disk_cache_paths(
            map_name, max_hold_radius, window_seconds
        )
        if meta_path.exists() and holds_path.exists() and duels_path.exists():
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                if meta.get("fingerprint") == fingerprint:
                    all_holds = pl.read_parquet(holds_path).to_pandas()
                    all_duels = pl.read_parquet(duels_path).to_pandas()
                    demo_count = int(meta.get("demo_count", len(entries)))
                    total_kills = int(meta.get("total_kills", len(all_duels)))
                    self._update_summary_cache(
                        map_name,
                        all_duels,
                        demo_count,
                        total_kills,
                        max_hold_radius,
                        window_seconds,
                    )
                    result = _CachedMapData(
                        map_name=map_name,
                        manifest_mtime=mtime,
                        demo_count=demo_count,
                        total_kills=total_kills,
                        holds_df=all_holds,
                        duels_df=all_duels,
                    )
                    with self._lock:
                        self._map_cache[key] = result
                    return result
            except Exception:
                pass

        cfg = HoldDetectorConfig(
            window_seconds=window_seconds,
            max_radius=max_hold_radius,
        )

        holds_parts: list[pd.DataFrame] = []
        duels_parts: list[pd.DataFrame] = []
        total_kills = 0
        loaded_demos = 0

        for entry in entries:
            ticks_path = self._resolve_path(entry.get("ticks_path", ""))
            kills_path = self._resolve_path(entry.get("kills_path", ""))
            if not ticks_path.exists() or not kills_path.exists():
                continue

            try:
                ticks_df = pl.read_parquet(ticks_path)
                kills_df = pl.read_parquet(kills_path)
            except Exception:
                continue

            demo_id = str(entry.get("demo_id", ticks_path.parent.name))
            match_label = str(entry.get("match_label", demo_id))
            match_date = str(entry.get("match_date", ""))

            holds_df, duels_df = process_demo_holds(
                ticks_df,
                kills_df,
                demo_id=demo_id,
                match_label=match_label,
                match_date=match_date,
                config=cfg,
                overview=overview,
            )

            # Retain only holding ticks in memory for fast occupancy heatmap filtering
            if not holds_df.empty:
                keep_cols = [
                    c
                    for c in (
                        "anchor_x",
                        "anchor_y",
                        "anchor_yaw",
                        "dt_s",
                        "hold_duration_s",
                        "is_holding",
                        "layer",
                        "phase",
                        "team_norm",
                        "weapon_class_norm",
                    )
                    if c in holds_df.columns
                ]
                holding_only = holds_df.loc[holds_df["is_holding"], keep_cols].copy()
                if not holding_only.empty:
                    holds_parts.append(holding_only)

            if not duels_df.empty:
                duels_parts.append(duels_df)

            total_kills += int(entry.get("total_kills") or len(kills_df))
            loaded_demos += 1

        all_holds = (
            pd.concat(holds_parts, ignore_index=True) if holds_parts else pd.DataFrame()
        )
        all_duels = (
            pd.concat(duels_parts, ignore_index=True) if duels_parts else pd.DataFrame()
        )

        # Persist disk Parquet cache for instant server restarts
        try:
            meta_path.parent.mkdir(parents=True, exist_ok=True)
            all_holds.to_parquet(holds_path, index=False)
            all_duels.to_parquet(duels_path, index=False)
            meta_path.write_text(
                json.dumps(
                    {
                        "fingerprint": fingerprint,
                        "demo_count": loaded_demos,
                        "total_kills": total_kills,
                    },
                    indent=2,
                ),
                encoding="utf-8",
            )
        except Exception:
            pass

        # Update lightweight summary cache for /api/maps when using default hold params
        self._update_summary_cache(
            map_name,
            all_duels,
            loaded_demos,
            total_kills,
            max_hold_radius,
            window_seconds,
        )

        result = _CachedMapData(
            map_name=map_name,
            manifest_mtime=mtime,
            demo_count=loaded_demos,
            total_kills=total_kills,
            holds_df=all_holds,
            duels_df=all_duels,
        )
        with self._lock:
            self._map_cache[key] = result
        return result

    def list_maps_payload(self) -> list[dict[str, Any]]:
        maps_meta = self.get_maps_meta()
        manifest, _ = self.get_manifest()
        manifest_maps = manifest.get("maps", {}) or {}

        # Active Duty maps first, followed by any additional configured maps
        ordered_names = [m for m in ACTIVE_DUTY_MAPS if m in maps_meta]
        ordered_names += [m for m in sorted(maps_meta.keys()) if m not in ordered_names]

        payload: list[dict[str, Any]] = []
        for name in ordered_names:
            ov = maps_meta[name]
            entries = manifest_maps.get(name, []) or []
            demo_count = len(entries)
            total_kills = sum(int(e.get("total_kills") or 0) for e in entries)

            dates = sorted(
                str(e["match_date"])
                for e in entries
                if e.get("match_date")
            )
            date_range = (
                f"{dates[0]} to {dates[-1]}"
                if len(dates) >= 2 and dates[0] != dates[-1]
                else (dates[0] if dates else "")
            )

            team_set: set[str] = set()
            for e in entries:
                for key in ("team_a", "team_b"):
                    t = str(e.get(key) or "").strip()
                    if t and t.lower() != "unknown":
                        team_set.add(t)

            cached_sum = self._summary_cache.get(name, {})
            total_duels = (
                int(cached_sum.get("total_duels", 0))
                if cached_sum.get("demo_count") == demo_count
                else 0
            )

            layers_payload = [
                {
                    "id": lyr.id,
                    "label": lyr.label,
                    "image": lyr.image,
                    "z_min": lyr.z_min,
                    "z_max": lyr.z_max,
                }
                for lyr in ov.layers
            ]

            payload.append(
                {
                    "name": ov.name,
                    "display_name": ov.display_name,
                    "demo_count": demo_count,
                    "target_demos": TARGET_DEMOS_PER_MAP,
                    "total_kills": total_kills,
                    "total_duels": total_duels,
                    "date_range": date_range,
                    "teams": sorted(team_set)[:12],
                    "layers": layers_payload,
                    "pos_x": ov.pos_x,
                    "pos_y": ov.pos_y,
                    "scale": ov.scale,
                    "size": ov.size,
                    "image": ov.image,
                }
            )
        return payload


store = DataStore()

app = FastAPI(
    title="CS2 Angle Advantage Visualizer API",
    version="0.1.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
def health() -> dict[str, Any]:
    maps_meta = store.get_maps_meta()
    manifest, _ = store.get_manifest()
    total_demos = sum(len(v or []) for v in (manifest.get("maps", {}) or {}).values())
    return {
        "status": "ok",
        "maps_available": len(maps_meta),
        "total_demos": total_demos,
    }


@app.get("/api/maps")
def get_maps() -> list[dict[str, Any]]:
    return store.list_maps_payload()


@app.get("/api/maps/{map_name}/analysis")
def get_map_analysis(
    map_name: str,
    layer: str | None = Query(default=None),
    side: str = Query(default="all", pattern="^(all|CT|T|ct|t)$"),
    metric: str = Query(default="win_rate", pattern="^(kd|kda|win_rate|held)$"),
    rank_by: str = Query(default="win_rate", pattern="^(volume|win_rate|kd|kda|held)$"),
    phase: str = Query(default="all", pattern="^(all|pre_plant|post_plant)$"),
    weapon_class: str = Query(default="all"),
    exclude_flashed: bool = Query(default=False),
    exclude_smoke: bool = Query(default=False),
    top_n: int = Query(default=DEFAULT_TOP_N, ge=1, le=50),
    min_duels: int = Query(default=DEFAULT_MIN_DUELS, ge=1, le=100),
    sigma_units: float = Query(default=DEFAULT_SIGMA_UNITS, ge=10.0, le=200.0),
    max_hold_radius: float = Query(default=DEFAULT_MAX_HOLD_RADIUS, ge=40.0, le=250.0),
    min_hold_seconds: float = Query(default=DEFAULT_MIN_HOLD_SECONDS, ge=0.0, le=10.0),
    window_seconds: float = Query(default=DEFAULT_WINDOW_SECONDS, ge=1.0, le=5.0),
    cluster_radius_units: float = Query(
        default=DEFAULT_CLUSTER_RADIUS_UNITS, ge=30.0, le=200.0
    ),
) -> dict[str, Any]:
    maps_meta = store.get_maps_meta()
    if map_name not in maps_meta:
        raise HTTPException(status_code=404, detail=f"Map '{map_name}' not found")

    overview = maps_meta[map_name]
    cached = store.load_map_holds(
        map_name,
        max_hold_radius=max_hold_radius,
        window_seconds=window_seconds,
    )

    filters = AnalysisFilters(
        layer=layer,
        side=side,
        metric=metric,
        rank_by=rank_by,
        phase=phase,
        weapon_class=weapon_class,
        exclude_flashed=exclude_flashed,
        exclude_smoke=exclude_smoke,
        top_n=top_n,
        min_duels=min_duels,
        sigma_units=sigma_units,
        min_hold_seconds=min_hold_seconds,
        cluster_radius_units=cluster_radius_units,
    )

    analysis_key = (
        map_name,
        cached.manifest_mtime,
        layer,
        side.lower(),
        metric,
        rank_by,
        phase,
        weapon_class.lower(),
        exclude_flashed,
        exclude_smoke,
        top_n,
        min_duels,
        round(sigma_units, 1),
        round(max_hold_radius, 1),
        round(min_hold_seconds, 2),
        round(window_seconds, 2),
        round(cluster_radius_units, 1),
    )
    with store._lock:
        hit = store._analysis_cache.get(analysis_key)
        if hit is not None:
            store._analysis_cache.move_to_end(analysis_key)
            return hit

    result = analyze_map(
        map_name=map_name,
        overview=overview,
        holds_df=cached.holds_df,
        duels_df=cached.duels_df,
        demo_count=cached.demo_count,
        total_kills=cached.total_kills,
        filters=filters,
    )
    with store._lock:
        store._analysis_cache[analysis_key] = result
        while len(store._analysis_cache) > 64:
            store._analysis_cache.popitem(last=False)
    return result


@app.get("/api/maps/{map_name}/positions/{position_id}/duels")
def get_position_duels(
    map_name: str,
    position_id: str,
    layer: str | None = Query(default=None),
    side: str = Query(default="all", pattern="^(all|CT|T|ct|t)$"),
    metric: str = Query(default="win_rate", pattern="^(kd|kda|win_rate|held)$"),
    rank_by: str = Query(default="win_rate", pattern="^(volume|win_rate|kd|kda|held)$"),
    phase: str = Query(default="all", pattern="^(all|pre_plant|post_plant)$"),
    weapon_class: str = Query(default="all"),
    exclude_flashed: bool = Query(default=False),
    exclude_smoke: bool = Query(default=False),
    top_n: int = Query(default=DEFAULT_TOP_N, ge=1, le=50),
    min_duels: int = Query(default=DEFAULT_MIN_DUELS, ge=1, le=100),
    sigma_units: float = Query(default=DEFAULT_SIGMA_UNITS, ge=10.0, le=200.0),
    max_hold_radius: float = Query(default=DEFAULT_MAX_HOLD_RADIUS, ge=40.0, le=250.0),
    min_hold_seconds: float = Query(default=DEFAULT_MIN_HOLD_SECONDS, ge=0.0, le=10.0),
    window_seconds: float = Query(default=DEFAULT_WINDOW_SECONDS, ge=1.0, le=5.0),
    cluster_radius_units: float = Query(
        default=DEFAULT_CLUSTER_RADIUS_UNITS, ge=30.0, le=200.0
    ),
) -> dict[str, Any]:
    analysis = get_map_analysis(
        map_name=map_name,
        layer=layer,
        side=side,
        metric=metric,
        rank_by=rank_by,
        phase=phase,
        weapon_class=weapon_class,
        exclude_flashed=exclude_flashed,
        exclude_smoke=exclude_smoke,
        top_n=top_n,
        min_duels=min_duels,
        sigma_units=sigma_units,
        max_hold_radius=max_hold_radius,
        min_hold_seconds=min_hold_seconds,
        window_seconds=window_seconds,
        cluster_radius_units=cluster_radius_units,
    )
    for pos in analysis["positions"]:
        if pos["id"] == position_id:
            return {
                "position_id": position_id,
                "count": len(pos["duels_list"]),
                "duels_list": pos["duels_list"],
                "duels": pos["duels_list"],
            }
    raise HTTPException(
        status_code=404,
        detail=f"Position '{position_id}' not found for map '{map_name}'",
    )
