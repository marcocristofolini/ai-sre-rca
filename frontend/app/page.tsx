import IncidentNavigation from '../components/IncidentNavigation';
import {
  fetchAlertReport,
  fetchClusters,
  fetchIdentity,
  fetchIncidents,
  fetchUsageSummary,
} from '../lib/api';
import { getDictionary } from '../lib/i18n';
import { getServerLocale } from '../lib/i18n-server';

export default async function OverviewPage() {
  const locale = await getServerLocale();
  const t = getDictionary(locale);

  const [identity, usage, clusters, incidentsRes, alertsRes] = await Promise.all([
    fetchIdentity().catch(() => null),
    fetchUsageSummary(),
    fetchClusters(),
    fetchIncidents(new URLSearchParams({ limit: '6', offset: '0' })).catch(() => null),
    fetchAlertReport({ hours: 168 }).catch(() => ({ report: null, status: 500 })),
  ]);

  const incidents = incidentsRes?.items ?? [];
  const alertReport = alertsRes.report;
  const connectedCount = clusters.filter((c) => c.agent_status === 'connected').length;

  return (
    <main className="tcPage">
      <IncidentNavigation locale={locale} />

      <section className="panel wideSection tcHero">
        <div>
          <div className="sectionLabel">{t.overview.kicker}</div>
          <h1>{t.overview.title}</h1>
          <p className="muted">{t.overview.subtitle}</p>
          <div className="tcActionRow">
            <a className="tcBtnPrimary" href="/incidents/new">{t.overview.startBtn}</a>
            <a className="tcBtnSecondary" href="/clusters">{t.overview.connectClusterBtn}</a>
            <a className="tcBtnSecondary" href="/demo">{t.overview.demosBtn}</a>
          </div>
        </div>
        {identity && (
          <div className="tcIdentityBox">
            <div><span className="sectionLabel">Tenant</span><strong>{identity.tenant_id}</strong></div>
            <div><span className="sectionLabel">Subject</span><strong>{identity.subject}</strong></div>
            <div>
              <span className="sectionLabel">{t.overview.planLabel}</span>
              <strong>{usage ? usage.quota.plan_tier.toUpperCase() : identity.demo_mode ? 'DEMO' : 'STANDARD'}</strong>
            </div>
          </div>
        )}
      </section>

      <section className="tcKpiGrid" aria-label="Operational metrics">
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.investigationsMonth}</span>
          <strong>
            {usage
              ? `${usage.investigations_this_month} / ${usage.quota.max_investigations_per_month}`
              : incidents.length}
          </strong>
        </article>
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.connectedClusters}</span>
          <strong>
            {connectedCount} / {clusters.length}
            {usage ? ` (max ${usage.quota.max_clusters})` : ''}
          </strong>
        </article>
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.openAlertProblems}</span>
          <strong>{alertReport ? alertReport.totals.open_problems : '—'}</strong>
        </article>
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.noiseCandidates}</span>
          <strong>{alertReport ? alertReport.totals.noise_candidates : '—'}</strong>
        </article>
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.webhooksMonth}</span>
          <strong>{usage ? usage.webhooks_this_month : '—'}</strong>
        </article>
        <article className="panel tcKpiCard">
          <span className="sectionLabel">{t.overview.llmRequestsMonth}</span>
          <strong>{usage ? usage.llm_requests_this_month : '—'}</strong>
        </article>
      </section>

      <div className="tcTwoCol">
        <section className="panel">
          <div className="tcSectionHead">
            <div>
              <div className="sectionLabel">RCA</div>
              <h2>{t.overview.recentIncidents}</h2>
            </div>
            <a className="diagnosisTextLink" href="/incidents">{t.overview.viewAllIncidents}</a>
          </div>
          {incidents.length === 0 ? (
            <p className="muted">{t.overview.noIncidents}</p>
          ) : (
            <div className="tcStackList">
              {incidents.map((item) => (
                <a
                  key={item.incident_id}
                  href={`/incidents/${encodeURIComponent(item.incident_id)}`}
                  className="tcListCard"
                >
                  <div className="tcListTop">
                    <strong>{item.title}</strong>
                    <span className={`tcBadge ${item.status}`}>{item.status}</span>
                  </div>
                  <p className="muted">{item.root_cause}</p>
                  <small>
                    {item.cluster}
                    {item.namespace ? ` / ${item.namespace}` : ''} · {item.severity} · {item.investigation_mode}
                  </small>
                </a>
              ))}
            </div>
          )}
        </section>

        <section className="panel">
          <div className="tcSectionHead">
            <div>
              <div className="sectionLabel">HYBRID AGENTS</div>
              <h2>{t.overview.clusterFleet}</h2>
            </div>
            <a className="diagnosisTextLink" href="/clusters">{t.overview.manageClusters}</a>
          </div>
          {clusters.length === 0 ? (
            <p className="muted">{t.overview.noClusters}</p>
          ) : (
            <div className="tcStackList">
              {clusters.slice(0, 6).map((c) => (
                <div key={c.id} className="tcListCard">
                  <div className="tcListTop">
                    <strong>{c.name}</strong>
                    <span className={`tcBadge ${c.agent_status}`}>{c.agent_status}</span>
                  </div>
                  <small>
                    mode: {c.mode}
                    {c.agent_version ? ` · agent ${c.agent_version}` : ''}
                  </small>
                </div>
              ))}
            </div>
          )}

          <div className="tcSubSection">
            <div className="tcSectionHead">
              <h3>{t.overview.alertHealth}</h3>
              <a className="diagnosisTextLink" href="/alerts">{t.overview.openNoiseReport}</a>
            </div>
            <div className="tcDemoRow">
              <span className="sectionLabel">{t.overview.demoQuickLinks}</span>
              <div className="tcChipRow">
                <a className="demoLink" href="/demo">{t.overview.k8sDemo}</a>
                <a className="demoLink" href="/trace">{t.overview.traceDemo}</a>
                <a className="demoLink" href="/stateful/postgresql">{t.overview.pgDemo}</a>
                <a className="demoLink" href="/stateful/kafka">{t.overview.kafkaDemo}</a>
                <a className="demoLink" href="/stateful/redis">{t.overview.redisDemo}</a>
              </div>
            </div>
          </div>
        </section>
      </div>
    </main>
  );
}
