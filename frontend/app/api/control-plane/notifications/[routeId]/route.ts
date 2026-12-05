import { NextRequest, NextResponse } from 'next/server';
import { forwardedAuthHeaders } from '../../../../../lib/api';

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ routeId: string }> },
) {
  const { routeId } = await params;
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(routeId)) {
    return NextResponse.json({ detail: 'invalid route id' }, { status: 400 });
  }
  const upstream = await fetch(
    `${process.env.API_URL ?? 'http://localhost:8080'}/api/v1/notifications/routes/${encodeURIComponent(routeId)}`,
    { method: 'DELETE', headers: await forwardedAuthHeaders(), cache: 'no-store', signal: request.signal },
  );
  return new NextResponse(upstream.status === 204 ? null : upstream.body, {
    status: upstream.status,
    headers: upstream.status === 204 ? {} : { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}
