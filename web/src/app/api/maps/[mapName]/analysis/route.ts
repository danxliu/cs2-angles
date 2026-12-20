import type { NextRequest } from 'next/server';
import { proxyAnalyticsJson } from '@/lib/analytics-proxy';

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ mapName: string }> }
) {
  const { mapName } = await context.params;
  return proxyAnalyticsJson(
    `/api/maps/${encodeURIComponent(mapName)}/analysis`,
    request.nextUrl.searchParams
  );
}
