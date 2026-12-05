import { NextRequest, NextResponse } from 'next/server';

import { OIDC_TX_COOKIE, SESSION_COOKIE } from '../../../../lib/auth';

function clearAuthCookies(response: NextResponse) {
  response.cookies.delete(SESSION_COOKIE);
  response.cookies.delete(OIDC_TX_COOKIE);
  return response;
}

export async function POST() {
  return clearAuthCookies(NextResponse.json({ logged_out: true }));
}

export async function GET(request: NextRequest) {
  const destination = new URL('/', request.url);
  return clearAuthCookies(NextResponse.redirect(destination));
}
