import { type ClassValue, clsx } from 'clsx';
import { twMerge } from 'tailwind-merge';
import type { AnalysisResponse, DuelRecord, MetricType, PositionItem } from '@/types/api';

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}

export function formatKd(val: number | undefined | null): string {
  if (val === undefined || val === null || Number.isNaN(val) || !Number.isFinite(val)) return '0.00';
  return val.toFixed(2);
}

export function formatPct(val: number | undefined | null, digits = 0): string {
  if (val === undefined || val === null || Number.isNaN(val) || !Number.isFinite(val)) return '0%';
  const pct = val <= 1.0001 && val >= 0 ? val * 100 : val;
  return `${pct.toFixed(digits)}%`;
}

export function formatSeconds(val: number | undefined | null): string {
  if (val === undefined || val === null || Number.isNaN(val) || !Number.isFinite(val)) return '0.0s';
  if (val >= 60) {
    const mins = Math.floor(val / 60);
    const secs = Math.round(val % 60);
    return `${mins}m ${secs}s`;
  }
  return `${val.toFixed(1)}s`;
}

export function formatUnits(val: number | undefined | null): string {
  if (val === undefined || val === null || Number.isNaN(val) || !Number.isFinite(val)) return '0u';
  return `${Math.round(val)}u`;
}

export function formatWeaponName(raw: string): string {
  if (!raw) return 'Unknown';
  const cleaned = raw.replace(/^weapon_/i, '').trim().toLowerCase();
  const compact = cleaned.replace(/[^a-z0-9]+/g, '');
  const special: Record<string, string> = {
    ak47: 'AK-47',
    m4a1: 'M4A4',
    m4a4: 'M4A4',
    m4a1silencer: 'M4A1-S',
    m4a1silenceroff: 'M4A1-S',
    m4a1s: 'M4A1-S',
    awp: 'AWP',
    ssg08: 'SSG 08',
    uspsilencer: 'USP-S',
    uspsilenceroff: 'USP-S',
    usps: 'USP-S',
    hkp2000: 'P2000',
    p2000: 'P2000',
    glock: 'Glock-18',
    glock18: 'Glock-18',
    deagle: 'Desert Eagle',
    deserteagle: 'Desert Eagle',
    cz75a: 'CZ75-Auto',
    cz75auto: 'CZ75-Auto',
    tec9: 'Tec-9',
    fiveseven: 'Five-SeveN',
    elite: 'Dual Berettas',
    dualberettas: 'Dual Berettas',
    revolver: 'R8 Revolver',
    r8revolver: 'R8 Revolver',
    p250: 'P250',
    mp9: 'MP9',
    mac10: 'MAC-10',
    mp7: 'MP7',
    mp5sd: 'MP5-SD',
    ump45: 'UMP-45',
    p90: 'P90',
    bizon: 'PP-Bizon',
    ppbizon: 'PP-Bizon',
    galilar: 'Galil AR',
    famas: 'FAMAS',
    aug: 'AUG',
    sg556: 'SG 553',
    sg553: 'SG 553',
    g3sg1: 'G3SG1',
    scar20: 'SCAR-20',
    xm1014: 'XM1014',
    mag7: 'MAG-7',
    nova: 'Nova',
    sawedoff: 'Sawed-Off',
    m249: 'M249',
    negev: 'Negev',
    taser: 'Zeus x27',
    zeusx27: 'Zeus x27',
  };
  if (special[compact]) return special[compact];
  return cleaned.replace(/_/g, ' ').replace(/\b\w/g, (c) => c.toUpperCase());
}

/** Linearly interpolate between two RGB colors. */
function lerpRgb(
  a: [number, number, number],
  b: [number, number, number],
  t: number
): [number, number, number] {
  const clamped = Math.max(0, Math.min(1, t));
  return [
    Math.round(a[0] + (b[0] - a[0]) * clamped),
    Math.round(a[1] + (b[1] - a[1]) * clamped),
    Math.round(a[2] + (b[2] - a[2]) * clamped),
  ];
}

const RED: [number, number, number] = [220, 38, 38]; // #dc2626
const AMBER: [number, number, number] = [250, 204, 21]; // #facc15
const GREEN: [number, number, number] = [22, 163, 74]; // #16a34a

const INDIGO: [number, number, number] = [49, 46, 129]; // #312e81
const CYAN: [number, number, number] = [6, 182, 212]; // #06b6d4
const MINT: [number, number, number] = [52, 211, 153]; // #34d399

export function divergingColorRgb(t: number): [number, number, number] {
  const clamped = Math.max(0, Math.min(1, t));
  if (clamped < 0.5) {
    return lerpRgb(RED, AMBER, clamped / 0.5);
  }
  return lerpRgb(AMBER, GREEN, (clamped - 0.5) / 0.5);
}

export function sequentialColorRgb(t: number): [number, number, number] {
  const clamped = Math.max(0, Math.min(1, t));
  if (clamped < 0.5) {
    return lerpRgb(INDIGO, CYAN, clamped / 0.5);
  }
  return lerpRgb(CYAN, MINT, (clamped - 0.5) / 0.5);
}

export function positionDotAppearance(
  pos: PositionItem,
  metric: MetricType,
  maxHoldTimeS = 1
): { fill: string; textFill: string } {
  let rgb: [number, number, number];

  if (metric === 'win_rate') {
    const wr = pos.win_rate <= 1.0001 ? pos.win_rate : pos.win_rate / 100;
    const t = (wr - 0.35) / 0.3;
    rgb = divergingColorRgb(t);
  } else if (metric === 'kda') {
    const t =
      (Math.log(Math.max(pos.kda, 0.3)) - Math.log(0.6)) /
      (Math.log(2.0) - Math.log(0.6));
    rgb = divergingColorRgb(t);
  } else {
    // Most Held: sequential color scale normalized against max hold time
    const denom = Math.max(maxHoldTimeS, 1);
    const t = Math.min(1, Math.max(0.15, pos.hold_time_seconds / denom));
    rgb = sequentialColorRgb(t);
  }

  const luminance = (0.299 * rgb[0] + 0.587 * rgb[1] + 0.114 * rgb[2]) / 255;
  return {
    fill: `rgb(${rgb[0]}, ${rgb[1]}, ${rgb[2]})`,
    textFill: luminance < 0.45 ? '#fafafa' : '#09090b',
  };
}

export function wrTextClass(wr: number): string {
  const norm = wr <= 1.0001 ? wr : wr / 100;
  if (norm >= 0.56) return 'text-emerald-400';
  if (norm >= 0.44) return 'text-amber-300';
  return 'text-rose-400';
}

/**
 * Convert Source 2 yaw (degrees) to SVG unit direction vector on 1024x1024 radar.
 * Source 2: 0° = +X (right), +90° = +Y (north/up), which maps to -Y (up) in SVG canvas.
 */
export function yawToRadarDir(yawDeg: number): { dx: number; dy: number } {
  const rad = (yawDeg * Math.PI) / 180;
  return {
    dx: Math.cos(rad),
    dy: -Math.sin(rad),
  };
}

export function getPositionDuels(pos: PositionItem | null | undefined): DuelRecord[] {
  if (!pos) return [];
  if (Array.isArray(pos.duels_list)) return pos.duels_list;
  if (Array.isArray(pos.duels_records)) return pos.duels_records;
  const raw = pos as unknown as { duels?: unknown };
  if (Array.isArray(raw.duels)) return raw.duels as DuelRecord[];
  return [];
}

export function normalizeAnalysis(raw: AnalysisResponse): AnalysisResponse {
  const positions = (raw.positions ?? []).map((p) => {
    const anyPos = p as unknown as Record<string, unknown>;
    let duelsList: DuelRecord[] | undefined = Array.isArray(anyPos.duels_list)
      ? (anyPos.duels_list as DuelRecord[])
      : undefined;
    let duelCount = typeof p.duels === 'number' ? p.duels : (p.kills ?? 0) + (p.deaths ?? 0);

    if (!duelsList && Array.isArray(anyPos.duels)) {
      duelsList = anyPos.duels as DuelRecord[];
      duelCount = duelsList.length;
    }

    return {
      ...p,
      duels: duelCount,
      duels_list: duelsList,
      top_weapons: Array.isArray(p.top_weapons) ? p.top_weapons : [],
    };
  });

  return {
    ...raw,
    positions,
  };
}
