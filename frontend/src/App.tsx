import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { fetchAnalysis, fetchMaps, fetchPositionDuels } from '@/api/client';
import type {
  AnalysisResponse,
  DuelRecord,
  FilterState,
  MapSummary,
  PositionItem,
  XMarkerMode,
} from '@/types/api';
import { DEFAULT_FILTERS } from '@/types/api';
import { getPositionDuels } from '@/lib/utils';
import { MapSelector } from '@/components/MapSelector';
import { FilterBar } from '@/components/FilterBar';
import { MapCanvas } from '@/components/MapCanvas';
import { DuelDrawer } from '@/components/DuelDrawer';

export default function App() {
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
    setLoadingMaps(true);
    setMapsError(null);

    fetchMaps(controller.signal)
      .then((list) => {
        setMaps(list);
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
        setMapsError(err instanceof Error ? err.message : 'Unable to reach backend API');
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingMaps(false);
      });

    return () => controller.abort();
  }, [mapsRetryToken]);

  const currentMapMeta = useMemo(
    () => maps.find((m) => m.name === selectedMap) ?? null,
    [maps, selectedMap]
  );

  // Resolve active layer & its B/W radar image path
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

  const activeLayerObj = useMemo(() => {
    return currentLayers.find((l) => l.id === filters.layer) ?? currentLayers[0] ?? null;
  }, [currentLayers, filters.layer]);

  // Keep layer valid when switching maps
  const handleSelectMap = useCallback(
    (mapName: string) => {
      const target = maps.find((m) => m.name === mapName);
      const defaultLayer = target?.layers?.[0]?.id ?? 'upper';
      setSelectedMap(mapName);
      setFilters((prev) => ({ ...prev, layer: defaultLayer }));
      setSelectedPositionId(null);
      setSelectedDuelIndex(0);
      setFallbackDuels(null);
    },
    [maps]
  );

  const handleFilterChange = useCallback((patch: Partial<FilterState>) => {
    setFilters((prev) => ({ ...prev, ...patch }));
    // Clear active position if data-changing filter updates (keep if only visual opacity/lines)
    const visualOnly = Object.keys(patch).every(
      (k) => k === 'overlayOpacity' || k === 'showAllDuelLines'
    );
    if (!visualOnly) {
      setSelectedPositionId(null);
      setSelectedDuelIndex(0);
      setFallbackDuels(null);
    }
  }, []);

  const handleResetAdvanced = useCallback(() => {
    setFilters((prev) => ({
      ...prev,
      maxHoldRadius: DEFAULT_FILTERS.maxHoldRadius,
      minHoldSeconds: DEFAULT_FILTERS.minHoldSeconds,
      sigmaUnits: DEFAULT_FILTERS.sigmaUnits,
      minDuels: DEFAULT_FILTERS.minDuels,
      overlayOpacity: DEFAULT_FILTERS.overlayOpacity,
      excludeFlashed: DEFAULT_FILTERS.excludeFlashed,
      excludeSmoke: DEFAULT_FILTERS.excludeSmoke,
      showAllDuelLines: DEFAULT_FILTERS.showAllDuelLines,
    }));
  }, []);

  // Only API-affecting filters trigger network refetches (sliders debounced cleanly)
  const queryFiltersKey = useMemo(
    () =>
      JSON.stringify({
        layer: filters.layer,
        side: filters.side,
        metric: filters.metric,
        rankBy: filters.rankBy,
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
      filters.rankBy,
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

  const filtersRef = useRef(filters);
  filtersRef.current = filters;

  useEffect(() => {
    if (!selectedMap) return;
    const controller = new AbortController();
    const timer = window.setTimeout(() => {
      setLoadingAnalysis(true);
      setAnalysisError(null);

      fetchAnalysis(selectedMap, filtersRef.current, controller.signal)
        .then((res) => {
          setAnalysis(res);
        })
        .catch((err: unknown) => {
          if ((err as { name?: string })?.name === 'AbortError') return;
          setAnalysisError(
            err instanceof Error ? err.message : 'Unable to fetch analysis from backend'
          );
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoadingAnalysis(false);
        });
    }, 110);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [selectedMap, queryFiltersKey, analysisRetryToken]);

  const positions = analysis?.positions ?? [];

  const selectedPosition: PositionItem | null = useMemo(() => {
    if (selectedPositionId === null) return null;
    return positions.find((p) => p.id === selectedPositionId) ?? null;
  }, [positions, selectedPositionId]);

  const inlineDuels = useMemo(() => getPositionDuels(selectedPosition), [selectedPosition]);

  // Fallback fetch if backend omitted inline duels_list on /analysis
  useEffect(() => {
    if (!selectedMap || !selectedPosition) {
      setFallbackDuels(null);
      setLoadingDuels(false);
      return;
    }
    if (inlineDuels.length > 0) {
      setFallbackDuels(null);
      setLoadingDuels(false);
      return;
    }

    const controller = new AbortController();
    setLoadingDuels(true);
    fetchPositionDuels(selectedMap, selectedPosition.id, filtersRef.current, controller.signal)
      .then((list) => setFallbackDuels(list))
      .catch((err: unknown) => {
        if ((err as { name?: string })?.name === 'AbortError') return;
        setFallbackDuels([]);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoadingDuels(false);
      });

    return () => controller.abort();
  }, [selectedMap, selectedPosition, inlineDuels.length]);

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

  // Keyboard navigation: ArrowLeft / ArrowRight step duels, Escape closes drawer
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
      setMapsRetryToken((t) => t + 1);
    } else {
      setAnalysisRetryToken((t) => t + 1);
    }
  }, [mapsError]);

  return (
    <div className="flex h-screen w-screen flex-col overflow-hidden bg-[#090d16] text-slate-100">
      <MapSelector
        maps={maps}
        selectedMap={selectedMap}
        onSelectMap={handleSelectMap}
        summary={analysis?.summary ?? null}
        loadingMaps={loadingMaps}
        loadingAnalysis={loadingAnalysis}
      />

      <FilterBar
        filters={filters}
        onChange={handleFilterChange}
        onResetAdvanced={handleResetAdvanced}
        layers={currentLayers}
      />

      <main className="relative flex min-h-0 flex-1 overflow-hidden">
        <MapCanvas
          mapImage={activeLayerObj?.image ?? currentMapMeta?.image ?? null}
          mapDisplayName={currentMapMeta?.display_name ?? selectedMap ?? 'Select Map'}
          heatmap={analysis?.heatmap ?? null}
          positions={positions}
          metric={filters.metric}
          overlayOpacity={filters.overlayOpacity}
          showAllDuelLines={filters.showAllDuelLines}
          selectedPosition={selectedPosition}
          positionDuels={positionDuels}
          selectedDuel={selectedDuel}
          onSelectPosition={handleSelectPosition}
          xMode={xMode}
          onToggleXMode={setXMode}
          loading={loadingMaps || loadingAnalysis}
          error={combinedError}
          onRetry={handleRetry}
          hasDemos={(currentMapMeta?.demo_count ?? 0) > 0}
        />

        {selectedPosition && (
          <DuelDrawer
            position={selectedPosition}
            duels={positionDuels}
            selectedDuelIndex={clampedDuelIndex}
            loadingDuels={loadingDuels}
            metric={filters.metric}
            onSelectDuel={setSelectedDuelIndex}
            onPrev={handlePrevDuel}
            onNext={handleNextDuel}
            onClose={() => handleSelectPosition(null)}
          />
        )}
      </main>
    </div>
  );
}
