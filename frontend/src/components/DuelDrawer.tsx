import { useEffect, useRef } from 'react';
import {
  ChevronLeft,
  ChevronRight,
  Clock,
  Crosshair,
  EyeOff,
  Flame,
  Shield,
  Target,
  Wind,
  X,
} from 'lucide-react';
import type { DuelRecord, MetricType, PositionItem } from '@/types/api';
import {
  cn,
  formatDateShort,
  formatKd,
  formatPct,
  formatSeconds,
  formatUnits,
  formatWeaponName,
  kdTextClass,
  positionDotColor,
  wrTextClass,
} from '@/lib/utils';
import { Badge } from '@/components/ui/badge';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

interface DuelDrawerProps {
  position: PositionItem;
  duels: DuelRecord[];
  selectedDuelIndex: number;
  loadingDuels: boolean;
  metric: MetricType;
  onSelectDuel: (index: number) => void;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}

export function DuelDrawer({
  position,
  duels,
  selectedDuelIndex,
  loadingDuels,
  metric,
  onSelectDuel,
  onPrev,
  onNext,
  onClose,
}: DuelDrawerProps) {
  const rowRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // Smoothly scroll the active duel row into view whenever index changes
  useEffect(() => {
    const el = rowRefs.current[selectedDuelIndex];
    if (el) {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }, [selectedDuelIndex, duels.length]);

  const total = duels.length;
  const currentNum = total > 0 ? selectedDuelIndex + 1 : 0;

  return (
    <aside
      aria-label="Position duel breakdown"
      className="animate-slide-in-right relative z-30 flex h-full w-[388px] max-w-[92vw] shrink-0 flex-col border-l border-slate-800/90 bg-[#0b101d]/97 shadow-panel backdrop-blur-xl"
    >
      {/* Header */}
      <div className="shrink-0 space-y-3 border-b border-slate-800/90 p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-center gap-2.5">
            <div
              className="flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-extrabold text-slate-950 shadow-md ring-2 ring-white/20"
              style={{ backgroundColor: positionDotColor(position, metric) }}
            >
              {position.rank}
            </div>
            <div>
              <h2 className="text-sm font-bold tracking-tight text-white">
                Angle #{position.rank}
              </h2>
              <p className="font-mono text-[10px] text-slate-400">
                {position.duels} hold duels · Yaw {Math.round(position.dominant_yaw)}°
              </p>
            </div>
          </div>
          <Button
            variant="ghost"
            size="icon-sm"
            onClick={onClose}
            title="Close (Esc)"
            aria-label="Close panel"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        {/* Big Stat Cards */}
        <div className="grid grid-cols-3 gap-2">
          <StatCard
            label="K/D"
            value={formatKd(position.kd)}
            valueClass={kdTextClass(position.kd)}
          />
          <StatCard
            label="KDA"
            value={formatKd(position.kda)}
            valueClass="text-slate-100"
          />
          <StatCard
            label="Win %"
            value={formatPct(position.win_rate, 0)}
            valueClass={wrTextClass(position.win_rate)}
          />
        </div>

        {/* Compact Detail Pills */}
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge variant="default" className="font-mono">
            {position.kills}K / {position.deaths}D / {position.assists}A
          </Badge>
          <Badge variant="default" className="font-mono">
            <Clock className="h-2.5 w-2.5 text-slate-400" />
            {formatSeconds(position.avg_hold_seconds)} avg
          </Badge>
          <Badge variant="sky" className="font-mono">
            <Shield className="h-2.5 w-2.5" />
            CT {position.ct_count} / T {position.t_count}
          </Badge>
          <Badge variant="amber" className="font-mono">
            <Crosshair className="h-2.5 w-2.5" />
            {formatPct(position.hs_rate, 0)} HS
          </Badge>
        </div>

        {/* Top Weapons */}
        {position.top_weapons && position.top_weapons.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
            <span className="text-[10px] font-medium uppercase tracking-wider text-slate-500">
              Top:
            </span>
            {position.top_weapons.slice(0, 4).map((w) => (
              <span
                key={w}
                className="rounded border border-slate-700/70 bg-slate-900/90 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-300"
              >
                {formatWeaponName(w)}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Duel Stepper */}
      <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-800/90 bg-slate-950/60 px-4 py-2.5">
        <Button
          variant="outline"
          size="sm"
          onClick={onPrev}
          disabled={total <= 1}
          className="gap-1"
          title="Previous duel (←)"
        >
          <ChevronLeft className="h-3.5 w-3.5" />
          Prev
        </Button>

        <div className="text-center">
          <div className="font-mono text-xs font-semibold text-white">
            Duel {currentNum} <span className="text-slate-500">/ {total}</span>
          </div>
          <div className="text-[9px] text-slate-500">Use ← / → keys · Esc to close</div>
        </div>

        <Button
          variant="outline"
          size="sm"
          onClick={onNext}
          disabled={total <= 1}
          className="gap-1"
          title="Next duel (→)"
        >
          Next
          <ChevronRight className="h-3.5 w-3.5" />
        </Button>
      </div>

      {/* Scrollable Duel List */}
      <div className="flex-1 space-y-2 overflow-y-auto p-3">
        {loadingDuels ? (
          <div className="space-y-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <Skeleton key={i} className="h-[88px] w-full rounded-xl" />
            ))}
          </div>
        ) : duels.length === 0 ? (
          <div className="flex h-40 flex-col items-center justify-center rounded-xl border border-dashed border-slate-800 text-center">
            <Target className="mb-2 h-5 w-5 text-slate-600" />
            <p className="text-xs font-medium text-slate-400">No duel records returned</p>
          </div>
        ) : (
          duels.map((duel, idx) => {
            const active = idx === selectedDuelIndex;
            const win = duel.holder_won;
            const isPost = duel.phase === 'post_plant';

            return (
              <button
                key={duel.id ?? idx}
                ref={(el) => {
                  rowRefs.current[idx] = el;
                }}
                type="button"
                onClick={() => onSelectDuel(idx)}
                className={cn(
                  'w-full rounded-xl border p-2.5 text-left transition-all',
                  active
                    ? win
                      ? 'border-emerald-500/60 bg-emerald-500/[0.08] shadow-[inset_0_0_0_1px_rgba(16,185,129,0.2)]'
                      : 'border-rose-500/60 bg-rose-500/[0.08] shadow-[inset_0_0_0_1px_rgba(244,63,94,0.2)]'
                    : 'border-slate-800/80 bg-slate-900/55 hover:border-slate-700 hover:bg-slate-800/60'
                )}
              >
                {/* Row 1: WIN/LOSS, Side, Match + Round */}
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <Badge variant={win ? 'emerald' : 'rose'} className="px-1.5 py-0 font-mono font-bold">
                      {win ? 'WIN' : 'LOSS'}
                    </Badge>
                    <Badge
                      variant={duel.holder_side === 'CT' ? 'sky' : 'amber'}
                      className="px-1.5 py-0 font-mono"
                    >
                      {duel.holder_side}
                    </Badge>
                    <span className="font-mono text-[10px] font-semibold text-slate-300">
                      R{duel.round_num}
                    </span>
                    {isPost && (
                      <Badge variant="violet" className="px-1 py-0 text-[9px]">
                        <Flame className="h-2.5 w-2.5" />
                        Post
                      </Badge>
                    )}
                  </div>
                  <span className="font-mono text-[10px] text-slate-500">
                    {formatDateShort(duel.match_date)}
                  </span>
                </div>

                {/* Row 2: Match label */}
                {duel.match_label && (
                  <div className="mt-1 truncate text-[10px] font-medium text-slate-400">
                    {duel.match_label}
                  </div>
                )}

                {/* Row 3: Holder vs Enemy */}
                <div className="mt-1.5 flex items-center gap-1.5 text-xs">
                  <span className="inline-flex h-2 w-2 shrink-0 rounded-full bg-emerald-500" />
                  <span
                    className={cn(
                      'truncate font-semibold',
                      win ? 'text-white' : 'text-slate-300 line-through decoration-rose-400/70'
                    )}
                  >
                    {duel.holder_name || 'Holder'}
                  </span>
                  <span className="text-[10px] font-medium text-slate-500">vs</span>
                  <span className="inline-flex h-2 w-2 shrink-0 rounded-full bg-rose-500" />
                  <span
                    className={cn(
                      'truncate font-semibold',
                      !win ? 'text-white' : 'text-slate-300 line-through decoration-rose-400/70'
                    )}
                  >
                    {duel.enemy_name || 'Enemy'}
                  </span>
                </div>

                {/* Row 4: Weapon + modifier chips */}
                <div className="mt-2 flex flex-wrap items-center gap-1">
                  <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-slate-200">
                    {formatWeaponName(duel.weapon)}
                  </span>
                  {duel.headshot && (
                    <Badge variant="amber" className="px-1 py-0 text-[9px]">
                      HS
                    </Badge>
                  )}
                  {duel.throughsmoke && (
                    <Badge variant="outline" className="px-1 py-0 text-[9px] text-slate-300">
                      <Wind className="h-2.5 w-2.5" />
                      Smoke
                    </Badge>
                  )}
                  {duel.wallbang && (
                    <Badge variant="outline" className="px-1 py-0 text-[9px] text-slate-300">
                      Wall
                    </Badge>
                  )}
                  {duel.attackerblind && (
                    <Badge variant="outline" className="px-1 py-0 text-[9px] text-amber-200">
                      <EyeOff className="h-2.5 w-2.5" />
                      Blind
                    </Badge>
                  )}
                  <span className="ml-auto font-mono text-[10px] text-slate-400">
                    Held {formatSeconds(duel.hold_duration_s)} · {formatUnits(duel.distance_units)}
                  </span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}

function StatCard({
  label,
  value,
  valueClass,
}: {
  label: string;
  value: string;
  valueClass?: string;
}) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/80 px-2.5 py-2 text-center">
      <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
        {label}
      </div>
      <div className={cn('mt-0.5 font-mono text-lg font-bold leading-tight', valueClass)}>
        {value}
      </div>
    </div>
  );
}
