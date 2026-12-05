import IncidentNavigation from '../../components/IncidentNavigation';
import RemediationWorkspace, {
  RemediationPlanView,
} from '../../components/RemediationWorkspace';
import { fetchIdentity, forwardedAuthHeaders } from '../../lib/api';

async function loadInitialPlans(): Promise<{
  available: boolean;
  plans: RemediationPlanView[];
  reason?: string;
}> {
  const base = (process.env.REMEDIATOR_API_URL ?? 'http://localhost:8082').replace(/\/+$/, '');
  try {
    const res = await fetch(`${base}/api/v1/remediation/plans?limit=50`, {
      cache: 'no-store',
      headers: await forwardedAuthHeaders(),
      signal: AbortSignal.timeout(5_000),
    });
    if (!res.ok) {
      return { available: false, plans: [], reason: `Remediator API returned ${res.status}` };
    }
    const plans = (await res.json()) as RemediationPlanView[];
    return { available: true, plans };
  } catch (error) {
    return { available: false, plans: [], reason: String(error) };
  }
}

export default async function RemediationPage() {
  const [identity, plansState] = await Promise.all([
    fetchIdentity().catch(() => ({
      subject: 'anonymous',
      tenant_id: 'default',
      roles: [] as string[],
      clusters: [] as string[],
      auth_enabled: false,
    })),
    loadInitialPlans(),
  ]);

  return (
    <main className="diagnosis incidentWorkspace">
      <IncidentNavigation />
      <section className="diagnosisHero">
        <div className="diagnosisKicker">
          Guarded Remediation Plane · tenant {identity.tenant_id} · subject {identity.subject}
        </div>
        <h1>Guarded Remediation</h1>
        <p className="muted">
          Physically isolated from the read-only investigator. Every scale action requires
          deterministic evidence, server-side dry-run, four-eyes human approval, and drift
          verification before execution.
        </p>
      </section>

      <RemediationWorkspace
        initialPlans={plansState.plans}
        currentSubject={identity.subject}
        currentRoles={identity.roles}
        remediatorAvailable={plansState.available}
        unavailableReason={plansState.reason}
      />
    </main>
  );
}
