import { NextRequest, NextResponse } from 'next/server';

import { forwardedAuthHeaders } from '../../../../../../lib/api';

const ALLOWED_ACTIONS = new Set(['approve', 'reject', 'execute', 'rollback']);

function remediatorBaseUrl(): string {
  return (process.env.REMEDIATOR_API_URL ?? 'http://localhost:8082').replace(/\/+$/, '');
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ planId: string; action: string }> }
) {
  const { planId, action } = await context.params;
  if (!ALLOWED_ACTIONS.has(action)) {
    return NextResponse.json({ detail: `Unsupported remediation action: ${action}` }, { status: 400 });
  }

  const url = `${remediatorBaseUrl()}/api/v1/remediation/plans/${encodeURIComponent(planId)}/${action}`;
  try {
    const rawBody = await request.text();
    const res = await fetch(url, {
      method: 'POST',
      cache: 'no-store',
      headers: {
        'Content-Type': 'application/json',
        ...(await forwardedAuthHeaders()),
      },
      body: rawBody || '{}',
      signal: AbortSignal.timeout(20_000),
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
