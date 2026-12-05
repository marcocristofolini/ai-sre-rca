import { cookies, headers } from 'next/headers';
import { LOCALE_COOKIE, normalizeLocale, type Locale } from './i18n';

export async function getServerLocale(): Promise<Locale> {
  const store = await cookies();
  const cookieLocale = store.get(LOCALE_COOKIE)?.value;
  if (cookieLocale) {
    return normalizeLocale(cookieLocale);
  }
  const incoming = await headers();
  const acceptLanguage = incoming.get('accept-language');
  if (acceptLanguage && acceptLanguage.toLowerCase().startsWith('pt')) {
    return 'pt-BR';
  }
  return 'en';
}
