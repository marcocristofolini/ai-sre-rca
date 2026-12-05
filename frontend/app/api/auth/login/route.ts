import { NextRequest, NextResponse } from 'next/server';

import {
  OIDC_TX_COOKIE,
  discoverOidcMetadata,
  generatePkcePair,
  generateState,
  getSessionSecret,
  isOidcLoginConfigured,
  isSecureRequest,
  resolveRedirectUri,
  sanitizeReturnTo,
  sealCookiePayload,
} from '../../../../lib/auth';

export async function GET(request: NextRequest) {
  if (!isOidcLoginConfigured()) {
    return NextResponse.json(
      { detail: 'OIDC browser login is not configured (set OIDC_ISSUER, OIDC_CLIENT_ID, AUTH_SESSION_SECRET)' },
      { status: 503 }
    );
  }

  const issuer = process.env.OIDC_ISSUER!.trim();
  const clientId = process.env.OIDC_CLIENT_ID!.trim();
  const secret = getSessionSecret()!;
  const scopes = process.env.OIDC_SCOPES?.trim() || 'openid profile email';
  const returnTo = sanitizeReturnTo(request.nextUrl.searchParams.get('returnTo'));

  try {
    const metadata = await discoverOidcMetadata(issuer);
    const { codeVerifier, codeChallenge } = generatePkcePair();
    const state = generateState();
    const redirectUri = resolveRedirectUri(request.url);

    const authUrl = new URL(metadata.authorization_endpoint);
    authUrl.searchParams.set('response_type', 'code');
    authUrl.searchParams.set('client_id', clientId);
    authUrl.searchParams.set('redirect_uri', redirectUri);
    authUrl.searchParams.set('scope', scopes);
    authUrl.searchParams.set('state', state);
    authUrl.searchParams.set('code_challenge', codeChallenge);
    authUrl.searchParams.set('code_challenge_method', 'S256');
    const audience = process.env.OIDC_AUDIENCE?.trim();
    if (audience) {
      authUrl.searchParams.set('audience', audience);
    }

    const sealedTx = sealCookiePayload(
      { state, codeVerifier, returnTo, createdAt: Date.now() },
      secret
    );
    const response = NextResponse.redirect(authUrl);
    response.cookies.set(OIDC_TX_COOKIE, sealedTx, {
      httpOnly: true,
      sameSite: 'lax',
      secure: isSecureRequest(request.url),
      path: '/',
      maxAge: 600,
    });
    return response;
  } catch (error) {
    return NextResponse.json(
      { detail: `Unable to start OIDC login: ${String(error)}` },
      { status: 502 }
    );
  }
}
