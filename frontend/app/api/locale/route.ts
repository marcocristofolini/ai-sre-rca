import { NextResponse } from 'next/server';
import { LOCALE_COOKIE, normalizeLocale } from '../../../lib/i18n';

export async function POST(request: Request) {
  let raw: string | null = null;
  try {
    const body = await request.json();
    if (body && typeof body.locale === 'string') {
      raw = body.locale;
    }
  } catch {
    raw = null;
  }
  const locale = normalizeLocale(raw);
  const response = NextResponse.json({ locale });
  response.cookies.set(LOCALE_COOKIE, locale, {
    path: '/',
    maxAge: 60 * 60 * 24 * 365,
    sameSite: 'lax',
  });
  return response;
}
