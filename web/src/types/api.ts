export type SideFilter = 'all' | 'CT' | 'T';
export type MetricType = 'win_rate' | 'kda' | 'held';
export type RankByType = 'win_rate' | 'kda' | 'held';
export type PhaseFilter = 'all' | 'pre_plant' | 'post_plant';
export type WeaponClassFilter = 'all' | 'rifle' | 'sniper' | 'smg' | 'pistol';
export type XMarkerMode = 'eliminated' | 'winner';

export interface MapLayer {
  id: string;
  label: string;
  image: string;
  z_min: number | null;
  z_max: number | null;
}

export interface MapSummary {
  name: string;
  display_name: string;
  demo_count: number;
  target_demos: number;
  total_kills: number;
  total_duels: number;
  date_range?: string | [string, string] | null;
  teams?: string[];
  layers: MapLayer[];
  pos_x: number;
  pos_y: number;
  scale: number;
  size: number;
  image: string;
}

export interface DuelRecord {
  id: string | number;
  holder_px: number;
  holder_py: number;
  enemy_px: number;
  enemy_py: number;
  holder_yaw: number;
  enemy_yaw: number;
  duel_yaw?: number;
  holder_won: boolean;
  holder_side: 'CT' | 'T';
  holder_name: string;
  enemy_name: string;
  weapon: string;
  weapon_class: string;
  headshot: boolean;
  throughsmoke: boolean;
  wallbang: boolean;
  attackerblind: boolean;
  hold_duration_s: number;
  distance_units: number;
  round_num: number;
  phase: 'pre_plant' | 'post_plant' | string;
  match_label: string;
  match_date: string;
}

export interface PositionItem {
  id: string | number;
  rank: number;
  px: number;
  py: number;
  world_x: number;
  world_y: number;
  layer: string;
  dominant_yaw: number;
  kills: number;
  deaths: number;
  assists: number;
  duels: number;
  kd: number;
  kda: number;
  win_rate: number;
  ct_count: number;
  t_count: number;
  avg_hold_seconds: number;
  hold_time_seconds: number;
  hs_rate: number;
  top_weapons: string[];
  duels_list?: DuelRecord[];
  duels_records?: DuelRecord[];
}

export interface HeatmapData {
  metric: MetricType | string;
  image_data_url: string;
  min_val: number;
  max_val: number;
  max_held_s: number;
}

export interface AnalysisSummary {
  demo_count: number;
  total_kills: number;
  total_hold_duels: number;
  avg_hold_seconds: number;
  ct_win_rate: number;
}

export interface AnalysisResponse {
  map_name: string;
  layer: string;
  grid_size: number;
  heatmap: HeatmapData;
  summary: AnalysisSummary;
  positions: PositionItem[];
}

export interface FilterState {
  layer: string;
  side: SideFilter;
  metric: MetricType;
  phase: PhaseFilter;
  weaponClass: WeaponClassFilter;
  excludeFlashed: boolean;
  excludeSmoke: boolean;
  topN: number;
  minDuels: number;
  sigmaUnits: number;
  maxHoldRadius: number;
  minHoldSeconds: number;
  overlayOpacity: number;
  showAllDuelLines: boolean;
}

export const DEFAULT_FILTERS: FilterState = {
  layer: 'upper',
  side: 'all',
  metric: 'win_rate',
  phase: 'all',
  weaponClass: 'all',
  excludeFlashed: false,
  excludeSmoke: false,
  topN: 20,
  minDuels: 6,
  sigmaUnits: 60,
  maxHoldRadius: 120,
  minHoldSeconds: 2.0,
  overlayOpacity: 0.72,
  showAllDuelLines: false,
};

export function metricToRankBy(metric: MetricType): RankByType {
  switch (metric) {
    case 'kda':
      return 'kda';
    case 'held':
      return 'held';
    case 'win_rate':
    default:
      return 'win_rate';
  }
}
