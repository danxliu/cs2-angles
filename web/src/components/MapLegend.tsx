'use client';

import { X } from '@phosphor-icons/react';
import type { HeatmapData, MetricType, XMarkerMode } from '@/types/api';
import { formatSeconds } from '@/lib/utils';

interface MapLegendProps {
  metric: MetricType;
  heatmap: HeatmapData | null;
  xMode: XMarkerMode;
}

export function MapLegend({ metric, heatmap, xMode }: MapLegendProps) {
  const isHeld = metric === 'held';
  const title =
    metric === 'win_rate' ? 'Win %' : metric === 'kda' ? 'KDA' : 'Most Held';

  const gradient = isHeld
    ? 'linear-gradient(90deg, #312e81 0%, #06b6d4 50%, #34d399 100%)'
    : 'linear-gradient(90deg, #dc2626 0%, #facc15 50%, #16a34a 100%)';

  const stops =
    metric === 'win_rate'
      ? ['35%', '50%', '65%+']
      : metric === 'kda'
        ? ['0.6', '1.1', '2.0+']
        : ['0s', heatmap?.max_held_s ? formatSeconds(heatmap.max_held_s) : 'max'];

  return (
    <div
      data-no-pan="true"
      data-no-zoom="true"
      className="pointer-events-auto absolute bottom-[max(0.75rem,env(safe-area-inset-bottom))] left-3 z-20 flex max-w-[calc(100%-4.5rem)] flex-col gap-1.5 rounded-md border border-zinc-800/80 bg-zinc-950/85 px-2.5 py-2 text-[11px] text-zinc-400 backdrop-blur-sm sm:bottom-4 sm:left-4 sm:max-w-none sm:gap-2 sm:px-3"
    >
      <div className="flex items-center gap-2.5 sm:gap-3">
        <span className="w-14 shrink-0 font-medium text-zinc-300 sm:w-16">{title}</span>
        <div className="w-28 space-y-1 sm:w-36">
          <div className="h-1.5 w-full rounded-sm" style={{ background: gradient }} />
          <div className="flex items-center justify-between text-[10px] text-zinc-400 tabular-nums">
            {stops.map((s) => (
              <span key={s}>{s}</span>
            ))}
          </div>
        </div>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 border-t border-zinc-800/80 pt-1.5 text-[10px] text-zinc-400">
        <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 sm:gap-x-3">
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-green-500" />
            Holder
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="h-2 w-2 rounded-full bg-red-500" />
            Enemy
          </span>
          <span className="inline-flex items-center gap-1">
            <span className="inline-block w-3 border-t border-dashed border-zinc-200" />
            Line
          </span>
          <span className="inline-flex items-center gap-1">
            <X className="h-2.5 w-2.5 text-zinc-200" weight="bold" />
            {xMode === 'eliminated' ? 'Eliminated' : 'Winner'}
          </span>
        </div>
        <a
          href="https://setpos.gg"
          target="_blank"
          rel="noreferrer"
          title="Vector minimaps by setpos.gg (CC BY 4.0)"
          className="text-[10px] text-zinc-500 transition-colors hover:text-zinc-300"
        >
          setpos.gg
        </a>
      </div>
    </div>
  );
}
