import { proxyAnalyticsJson } from '@/lib/analytics-proxy';

export async function GET() {
  return proxyAnalyticsJson('/api/health');
}
