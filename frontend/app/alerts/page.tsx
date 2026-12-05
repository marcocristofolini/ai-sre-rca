import IncidentNavigation from '../../components/IncidentNavigation';
import { fetchAlertReport } from '../../lib/api';
import { getDictionary } from '../../lib/i18n';
import { getServerLocale } from '../../lib/i18n-server';

type Props = {
  searchParams?: Promise<{ cluster?: string; hours?: string }>;
};

export default async function AlertsPage({ searchParams }: Props) {
  const locale = await getServerLocale();
  const t = getDictionary(locale);
  const params = searchParams ? await searchParams : {};
  const cluster = params.cluster?.trim() || undefined;
  const rawHours = Number(params.hours ?? '168');
  const hours = Number.isFinite(rawHours) && rawHours >= 1 && rawHours <= 720 ? rawHours : 168;

  const { report, status } = await fetchAlertReport({ cluster, hours });

  return (
    <main className="tcPage">
      <IncidentNavigation locale={locale} />

      <section className="panel wideSection tcHero">
        <div>
          <div className="sectionLabel">{t.alerts.kicker}</div>
          <h1>{t.alerts.title}</h1>
          <p className="muted">{t.alerts.subtitle}</p>
        </div>
        <form className="tcFilterForm" method="get" action="/alerts">
          <input
            type="text"
            name="cluster"
            defaultValue={cluster ?? ''}
            placeholder={t.alerts.clusterPlaceholder}
          />
          <select name="hours" defaultValue={String(hours)} aria-label={t.alerts.windowLabel}>
            <option value="24">24h</option>
            <option value="168">7d (168h)</option>
            <option value="720">30d (720h)</option>
          </select>
          <button type="submit" className="tcBtnPrimary">{t.alerts.applyFilter}</button>
        </form>
      </section>

      {status === 404 && (
        <section className="panel errorPanel">
          <p>{t.alerts.disabledNotice}</p>
        </section>
      )}

      {report && (
        <>
          <section className="tcKpiGrid">
            <article className="panel tcKpiCard">
              <span className="sectionLabel">{t.alerts.occurrences}</span>
              <strong>{report.totals.occurrences}</strong>
            </article>
            <article className="panel tcKpiCard">
              <span className="sectionLabel">{t.alerts.problems}</span>
              <strong>{report.totals.problems}</strong>
            </article>
            <article className="panel tcKpiCard">
              <span className="sectionLabel">{t.alerts.openProblems}</span>
              <strong>{report.totals.open_problems}</strong>
            </article>
            <article className="panel tcKpiCard">
              <span className="sectionLabel">{t.alerts.noiseCandidates}</span>
              <strong>{report.totals.noise_candidates}</strong>
            </article>
          </section>

          <section className="panel wideSection">
            <div className="sectionLabel">CORRELATION</div>
            <h2>{t.alerts.groupedProblems}</h2>
            {report.problems.length === 0 ? (
              <p className="muted">{t.alerts.noProblems}</p>
            ) : (
              <div className="tcTableWrap">
                <table className="tcTable">
                  <thead>
                    <tr>
                      <th>Target</th>
                      <th>Cluster / Namespace</th>
                      <th>Alerts</th>
                      <th>Occurrences</th>
                      <th>Status</th>
                      <th>Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {report.problems.map((p) => (
                      <tr key={p.group_id}>
                        <td><strong>{p.target_kind}: {p.target}</strong></td>
                        <td>{p.cluster}{p.namespace ? ` / ${p.namespace}` : ''}</td>
                        <td>{p.alert_names.join(', ')}</td>
                        <td>{p.occurrences}</td>
                        <td>
                          <span className={`tcBadge ${p.open ? 'open' : 'resolved'}`}>
                            {p.open ? t.alerts.openBadge : t.alerts.resolvedBadge}
                          </span>
                        </td>
                        <td>
                          <a
                            className="diagnosisTextLink"
                            href={`/incidents/new?cluster=${encodeURIComponent(p.cluster)}${p.namespace ? `&namespace=${encodeURIComponent(p.namespace)}` : ''}`}
                          >
                            {t.alerts.investigateCta}
                          </a>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          <div className="tcTwoCol">
            <section className="panel">
              <div className="sectionLabel">NOISE SCORE</div>
              <h2>{t.alerts.noiseTableTitle}</h2>
              {report.alerts.length === 0 ? (
                <p className="muted">{t.alerts.noNoise}</p>
              ) : (
                <div className="tcTableWrap">
                  <table className="tcTable">
                    <thead>
                      <tr>
                        <th>Alert</th>
                        <th>Cluster</th>
                        <th>Short / Total</th>
                        <th>Median (s)</th>
                        <th>Classification</th>
                      </tr>
                    </thead>
                    <tbody>
                      {report.alerts.map((a) => (
                        <tr key={`${a.cluster}:${a.alert_name}`}>
                          <td><strong>{a.alert_name}</strong></td>
                          <td>{a.cluster}</td>
                          <td>{a.short_lived} / {a.occurrences}</td>
                          <td>{a.median_open_seconds != null ? Math.round(a.median_open_seconds) : '—'}</td>
                          <td>
                            <span className={`tcBadge ${a.noise_candidate ? 'warn' : 'connected'}`}>
                              {a.noise_candidate ? t.alerts.noiseBadge : t.alerts.signalBadge}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>

            <section className="panel">
              <div className="sectionLabel">CO-FIRING</div>
              <h2>{t.alerts.coFiringTitle}</h2>
              {report.co_firing.length === 0 ? (
                <p className="muted">{t.alerts.noCoFiring}</p>
              ) : (
                <div className="tcStackList">
                  {report.co_firing.map((pair, idx) => (
                    <div key={`${pair.cluster}-${idx}`} className="tcListCard">
                      <div className="tcListTop">
                        <strong>{pair.alerts[0]} + {pair.alerts[1]}</strong>
                        <span className="tcBadge">{pair.groups} groups</span>
                      </div>
                      <small>{pair.cluster}</small>
                    </div>
                  ))}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </main>
  );
}
