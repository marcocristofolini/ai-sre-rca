import { notFound } from 'next/navigation';
import InvestigationView from '../../../components/InvestigationView';
import IncidentCopilot from '../../../components/IncidentCopilot';
import { fetchIncident, IncidentFetchError } from '../../../lib/api';
import { getServerLocale } from '../../../lib/i18n-server';

export default async function IncidentPage({ params, searchParams }: {
  params: Promise<{ incidentId: string }>;
  searchParams: Promise<{ jobId?: string }>;
}) {
  const { incidentId } = await params;
  const { jobId } = await searchParams;
  const locale = await getServerLocale();
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(incidentId)) notFound();
  try {
    const data = await fetchIncident(incidentId);
    return <><InvestigationView data={data} mode="persisted" jobId={jobId} locale={locale} /><div className="diagnosis diagnosisCopilot"><IncidentCopilot incidentId={incidentId} evidenceIds={data.evidence.map((item) => item.id)} /></div></>;
  } catch (error) {
    if (error instanceof IncidentFetchError) {
      if (error.status === 404) notFound();
      if (error.status === 401 || error.status === 403) {
        return <main lang={locale}><section className="panel errorPanel"><h1>{locale === 'pt-BR' ? 'Acesso à investigação restrito' : 'Investigation access restricted'}</h1><p>{locale === 'pt-BR' ? 'Use uma sessão autorizada para este tenant e cluster.' : 'Use an authorized session for this tenant and cluster.'}</p><a href="/ops">{locale === 'pt-BR' ? 'Consultar acesso' : 'Check access'}</a></section></main>;
      }
    }
    throw error;
  }
}
