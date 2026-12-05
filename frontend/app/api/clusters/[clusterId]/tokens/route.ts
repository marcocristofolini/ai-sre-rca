import { NextRequest, NextResponse } from 'next/server';
import { forwardedAuthHeaders } from '../../../../../lib/api';

const ID_RE = /^[a-zA-Z0-9_-]{1,128}$/;

export async function GET(
  request: NextRequest,
  { params }: { params: Promise<{ clusterId: string }> },
) {
  const { clusterId } = await params;
  if (!ID_RE.test(clusterId)) {
    return NextResponse.json({ detail: 'invalid cluster id' }, { status: 400 });
  }
  const upstream = await fetch(
    `${process.env.API_URL ?? 'http://localhost:8080'}/api/v1/clusters/${encodeURIComponent(clusterId)}/tokens`,
    { headers: await forwardedAuthHeaders(), cache: 'no-store', signal: request.signal },
  );
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}

export async function POST(
  request: NextRequest,
  { params }: { params: Promise<{ clusterId: string }> },
) {
  const { clusterId } = await params;
  if (!ID_RE.test(clusterId)) {
    return NextResponse.json({ detail: 'invalid cluster id' }, { status: 400 });
  }
  const body = await request.json().catch(() => null);
  const upstream = await fetch(
    `${process.env.API_URL ?? 'http://localhost:8080'}/api/v1/clusters/${encodeURIComponent(clusterId)}/tokens`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...(await forwardedAuthHeaders()) },
      body: JSON.stringify(body),
      cache: 'no-store',
      signal: request.signal,
    },
  );
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}
