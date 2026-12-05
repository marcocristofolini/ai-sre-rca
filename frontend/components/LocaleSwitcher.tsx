'use client';

import { useRouter } from 'next/navigation';
import { useState } from 'react';
import type { Locale } from '../lib/i18n';

export default function LocaleSwitcher({ locale }: { locale: Locale }) {
  const router = useRouter();
  const [busy, setBusy] = useState(false);

  async function toggle(next: Locale) {
    if (next === locale || busy) return;
    setBusy(true);
    try {
      await fetch('/api/locale', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ locale: next }),
      });
      router.refresh();
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="localeSwitcher" role="group" aria-label="Language">
      <button
        type="button"
        className={`localeBtn ${locale === 'en' ? 'active' : ''}`}
        disabled={busy}
        onClick={() => toggle('en')}
      >
        EN
      </button>
      <button
        type="button"
        className={`localeBtn ${locale === 'pt-BR' ? 'active' : ''}`}
        disabled={busy}
        onClick={() => toggle('pt-BR')}
      >
        PT-BR
      </button>
    </div>
  );
}
