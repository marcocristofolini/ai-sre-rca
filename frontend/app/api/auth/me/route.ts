import { NextResponse } from 'next/server';

import { forwardedAuthHeaders } from '../../../../lib/api';
import { isOidcLoginConfigured } from '../../../../lib/auth';

export async function GET() {
  const base = process.env.API_URL ?? 'http://localhost:8080';
  const oidcConfigured = isOidcLoginConfigured();
  try {
    const res = await fetch(`${base}/api/v1/system/me`, {
      cache: 'no-store',
      headers: await forwardedAuthHeaders(),
      signal: AbortSignal.timeout(5_000),
    });
    if (res.status === 401 || res.status === 403) {
      return NextResponse.json({
        authenticated: false,
        oidc_login_configured: oidcConfigured,
      });
    }
    if (!res.ok) {
      return NextResponse.json(
        { authenticated: false, oidc_login_configured: oidcConfigured, detail: `API returned ${res.status}` },
        { status: 502 }
      );
    }
    const identity = await res.json();
    return NextResponse.json({
      authenticated: true,
      oidc_login_configured: oidcConfigured,
      identity,
    });
  } catch (error) {
    return NextResponse.json(
      { authenticated: false, oidc_login_configured: oidcConfigured, detail: String(error) },
      { status: 502 }
    );
  }
}
