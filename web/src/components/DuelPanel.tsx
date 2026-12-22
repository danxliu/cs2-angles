'use client';

import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  ArrowsOutSimple,
  CaretLeft,
  CaretRight,
  Check,
  Copy,
  Crosshair,
  X,
} from '@phosphor-icons/react';
import type { DuelRecord, PositionItem } from '@/types/api';
import { withBasePath } from '@/lib/base-path';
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
  mapName: string;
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
  mapName,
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
  const [failedUrls, setFailedUrls] = useState<Set<string>>(() => new Set());
  const [expanded, setExpanded] = useState(false);
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copying' | 'copied' | 'error'>('idle');
  const [debugPayload, setDebugPayload] = useState<string | null>(null);
  const debugTextareaRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    if (copyStatus !== 'copied' && copyStatus !== 'error') return;
    const timer = window.setTimeout(
      () => setCopyStatus('idle'),
      copyStatus === 'copied' ? 1800 : 3000
    );
    return () => window.clearTimeout(timer);
  }, [copyStatus]);

  useEffect(() => {
    if (!debugPayload) return;
    const timer = window.setTimeout(() => {
      const el = debugTextareaRef.current;
      if (el) {
        el.focus();
        el.select();
      }
    }, 50);
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        e.preventDefault();
        setDebugPayload(null);
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => {
      window.clearTimeout(timer);
      window.removeEventListener('keydown', onKeyDown, true);
    };
  }, [debugPayload]);

  useEffect(() => {
    const el = rowRefs.current[selectedDuelIndex];
    if (el) {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    }
  }, [selectedDuelIndex, duels.length]);

  const total = duels.length;
  const currentNum = total > 0 ? selectedDuelIndex + 1 : 0;
  const selectedDuel = total > 0 ? duels[selectedDuelIndex] : null;
  const duelScreenshotUrl =
    selectedDuel && mapName
      ? withBasePath(
          `/screenshots/${encodeURIComponent(mapName)}/${encodeURIComponent(String(selectedDuel.id))}.webp`
        )
      : null;
  const screenshotUrl =
    duelScreenshotUrl && !failedUrls.has(duelScreenshotUrl) ? duelScreenshotUrl : null;
  const previewLabel = selectedDuel
    ? `${selectedDuel.holder_name} POV · ${formatWeaponName(selectedDuel.weapon)}`
    : '';
  const previewAlt = selectedDuel
    ? `${selectedDuel.holder_name} POV holding ${mapName}`
    : 'Angle preview';

  const markImageFailed = (url: string) => {
    setFailedUrls((prev) => {
      if (prev.has(url)) return prev;
      const next = new Set(prev);
      next.add(url);
      return next;
    });
  };

  const writeClipboard = async (text: string) => {
    if (navigator.clipboard?.writeText) {
      try {
        await navigator.clipboard.writeText(text);
        return;
      } catch {
        // Fall through to the legacy path when clipboard permission is denied.
      }
    }
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.style.position = 'fixed';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.focus();
    textarea.select();
    const ok = document.execCommand('copy');
    textarea.remove();
    if (!ok) throw new Error('Clipboard copy failed');
  };

  const handleCopyDebug = async () => {
    setCopyStatus('copying');
    const positionSummary: Record<string, unknown> = {
      ...(position as unknown as Record<string, unknown>),
    };
    delete positionSummary.duels_list;
    delete positionSummary.duels_records;
    const absoluteUrl = (url: string) => new URL(url, window.location.origin).href;

    const payload = {
      schema: 'cs2-angle-viz/debug/v2',
      captured_at: new Date().toISOString(),
      page_url: window.location.href,
      map_name: mapName,
      position: positionSummary,
      selected_duel_index: selectedDuelIndex,
      selected_duel_id: selectedDuel?.id ?? null,
      selected_duel: selectedDuel,
      duels,
      screenshots: {
        displayed: screenshotUrl ? absoluteUrl(screenshotUrl) : null,
        selected_duel_pov: duelScreenshotUrl ? absoluteUrl(duelScreenshotUrl) : null,
      },
    };

    const debugText = JSON.stringify(payload, null, 2);
    try {
      await writeClipboard(debugText);
      setCopyStatus('copied');
    } catch {
      setCopyStatus('error');
      setDebugPayload(debugText);
    }
  };

  const renderCopyDebugButton = (className?: string) => (
    <Button
      variant="outline"
      size="sm"
      onClick={handleCopyDebug}
      disabled={copyStatus === 'copying'}
      title="Copy angle, duel, and preview debug JSON"
      aria-label="Copy debug information for this angle"
      className={cn('h-7 gap-1.5 px-2', className)}
    >
      {copyStatus === 'copied' ? (
        <Check className="h-3.5 w-3.5" />
      ) : (
        <Copy className="h-3.5 w-3.5" />
      )}
      <span aria-live="polite">
        {copyStatus === 'copied'
          ? 'Copied'
          : copyStatus === 'error'
            ? 'Copy failed'
            : copyStatus === 'copying'
              ? 'Copying…'
              : 'Copy debug'}
      </span>
    </Button>
  );

  useEffect(() => {
    if (!expanded || debugPayload) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        e.stopPropagation();
        setExpanded(false);
      }
    };
    window.addEventListener('keydown', onKeyDown, true);
    return () => window.removeEventListener('keydown', onKeyDown, true);
  }, [expanded, debugPayload]);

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
          <div className="flex shrink-0 items-center gap-1">
            {renderCopyDebugButton()}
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

      {/* Per-duel POV screenshot */}
      {screenshotUrl && (
        <div className="shrink-0 border-b border-zinc-800 bg-black">
          <button
            type="button"
            onClick={() => setExpanded(true)}
            className="group relative block h-28 w-full overflow-hidden focus:outline-none sm:h-auto sm:aspect-video cursor-pointer"
            title="Expand POV screenshot"
          >
            <img
              src={screenshotUrl}
              alt={previewAlt}
              onError={() => markImageFailed(screenshotUrl)}
              className="h-full w-full object-cover transition-transform duration-200 group-hover:scale-[1.02]"
            />
            <div className="pointer-events-none absolute inset-0 bg-gradient-to-t from-black/70 via-transparent to-transparent" />
            <div className="pointer-events-none absolute right-2 bottom-1.5 left-2 flex items-center justify-between gap-2 text-[11px] text-zinc-200">
              <span className="truncate font-medium drop-shadow">{previewLabel}</span>
              <span className="inline-flex shrink-0 items-center gap-1 rounded bg-zinc-950/75 px-1.5 py-0.5 text-[10px] text-zinc-300 opacity-80 transition-opacity group-hover:opacity-100">
                <ArrowsOutSimple className="h-3 w-3" />
                Expand
              </span>
            </div>
          </button>
        </div>
      )}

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
      {/* Full-viewport lightbox for expanded POV screenshot */}
      {expanded &&
        screenshotUrl &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Angle POV screenshot"
            onClick={() => setExpanded(false)}
            className="fixed inset-0 z-50 flex items-center justify-center bg-black"
          >
            <img
              src={screenshotUrl}
              alt={previewAlt}
              className="h-full w-full object-contain"
            />
            <div
              onClick={(e) => e.stopPropagation()}
              className="absolute inset-x-0 top-0 flex items-start justify-between gap-3 bg-gradient-to-b from-black/80 via-black/40 to-transparent px-4 pt-3 pb-12 text-xs text-zinc-100"
            >
              <span className="min-w-0 truncate pt-1.5 font-medium drop-shadow">
                {selectedDuel ? (
                  <>
                    {selectedDuel.holder_name} vs {selectedDuel.enemy_name} ·{' '}
                    {selectedDuel.match_label ? `${selectedDuel.match_label} · ` : ''}
                    R{selectedDuel.round_num} · {formatWeaponName(selectedDuel.weapon)}
                  </>
                ) : (
                  previewLabel
                )}
              </span>
              <div className="flex shrink-0 items-center gap-1.5">
                {renderCopyDebugButton(
                  'border-zinc-700 bg-black/50 text-zinc-100 hover:bg-black/75 hover:text-white'
                )}
                <Button
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => setExpanded(false)}
                  aria-label="Close preview"
                  className="bg-black/50 text-zinc-100 hover:bg-black/75"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
            </div>
          </div>,
          document.body
        )}

      {/* Manual-copy fallback when the browser blocks clipboard access */}
      {debugPayload &&
        createPortal(
          <div
            role="dialog"
            aria-modal="true"
            aria-label="Copy debug JSON"
            onClick={() => setDebugPayload(null)}
            className="fixed inset-0 z-[60] flex items-center justify-center bg-black/80 p-4 backdrop-blur-sm"
          >
            <div
              onClick={(e) => e.stopPropagation()}
              className="flex max-h-[88dvh] w-full max-w-2xl flex-col overflow-hidden rounded-lg border border-zinc-700 bg-zinc-950 shadow-2xl"
            >
              <div className="flex items-center justify-between gap-3 border-b border-zinc-800 px-4 py-3 text-sm font-medium text-zinc-100">
                <span>Copy debug JSON</span>
                <Button
                  variant="ghost"
                  size="icon-sm"
                  onClick={() => setDebugPayload(null)}
                  aria-label="Close debug JSON"
                >
                  <X className="h-4 w-4" />
                </Button>
              </div>
              <div className="min-h-0 flex-1 space-y-2 p-4">
                <p className="text-xs text-zinc-400">
                  Automatic copy was blocked by the browser. The JSON below is selected—press
                  Ctrl+C (or Cmd+C on macOS) to copy it.
                </p>
                <textarea
                  ref={debugTextareaRef}
                  readOnly
                  value={debugPayload}
                  onFocus={(e) => e.currentTarget.select()}
                  style={{ height: 'min(50dvh, 420px)' }}
                  className="w-full resize-none rounded-md border border-zinc-800 bg-zinc-900 p-2 font-mono text-[11px] leading-relaxed text-zinc-200 outline-none focus:border-zinc-600"
                />
              </div>
              <div className="flex items-center justify-end gap-2 border-t border-zinc-800 px-4 py-3">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={async () => {
                    try {
                      await writeClipboard(debugPayload);
                      setDebugPayload(null);
                      setCopyStatus('copied');
                    } catch {
                      setCopyStatus('error');
                    }
                  }}
                >
                  Try copy again
                </Button>
                <Button variant="secondary" size="sm" onClick={() => setDebugPayload(null)}>
                  Close
                </Button>
              </div>
            </div>
          </div>,
          document.body
        )}
    </aside>
  );
}
