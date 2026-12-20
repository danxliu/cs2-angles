import { Crosshair, Clock, Shield, Swords } from 'lucide-react';
import type { AnalysisSummary, MapSummary } from '@/types/api';
import { cn, formatPct, formatSeconds } from '@/lib/utils';
import { Skeleton } from '@/components/ui/skeleton';

interface MapSelectorProps {
  maps: MapSummary[];
  selectedMap: string | null;
  onSelectMap: (mapName: string) => void;
  summary: AnalysisSummary | null;
  loadingMaps: boolean;
  loadingAnalysis: boolean;
}

export function MapSelector({
  maps,
  selectedMap,
  onSelectMap,
  summary,
  loadingMaps,
  loadingAnalysis,
}: MapSelectorProps) {
  return (
    <header className="relative z-30 flex h-14 shrink-0 items-center justify-between gap-4 border-b border-slate-800/90 bg-[#0b101d]/95 px-4 backdrop-blur-md">
      {/* Brand */}
      <div className="flex shrink-0 items-center gap-2.5">
        <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-emerald-500/20 to-sky-500/15 ring-1 ring-emerald-500/35">
          <Crosshair className="h-4 w-4 text-emerald-400" />
        </div>
        <div className="leading-tight">
          <div className="flex items-center gap-1.5">
            <span className="text-sm font-bold tracking-tight text-white">CS2 Angle Lab</span>
            <span className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1 py-px font-mono text-[9px] font-semibold uppercase tracking-wider text-emerald-300">
              Pro
            </span>
          </div>
          <p className="hidden text-[10px] font-medium text-slate-400 xl:block">
            Hold-angle advantage visualizer
          </p>
        </div>
      </div>

      {/* Map Tabs */}
      <nav
        aria-label="Maps"
        className="flex min-w-0 flex-1 items-center gap-1 overflow-x-auto no-scrollbar py-1"
      >
        {loadingMaps ? (
          <div className="flex items-center gap-1.5">
            {Array.from({ length: 7 }).map((_, i) => (
              <Skeleton key={i} className="h-8 w-20 rounded-lg" />
            ))}
          </div>
        ) : (
          maps.map((m) => {
            const isActive = selectedMap === m.name;
            const hasDemos = m.demo_count > 0;
            return (
              <button
                key={m.name}
                type="button"
                disabled={!hasDemos}
                onClick={() => hasDemos && onSelectMap(m.name)}
                title={
                  hasDemos
                    ? `${m.display_name} — ${m.demo_count} pro matches (${m.total_duels || m.total_kills} events)`
                    : `${m.display_name} — No demos ingested yet`
                }
                className={cn(
                  'group inline-flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition-all',
                  isActive
                    ? 'border-emerald-500/50 bg-emerald-500/12 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.06)]'
                    : hasDemos
                      ? 'border-transparent bg-slate-900/50 text-slate-300 hover:border-slate-700/80 hover:bg-slate-800/75 hover:text-white'
                      : 'cursor-not-allowed border-transparent bg-slate-900/25 text-slate-500 opacity-55'
                )}
              >
                <span>{m.display_name}</span>
                <span
                  className={cn(
                    'rounded px-1.5 py-px font-mono text-[10px] font-semibold leading-tight',
                    isActive
                      ? 'bg-emerald-500/25 text-emerald-200'
                      : hasDemos
                        ? 'bg-slate-800 text-slate-400 group-hover:text-slate-200'
                        : 'bg-slate-800/60 text-slate-500'
                  )}
                >
                  {m.demo_count}
                </span>
              </button>
            );
          })
        )}
      </nav>

      {/* Summary Chips */}
      <div className="hidden shrink-0 items-center gap-2 lg:flex">
        <SummaryChip
          icon={<Swords className="h-3.5 w-3.5 text-emerald-400" />}
          label="Hold Duels"
          value={summary ? summary.total_hold_duels.toLocaleString() : '—'}
          loading={loadingAnalysis && !summary}
        />
        <SummaryChip
          icon={<Clock className="h-3.5 w-3.5 text-sky-400" />}
          label="Avg Hold"
          value={summary ? formatSeconds(summary.avg_hold_seconds) : '—'}
          loading={loadingAnalysis && !summary}
        />
        <SummaryChip
          icon={<Shield className="h-3.5 w-3.5 text-indigo-400" />}
          label="CT Win"
          value={summary ? formatPct(summary.ct_win_rate, 1) : '—'}
          loading={loadingAnalysis && !summary}
          accent="text-indigo-200"
        />
      </div>
    </header>
  );
}

function SummaryChip({
  icon,
  label,
  value,
  loading,
  accent,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
  loading?: boolean;
  accent?: string;
}) {
  return (
    <div className="flex items-center gap-2 rounded-lg border border-slate-800 bg-slate-900/75 px-2.5 py-1.5">
      {icon}
      <div className="flex flex-col leading-none">
        <span className="text-[9px] font-medium uppercase tracking-wider text-slate-400">
          {label}
        </span>
        {loading ? (
          <Skeleton className="mt-1 h-3 w-10" />
        ) : (
          <span className={cn('mt-0.5 font-mono text-xs font-semibold text-slate-100', accent)}>
            {value}
          </span>
        )}
      </div>
    </div>
  );
}
