'use client';

import { useCallback, useEffect, useMemo, useState } from 'react';
import { fetchAnalysis, fetchMaps, fetchPositionDuels } from '@/lib/api';
import { isSvgMapUrl, loadSvgMap } from '@/lib/svg-map-cache';
import { getPositionDuels } from '@/lib/utils';
import {
  DEFAULT_FILTERS,
  type AnalysisResponse,
  type DuelRecord,
  type FilterState,
  type MapSummary,
  type PositionItem,
  type XMarkerMode,
} from '@/types/api';
import { DuelPanel } from '@/components/DuelPanel';
import { MapHeader } from '@/components/MapHeader';
import { MapViewport } from '@/components/MapViewport';
import { Toolbar } from '@/components/Toolbar';

export function AngleVisualizer() {
  const [maps, setMaps] = useState<MapSummary[]>([]);
  const [loadingMaps, setLoadingMaps] = useState(true);
  const [mapsError, setMapsError] = useState<string | null>(null);
  const [mapsRetryToken, setMapsRetryToken] = useState(0);

  const [selectedMap, setSelectedMap] = useState<string | null>(null);
  const [filters, setFilters] = useState<FilterState>(DEFAULT_FILTERS);
  const [xMode, setXMode] = useState<XMarkerMode>('eliminated');

  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [loadingAnalysis, setLoadingAnalysis] = useState(false);
  const [analysisError, setAnalysisError] = useState<string | null>(null);
  const [analysisRetryToken, setAnalysisRetryToken] = useState(0);

  const [selectedPositionId, setSelectedPositionId] = useState<string | number | null>(null);
  const [selectedDuelIndex, setSelectedDuelIndex] = useState(0);
  const [fallbackDuels, setFallbackDuels] = useState<DuelRecord[] | null>(null);
  const [loadingDuels, setLoadingDuels] = useState(false);

  // Load maps catalog on startup
  useEffect(() => {
    const controller = new AbortController();

    fetchMaps(controller.signal)
      .then((list) => {
        setMaps(list);
        setMapsError(null);
        setSelectedMap((prev) => {
          if (prev && list.some((m) => m.name === prev && m.demo_count > 0)) return prev;
          const mirage = list.find((m) => m.name === 'de_mirage' && m.demo_count > 0);
          if (mirage) return mirage.name;
          const firstWithDemos = list.find((m) => m.demo_count > 0);
          return firstWithDemos?.name ?? list[0]?.name ?? null;
        });
      })
      .catch((err: unknown) => {
        if ((err as { name?: string })?.name === 'AbortError') return;
        setMapsError(err instanceof Error ? err.message : 'Unable to reach API');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingMaps(false);
      });

    return () => controller.abort();
  }, [mapsRetryToken]);

  // Preload all map radar images on mount so switching maps shows clean radar instantly
  useEffect(() => {
    if (maps.length === 0) return;
    const urls = new Set<string>();
    for (const m of maps) {
      if (m.image) urls.add(m.image);
      for (const layer of m.layers ?? []) {
        if (layer.image) urls.add(layer.image);
      }
    }
    for (const url of urls) {
      if (isSvgMapUrl(url)) {
        void loadSvgMap(url);
      } else {
        const img = new window.Image();
        img.src = url;
      }
    }
  }, [maps]);

  const currentMapMeta = useMemo(
    () => maps.find((m) => m.name === selectedMap) ?? null,
    [maps, selectedMap]
  );

  const currentLayers = useMemo(() => {
    if (!currentMapMeta) return [];
    if (Array.isArray(currentMapMeta.layers) && currentMapMeta.layers.length > 0) {
      return currentMapMeta.layers;
    }
    return [
      {
        id: 'upper',
        label: 'Main',
        image: currentMapMeta.image,
        z_min: null,
        z_max: null,
      },
    ];
  }, [currentMapMeta]);

  const activeLayerObj = useMemo(
    () => currentLayers.find((l) => l.id === filters.layer) ?? currentLayers[0] ?? null,
    [currentLayers, filters.layer]
  );

  const handleSelectMap = useCallback(
    (mapName: string) => {
      const target = maps.find((m) => m.name === mapName);
      const defaultLayer = target?.layers?.[0]?.id ?? 'upper';
      // Immediately clear stale state & show loading for new map
      setSelectedMap(mapName);
      setFilters((prev) => ({ ...prev, layer: defaultLayer }));
      setSelectedPositionId(null);
      setSelectedDuelIndex(0);
      setFallbackDuels(null);
      setAnalysis(null);
      setLoadingAnalysis(true);
    },
    [maps]
  );

  const handleFilterChange = useCallback((patch: Partial<FilterState>) => {
    setFilters((prev) => ({ ...prev, ...patch }));
    const visualOnly = Object.keys(patch).every(
      (k) => k === 'overlayOpacity' || k === 'showAllDuelLines'
    );
    if (!visualOnly) {
      setSelectedPositionId(null);
      setSelectedDuelIndex(0);
      setFallbackDuels(null);
      if (patch.layer !== undefined) {
        setAnalysis(null);
        setLoadingAnalysis(true);
      }
    }
  }, []);

  const handleResetSettings = useCallback(() => {
    setFilters((prev) => ({
      ...prev,
      weaponClass: DEFAULT_FILTERS.weaponClass,
      phase: DEFAULT_FILTERS.phase,
      maxHoldRadius: DEFAULT_FILTERS.maxHoldRadius,
      minHoldSeconds: DEFAULT_FILTERS.minHoldSeconds,
      sigmaUnits: DEFAULT_FILTERS.sigmaUnits,
      minDuels: DEFAULT_FILTERS.minDuels,
      overlayOpacity: DEFAULT_FILTERS.overlayOpacity,
      excludeFlashed: DEFAULT_FILTERS.excludeFlashed,
      excludeSmoke: DEFAULT_FILTERS.excludeSmoke,
      showAllDuelLines: DEFAULT_FILTERS.showAllDuelLines,
    }));
    setXMode('eliminated');
    setSelectedPositionId(null);
    setSelectedDuelIndex(0);
    setFallbackDuels(null);
  }, []);

  const apiFilters = useMemo<FilterState>(
    () => ({
      ...DEFAULT_FILTERS,
      layer: filters.layer,
      side: filters.side,
      metric: filters.metric,
      phase: filters.phase,
      weaponClass: filters.weaponClass,
      excludeFlashed: filters.excludeFlashed,
      excludeSmoke: filters.excludeSmoke,
      topN: filters.topN,
      minDuels: filters.minDuels,
      sigmaUnits: filters.sigmaUnits,
      maxHoldRadius: filters.maxHoldRadius,
      minHoldSeconds: filters.minHoldSeconds,
    }),
    [
      filters.layer,
      filters.side,
      filters.metric,
      filters.phase,
      filters.weaponClass,
      filters.excludeFlashed,
      filters.excludeSmoke,
      filters.topN,
      filters.minDuels,
      filters.sigmaUnits,
      filters.maxHoldRadius,
      filters.minHoldSeconds,
    ]
  );

  useEffect(() => {
    if (!selectedMap) return;
    const controller = new AbortController();

    const timer = window.setTimeout(() => {
      setLoadingAnalysis(true);
      setAnalysisError(null);

      fetchAnalysis(selectedMap, apiFilters, controller.signal)
        .then((res) => {
          setAnalysis(res);
        })
        .catch((err: unknown) => {
          if ((err as { name?: string })?.name === 'AbortError') return;
          setAnalysisError(
            err instanceof Error ? err.message : 'Unable to fetch map analytics'
          );
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoadingAnalysis(false);
        });
    }, 80);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [selectedMap, apiFilters, analysisRetryToken]);

  const matchingAnalysis =
    analysis !== null &&
    selectedMap !== null &&
    analysis.map_name === selectedMap &&
    analysis.layer === filters.layer
      ? analysis
      : null;

  const positions = useMemo(
    () => matchingAnalysis?.positions ?? [],
    [matchingAnalysis]
  );

  const selectedPosition: PositionItem | null = useMemo(() => {
    if (selectedPositionId === null) return null;
    return positions.find((p) => p.id === selectedPositionId) ?? null;
  }, [positions, selectedPositionId]);

  const inlineDuels = useMemo(() => getPositionDuels(selectedPosition), [selectedPosition]);

  useEffect(() => {
    if (!selectedMap || !selectedPosition || inlineDuels.length > 0) {
      return;
    }

    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoadingDuels(true);
      fetchPositionDuels(selectedMap, selectedPosition.id, apiFilters, controller.signal)
        .then((list) => setFallbackDuels(list))
        .catch((err: unknown) => {
          if ((err as { name?: string })?.name === 'AbortError') return;
          setFallbackDuels([]);
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoadingDuels(false);
        });
    }, 0);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [selectedMap, selectedPosition, inlineDuels.length, apiFilters]);

  const positionDuels = useMemo(() => {
    if (inlineDuels.length > 0) return inlineDuels;
    return fallbackDuels ?? [];
  }, [inlineDuels, fallbackDuels]);

  const clampedDuelIndex = useMemo(() => {
    if (positionDuels.length === 0) return 0;
    return Math.max(0, Math.min(selectedDuelIndex, positionDuels.length - 1));
  }, [positionDuels.length, selectedDuelIndex]);

  const selectedDuel: DuelRecord | null = useMemo(() => {
    if (positionDuels.length === 0) return null;
    return positionDuels[clampedDuelIndex] ?? null;
  }, [positionDuels, clampedDuelIndex]);

  const handleSelectPosition = useCallback((pos: PositionItem | null) => {
    setSelectedPositionId(pos ? pos.id : null);
    setSelectedDuelIndex(0);
    setFallbackDuels(null);
    setLoadingDuels(false);
  }, []);

  const handlePrevDuel = useCallback(() => {
    setSelectedDuelIndex(() => {
      if (positionDuels.length === 0) return 0;
      return (clampedDuelIndex - 1 + positionDuels.length) % positionDuels.length;
    });
  }, [positionDuels.length, clampedDuelIndex]);

  const handleNextDuel = useCallback(() => {
    setSelectedDuelIndex(() => {
      if (positionDuels.length === 0) return 0;
      return (clampedDuelIndex + 1) % positionDuels.length;
    });
  }, [positionDuels.length, clampedDuelIndex]);

  // Keyboard navigation: ArrowLeft / ArrowRight step duels, Escape closes DuelPanel
  useEffect(() => {
    if (!selectedPosition) return;
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (target && ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return;

      if (e.key === 'Escape') {
        e.preventDefault();
        handleSelectPosition(null);
      } else if (e.key === 'ArrowLeft') {
        if (positionDuels.length > 0) {
          e.preventDefault();
          handlePrevDuel();
        }
      } else if (e.key === 'ArrowRight') {
        if (positionDuels.length > 0) {
          e.preventDefault();
          handleNextDuel();
        }
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [selectedPosition, positionDuels.length, handlePrevDuel, handleNextDuel, handleSelectPosition]);

  const combinedError = mapsError || analysisError;
  const handleRetry = useCallback(() => {
    if (mapsError) {
      setLoadingMaps(true);
      setMapsError(null);
      setMapsRetryToken((t) => t + 1);
    } else {
      setLoadingAnalysis(true);
      setAnalysisError(null);
      setAnalysisRetryToken((t) => t + 1);
    }
  }, [mapsError]);

  return (
    <div className="flex h-dvh w-full flex-col overflow-hidden bg-[#09090b] text-zinc-50">
      <MapHeader
        maps={maps}
        selectedMap={selectedMap}
        onSelectMap={handleSelectMap}
        summary={matchingAnalysis?.summary ?? null}
        loadingMaps={loadingMaps}
      />

      <Toolbar
        filters={filters}
        onChange={handleFilterChange}
        onResetSettings={handleResetSettings}
        layers={currentLayers}
        xMode={xMode}
        onChangeXMode={setXMode}
      />

      <main className="relative flex min-h-0 flex-1 overflow-hidden">
        <MapViewport
          key={`${selectedMap ?? 'none'}:${filters.layer}`}
          selectedMap={selectedMap}
          selectedLayer={filters.layer}
          mapImage={activeLayerObj?.image ?? currentMapMeta?.image ?? null}
          analysis={analysis}
          metric={filters.metric}
          overlayOpacity={filters.overlayOpacity}
          showAllDuelLines={filters.showAllDuelLines}
          selectedPosition={selectedPosition}
          positionDuels={positionDuels}
          selectedDuel={selectedDuel}
          onSelectPosition={handleSelectPosition}
          xMode={xMode}
          loading={loadingMaps || loadingAnalysis}
          error={combinedError}
          onRetry={handleRetry}
          hasDemos={(currentMapMeta?.demo_count ?? 0) > 0}
        >
          {selectedPosition && (
            <DuelPanel
              mapName={selectedMap ?? ''}
              position={selectedPosition}
              duels={positionDuels}
              selectedDuelIndex={clampedDuelIndex}
              loadingDuels={loadingDuels}
              onSelectDuel={setSelectedDuelIndex}
              onPrev={handlePrevDuel}
              onNext={handleNextDuel}
              onClose={() => handleSelectPosition(null)}
            />
          )}
        </MapViewport>
      </main>
    </div>
  );
}
