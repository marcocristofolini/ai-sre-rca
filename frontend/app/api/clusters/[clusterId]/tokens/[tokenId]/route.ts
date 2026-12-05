import { NextRequest, NextResponse } from 'next/server';
import { forwardedAuthHeaders } from '../../../../../../lib/api';

const ID_RE = /^[a-zA-Z0-9_-]{1,128}$/;

export async function DELETE(
  request: NextRequest,
  { params }: { params: Promise<{ clusterId: string; tokenId: string }> },
) {
  const { clusterId, tokenId } = await params;
  if (!ID_RE.test(clusterId) || !ID_RE.test(tokenId)) {
    return NextResponse.json({ detail: 'invalid identifier' }, { status: 400 });
  }
  const upstream = await fetch(
    `${process.env.API_URL ?? 'http://localhost:8080'}/api/v1/clusters/${encodeURIComponent(clusterId)}/tokens/${encodeURIComponent(tokenId)}`,
    { method: 'DELETE', headers: await forwardedAuthHeaders(), cache: 'no-store', signal: request.signal },
  );
  return new NextResponse(upstream.status === 204 ? null : upstream.body, {
    status: upstream.status,
    headers: upstream.status === 204 ? {} : { 'Content-Type': upstream.headers.get('Content-Type') ?? 'application/json' },
  });
}
