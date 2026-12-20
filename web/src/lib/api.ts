import {
  metricToRankBy,
  type AnalysisResponse,
  type DuelRecord,
  type FilterState,
  type HeatmapData,
  type MapSummary,
  type MetricType,
  type PositionItem,
} from '@/types/api';
import { IS_STATIC, withBasePath } from '@/lib/base-path';
import { normalizeAnalysis } from '@/lib/utils';

interface StaticBundle {
  map_name: string;
  layer: string;
  grid_size: number;
  summary: AnalysisResponse['summary'];
  heatmaps: Record<
    MetricType,
    {
      metric: MetricType;
      image_url: string;
      min_val: number;
      max_val: number;
      max_held_s: number;
    }
  >;
  positions: Record<MetricType, PositionItem[]>;
}

const staticBundleCache = new Map<string, StaticBundle>();

function buildFilterParams(filters: FilterState): URLSearchParams {
  const params = new URLSearchParams();
  params.set('layer', filters.layer);
  params.set('side', filters.side);
  params.set('metric', filters.metric);
  params.set('rank_by', metricToRankBy(filters.metric));
  params.set('phase', filters.phase);
  params.set('weapon_class', filters.weaponClass);
  params.set('exclude_flashed', String(filters.excludeFlashed));
  params.set('exclude_smoke', String(filters.excludeSmoke));
  params.set('top_n', String(filters.topN));
  params.set('min_duels', String(filters.minDuels));
  params.set('sigma_units', String(filters.sigmaUnits));
  params.set('max_hold_radius', String(filters.maxHoldRadius));
  params.set('min_hold_seconds', String(filters.minHoldSeconds));
  return params;
}

async function parseErrorMessage(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (data?.detail) {
      return typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail);
    }
  } catch {
    // ignore JSON parse failure
  }
  return `Request failed (${res.status} ${res.statusText})`;
}

function hydrateMapPaths(list: MapSummary[]): MapSummary[] {
  return list.map((m) => ({
    ...m,
    image: withBasePath(m.image),
    layers: (m.layers ?? []).map((l) => ({
      ...l,
      image: withBasePath(l.image),
    })),
  }));
}

function filterStaticPositions(
  positions: PositionItem[],
  excludeFlashed: boolean,
  excludeSmoke: boolean
): PositionItem[] {
  if (!excludeFlashed && !excludeSmoke) return positions;
  return positions.map((p) => {
    const duels = (p.duels_list ?? []).filter(
      (d) => !(excludeFlashed && d.attackerblind) && !(excludeSmoke && d.throughsmoke)
    );
    return { ...p, duels_list: duels };
  });
}

function bundleToAnalysis(bundle: StaticBundle, filters: FilterState): AnalysisResponse {
  const metric = filters.metric;
  const hmRaw = bundle.heatmaps[metric] ?? bundle.heatmaps.win_rate;
  const heatmap: HeatmapData = {
    metric: hmRaw.metric,
    image_data_url: withBasePath(hmRaw.image_url),
    min_val: hmRaw.min_val,
    max_val: hmRaw.max_val,
    max_held_s: hmRaw.max_held_s,
  };
  const rawPositions = bundle.positions[metric] ?? bundle.positions.win_rate ?? [];
  const positions = filterStaticPositions(
    rawPositions,
    filters.excludeFlashed,
    filters.excludeSmoke
  );
  return normalizeAnalysis({
    map_name: bundle.map_name,
    layer: bundle.layer,
    grid_size: bundle.grid_size,
    heatmap,
    summary: bundle.summary,
    positions,
  });
}

export async function fetchMaps(signal?: AbortSignal): Promise<MapSummary[]> {
  if (IS_STATIC) {
    const res = await fetch(withBasePath('/data/maps.json'), {
      signal,
      cache: 'force-cache',
    });
    if (!res.ok) {
      throw new Error(await parseErrorMessage(res));
    }
    const data = await res.json();
    const list = Array.isArray(data) ? (data as MapSummary[]) : [];
    return hydrateMapPaths(list);
  }

  const res = await fetch('/api/maps', { signal, cache: 'no-store' });
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  const data = await res.json();
  if (Array.isArray(data)) return data as MapSummary[];
  if (Array.isArray(data?.maps)) return data.maps as MapSummary[];
  return [];
}

export async function fetchAnalysis(
  mapName: string,
  filters: FilterState,
  signal?: AbortSignal
): Promise<AnalysisResponse> {
  if (IS_STATIC) {
    const key = `${mapName}/${filters.layer}/${filters.side}_${filters.weaponClass}_${filters.phase}`;
    const cached = staticBundleCache.get(key);
    if (cached) {
      return bundleToAnalysis(cached, filters);
    }
    const url = withBasePath(`/data/${key}.json`);
    const res = await fetch(url, { signal, cache: 'force-cache' });
    if (!res.ok) {
      throw new Error(await parseErrorMessage(res));
    }
    const bundle = (await res.json()) as StaticBundle;
    staticBundleCache.set(key, bundle);
    return bundleToAnalysis(bundle, filters);
  }

  const params = buildFilterParams(filters);
  const res = await fetch(
    `/api/maps/${encodeURIComponent(mapName)}/analysis?${params.toString()}`,
    { signal, cache: 'no-store' }
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  const data = (await res.json()) as AnalysisResponse;
  return normalizeAnalysis(data);
}

export async function fetchPositionDuels(
  mapName: string,
  positionId: string | number,
  filters: FilterState,
  signal?: AbortSignal
): Promise<DuelRecord[]> {
  if (IS_STATIC) {
    const analysis = await fetchAnalysis(mapName, filters, signal);
    const pos = analysis.positions.find((p) => String(p.id) === String(positionId));
    return pos?.duels_list ?? [];
  }

  const params = buildFilterParams(filters);
  const res = await fetch(
    `/api/maps/${encodeURIComponent(mapName)}/positions/${encodeURIComponent(String(positionId))}/duels?${params.toString()}`,
    { signal, cache: 'no-store' }
  );
  if (!res.ok) {
    throw new Error(await parseErrorMessage(res));
  }
  const data = await res.json();
  if (Array.isArray(data)) return data as DuelRecord[];
  if (Array.isArray(data?.duels_list)) return data.duels_list as DuelRecord[];
  if (Array.isArray(data?.duels)) return data.duels as DuelRecord[];
  return [];
}
