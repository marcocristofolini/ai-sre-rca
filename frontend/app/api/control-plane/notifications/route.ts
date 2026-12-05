import { NextRequest, NextResponse } from 'next/server';
import { forwardedAuthHeaders } from '../../../../lib/api';

const BASE = () => process.env.API_URL ?? 'http://localhost:8080';

export async function GET(request: NextRequest) {
  const upstream = await fetch(`${BASE()}/api/v1/notifications/routes`, {
    headers: await forwardedAuthHeaders(),
    cache: 'no-store',
    signal: request.signal,
  });
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}

export async function POST(request: NextRequest) {
  const body = await request.json().catch(() => null);
  const upstream = await fetch(`${BASE()}/api/v1/notifications/routes`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...(await forwardedAuthHeaders()) },
    body: JSON.stringify(body),
    cache: 'no-store',
    signal: request.signal,
  });
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}
