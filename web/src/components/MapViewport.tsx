'use client';

import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowsOut,
  Compass,
  Minus,
  Plus,
  WarningCircle,
} from '@phosphor-icons/react';
import type {
  AnalysisResponse,
  DuelRecord,
  MetricType,
  PositionItem,
  XMarkerMode,
} from '@/types/api';
import {
  getCachedSvgMap,
  isSvgMapUrl,
  loadSvgMap,
  type ParsedSvgMap,
} from '@/lib/svg-map-cache';
import {
  cn,
  formatKd,
  formatPct,
  formatSeconds,
  formatUnits,
  formatWeaponName,
  positionDotAppearance,
  wrTextClass,
  yawToRadarDir,
} from '@/lib/utils';
import { Button } from '@/components/ui/button';
import { MapLegend } from '@/components/MapLegend';

interface MapViewportProps {
  selectedMap: string | null;
  selectedLayer: string;
  mapImage: string | null;
  analysis: AnalysisResponse | null;
  metric: MetricType;
  overlayOpacity: number;
  showAllDuelLines: boolean;
  selectedPosition: PositionItem | null;
  positionDuels: DuelRecord[];
  selectedDuel: DuelRecord | null;
  onSelectPosition: (pos: PositionItem | null) => void;
  xMode: XMarkerMode;
  loading: boolean;
  error: string | null;
  onRetry: () => void;
  hasDemos: boolean;
  children?: React.ReactNode;
}

interface ViewBoxState {
  x: number;
  y: number;
  w: number;
  h: number;
}

const MAP_SIZE = 1024;
const MIN_ZOOM = 0.75;
const MAX_ZOOM = 8.0;
const MIN_VB = MAP_SIZE / MAX_ZOOM;
const MAX_VB = MAP_SIZE / MIN_ZOOM;
const INITIAL_VB: ViewBoxState = { x: 0, y: 0, w: MAP_SIZE, h: MAP_SIZE };

function clampViewBox(vb: ViewBoxState): ViewBoxState {
  const w = Math.max(MIN_VB, Math.min(MAX_VB, vb.w));
  const h = w;
  const minX = -w * 0.7;
  const maxX = MAP_SIZE - w * 0.3;
  const minY = -h * 0.7;
  const maxY = MAP_SIZE - h * 0.3;
  return {
    x: Math.max(minX, Math.min(maxX, vb.x)),
    y: Math.max(minY, Math.min(maxY, vb.y)),
    w,
    h,
  };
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
  // Source 2 +Y up = SVG -Y up: dy = -sin(yaw * pi / 180)
  const x1 = cx + Math.cos(startRad) * length;
  const y1 = cy - Math.sin(startRad) * length;
  const x2 = cx + Math.cos(endRad) * length;
  const y2 = cy - Math.sin(endRad) * length;
  return `M ${cx} ${cy} L ${x1} ${y1} A ${length} ${length} 0 0 0 ${x2} ${y2} Z`;
}

export function MapViewport({
  selectedMap,
  selectedLayer,
  mapImage,
  analysis,
  metric,
  overlayOpacity,
  showAllDuelLines,
  selectedPosition,
  positionDuels,
  selectedDuel,
  onSelectPosition,
  xMode,
  loading,
  error,
  onRetry,
  hasDemos,
  children,
}: MapViewportProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [vb, setVb] = useState<ViewBoxState>(INITIAL_VB);
  const vbRef = useRef<ViewBoxState>(vb);
  useEffect(() => {
    vbRef.current = vb;
  }, [vb]);

  const [containerSize, setContainerSize] = useState<{ w: number; h: number }>({
    w: 900,
    h: 700,
  });
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const update = () => {
      const rect = el.getBoundingClientRect();
      if (rect.width > 0 && rect.height > 0) {
        setContainerSize({ w: rect.width, h: rect.height });
      }
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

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

  const activePointersRef = useRef<Map<number, { x: number; y: number }>>(new Map());
  const pinchRef = useRef<{
    active: boolean;
    startDist: number;
    startMidSvgX: number;
    startMidSvgY: number;
    startVb: ViewBoxState;
  }>({
    active: false,
    startDist: 0,
    startMidSvgX: 0,
    startMidSvgY: 0,
    startVb: INITIAL_VB,
  });

  useEffect(() => {
    return () => {
      if (dragRef.current.resetTimer !== null) {
        window.clearTimeout(dragRef.current.resetTimer);
      }
    };
  }, []);

  // Strict zero-stale gating: never render Map A's heatmap or dots on Map B
  const isMatchingAnalysis =
    analysis !== null &&
    selectedMap !== null &&
    analysis.map_name === selectedMap &&
    analysis.layer === selectedLayer;

  const heatmap = isMatchingAnalysis ? analysis.heatmap : null;
  const positions = useMemo(
    () => (isMatchingAnalysis ? analysis.positions : []),
    [isMatchingAnalysis, analysis]
  );

  const resetView = useCallback(() => {
    setVb(INITIAL_VB);
  }, []);

  const zoomBy = useCallback((factor: number) => {
    setVb((prev) => {
      const nextW = Math.max(MIN_VB, Math.min(MAX_VB, prev.w / factor));
      const cx = prev.x + prev.w / 2;
      const cy = prev.y + prev.h / 2;
      return clampViewBox({
        x: cx - nextW / 2,
        y: cy - nextW / 2,
        w: nextW,
        h: nextW,
      });
    });
  }, []);

  // Non-passive wheel listener for smooth zoom toward cursor via SVG viewBox
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;

    const onWheel = (e: WheelEvent) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest('[data-no-zoom]')) return;
      e.preventDefault();

      const rect = el.getBoundingClientRect();
      const fittedPx = Math.max(1, Math.min(rect.width, rect.height));
      const cur = vbRef.current;
      const unitsPerPx = cur.w / fittedPx;

      const svgX =
        cur.x + cur.w / 2 + (e.clientX - (rect.left + rect.width / 2)) * unitsPerPx;
      const svgY =
        cur.y + cur.h / 2 + (e.clientY - (rect.top + rect.height / 2)) * unitsPerPx;

      const factor = e.deltaY < 0 ? 1.16 : 1 / 1.16;
      const nextW = Math.max(MIN_VB, Math.min(MAX_VB, cur.w / factor));
      const ratio = nextW / cur.w;

      setVb(
        clampViewBox({
          x: svgX - (svgX - cur.x) * ratio,
          y: svgY - (svgY - cur.y) * ratio,
          w: nextW,
          h: nextW,
        })
      );
    };

    const preventGesture = (e: Event) => {
      const target = e.target as HTMLElement | null;
      if (target?.closest('[data-no-zoom]')) return;
      e.preventDefault();
    };

    const preventMultiTouch = (e: TouchEvent) => {
      if (e.touches.length < 2) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest('[data-no-zoom]')) return;
      e.preventDefault();
    };

    el.addEventListener('wheel', onWheel, { passive: false });
    el.addEventListener('touchmove', preventMultiTouch, { passive: false });
    el.addEventListener('gesturestart', preventGesture, { passive: false });
    el.addEventListener('gesturechange', preventGesture, { passive: false });
    return () => {
      el.removeEventListener('wheel', onWheel);
      el.removeEventListener('touchmove', preventMultiTouch);
      el.removeEventListener('gesturestart', preventGesture);
      el.removeEventListener('gesturechange', preventGesture);
    };
  }, []);

  const beginPinch = useCallback(() => {
    const el = containerRef.current;
    if (!el || activePointersRef.current.size < 2) return;
    const pts = Array.from(activePointersRef.current.values());
    const p1 = pts[0];
    const p2 = pts[1];
    const dist = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y));
    const midX = (p1.x + p2.x) / 2;
    const midY = (p1.y + p2.y) / 2;
    const rect = el.getBoundingClientRect();
    const fittedPx = Math.max(1, Math.min(rect.width, rect.height));
    const cur = vbRef.current;
    const unitsPerPx = cur.w / fittedPx;
    pinchRef.current = {
      active: true,
      startDist: dist,
      startMidSvgX: cur.x + cur.w / 2 + (midX - (rect.left + rect.width / 2)) * unitsPerPx,
      startMidSvgY: cur.y + cur.h / 2 + (midY - (rect.top + rect.height / 2)) * unitsPerPx,
      startVb: cur,
    };
    dragRef.current.active = false;
    dragRef.current.moved = true;
    setIsDragging(true);
  }, []);

  const handlePointerDown = useCallback(
    (e: React.PointerEvent<HTMLDivElement>) => {
      if (e.pointerType === 'mouse' && e.button !== 0) return;
      const target = e.target as HTMLElement;
      if (target.closest('button') || target.closest('[data-no-pan]')) return;

      if (dragRef.current.resetTimer !== null) {
        window.clearTimeout(dragRef.current.resetTimer);
        dragRef.current.resetTimer = null;
      }

      activePointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
      e.currentTarget.setPointerCapture(e.pointerId);

      if (activePointersRef.current.size >= 2) {
        beginPinch();
        return;
      }

      const cur = vbRef.current;
      dragRef.current = {
        active: true,
        moved: false,
        startX: e.clientX,
        startY: e.clientY,
        originX: cur.x,
        originY: cur.y,
        resetTimer: null,
      };
      setIsDragging(true);
    },
    [beginPinch]
  );

  const handlePointerMove = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    const el = containerRef.current;
    if (el && e.pointerType === 'mouse') {
      const rect = el.getBoundingClientRect();
      setPointerPos({ x: e.clientX - rect.left, y: e.clientY - rect.top });
    }
    if (!el) return;

    if (activePointersRef.current.has(e.pointerId)) {
      activePointersRef.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    }

    if (activePointersRef.current.size >= 2 && pinchRef.current.active) {
      const pts = Array.from(activePointersRef.current.values());
      const p1 = pts[0];
      const p2 = pts[1];
      const dist = Math.max(1, Math.hypot(p2.x - p1.x, p2.y - p1.y));
      const midX = (p1.x + p2.x) / 2;
      const midY = (p1.y + p2.y) / 2;
      const rect = el.getBoundingClientRect();
      const fittedPx = Math.max(1, Math.min(rect.width, rect.height));
      const { startDist, startMidSvgX, startMidSvgY, startVb } = pinchRef.current;
      const factor = dist / startDist;
      const nextW = Math.max(MIN_VB, Math.min(MAX_VB, startVb.w / factor));
      const unitsPerPx = nextW / fittedPx;
      const nextX = startMidSvgX - nextW / 2 - (midX - (rect.left + rect.width / 2)) * unitsPerPx;
      const nextY = startMidSvgY - nextW / 2 - (midY - (rect.top + rect.height / 2)) * unitsPerPx;
      setVb(clampViewBox({ x: nextX, y: nextY, w: nextW, h: nextW }));
      return;
    }

    if (!dragRef.current.active) return;

    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.hypot(dx, dy) > 4) {
      dragRef.current.moved = true;
    }

    const rect = el.getBoundingClientRect();
    const fittedPx = Math.max(1, Math.min(rect.width, rect.height));
    const unitsPerPx = vbRef.current.w / fittedPx;

    setVb((prev) =>
      clampViewBox({
        ...prev,
        x: dragRef.current.originX - dx * unitsPerPx,
        y: dragRef.current.originY - dy * unitsPerPx,
      })
    );
  }, []);

  const handlePointerUp = useCallback((e: React.PointerEvent<HTMLDivElement>) => {
    activePointersRef.current.delete(e.pointerId);
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }

    if (pinchRef.current.active && activePointersRef.current.size === 1) {
      // Smoothly transition remaining finger to single-finger pan without jumping
      const [remaining] = Array.from(activePointersRef.current.values());
      const cur = vbRef.current;
      pinchRef.current.active = false;
      dragRef.current = {
        active: true,
        moved: true,
        startX: remaining.x,
        startY: remaining.y,
        originX: cur.x,
        originY: cur.y,
        resetTimer: null,
      };
      return;
    }

    if (activePointersRef.current.size === 0) {
      pinchRef.current.active = false;
      if (dragRef.current.active || dragRef.current.moved) {
        dragRef.current.active = false;
        setIsDragging(false);
        if (dragRef.current.moved) {
          if (dragRef.current.resetTimer !== null) {
            window.clearTimeout(dragRef.current.resetTimer);
          }
          dragRef.current.resetTimer = window.setTimeout(() => {
            dragRef.current.moved = false;
            dragRef.current.resetTimer = null;
          }, 0);
        }
      }
    }
  }, []);

  // Proportional damped SVG sizing so dots, strokes, and X stay surgical when zoomed in
  const sizeScale = useMemo(() => Math.pow(vb.w / MAP_SIZE, 0.76), [vb.w]);

  const duelRange = useMemo(() => {
    if (positions.length === 0) return { min: 1, max: 1, maxHold: 1 };
    const counts = positions.map((p) => p.duels);
    const holds = positions.map((p) => p.hold_time_seconds);
    return {
      min: Math.min(...counts),
      max: Math.max(...counts),
      maxHold: Math.max(...holds, 1),
    };
  }, [positions]);

  const getDotRadius = useCallback(
    (duels: number) => {
      const span = Math.max(1, duelRange.max - duelRange.min);
      const t = (duels - duelRange.min) / span;
      return (11 + t * 5) * sizeScale;
    },
    [duelRange, sizeScale]
  );

  // Selected duel visual geometry & single-X logic
  const duelVisual = useMemo(() => {
    if (!selectedDuel) return null;
    const hx = selectedDuel.holder_px;
    const hy = selectedDuel.holder_py;
    const ex = selectedDuel.enemy_px;
    const ey = selectedDuel.enemy_py;
    const midX = (hx + ex) / 2;
    const midY = (hy + ey) / 2;
    const pxDist = Math.hypot(ex - hx, ey - hy);

    const xOnHolder =
      xMode === 'eliminated' ? !selectedDuel.holder_won : selectedDuel.holder_won;
    const xOnEnemy = !xOnHolder;

    const nx = pxDist > 1 ? -(ey - hy) / pxDist : 0;
    const ny = pxDist > 1 ? (ex - hx) / pxDist : -1;
    const labelOffset = 18 * sizeScale;
    const labelX = midX + nx * labelOffset;
    const labelY = midY + ny * labelOffset;
    const pillText = `${formatWeaponName(selectedDuel.weapon)} · ${formatUnits(selectedDuel.distance_units)}`;

    return {
      hx,
      hy,
      ex,
      ey,
      pxDist,
      xOnHolder,
      xOnEnemy,
      labelX,
      labelY,
      pillText,
    };
  }, [selectedDuel, xMode, sizeScale]);

  const tooltipStyle = useMemo<React.CSSProperties>(() => {
    const w = containerSize.w;
    const h = containerSize.h;
    const cardW = 224;
    const cardH = 128;
    let left = pointerPos.x + 16;
    let top = pointerPos.y - 14;
    if (left + cardW > w - 12) left = pointerPos.x - cardW - 16;
    if (top + cardH > h - 12) top = h - cardH - 12;
    if (top < 12) top = 12;
    if (left < 12) left = 12;
    return { left, top };
  }, [pointerPos, containerSize]);

  const mapLayerKey = `${selectedMap ?? 'none'}:${selectedLayer}`;
  const isSvgLayer = isSvgMapUrl(mapImage);

  const [loadedSvg, setLoadedSvg] = useState<{ url: string; parsed: ParsedSvgMap } | null>(
    null
  );
  const cachedSvg = isSvgLayer ? getCachedSvgMap(mapImage) : null;
  const parsedSvg =
    cachedSvg ?? (isSvgLayer && loadedSvg?.url === mapImage ? loadedSvg.parsed : null);

  useEffect(() => {
    if (!isSvgLayer || !mapImage || getCachedSvgMap(mapImage)) return;
    let cancelled = false;
    void loadSvgMap(mapImage).then((parsed) => {
      if (!cancelled && parsed) {
        setLoadedSvg({ url: mapImage, parsed });
      }
    });
    return () => {
      cancelled = true;
    };
  }, [isSvgLayer, mapImage]);

  return (
    <div
      ref={containerRef}
      onPointerDown={handlePointerDown}
      onPointerMove={handlePointerMove}
      onPointerUp={handlePointerUp}
      onPointerCancel={handlePointerUp}
      onDoubleClick={(e) => {
        if ((e.target as HTMLElement).closest('[data-no-pan]')) return;
        resetView();
      }}
      className={cn(
        'relative flex-1 touch-none overflow-hidden bg-[#09090b] select-none',
        isDragging ? 'cursor-grabbing' : 'cursor-grab'
      )}
    >
      {/* Native SVG viewBox stage (zero CSS transform scale -> razor-sharp zoom) */}
      <svg
        viewBox={`${vb.x} ${vb.y} ${vb.w} ${vb.h}`}
        preserveAspectRatio="xMidYMid meet"
        className="block h-full w-full"
        onClick={(e) => {
          if (
            !dragRef.current.moved &&
            (e.target === e.currentTarget ||
              (e.target as Element).getAttribute('data-bg-hit') === 'true')
          ) {
            onSelectPosition(null);
          }
        }}
      >
        <defs>
          <clipPath id="radar-bounds-clip">
            <rect x={0} y={0} width={MAP_SIZE} height={MAP_SIZE} rx={6} />
          </clipPath>
          <filter id="heatmap-smooth" x="-2%" y="-2%" width="104%" height="104%">
            <feGaussianBlur stdDeviation="0.6" />
          </filter>
        </defs>

        <g clipPath="url(#radar-bounds-clip)">
          <rect
            data-bg-hit="true"
            x={0}
            y={0}
            width={MAP_SIZE}
            height={MAP_SIZE}
            fill="#09090b"
          />

          {/* LAYER 1: Inline 4K Vector SVG Map (with <image> fallback for PNG / loading) */}
          {mapImage && parsedSvg ? (
            <g
              key={`radar-svg:${mapLayerKey}`}
              transform={parsedSvg.transform || undefined}
              fill={parsedSvg.fill ?? 'none'}
              style={{ pointerEvents: 'none' }}
              dangerouslySetInnerHTML={{ __html: parsedSvg.innerHtml }}
            />
          ) : (
            mapImage && (
              <image
                key={`radar:${mapLayerKey}`}
                href={mapImage}
                x={0}
                y={0}
                width={MAP_SIZE}
                height={MAP_SIZE}
                preserveAspectRatio="none"
                style={{ pointerEvents: 'none', imageRendering: 'auto' }}
              />
            )
          )}

          {/* LAYER 2: Strictly gated Heatmap Overlay */}
          {heatmap?.image_data_url && (
            <image
              key={`heatmap:${mapLayerKey}`}
              href={heatmap.image_data_url}
              x={0}
              y={0}
              width={MAP_SIZE}
              height={MAP_SIZE}
              preserveAspectRatio="none"
              opacity={overlayOpacity}
              filter="url(#heatmap-smooth)"
              style={{ pointerEvents: 'none', imageRendering: 'auto' }}
            />
          )}

          {/* Optional faint background duel lines for selected angle */}
          {isMatchingAnalysis &&
            selectedPosition &&
            showAllDuelLines &&
            positionDuels.length > 0 && (
              <g style={{ pointerEvents: 'none' }}>
                {positionDuels.map((d) => {
                  if (selectedDuel && d.id === selectedDuel.id) return null;
                  return (
                    <line
                      key={d.id}
                      x1={d.holder_px}
                      y1={d.holder_py}
                      x2={d.enemy_px}
                      y2={d.enemy_py}
                      stroke={d.holder_won ? '#22c55e' : '#ef4444'}
                      strokeWidth={1.25 * sizeScale}
                      strokeOpacity={0.28}
                      strokeDasharray={`${4 * sizeScale} ${4 * sizeScale}`}
                    />
                  );
                })}
              </g>
            )}

          {/* Directional sightline wedge on hovered or selected dot */}
          {isMatchingAnalysis &&
            [hoveredPos, selectedPosition]
              .filter((p): p is PositionItem => Boolean(p))
              .filter((p, idx, arr) => arr.findIndex((o) => o.id === p.id) === idx)
              .map((p) => {
                const yaw =
                  hoveredPos?.id === p.id && selectedDuel && selectedPosition?.id === p.id
                    ? (selectedDuel.duel_yaw ?? p.dominant_yaw)
                    : p.dominant_yaw;
                const dir = yawToRadarDir(yaw);
                const len = 70 * sizeScale;
                const wedgePath = buildSightlineWedge(p.px, p.py, yaw, len, 19);
                const ax = p.px + dir.dx * len * 0.9;
                const ay = p.py + dir.dy * len * 0.9;
                return (
                  <g key={`yaw-${p.id}`} style={{ pointerEvents: 'none' }}>
                    <path
                      d={wedgePath}
                      fill="#fafafa"
                      fillOpacity={hoveredPos?.id === p.id ? 0.2 : 0.12}
                    />
                    <line
                      x1={p.px}
                      y1={p.py}
                      x2={ax}
                      y2={ay}
                      stroke="#fafafa"
                      strokeWidth={1.6 * sizeScale}
                      strokeOpacity={0.7}
                      strokeDasharray={`${4 * sizeScale} ${3 * sizeScale}`}
                    />
                  </g>
                );
              })}

          {/* LAYER 3: Strictly gated Top-20 Numbered Dots */}
          {isMatchingAnalysis && (
            <g key={`dots:${mapLayerKey}`}>
              {positions.map((pos) => {
                const isSelected = selectedPosition?.id === pos.id;
                const isHovered = hoveredPos?.id === pos.id;
                const hasSelection = Boolean(selectedPosition);
                const r = getDotRadius(pos.duels);
                const { fill, textFill } = positionDotAppearance(
                  pos,
                  metric,
                  duelRange.maxHold
                );
                const dotOpacity = !hasSelection || isSelected || isHovered ? 1 : 0.32;

                return (
                  <g
                    key={pos.id}
                    data-no-pan="true"
                    transform={`translate(${pos.px}, ${pos.py})`}
                    opacity={dotOpacity}
                    style={{ cursor: 'pointer' }}
                    onMouseEnter={() => setHoveredPos(pos)}
                    onMouseLeave={() =>
                      setHoveredPos((cur) => (cur?.id === pos.id ? null : cur))
                    }
                    onClick={(e) => {
                      e.stopPropagation();
                      if (dragRef.current.moved) return;
                      onSelectPosition(isSelected ? null : pos);
                    }}
                  >
                    {(isSelected || isHovered) && (
                      <circle
                        r={r + 4 * sizeScale}
                        fill="none"
                        stroke="#fafafa"
                        strokeWidth={2 * sizeScale}
                        strokeOpacity={isSelected ? 0.95 : 0.75}
                      />
                    )}
                    <circle
                      r={r}
                      fill={fill}
                      stroke="#09090b"
                      strokeWidth={2 * sizeScale}
                    />
                    <text
                      textAnchor="middle"
                      dominantBaseline="central"
                      fill={textFill}
                      fontSize={(pos.rank >= 10 ? 9.5 : 10.5) * sizeScale}
                      fontWeight={700}
                      fontFamily="Inter, system-ui, sans-serif"
                      style={{ pointerEvents: 'none' }}
                    >
                      {pos.rank}
                    </text>
                  </g>
                );
              })}
            </g>
          )}

          {/* LAYER 4: Exact Selected Duel Overlay */}
          {isMatchingAnalysis && duelVisual && selectedDuel && (
            <g style={{ pointerEvents: 'none' }}>
              {/* Dark halo dashed sightline */}
              <line
                x1={duelVisual.hx}
                y1={duelVisual.hy}
                x2={duelVisual.ex}
                y2={duelVisual.ey}
                stroke="#09090b"
                strokeWidth={4.8 * sizeScale}
                strokeDasharray={`${6.5 * sizeScale} ${5.5 * sizeScale}`}
                strokeLinecap="round"
                strokeOpacity={0.9}
              />
              {/* Crisp light dashed sightline */}
              <line
                x1={duelVisual.hx}
                y1={duelVisual.hy}
                x2={duelVisual.ex}
                y2={duelVisual.ey}
                stroke="#fafafa"
                strokeWidth={2.2 * sizeScale}
                strokeDasharray={`${6.5 * sizeScale} ${5.5 * sizeScale}`}
                strokeLinecap="round"
              />

              {/* Midpoint weapon + distance tag */}
              {duelVisual.pxDist > 36 * sizeScale && (
                <g transform={`translate(${duelVisual.labelX}, ${duelVisual.labelY})`}>
                  <rect
                    x={-(duelVisual.pillText.length * 3.0 + 9) * sizeScale}
                    y={-9 * sizeScale}
                    width={(duelVisual.pillText.length * 6.0 + 18) * sizeScale}
                    height={18 * sizeScale}
                    rx={4 * sizeScale}
                    fill="#09090b"
                    fillOpacity={0.92}
                    stroke="#27272a"
                    strokeWidth={1 * sizeScale}
                  />
                  <text
                    textAnchor="middle"
                    dominantBaseline="central"
                    fill="#fafafa"
                    fontSize={9.5 * sizeScale}
                    fontWeight={500}
                    fontFamily="Inter, system-ui, sans-serif"
                  >
                    {duelVisual.pillText}
                  </text>
                </g>
              )}

              {/* Enemy red circle */}
              <DuelMarker
                x={duelVisual.ex}
                y={duelVisual.ey}
                fill="#ef4444"
                ring="#fecaca"
                showX={duelVisual.xOnEnemy}
                sizeScale={sizeScale}
              />

              {/* Holder green circle */}
              <DuelMarker
                x={duelVisual.hx}
                y={duelVisual.hy}
                fill="#22c55e"
                ring="#bbf7d0"
                showX={duelVisual.xOnHolder}
                sizeScale={sizeScale}
              />
            </g>
          )}
        </g>
      </svg>

      {/* Hover Tooltip */}
      {isMatchingAnalysis && hoveredPos && !isDragging && (
        <div
          className="pointer-events-none absolute z-30 w-[224px] rounded-md border border-zinc-800 bg-zinc-950/95 px-3 py-2.5 text-xs backdrop-blur-sm"
          style={tooltipStyle}
        >
          <div className="mb-2 flex items-center justify-between gap-2">
            <span className="font-semibold text-zinc-50 tabular-nums">
              Angle #{hoveredPos.rank}
            </span>
            <span className="text-[11px] text-zinc-400 tabular-nums">
              {hoveredPos.duels} duels
            </span>
          </div>

          <div className="mb-2 grid grid-cols-3 divide-x divide-zinc-800 border-y border-zinc-800/80 py-1.5 text-center tabular-nums">
            <div>
              <div className="text-[10px] text-zinc-400">Win %</div>
              <div className={cn('font-semibold', wrTextClass(hoveredPos.win_rate))}>
                {formatPct(hoveredPos.win_rate, 0)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-zinc-400">KDA</div>
              <div className="font-semibold text-zinc-100">
                {formatKd(hoveredPos.kda)}
              </div>
            </div>
            <div>
              <div className="text-[10px] text-zinc-400">K/D/A</div>
              <div className="font-semibold text-zinc-100">
                {hoveredPos.kills}/{hoveredPos.deaths}/{hoveredPos.assists}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between text-[11px] text-zinc-400 tabular-nums">
            <span>Hold {formatSeconds(hoveredPos.avg_hold_seconds)}</span>
            <span>
              CT {hoveredPos.ct_count} · T {hoveredPos.t_count}
            </span>
          </div>
        </div>
      )}

      {/* Subtle Top-Center Loading Spinner Pill */}
      {loading && (
        <div className="pointer-events-none absolute left-1/2 top-4 z-20 flex -translate-x-1/2 items-center gap-2 rounded-md border border-zinc-800 bg-zinc-950/90 px-3 py-1 text-xs text-zinc-300 backdrop-blur-sm">
          <span className="h-3 w-3 animate-spin rounded-full border-2 border-zinc-400 border-t-transparent" />
          <span>Loading…</span>
        </div>
      )}

      {/* Bottom-Left Map Legend */}
      <MapLegend metric={metric} heatmap={heatmap} xMode={xMode} />

      {/* Bottom-Right Zoom Controls (shifts left if sidebar is open so it's never covered) */}
      <div
        data-no-pan="true"
        data-no-zoom="true"
        className={cn(
          'absolute bottom-[max(0.75rem,env(safe-area-inset-bottom))] z-20 flex flex-col items-center gap-1 rounded-md border border-zinc-800/80 bg-zinc-950/85 p-1 backdrop-blur-sm transition-[right] duration-150 sm:bottom-4',
          selectedPosition ? 'right-3 sm:right-[356px]' : 'right-3 sm:right-4'
        )}
      >
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => zoomBy(1.3)}
          title="Zoom in"
          aria-label="Zoom in"
        >
          <Plus className="h-3.5 w-3.5" />
        </Button>
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={() => zoomBy(1 / 1.3)}
          title="Zoom out"
          aria-label="Zoom out"
        >
          <Minus className="h-3.5 w-3.5" />
        </Button>
        <div className="my-0.5 h-px w-5 bg-zinc-800" />
        <Button
          variant="ghost"
          size="icon-sm"
          onClick={resetView}
          title="Reset view (double-click)"
          aria-label="Reset view"
        >
          <ArrowsOut className="h-3.5 w-3.5" />
        </Button>
      </div>

      {/* Error Banner */}
      {error && (
        <div
          data-no-pan="true"
          data-no-zoom="true"
          className="absolute left-1/2 top-14 z-40 flex max-w-md -translate-x-1/2 items-center gap-3 rounded-md border border-rose-900/70 bg-zinc-950/95 px-3.5 py-2.5 text-xs text-zinc-200"
        >
          <WarningCircle className="h-4 w-4 shrink-0 text-rose-400" />
          <div className="min-w-0 flex-1">
            <div className="font-medium text-zinc-100">Failed to load analytics</div>
            <p className="truncate text-[11px] text-zinc-400">{error}</p>
          </div>
          <Button variant="outline" size="sm" onClick={onRetry}>
            Retry
          </Button>
        </div>
      )}

      {/* Empty State */}
      {!loading && !error && isMatchingAnalysis && positions.length === 0 && (
        <div className="pointer-events-none absolute inset-0 z-10 flex items-center justify-center p-6">
          <div className="max-w-xs rounded-md border border-zinc-800 bg-zinc-950/90 p-5 text-center backdrop-blur-sm">
            <Compass className="mx-auto mb-2 h-5 w-5 text-zinc-500" />
            <h3 className="text-xs font-semibold text-zinc-100">
              {hasDemos ? 'No hold angles match these filters' : 'No demos for this map'}
            </h3>
            <p className="mt-1 text-[11px] text-zinc-400">
              {hasDemos
                ? 'Lower Min Duels or Min Hold Time in Settings, or reset Side/Weapon filters.'
                : 'Select another map from the header.'}
            </p>
          </div>
        </div>
      )}

      {/* Overlaid DuelPanel */}
      {children}
    </div>
  );
}

function DuelMarker({
  x,
  y,
  fill,
  ring,
  showX,
  sizeScale,
}: {
  x: number;
  y: number;
  fill: string;
  ring: string;
  showX: boolean;
  sizeScale: number;
}) {
  const r = 10 * sizeScale;
  const xSize = 4.2 * sizeScale;
  return (
    <g transform={`translate(${x}, ${y})`}>
      <circle
        r={r + 2.8 * sizeScale}
        fill="none"
        stroke={ring}
        strokeWidth={1.4 * sizeScale}
        strokeOpacity={0.6}
      />
      <circle r={r} fill={fill} stroke="#09090b" strokeWidth={2 * sizeScale} />
      {showX && (
        <g stroke="#fafafa" strokeWidth={2.4 * sizeScale} strokeLinecap="round">
          <line x1={-xSize} y1={-xSize} x2={xSize} y2={xSize} />
          <line x1={xSize} y1={-xSize} x2={-xSize} y2={xSize} />
        </g>
      )}
    </g>
  );
}
