import ClustersWorkspace from '../../components/ClustersWorkspace';
import IncidentNavigation from '../../components/IncidentNavigation';
import {
  fetchApiKeys,
  fetchClusters,
  fetchNotificationRoutes,
  fetchTenantLlmConfig,
} from '../../lib/api';
import { getDictionary } from '../../lib/i18n';
import { getServerLocale } from '../../lib/i18n-server';

export default async function ClustersPage() {
  const locale = await getServerLocale();
  const t = getDictionary(locale);

  const [clusters, llm, apiKeys, routes] = await Promise.all([
    fetchClusters(),
    fetchTenantLlmConfig(),
    fetchApiKeys(),
    fetchNotificationRoutes(),
  ]);

  return (
    <main className="tcPage">
      <IncidentNavigation locale={locale} />
      <section className="panel wideSection tcHero">
        <div>
          <div className="sectionLabel">{t.clusters.kicker}</div>
          <h1>{t.clusters.title}</h1>
          <p className="muted">{t.clusters.subtitle}</p>
        </div>
      </section>
      <ClustersWorkspace
        initialClusters={clusters}
        initialLlm={llm}
        initialApiKeys={apiKeys}
        initialRoutes={routes}
        locale={locale}
      />
    </main>
  );
}
