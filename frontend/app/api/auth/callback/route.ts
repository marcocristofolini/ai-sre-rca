import { NextRequest, NextResponse } from 'next/server';

import {
  OIDC_TX_COOKIE,
  OidcTransaction,
  SESSION_COOKIE,
  discoverOidcMetadata,
  getSessionSecret,
  isOidcLoginConfigured,
  isSecureRequest,
  resolveRedirectUri,
  sanitizeReturnTo,
  sealCookiePayload,
  timingSafeEqualStr,
  unsealCookiePayload,
} from '../../../../lib/auth';

export async function GET(request: NextRequest) {
  if (!isOidcLoginConfigured()) {
    return NextResponse.json({ detail: 'OIDC login is not configured' }, { status: 503 });
  }

  const secret = getSessionSecret()!;
  const code = request.nextUrl.searchParams.get('code');
  const state = request.nextUrl.searchParams.get('state');
  const errorParam = request.nextUrl.searchParams.get('error');
  if (errorParam) {
    return NextResponse.json(
      { detail: `OIDC provider returned error: ${errorParam}` },
      { status: 401 }
    );
  }
  if (!code || !state) {
    return NextResponse.json({ detail: 'Missing code or state parameter' }, { status: 400 });
  }

  const rawTx = request.cookies.get(OIDC_TX_COOKIE)?.value;
  if (!rawTx) {
    return NextResponse.json({ detail: 'Missing OIDC transaction cookie' }, { status: 400 });
  }
  const tx = unsealCookiePayload<OidcTransaction>(rawTx, secret);
  if (!tx || !timingSafeEqualStr(tx.state, state) || Date.now() - tx.createdAt > 600_000) {
    return NextResponse.json({ detail: 'Invalid or expired OIDC state' }, { status: 400 });
  }

  try {
    const metadata = await discoverOidcMetadata(process.env.OIDC_ISSUER!.trim());
    const form = new URLSearchParams({
      grant_type: 'authorization_code',
      code,
      redirect_uri: resolveRedirectUri(request.url),
      client_id: process.env.OIDC_CLIENT_ID!.trim(),
      code_verifier: tx.codeVerifier,
    });
    const clientSecret = process.env.OIDC_CLIENT_SECRET?.trim();
    if (clientSecret) {
      form.set('client_secret', clientSecret);
    }

    const tokenRes = await fetch(metadata.token_endpoint, {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: form.toString(),
      cache: 'no-store',
      signal: AbortSignal.timeout(10_000),
    });
    if (!tokenRes.ok) {
      return NextResponse.json(
        { detail: `OIDC token exchange failed (${tokenRes.status})` },
        { status: 401 }
      );
    }

    const tokenJson = (await tokenRes.json()) as {
      access_token?: string;
      id_token?: string;
      expires_in?: number;
    };
    const bearer = tokenJson.access_token || tokenJson.id_token;
    if (!bearer) {
      return NextResponse.json({ detail: 'OIDC token response missing access_token' }, { status: 502 });
    }

    const expiresInSec =
      typeof tokenJson.expires_in === 'number' && tokenJson.expires_in > 0
        ? Math.min(tokenJson.expires_in, 86_400)
        : 3600;
    const sealedSession = sealCookiePayload(
      {
        accessToken: bearer,
        idToken: tokenJson.id_token,
        expiresAt: Date.now() + expiresInSec * 1000,
      },
      secret
    );

    const destination = new URL(sanitizeReturnTo(tx.returnTo), request.url);
    const response = NextResponse.redirect(destination);
    response.cookies.set(SESSION_COOKIE, sealedSession, {
      httpOnly: true,
      sameSite: 'lax',
      secure: isSecureRequest(request.url),
      path: '/',
      maxAge: expiresInSec,
    });
    response.cookies.delete(OIDC_TX_COOKIE);
    return response;
  } catch (error) {
    return NextResponse.json(
      { detail: `OIDC callback failed: ${String(error)}` },
      { status: 502 }
    );
  }
}
