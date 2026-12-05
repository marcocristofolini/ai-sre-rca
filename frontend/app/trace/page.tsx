import InvestigationView from '../../components/InvestigationView';
import { fetchTraceDemo } from '../../lib/api';
import { getServerLocale } from '../../lib/i18n-server';

export default async function TraceDemoPage() {
  const locale = await getServerLocale();
  try {
    const data = await fetchTraceDemo();
    return <InvestigationView data={data} locale={locale} />;
  } catch (error) {
    return (
      <main>
        <section className="panel errorPanel">
          <div className="sectionLabel">TRACE DEMO UNAVAILABLE</div>
          <h1>Tracecroft AI</h1>
          <p>Start the FastAPI service on port 8080, then reload this page.</p>
          <pre>{String(error)}</pre>
        </section>
      </main>
    );
  }
}
