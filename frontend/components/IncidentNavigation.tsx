import { getDictionary, type Locale } from '../lib/i18n';
import { getServerLocale } from '../lib/i18n-server';
import LocaleSwitcher from './LocaleSwitcher';

export default async function IncidentNavigation({ locale: propLocale }: { locale?: Locale } = {}) {
  const locale = propLocale ?? (await getServerLocale());
  const t = getDictionary(locale);

  return (
    <header className="topbar">
      <a className="brand" href="/">
        <span className="brandMark">
          <img src="/tracecroft-mark.svg" alt="" width="30" height="30" />
        </span>
        <span>
          Tracecroft <span className="brandNameAI">AI</span>
        </span>
      </a>
      <nav className="topActions" aria-label="Tracecroft AI navigation">
        <a className="demoLink" href="/">{t.nav.overview}</a>
        <a className="demoLink" href="/incidents">{t.nav.incidents}</a>
        <a className="demoLink" href="/incidents/new">{t.nav.startInvestigation}</a>
        <a className="demoLink" href="/alerts">{t.nav.alerts}</a>
        <a className="demoLink" href="/clusters">{t.nav.clusters}</a>
        <a className="demoLink" href="/remediation">{t.nav.remediation}</a>
        <a className="demoLink" href="/awareness">{t.nav.graph}</a>
        <a className="demoLink" href="/ops">{t.nav.ops}</a>
        <a className="demoLink" href="/demo">{t.nav.demos}</a>
        <LocaleSwitcher locale={locale} />
      </nav>
    </header>
  );
}
