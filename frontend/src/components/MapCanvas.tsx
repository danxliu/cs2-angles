import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  Compass,
  Maximize2,
  Minus,
  Plus,
  RefreshCw,
} from 'lucide-react';
import type {
  DuelRecord,
  HeatmapData,
  MetricType,
  PositionItem,
  XMarkerMode,
} from '@/types/api';
import {
  cn,
  formatKd,
  formatPct,
  formatSeconds,
  formatUnits,
  formatWeaponName,
  kdTextClass,
  positionDotColor,
  wrTextClass,
  yawToRadarDir,
} from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { LegendCard } from '@/components/LegendCard';

interface MapCanvasProps {
  mapImage: string | null;
  mapDisplayName: string;
  heatmap: HeatmapData | null;
  positions: PositionItem[];
  metric: MetricType;
  overlayOpacity: number;
  showAllDuelLines: boolean;
  selectedPosition: PositionItem | null;
  positionDuels: DuelRecord[];
  selectedDuel: DuelRecord | null;
  onSelectPosition: (pos: PositionItem | null) => void;
  xMode: XMarkerMode;
  onToggleXMode: (mode: XMarkerMode) => void;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  hasDemos: boolean;
}

const MAP_SIZE = 1024;
const MIN_ZOOM = 0.75;
const MAX_ZOOM = 7.0;

interface Transform {
  x: number;
  y: number;
  scale: number;
}

/** Build an SVG arc wedge path for the dominant sightline cone centered at (cx, cy). */
function buildSightlineWedge(
  cx: number,
  cy: number,
  yawDeg: number,
  length: number,
  halfAngleDeg = 18
): string {
  const startRad = ((yawDeg - halfAngleDeg) * Math.PI) / 180;
  const endRad = ((yawDeg + halfAngleDeg) * Math.PI) / 180;
  // Source 2 +Y up = SVG -Y up
  const x1 = cx + Math.cos(startRad) * length;
  const y1 = cy - Math.sin(startRad) * length;
  const x2 = cx + Math.cos(endRad) * length;
  const y2 = cy - Math.sin(endRad) * length;
  return `M ${cx} ${cy} L ${x1} ${y1} A ${length} ${length} 0 0 0 ${x2} ${y2} Z`;
}

export function MapCanvas({
  mapImage,
  mapDisplayName,
  heatmap,
  positions,
  metric,
  overlayOpacity,
  showAllDuelLines,
  selectedPosition,
  positionDuels,
  selectedDuel,
  onSelectPosition,
  xMode,
  onToggleXMode,
  loading,
  error,
  onRetry,
  hasDemos,
}: MapCanvasProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [transform, setTransform] = useState<Transform>({ x: 0, y: 0, scale: 1 });
  const [baseSize, setBaseSize] = useState(720);
  const [hoveredPos, setHoveredPos] = useState<PositionItem | null>(null);
  const [pointerPos, setPointerPos] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const [isDragging, setIsDragging] = useState(false);

  const dragRef = useRef<{
    active: boolean;
    moved: boolean;
    startX: number;
    startY: number;
    originX: number;
    originY: number;
    resetTimer: number | null;
  }>({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
    originX: 0,
    originY: 0,
    resetTimer: null,
  });

  useEffect(() => {
    return () => {
      if (dragRef.current.resetTimer !== null) {
        window.clearTimeout(dragRef.current.resetTimer);
      }
    };
  }, []);

  // Fit radar square nicely inside available viewport
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      const pad = 28;
      const side = Math.max(280, Math.min(rect.width - pad, rect.height - pad));
      setBaseSize(side);
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const resetView = useCallback(() => {
    setTransform({ x: 0, y: 0, scale: 1 });
  }, []);

  // Reset pan/zoom when map image changes (different map)
  const prevMapNameRef = useRef(mapDisplayName);
  useEffect(() => {
    if (prevMapNameRef.current !== mapDisplayName) {
      prevMapNameRef.current = mapDisplayName;
      resetView();
      setHoveredPos(null);
    }
  }, [mapDisplayName, resetView]);

  const zoomBy = useCallback((factor: number) => {
    setTransform((prev) => {
      const nextScale = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, prev.scale * factor));
      const ratio = nextScale / prev.scale;
      return {
        scale: nextScale,
        x: prev.x * ratio,
        y: prev.y * ratio,
      };
    });
  }, []);

  // Wheel zoom toward cursor
  const handleWheel = useCallback((e: React.WheelEvent<HTMLDivElement>) => {
    e.preventDefault();
    const el = containerRef.current;
    if (!el) return;
    const rect = el.getBoundingClientRect();
    const cx = e.clientX - (rect.left + rect.width / 2);
    const cy = e.clientY - (rect.top + rect.height / 2);
    const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;

    setTransform((prev) => {
      const nextScale = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, prev.scale * factor));
      const ratio = nextScale / prev.scale;
      return {
        scale: nextScale,
        x: cx - (cx - prev.x) * ratio,
        y: cy - (cy - prev.y) * ratio,
      };
    });
  }, []);

  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (e.button !== 0) return;
      // Ignore drags starting on buttons/controls
      const target = e.target as HTMLElement;
      if (target.closest('button') || target.closest('[data-no-pan]')) return;

      if (dragRef.current.resetTimer !== null) {
        window.clearTimeout(dragRef.current.resetTimer);
        dragRef.current.resetTimer = null;
      }
      dragRef.current = {
        active: true,
        moved: false,
        startX: e.clientX,
        startY: e.clientY,
        originX: transform.x,
        originY: transform.y,
        resetTimer: null,
      };
      setIsDragging(true);
      e.currentTarget.setPointerCapture(e.pointerId);
    },
    [transform.x, transform.y]
  );

  const handlePointerMove = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    const el = containerRef.current;
    if (el) {
      const rect = el.getBoundingClientRect();
      setPointerPos({ x: e.clientX - rect.left, y: e.clientY - rect.top });
    }
    if (!dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.hypot(dx, dy) > 4) {
      dragRef.current.moved = true;
    }
    setTransform((prev) => ({
      ...prev,
      x: dragRef.current.originX + dx,
      y: dragRef.current.originY + dy,
    }));
  }, []);

  const handlePointerUp = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    if (dragRef.current.active) {
      dragRef.current.active = false;
      setIsDragging(false);
      if (e.currentTarget.hasPointerCapture(e.pointerId)) {
        e.currentTarget.releasePointerCapture(e.pointerId);
      }
      if (dragRef.current.moved) {
        if (dragRef.current.resetTimer !== null) {
          window.clearTimeout(dragRef.current.resetTimer);
        }
        // Keep `moved=true` for the synchronous click firing right after drag,
        // then clear so subsequent clicks on `data-no-pan` dots are never swallowed.
        dragRef.current.resetTimer = window.setTimeout(() => {
          dragRef.current.moved = false;
          dragRef.current.resetTimer = null;
        }, 0);
      }
    }
  }, []);

  // Inverse scale factor so SVG dots/lines stay crisp at every zoom level
  const invScale = useMemo(() => 1 / Math.pow(Math.max(transform.scale, 1), 0.42), [transform.scale]);

  // Precompute duel volume range for dot sizing
  const duelRange = useMemo(() => {
    if (positions.length === 0) return { min: 1, max: 1 };
    const counts = positions.map((p) => p.duels);
    return { min: Math.min(...counts), max: Math.max(...counts) };
  }, [positions]);

  const getDotRadius = useCallback(
    (duels: number) => {
      const span = Math.max(1, duelRange.max - duelRange.min);
      const t = (duels - duelRange.min) / span;
      return (12 + t * 5.5) * invScale;
    },
    [duelRange, invScale]
  );

  // Selected duel derived coordinates & X marker logic (EXACTLY ONE X!)
  const duelVisual = useMemo(() => {
    if (!selectedDuel) return null;
    const hx = selectedDuel.holder_px;
    const hy = selectedDuel.holder_py;
    const ex = selectedDuel.enemy_px;
    const ey = selectedDuel.enemy_py;
    const midX = (hx + ex) / 2;
    const midY = (hy + ey) / 2;
    const pxDist = Math.hypot(ex - hx, ey - hy);

    // Default: X marks the ELIMINATED player (loser).
    // When holder_won is true  -> enemy lost  -> X on RED enemy circle.
    // When holder_won is false -> holder lost -> X on GREEN holder circle.
    const xOnHolder =
      xMode === 'eliminated' ? !selectedDuel.holder_won : selectedDuel.holder_won;
    const xOnEnemy = !xOnHolder;

    // Perpendicular offset for the weapon/distance pill so it doesn't sit on the line
    const nx = pxDist > 1 ? -(ey - hy) / pxDist : 0;
    const ny = pxDist > 1 ? (ex - hx) / pxDist : -1;
    const labelOffset = 18 * invScale;
    const labelX = midX + nx * labelOffset;
    const labelY = midY + ny * labelOffset;
    const pillText = `${formatWeaponName(selectedDuel.weapon)} · ${formatUnits(selectedDuel.distance_units)}`;

    return {
      hx,
      hy,
      ex,
      ey,
      midX,
      midY,
      pxDist,
      xOnHolder,
      xOnEnemy,
      labelX,
      labelY,
      pillText,
    };
  }, [selectedDuel, xMode, invScale]);

  // Compute safe floating tooltip position inside canvas container
  const tooltipStyle = useMemo<React.CSSProperties>(() => {
    const el = containerRef.current;
    const w = el?.clientWidth ?? 900;
    const h = el?.clientHeight ?? 700;
    const cardW = 228;
    const cardH = 158;
    let left = pointerPos.x + 18;
    let top = pointerPos.y - 16;
    if (left + cardW > w - 12) left = pointerPos.x - cardW - 18;
    if (top + cardH > h - 12) top = h - cardH - 12;
    if (top < 12) top = 12;
    if (left < 12) left = 12;
    return { left, top };
  }, [pointerPos]);

  return (
    <div
      ref={containerRef}
      onWheel={handleWheel}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onDoubleClick={(e) => {
        if ((e.target as HTMLElement).closest('[data-no-pan]')) return;
        resetView();
      }}
      className={cn(
        'canvas-backdrop relative flex flex-1 items-center justify-center overflow-hidden select-none',
        isDragging ? 'cursor-grabbing' : 'cursor-grab'
      )}
    >
      {/* Interactive Zoom/Pan Stage */}
      <div
        className="relative shrink-0 origin-center will-change-transform"
        style={{
          width: baseSize,
          height: baseSize,
          transform: `translate(${transform.x}px, ${transform.y}px) scale(${transform.scale})`,
        }}
      >
        <svg
          viewBox={`0 0 ${MAP_SIZE} ${MAP_SIZE}`}
          className="h-full w-full overflow-visible rounded-lg shadow-[0_24px_80px_rgba(0,0,0,0.85)] ring-1 ring-slate-800/80 bg-[#0b101b]"
          onClick={(e) => {
            // Clicking empty map area clears active selection (unless user dragged)
            if (!dragRef.current.moved && e.target === e.currentTarget.querySelector('[data-bg-hit]')) {
              onSelectPosition(null);
            }
          }}
        >
          <defs>
            <clipPath id="radar-bounds-clip">
              <rect x={0} y={0} width={MAP_SIZE} height={MAP_SIZE} rx={8} />
            </clipPath>
            <radialGradient id="sightline-grad" cx="0%" cy="50%" r="100%">
              <stop offset="0%" stopColor="#f8fafc" stopOpacity="0.42" />
              <stop offset="100%" stopColor="#f8fafc" stopOpacity="0" />
            </radialGradient>
            <filter id="marker-shadow" x="-50%" y="-50%" width="200%" height="200%">
              <feDropShadow dx="0" dy="1.5" stdDeviation="2.5" floodColor="#000000" floodOpacity="0.85" />
            </filter>
          </defs>

          <g clipPath="url(#radar-bounds-clip)">
            {/* Background hit rect */}
            <rect
              data-bg-hit="true"
              x={0}
              y={0}
              width={MAP_SIZE}
              height={MAP_SIZE}
              fill="#0b101b"
              onClick={() => {
                if (!dragRef.current.moved) onSelectPosition(null);
              }}
            />

            {/* LAYER 1: Clean B/W Map PNG */}
            {mapImage && (
              <image
                href={mapImage}
                x={0}
                y={0}
                width={MAP_SIZE}
                height={MAP_SIZE}
                preserveAspectRatio="none"
                style={{ pointerEvents: 'none' }}
              />
            )}

            {/* LAYER 2: Bayesian Heatmap Overlay (exact 1:1 aligned to 1024x1024) */}
            {heatmap?.image_data_url && (
              <image
                href={heatmap.image_data_url}
                x={0}
                y={0}
                width={MAP_SIZE}
                height={MAP_SIZE}
                preserveAspectRatio="none"
                opacity={overlayOpacity}
                style={{ pointerEvents: 'none', transition: 'opacity 120ms ease' }}
              />
            )}

            {/* Subtle optional faint lines for ALL duels from the selected position */}
            {selectedPosition && showAllDuelLines && positionDuels.length > 0 && (
              <g style={{ pointerEvents: 'none' }}>
                {positionDuels.map((d) => {
                  const isActive = selectedDuel && d.id === selectedDuel.id;
                  if (isActive) return null;
                  return (
                    <line
                      key={d.id}
                      x1={d.holder_px}
                      y1={d.holder_py}
                      x2={d.enemy_px}
                      y2={d.enemy_py}
                      stroke={d.holder_won ? '#34d399' : '#fb7185'}
                      strokeWidth={1.3 * invScale}
                      strokeOpacity={0.26}
                      strokeDasharray={`${4 * invScale} ${4 * invScale}`}
                    />
                  );
                })}
              </g>
            )}

            {/* Directional sightline wedge on hovered or selected position */}
            {[hoveredPos, selectedPosition]
              .filter((p): p is PositionItem => Boolean(p))
              .filter((p, idx, arr) => arr.findIndex((o) => o.id === p.id) === idx)
              .map((p) => {
                const dir = yawToRadarDir(p.dominant_yaw);
                const len = 72 * invScale;
                const wedgePath = buildSightlineWedge(p.px, p.py, p.dominant_yaw, len, 19);
                const ax = p.px + dir.dx * len * 0.88;
                const ay = p.py + dir.dy * len * 0.88;
                return (
                  <g key={`yaw-${p.id}`} style={{ pointerEvents: 'none' }}>
                    <path d={wedgePath} fill="#f8fafc" fillOpacity={hoveredPos?.id === p.id ? 0.22 : 0.13} />
                    <line
                      x1={p.px}
                      y1={p.py}
                      x2={ax}
                      y2={ay}
                      stroke="#f8fafc"
                      strokeWidth={1.8 * invScale}
                      strokeOpacity={0.7}
                      strokeDasharray={`${4 * invScale} ${3 * invScale}`}
                    />
                  </g>
                );
              })}

            {/* LAYER 3: Top-20 Numbered Position Dots */}
            <g>
              {positions.map((pos) => {
                const isSelected = selectedPosition?.id === pos.id;
                const isHovered = hoveredPos?.id === pos.id;
                const hasSelection = Boolean(selectedPosition);
                const r = getDotRadius(pos.duels);
                const color = positionDotColor(pos, metric);
                const dotOpacity = !hasSelection || isSelected || isHovered ? 1 : 0.34;

                return (
                  <g
                    key={pos.id}
                    data-no-pan="true"
                    transform={`translate(${pos.px}, ${pos.py})`}
                    opacity={dotOpacity}
                    style={{
                      cursor: 'pointer',
                      transition: 'opacity 140ms ease',
                    }}
                    onMouseEnter={() => setHoveredPos(pos)}
                    onMouseLeave={() => setHoveredPos((cur) => (cur?.id === pos.id ? null : cur))}
                    onClick={(e) => {
                      e.stopPropagation();
                      if (dragRef.current.moved) return;
                      onSelectPosition(isSelected ? null : pos);
                    }}
                  >
                    {/* Crisp outer focus ring when hovered or selected */}
                    {(isSelected || isHovered) && (
                      <circle
                        r={r + 4.5 * invScale}
                        fill="none"
                        stroke="#ffffff"
                        strokeWidth={2.2 * invScale}
                        strokeOpacity={isSelected ? 0.95 : 0.8}
                      />
                    )}
                    {/* Colored badge circle */}
                    <circle
                      r={r}
                      fill={color}
                      stroke="#090d16"
                      strokeWidth={2.2 * invScale}
                      filter="url(#marker-shadow)"
                    />
                    {/* Crisp white inner rim */}
                    <circle
                      r={r - 0.8 * invScale}
                      fill="none"
                      stroke="#ffffff"
                      strokeWidth={0.8 * invScale}
                      strokeOpacity={isSelected || isHovered ? 0.9 : 0.35}
                    />
                    {/* Rank number */}
                    <text
                      textAnchor="middle"
                      dominantBaseline="central"
                      fill="#090d16"
                      fontSize={(pos.rank >= 10 ? 9.6 : 10.8) * invScale}
                      fontWeight={800}
                      fontFamily="Inter, system-ui, sans-serif"
                      style={{ pointerEvents: 'none' }}
                    >
                      {pos.rank}
                    </text>
                  </g>
                );
              })}
            </g>

            {/* LAYER 4: EXACT SELECTED DUEL OVERLAY */}
            {duelVisual && selectedDuel && (
              <g style={{ pointerEvents: 'none' }}>
                {/* Dark halo dashed line for guaranteed contrast over any heatmap color */}
                <line
                  x1={duelVisual.hx}
                  y1={duelVisual.hy}
                  x2={duelVisual.ex}
                  y2={duelVisual.ey}
                  stroke="#020617"
                  strokeWidth={5.2 * invScale}
                  strokeDasharray={`${7 * invScale} ${6 * invScale}`}
                  strokeLinecap="round"
                  strokeOpacity={0.9}
                />
                {/* Crisp white dotted/dashed kill-angle line */}
                <line
                  x1={duelVisual.hx}
                  y1={duelVisual.hy}
                  x2={duelVisual.ex}
                  y2={duelVisual.ey}
                  stroke="#f8fafc"
                  strokeWidth={2.4 * invScale}
                  strokeDasharray={`${7 * invScale} ${6 * invScale}`}
                  strokeLinecap="round"
                />

                {/* Subtle midpoint weapon + distance pill */}
                {duelVisual.pxDist > 34 * invScale && (
                  <g transform={`translate(${duelVisual.labelX}, ${duelVisual.labelY})`}>
                    <rect
                      x={-(duelVisual.pillText.length * 3.1 + 10) * invScale}
                      y={-9 * invScale}
                      width={(duelVisual.pillText.length * 6.2 + 20) * invScale}
                      height={18 * invScale}
                      rx={5 * invScale}
                      fill="#090d16"
                      fillOpacity={0.9}
                      stroke="#334155"
                      strokeWidth={1 * invScale}
                    />
                    <text
                      textAnchor="middle"
                      dominantBaseline="central"
                      fill="#f1f5f9"
                      fontSize={9.6 * invScale}
                      fontWeight={600}
                      fontFamily="JetBrains Mono, ui-monospace, monospace"
                    >
                      {duelVisual.pillText}
                    </text>
                  </g>
                )}

                {/* ENEMY RED CIRCLE */}
                <DuelMarker
                  x={duelVisual.ex}
                  y={duelVisual.ey}
                  fill="#ef4444"
                  ring="#fecaca"
                  showX={duelVisual.xOnEnemy}
                  invScale={invScale}
                />

                {/* HOLDER GREEN CIRCLE */}
                <DuelMarker
                  x={duelVisual.hx}
                  y={duelVisual.hy}
                  fill="#22c55e"
                  ring="#bbf7d0"
                  showX={duelVisual.xOnHolder}
                  invScale={invScale}
                />
              </g>
            )}
          </g>
        </svg>
      </div>

      {/* Hover Tooltip Card */}
      {hoveredPos && !isDragging && (
        <div
          className="glass-panel pointer-events-none absolute z-30 w-[228px] rounded-xl border border-slate-700/80 p-3 shadow-panel"
          style={tooltipStyle}
        >
          <div className="mb-2 flex items-center justify-between">
            <div className="flex items-center gap-1.5">
              <span
                className="flex h-5 w-5 items-center justify-center rounded-full text-[10px] font-extrabold text-slate-950"
                style={{ backgroundColor: positionDotColor(hoveredPos, metric) }}
              >
                {hoveredPos.rank}
              </span>
              <span className="text-xs font-semibold text-white">Angle #{hoveredPos.rank}</span>
            </div>
            <span className="rounded bg-slate-800 px-1.5 py-0.5 font-mono text-[10px] text-slate-300">
              {hoveredPos.duels} duels
            </span>
          </div>

          <div className="mb-2 grid grid-cols-3 gap-1.5 text-center">
            <div className="rounded-md bg-slate-900/90 px-1.5 py-1">
              <div className="text-[9px] uppercase tracking-wider text-slate-400">K/D</div>
              <div className={cn('font-mono text-xs font-bold', kdTextClass(hoveredPos.kd))}>
                {formatKd(hoveredPos.kd)}
              </div>
            </div>
            <div className="rounded-md bg-slate-900/90 px-1.5 py-1">
              <div className="text-[9px] uppercase tracking-wider text-slate-400">KDA</div>
              <div className="font-mono text-xs font-bold text-slate-100">
                {formatKd(hoveredPos.kda)}
              </div>
            </div>
            <div className="rounded-md bg-slate-900/90 px-1.5 py-1">
              <div className="text-[9px] uppercase tracking-wider text-slate-400">Win %</div>
              <div className={cn('font-mono text-xs font-bold', wrTextClass(hoveredPos.win_rate))}>
                {formatPct(hoveredPos.win_rate, 0)}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between text-[10px] text-slate-300">
            <span className="font-mono">
              {hoveredPos.kills}K / {hoveredPos.deaths}D / {hoveredPos.assists}A
            </span>
            <span className="text-slate-400">
              Hold <span className="font-mono text-slate-200">{formatSeconds(hoveredPos.avg_hold_seconds)}</span>
            </span>
          </div>
          <div className="mt-1 flex items-center justify-between text-[10px]">
            <div className="flex items-center gap-1.5 font-mono">
              <span className="text-sky-300">CT {hoveredPos.ct_count}</span>
              <span className="text-slate-600">·</span>
              <span className="text-amber-300">T {hoveredPos.t_count}</span>
            </div>
            <span className="text-[9px] text-emerald-400/90">Click to inspect duels</span>
          </div>
        </div>
      )}

      {/* Top-Left Map Watermark & Hint */}
      <div className="pointer-events-none absolute left-4 top-4 z-10 flex items-center gap-2">
        <div className="glass-panel flex items-center gap-2 rounded-lg border border-slate-800/80 px-2.5 py-1.5">
          <Compass className="h-3.5 w-3.5 text-emerald-400" />
          <span className="text-xs font-semibold text-white">{mapDisplayName || '—'}</span>
          {selectedPosition && (
            <span className="rounded bg-emerald-500/15 px-1.5 py-px font-mono text-[10px] font-semibold text-emerald-300">
              #{selectedPosition.rank} selected
            </span>
          )}
        </div>
      </div>

      {/* Bottom-Right Zoom Controls */}
      <div
        data-no-pan="true"
        className="glass-panel absolute bottom-4 right-4 z-20 flex flex-col gap-1 rounded-xl border border-slate-700/70 p-1.5 shadow-panel"
      >
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => zoomBy(1.28)}
          title="Zoom in"
          aria-label="Zoom in"
        >
          <Plus className="h-3.5 w-3.5" />
        </Button>
        <div className="text-center font-mono text-[9px] font-semibold text-slate-400">
          {Math.round(transform.scale * 100)}%
        </div>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => zoomBy(1 / 1.28)}
          title="Zoom out"
          aria-label="Zoom out"
        >
          <Minus className="h-3.5 w-3.5" />
        </Button>
        <div className="my-0.5 h-px bg-slate-800" />
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={resetView}
          title="Reset view (double-click canvas)"
          aria-label="Reset view"
        >
          <Maximize2 className="h-3.5 w-3.5" />
        </Button>
      </div>

      {/* Bottom-Left Floating Legend Card */}
      <LegendCard
        metric={metric}
        heatmap={heatmap}
        xMode={xMode}
        onToggleXMode={onToggleXMode}
      />

      {/* Subtle Loading Indicator */}
      {loading && (
        <div className="glass-panel pointer-events-none absolute right-4 top-4 z-20 flex items-center gap-2 rounded-lg border border-emerald-500/30 px-3 py-1.5 text-xs font-medium text-emerald-200 shadow-glow">
          <span className="h-3 w-3 animate-spin rounded-full border-2 border-emerald-400 border-t-transparent" />
          Updating heatmap…
        </div>
      )}

      {/* Error Banner */}
      {error && (
        <div
          data-no-pan="true"
          className="absolute left-1/2 top-16 z-40 flex max-w-md -translate-x-1/2 items-start gap-3 rounded-xl border border-rose-500/40 bg-[#1a0f14]/95 px-4 py-3 text-xs text-rose-100 shadow-panel backdrop-blur-xl"
        >
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-400" />
          <div className="flex-1 space-y-1">
            <div className="font-semibold text-white">Failed to load map analytics</div>
            <p className="text-[11px] leading-relaxed text-rose-200/85">{error}</p>
          </div>
          <Button variant="outline" size="sm" onClick={onRetry} className="shrink-0 gap-1 border-rose-500/40">
            <RefreshCw className="h-3 w-3" />
            Retry
          </Button>
        </div>
      )}

      {/* Empty State */}
      {!loading && !error && positions.length === 0 && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center p-6">
          <div className="glass-panel max-w-sm rounded-2xl border border-slate-700/70 p-6 text-center shadow-panel">
            <div className="mx-auto mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-slate-800/90 text-slate-400">
              <Compass className="h-5 w-5" />
            </div>
            <h3 className="text-sm font-semibold text-white">
              {hasDemos ? 'No hold angles match these filters' : 'No demos ingested for this map'}
            </h3>
            <p className="mt-1.5 text-xs leading-relaxed text-slate-400">
              {hasDemos
                ? 'Try lowering Min Duels or Min Hold Time in Advanced settings, or switch Side/Weapon filters back to All.'
                : 'Select another active map from the top bar to explore pro hold-angle data.'}
            </p>
          </div>
        </div>
      )}
    </div>
  );
}

/** Green holder or red enemy circle with optional crisp X mark. */
function DuelMarker({
  x,
  y,
  fill,
  ring,
  showX,
  invScale,
}: {
  x: number;
  y: number;
  fill: string;
  ring: string;
  showX: boolean;
  invScale: number;
}) {
  const r = 10.5 * invScale;
  const xSize = 4.6 * invScale;
  return (
    <g transform={`translate(${x}, ${y})`} filter="url(#marker-shadow)">
      {/* Subtle outer pulse ring */}
      <circle r={r + 3 * invScale} fill="none" stroke={ring} strokeWidth={1.6 * invScale} strokeOpacity={0.65} />
      {/* Core solid circle */}
      <circle r={r} fill={fill} stroke="#090d16" strokeWidth={2.2 * invScale} />
      {/* Crisp white X mark strictly on ONE player */}
      {showX && (
        <g stroke="#ffffff" strokeWidth={2.6 * invScale} strokeLinecap="round">
          <line x1={-xSize} y1={-xSize} x2={xSize} y2={xSize} />
          <line x1={xSize} y1={-xSize} x2={-xSize} y2={xSize} />
        </g>
      )}
    </g>
  );
}
