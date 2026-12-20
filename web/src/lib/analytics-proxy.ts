import { NextResponse } from 'next/server';

export function getAnalyticsApiUrl(): string {
  const raw = process.env.ANALYTICS_API_URL ?? 'http://127.0.0.1:8000';
  return raw.replace(/\/+$/, '');
}

export async function proxyAnalyticsJson(
  upstreamPath: string,
  searchParams?: URLSearchParams
): Promise<NextResponse> {
  const baseUrl = getAnalyticsApiUrl();
  const qs = searchParams?.toString();
  const url = qs ? `${baseUrl}${upstreamPath}?${qs}` : `${baseUrl}${upstreamPath}`;

  try {
    const upstreamRes = await fetch(url, {
      method: 'GET',
      cache: 'no-store',
      headers: {
        Accept: 'application/json',
      },
    });

    const text = await upstreamRes.text();
    let payload: unknown;
    try {
      payload = text ? JSON.parse(text) : {};
    } catch {
      payload = { detail: text || upstreamRes.statusText };
    }

    return NextResponse.json(payload, {
      status: upstreamRes.status,
      headers: {
        'Cache-Control': 'no-store',
      },
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : 'Unable to reach analytics engine';
    return NextResponse.json(
      { detail: `Analytics engine unavailable: ${message}` },
      { status: 502, headers: { 'Cache-Control': 'no-store' } }
    );
  }
}
