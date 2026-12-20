'use client';

import { useEffect, useRef } from 'react';
import { CaretLeft, CaretRight, Crosshair, X } from '@phosphor-icons/react';
import type { DuelRecord, PositionItem } from '@/types/api';
import {
  cn,
  formatKd,
  formatPct,
  formatSeconds,
  formatUnits,
  formatWeaponName,
  wrTextClass,
} from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';

interface DuelPanelProps {
  position: PositionItem;
  duels: DuelRecord[];
  selectedDuelIndex: number;
  loadingDuels: boolean;
  onSelectDuel: (index: number) => void;
  onPrev: () => void;
  onNext: () => void;
  onClose: () => void;
}

export function DuelPanel({
  position,
  duels,
  selectedDuelIndex,
  loadingDuels,
  onSelectDuel,
  onPrev,
  onNext,
  onClose,
}: DuelPanelProps) {
  const rowRefs = useRef<(HTMLButtonElement | null)[]>([]);

  useEffect(() => {
    const el = rowRefs.current[selectedDuelIndex];
    if (el) {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }, [selectedDuelIndex, duels.length]);

  const total = duels.length;
  const currentNum = total > 0 ? selectedDuelIndex + 1 : 0;

  const ctPct =
    position.duels > 0
      ? Math.round((position.ct_count / position.duels) * 100)
      : 0;
  const sideSummary =
    ctPct >= 50 ? `CT ${ctPct}%` : `T ${100 - ctPct}%`;

  const topWeaponsText = (position.top_weapons ?? [])
    .slice(0, 3)
    .map(formatWeaponName)
    .join(', ');

  return (
    <aside
      aria-label="Angle duel breakdown"
      data-no-pan="true"
      data-no-zoom="true"
      className="absolute inset-x-0 bottom-0 top-auto z-30 flex max-h-[38dvh] w-full flex-col border-t border-zinc-800 bg-zinc-950/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md sm:inset-x-auto sm:top-0 sm:right-0 sm:bottom-0 sm:max-h-none sm:w-[340px] sm:border-t-0 sm:border-l sm:pb-0"
    >
      {/* Header */}
      <div className="shrink-0 space-y-1.5 border-b border-zinc-800 px-3 py-2 sm:space-y-3 sm:px-4 sm:py-3">
        <div className="flex items-start justify-between gap-2">
          <div className="flex items-baseline gap-2 sm:block">
            <h2 className="text-sm font-semibold text-zinc-50 tabular-nums">
              Angle #{position.rank}
            </h2>
            <p className="text-xs text-zinc-400 tabular-nums sm:mt-0.5">
              {position.duels} duels · {sideSummary}
            </p>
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

        {/* 3-column metrics strip */}
        <div className="grid grid-cols-3 divide-x divide-zinc-800 border-y border-zinc-800/80 py-1.5 text-center tabular-nums sm:py-2">
          <div className="px-1">
            <div className="text-[11px] text-zinc-400">Win %</div>
            <div className={cn('mt-0.5 text-sm font-semibold', wrTextClass(position.win_rate))}>
              {formatPct(position.win_rate, 0)}
            </div>
          </div>
          <div className="px-1">
            <div className="text-[11px] text-zinc-400">KDA</div>
            <div className="mt-0.5 text-sm font-semibold text-zinc-100">
              {formatKd(position.kda)}
            </div>
          </div>
          <div className="px-1">
            <div className="text-[11px] text-zinc-400">K / D / A</div>
            <div className="mt-0.5 text-sm font-semibold text-zinc-100">
              {position.kills} / {position.deaths} / {position.assists}
            </div>
          </div>
        </div>

        {/* Subtle single summary line */}
        <p className="truncate text-[11px] text-zinc-400 tabular-nums">
          Avg hold {formatSeconds(position.avg_hold_seconds)} · HS{' '}
          {formatPct(position.hs_rate, 0)}
          {topWeaponsText ? ` · ${topWeaponsText}` : ''}
        </p>
      </div>

      {/* Stepper row */}
      <div className="flex shrink-0 items-center justify-between border-b border-zinc-800 bg-[#111113] px-3 py-1.5 sm:py-2">
        <Button
          variant="outline"
          size="sm"
          onClick={onPrev}
          disabled={total <= 1}
          className="gap-1"
          title="Previous duel (←)"
        >
          <CaretLeft className="h-3.5 w-3.5" />
          Prev
        </Button>

        <span className="text-xs font-medium text-zinc-300 tabular-nums">
          {currentNum} / {total}
        </span>

        <Button
          variant="outline"
          size="sm"
          onClick={onNext}
          disabled={total <= 1}
          className="gap-1"
          title="Next duel (→)"
        >
          Next
          <CaretRight className="h-3.5 w-3.5" />
        </Button>
      </div>

      {/* Hairline-divided scrollable duel list */}
      <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-zinc-800/70">
        {loadingDuels ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 7 }).map((_, i) => (
              <Skeleton key={i} className="h-12 w-full" />
            ))}
          </div>
        ) : duels.length === 0 ? (
          <div className="flex h-40 flex-col items-center justify-center gap-1.5 px-4 text-center">
            <Crosshair className="h-5 w-5 text-zinc-600" />
            <p className="text-xs text-zinc-400">No duel records returned</p>
          </div>
        ) : (
          duels.map((duel, idx) => {
            const active = idx === selectedDuelIndex;
            const win = duel.holder_won;

            return (
              <button
                key={duel.id ?? idx}
                ref={(el) => {
                  rowRefs.current[idx] = el;
                }}
                type="button"
                onClick={() => onSelectDuel(idx)}
                className={cn(
                  'w-full border-l-2 px-3.5 py-2.5 text-left transition-colors cursor-pointer',
                  active
                    ? 'border-l-zinc-200 bg-zinc-900'
                    : 'border-l-transparent hover:bg-zinc-900/50'
                )}
              >
                <div className="flex items-center justify-between gap-2 text-xs">
                  <div className="flex min-w-0 items-center gap-2">
                    <span
                      className={cn(
                        'w-3 shrink-0 font-semibold tabular-nums',
                        win ? 'text-emerald-400' : 'text-rose-400'
                      )}
                    >
                      {win ? 'W' : 'L'}
                    </span>
                    <span className="truncate font-medium text-zinc-100">
                      {duel.holder_name}{' '}
                      <span className="font-normal text-zinc-500">vs</span>{' '}
                      {duel.enemy_name}
                    </span>
                  </div>
                  <span className="shrink-0 text-[11px] text-zinc-500 tabular-nums">
                    {duel.holder_side}
                  </span>
                </div>

                <div className="mt-0.5 truncate pl-5 text-[11px] text-zinc-400 tabular-nums">
                  {duel.match_label ? `${duel.match_label} · ` : ''}R
                  {duel.round_num} · {formatWeaponName(duel.weapon)} ·{' '}
                  {formatSeconds(duel.hold_duration_s)} ·{' '}
                  {formatUnits(duel.distance_units)}
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
