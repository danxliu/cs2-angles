import type { AnalysisResponse, DuelRecord, FilterState, MapSummary } from '@/types/api';
import { normalizeAnalysis } from '@/lib/utils';

const API_BASE = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/+$/, '') || '';

function apiUrl(path: string): string {
  return `${API_BASE}${path}`;
}

function buildFilterParams(filters: FilterState): URLSearchParams {
  const params = new URLSearchParams();
  params.set('layer', filters.layer);
  params.set('side', filters.side);
  params.set('metric', filters.metric);
  params.set('rank_by', filters.rankBy);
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

export async function fetchMaps(signal?: AbortSignal): Promise<MapSummary[]> {
  const res = await fetch(apiUrl('/api/maps'), { signal });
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
  const params = buildFilterParams(filters);
  const res = await fetch(apiUrl(`/api/maps/${encodeURIComponent(mapName)}/analysis?${params.toString()}`), {
    signal,
  });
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
  const params = buildFilterParams(filters);
  const res = await fetch(
    apiUrl(
      `/api/maps/${encodeURIComponent(mapName)}/positions/${encodeURIComponent(String(positionId))}/duels?${params.toString()}`
    ),
    { signal }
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
