import { readFile } from 'node:fs/promises';
import path from 'node:path';
import { NextResponse } from 'next/server';
import { getAnalyticsApiUrl } from '@/lib/analytics-proxy';
import type { MapLayer, MapSummary } from '@/types/api';

interface RawMapMetaEntry {
  name: string;
  display_name: string;
  pos_x: number;
  pos_y: number;
  scale: number;
  size: number;
  image: string;
  layers?: MapLayer[];
}

export async function GET() {
  try {
    const metaPath = path.join(process.cwd(), 'public', 'maps', 'maps_meta.json');
    const metaText = await readFile(metaPath, 'utf-8');
    const metaMap = JSON.parse(metaText) as Record<string, RawMapMetaEntry>;

    const baseUrl = getAnalyticsApiUrl();
    const upstreamRes = await fetch(`${baseUrl}/api/maps`, {
      method: 'GET',
      cache: 'no-store',
      headers: { Accept: 'application/json' },
    });

    if (!upstreamRes.ok) {
      const errText = await upstreamRes.text();
      let payload: unknown;
      try {
        payload = errText ? JSON.parse(errText) : { detail: upstreamRes.statusText };
      } catch {
        payload = { detail: errText || upstreamRes.statusText };
      }
      return NextResponse.json(payload, {
        status: upstreamRes.status,
        headers: { 'Cache-Control': 'no-store' },
      });
    }

    const liveMaps = (await upstreamRes.json()) as Partial<MapSummary>[];
    const liveByName = new Map<string, Partial<MapSummary>>();
    if (Array.isArray(liveMaps)) {
      for (const item of liveMaps) {
        if (item?.name) liveByName.set(item.name, item);
      }
    }

    const merged: MapSummary[] = Object.values(metaMap).map((meta) => {
      const live = liveByName.get(meta.name);
      return {
        name: meta.name,
        display_name: live?.display_name ?? meta.display_name,
        demo_count: live?.demo_count ?? 0,
        target_demos: live?.target_demos ?? 20,
        total_kills: live?.total_kills ?? 0,
        total_duels: live?.total_duels ?? 0,
        date_range: live?.date_range ?? '',
        teams: live?.teams ?? [],
        layers: meta.layers && meta.layers.length > 0 ? meta.layers : (live?.layers ?? []),
        pos_x: meta.pos_x,
        pos_y: meta.pos_y,
        scale: meta.scale,
        size: meta.size,
        image: meta.image,
      };
    });

    return NextResponse.json(merged, {
      status: 200,
      headers: { 'Cache-Control': 'no-store' },
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : 'Unable to load maps metadata';
    return NextResponse.json(
      { detail: `Failed to load maps: ${message}` },
      { status: 502, headers: { 'Cache-Control': 'no-store' } }
    );
  }
}
