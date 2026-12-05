import { NextRequest, NextResponse } from 'next/server';
import { forwardedAuthHeaders } from '../../../../lib/api';

export async function GET(request: NextRequest) {
  const cluster = request.nextUrl.searchParams.get('cluster')?.trim();
  if (!cluster || !/^[a-zA-Z0-9._-]{1,255}$/.test(cluster)) {
    return NextResponse.json({ detail: 'valid cluster query parameter is required' }, { status: 400 });
  }
  const upstream = await fetch(
    `${process.env.API_URL ?? 'http://localhost:8080'}/api/v1/system/doctor?cluster=${encodeURIComponent(cluster)}`,
    { headers: await forwardedAuthHeaders(), cache: 'no-store', signal: request.signal },
  );
  return new NextResponse(upstream.body, {
    status: upstream.status,
    headers: { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}
