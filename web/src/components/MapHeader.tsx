'use client';

import type { AnalysisSummary, MapSummary } from '@/types/api';
import { cn, formatPct } from '@/lib/utils';

interface MapHeaderProps {
  maps: MapSummary[];
  selectedMap: string | null;
  onSelectMap: (mapName: string) => void;
  summary: AnalysisSummary | null;
  loadingMaps: boolean;
}

export function MapHeader({
  maps,
  selectedMap,
  onSelectMap,
  summary,
  loadingMaps,
}: MapHeaderProps) {
  return (
    <header className="flex h-12 shrink-0 items-center justify-between gap-4 border-b border-zinc-800 bg-[#09090b] px-4">
      {/* Left: Brand wordmark + Map Tabs */}
      <div className="flex min-w-0 items-center gap-4">
        <span className="shrink-0 text-sm font-semibold tracking-tight text-zinc-50">
          CS2 Angles
        </span>

        <div className="h-4 w-px shrink-0 bg-zinc-800" />

        <nav
          aria-label="Active Duty maps"
          className="flex min-w-0 items-center gap-1 overflow-x-auto"
        >
          {loadingMaps && maps.length === 0 ? (
            <span className="px-2 text-xs text-zinc-500">Loading maps…</span>
          ) : (
            maps.map((m) => {
              const active = m.name === selectedMap;
              return (
                <button
                  key={m.name}
                  type="button"
                  onClick={() => onSelectMap(m.name)}
                  className={cn(
                    'inline-flex shrink-0 items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition-colors cursor-pointer whitespace-nowrap',
                    active
                      ? 'bg-zinc-800 text-zinc-50'
                      : 'text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200'
                  )}
                >
                  <span>{m.display_name}</span>
                  <span
                    className={cn(
                      'text-[11px] tabular-nums',
                      active ? 'text-zinc-400' : 'text-zinc-500'
                    )}
                  >
                    {m.demo_count}
                  </span>
                </button>
              );
            })
          )}
        </nav>
      </div>

      {/* Right: Quiet inline summary stats */}
      <div className="hidden shrink-0 items-center gap-1.5 text-xs text-zinc-400 tabular-nums md:flex">
        {summary ? (
          <>
            <span>{summary.total_hold_duels.toLocaleString()} duels</span>
            <span className="text-zinc-600">·</span>
            <span>{formatPct(summary.ct_win_rate, 0)} CT</span>
          </>
        ) : (
          <span className="text-zinc-600">—</span>
        )}
      </div>
    </header>
  );
}
