import type { HeatmapData, MetricType, XMarkerMode } from '@/types/api';
import { cn, formatSeconds } from '@/lib/utils';

interface LegendCardProps {
  metric: MetricType;
  heatmap: HeatmapData | null;
  xMode: XMarkerMode;
  onToggleXMode: (mode: XMarkerMode) => void;
}

export function LegendCard({ metric, heatmap, xMode, onToggleXMode }: LegendCardProps) {
  const isHeld = metric === 'held';

  let leftLabel = 'Low';
  let midLabel = 'Even';
  let rightLabel = 'High';
  let title = 'Angle Advantage';

  if (metric === 'win_rate') {
    title = 'Hold Win Rate';
    leftLabel = '35%';
    midLabel = '50%';
    rightLabel = '65%+';
  } else if (metric === 'kd') {
    title = 'Hold K/D Ratio';
    leftLabel = '0.55';
    midLabel = '1.0';
    rightLabel = '1.85+';
  } else if (metric === 'kda') {
    title = 'Hold KDA Ratio';
    leftLabel = '0.6';
    midLabel = '1.1';
    rightLabel = '2.0+';
  } else {
    title = 'Most Held Time';
    leftLabel = '0s';
    midLabel = '';
    rightLabel = heatmap?.max_held_s ? formatSeconds(heatmap.max_held_s) : 'High';
  }

  return (
    <div className="glass-panel pointer-events-auto absolute bottom-4 left-4 z-20 w-[238px] rounded-xl border border-slate-700/70 p-3 shadow-panel">
      {/* Heatmap Gradient Key */}
      <div className="space-y-1.5">
        <div className="flex items-center justify-between">
          <span className="text-[10px] font-semibold uppercase tracking-wider text-slate-300">
            {title}
          </span>
          {!isHeld && (
            <span className="font-mono text-[9px] text-slate-500">Bayesian smoothed</span>
          )}
        </div>
        <div
          className="h-2 w-full rounded-full ring-1 ring-inset ring-white/10"
          style={{
            background: isHeld
              ? 'linear-gradient(90deg, #312e81 0%, #0284c7 52%, #10b981 100%)'
              : 'linear-gradient(90deg, #dc2626 0%, #facc15 50%, #16a34a 100%)',
          }}
        />
        <div className="flex items-center justify-between font-mono text-[10px] text-slate-400">
          <span>{leftLabel}</span>
          {midLabel && <span>{midLabel}</span>}
          <span>{rightLabel}</span>
        </div>
      </div>

      <div className="my-2.5 h-px bg-slate-800/90" />

      {/* Duel Marker Key */}
      <div className="space-y-1.5 text-[10px] text-slate-300">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-emerald-500 ring-2 ring-emerald-400/35" />
            <span>Holder</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-rose-500 ring-2 ring-rose-400/35" />
            <span>Enemy</span>
          </div>
          <div className="flex items-center gap-1.5">
            <span className="inline-block w-4 border-t-2 border-dashed border-slate-200" />
            <span>Angle</span>
          </div>
        </div>

        {/* 1-click X marker preference toggle */}
        <div className="flex items-center justify-between pt-1">
          <span className="flex items-center gap-1 text-[10px] font-medium text-slate-400">
            <span className="inline-flex h-3.5 w-3.5 items-center justify-center rounded bg-slate-800 font-mono text-[9px] font-bold text-white">
              X
            </span>
            marks:
          </span>
          <div className="inline-flex rounded-md border border-slate-700/80 bg-slate-950/80 p-0.5">
            <button
              type="button"
              onClick={() => onToggleXMode('eliminated')}
              className={cn(
                'rounded px-1.5 py-0.5 text-[10px] font-medium transition-colors',
                xMode === 'eliminated'
                  ? 'bg-slate-700 text-white'
                  : 'text-slate-400 hover:text-slate-200'
              )}
            >
              Eliminated
            </button>
            <button
              type="button"
              onClick={() => onToggleXMode('winner')}
              className={cn(
                'rounded px-1.5 py-0.5 text-[10px] font-medium transition-colors',
                xMode === 'winner'
                  ? 'bg-slate-700 text-white'
                  : 'text-slate-400 hover:text-slate-200'
              )}
            >
              Winner
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
