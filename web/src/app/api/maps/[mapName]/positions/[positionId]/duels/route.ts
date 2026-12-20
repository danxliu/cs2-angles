import type { NextRequest } from 'next/server';
import { proxyAnalyticsJson } from '@/lib/analytics-proxy';

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ mapName: string; positionId: string }> }
) {
  const { mapName, positionId } = await context.params;
  return proxyAnalyticsJson(
    `/api/maps/${encodeURIComponent(mapName)}/positions/${encodeURIComponent(positionId)}/duels`,
    request.nextUrl.searchParams
  );
}
