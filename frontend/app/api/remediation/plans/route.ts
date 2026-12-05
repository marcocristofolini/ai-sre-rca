import { NextRequest, NextResponse } from 'next/server';

import { forwardedAuthHeaders } from '../../../../lib/api';

function remediatorBaseUrl(): string {
  return (process.env.REMEDIATOR_API_URL ?? 'http://localhost:8082').replace(/\/+$/, '');
}

export async function GET(request: NextRequest) {
  const qs = request.nextUrl.searchParams.toString();
  const url = `${remediatorBaseUrl()}/api/v1/remediation/plans${qs ? `?${qs}` : ''}`;
  try {
    const res = await fetch(url, {
      cache: 'no-store',
      headers: await forwardedAuthHeaders(),
      signal: AbortSignal.timeout(10_000),
    });
    const text = await res.text();
    return new NextResponse(text, {
      status: res.status,
      headers: { 'Content-Type': res.headers.get('content-type') ?? 'application/json' },
    });
  } catch (error) {
    return NextResponse.json(
      { detail: `Remediator service unavailable: ${String(error)}` },
      { status: 503 }
    );
  }
}

export async function POST(request: NextRequest) {
  const url = `${remediatorBaseUrl()}/api/v1/remediation/plans`;
  try {
    const body = await request.text();
    const res = await fetch(url, {
      method: 'POST',
      cache: 'no-store',
      headers: {
        'Content-Type': 'application/json',
        ...(await forwardedAuthHeaders()),
      },
      body,
      signal: AbortSignal.timeout(15_000),
    });
    const text = await res.text();
    return new NextResponse(text, {
      status: res.status,
      headers: { 'Content-Type': res.headers.get('content-type') ?? 'application/json' },
    });
  } catch (error) {
    return NextResponse.json(
      { detail: `Remediator service unavailable: ${String(error)}` },
      { status: 503 }
    );
  }
}
