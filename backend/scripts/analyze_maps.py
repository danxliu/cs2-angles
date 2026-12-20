"""CLI script to run hold detection & analytics across all maps in manifest.json.

Populates ``data/cache/maps_summary.json`` and prints a concise per-map table
of demos, kills, hold duels, average hold duration, and Top-3 angle stats.
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.analytics import AnalysisFilters, analyze_map
from app.main import store


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze parsed CS2 demos per map.")
    parser.add_argument(
        "--map",
        dest="map_name",
        default=None,
        help="Optional single map name (e.g. de_mirage).",
    )
    parser.add_argument("--metric", default="win_rate", choices=["kd", "kda", "win_rate", "held"])
    parser.add_argument("--rank-by", default="win_rate", choices=["win_rate", "kd", "kda", "held", "volume"])
    parser.add_argument("--min-duels", type=int, default=6)
    args = parser.parse_args()

    maps_meta = store.get_maps_meta()
    manifest, _ = store.get_manifest()
    manifest_maps = manifest.get("maps", {}) or {}

    targets = [args.map_name] if args.map_name else sorted(maps_meta.keys())

    print(
        f"{'Map':<18} {'Demos':>5} {'Kills':>6} {'HoldDuels':>9} {'AvgHold':>8} "
        f"{'CT WR':>7} {'TopPos':>6} {'Time(s)':>8}",
        flush=True,
    )
    print("-" * 78, flush=True)

    for map_name in targets:
        if map_name not in maps_meta:
            print(f"{map_name:<18} (not in maps_meta.json)", flush=True)
            continue
        entries = manifest_maps.get(map_name, []) or []
        if not entries:
            print(f"{map_name:<18} {0:>5} {0:>6} {0:>9} {'-':>8} {'-':>7} {0:>6} {0.0:>8.2f}", flush=True)
            continue

        t0 = time.perf_counter()
        cached = store.load_map_holds(map_name)
        ov = maps_meta[map_name]

        for lyr in ov.layers:
            res = analyze_map(
                map_name=map_name,
                overview=ov,
                holds_df=cached.holds_df,
                duels_df=cached.duels_df,
                demo_count=cached.demo_count,
                total_kills=cached.total_kills,
                filters=AnalysisFilters(
                    layer=lyr.id,
                    metric=args.metric,
                    rank_by=args.rank_by,
                    min_duels=args.min_duels,
                ),
            )
            dt = time.perf_counter() - t0
            s = res["summary"]
            label = map_name if len(ov.layers) == 1 else f"{map_name}:{lyr.id}"
            print(
                f"{label:<18} {s['demo_count']:>5} {s['total_kills']:>6} "
                f"{s['total_hold_duels']:>9} {s['avg_hold_seconds']:>7.2f}s "
                f"{s['ct_win_rate'] * 100:>6.1f}% {len(res['positions']):>6} {dt:>8.2f}",
                flush=True,
            )
            t0 = time.perf_counter()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
