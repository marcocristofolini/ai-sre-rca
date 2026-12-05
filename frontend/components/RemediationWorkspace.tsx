'use client';

import { useState } from 'react';

export type RemediationPlanView = {
  id: string;
  incident_id: string;
  tenant_id: string;
  cluster: string;
  namespace: string;
  deployment: string;
  action_type: string;
  desired_replicas: number;
  rationale: string;
  status: string;
  requested_by: string;
  approved_by?: string | null;
  rejected_by?: string | null;
  decision_note?: string | null;
  policy_checks: string[];
  dry_run?: Record<string, unknown> | null;
  rollback?: Record<string, unknown> | null;
  execution?: Record<string, unknown> | null;
  rollback_execution?: Record<string, unknown> | null;
  failure?: string | null;
  created_at: string;
  expires_at: string;
  approved_at?: string | null;
  executed_at?: string | null;
  rolled_back_at?: string | null;
};

type Props = {
  initialPlans: RemediationPlanView[];
  currentSubject: string;
  currentRoles: string[];
  remediatorAvailable: boolean;
  unavailableReason?: string;
};

const STATUS_LABELS: Record<string, string> = {
  awaiting_approval: 'Awaiting approval (4-eyes)',
  approved: 'Approved — ready to execute',
  executing: 'Executing',
  executed: 'Executed',
  rejected: 'Rejected',
  expired: 'Expired',
  policy_denied: 'Policy denied',
  dry_run_failed: 'Dry-run failed',
  execution_failed: 'Execution failed',
  rolling_back: 'Rolling back',
  rolled_back: 'Rolled back',
  rollback_failed: 'Rollback failed',
};

export default function RemediationWorkspace({
  initialPlans,
  currentSubject,
  currentRoles,
  remediatorAvailable,
  unavailableReason,
}: Props) {
  const [plans, setPlans] = useState<RemediationPlanView[]>(initialPlans);
  const [statusFilter, setStatusFilter] = useState<string>('all');
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [busyPlanId, setBusyPlanId] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: 'ok' | 'err'; text: string } | null>(null);

  // Proposal form state
  const [incidentId, setIncidentId] = useState('');
  const [namespace, setNamespace] = useState('');
  const [deployment, setDeployment] = useState('');
  const [desiredReplicas, setDesiredReplicas] = useState('3');
  const [rationale, setRationale] = useState('');
  const [submitting, setSubmitting] = useState(false);

  const isRemediator = currentRoles.includes('remediator');

  async function refreshPlans() {
    const res = await fetch('/api/remediation/plans', { cache: 'no-store' });
    if (res.ok) {
      setPlans(await res.json());
    }
  }

  async function handlePropose(e: React.FormEvent) {
    e.preventDefault();
    setSubmitting(true);
    setFeedback(null);
    try {
      const res = await fetch('/api/remediation/plans', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          incident_id: incidentId.trim(),
          namespace: namespace.trim(),
          deployment: deployment.trim(),
          desired_replicas: Number(desiredReplicas),
          rationale: rationale.trim(),
        }),
      });
      const body = await res.json();
      if (!res.ok) {
        setFeedback({ kind: 'err', text: body.detail ?? `Proposal failed (${res.status})` });
        return;
      }
      setPlans((prev) => [body, ...prev.filter((p) => p.id !== body.id)]);
      setIncidentId('');
      setNamespace('');
      setDeployment('');
      setRationale('');
      setFeedback({
        kind: 'ok',
        text: `Plan ${body.id} created with status: ${STATUS_LABELS[body.status] ?? body.status}`,
      });
    } catch (err) {
      setFeedback({ kind: 'err', text: String(err) });
    } finally {
      setSubmitting(false);
    }
  }

  async function handleAction(planId: string, action: 'approve' | 'reject' | 'execute' | 'rollback') {
    setBusyPlanId(planId);
    setFeedback(null);
    try {
      const res = await fetch(`/api/remediation/plans/${encodeURIComponent(planId)}/${action}`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ note: notes[planId]?.trim() || undefined }),
      });
      const body = await res.json();
      if (!res.ok) {
        setFeedback({ kind: 'err', text: body.detail ?? `Action '${action}' failed (${res.status})` });
        return;
      }
      setPlans((prev) => prev.map((p) => (p.id === body.id ? body : p)));
      setFeedback({
        kind: 'ok',
        text: `Plan ${body.id} updated: ${STATUS_LABELS[body.status] ?? body.status}`,
      });
    } catch (err) {
      setFeedback({ kind: 'err', text: String(err) });
    } finally {
      setBusyPlanId(null);
    }
  }

  const filtered =
    statusFilter === 'all' ? plans : plans.filter((plan) => plan.status === statusFilter);

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: '16px' }}>
      {!remediatorAvailable && (
        <section className="panel">
          <div className="sectionLabel">OPT-IN REMEDIATOR PLANE OFFLINE</div>
          <p className="muted" style={{ marginTop: '8px' }}>
            The read-only investigator operates independently. Enable the separate guarded remediator service
            (<code>REMEDIATOR_API_URL</code>) and opt-in <code>tracecroft-remediator-agent</code> to propose
            and approve four-eyes scale actions.
          </p>
          {unavailableReason && (
            <p className="muted" style={{ marginTop: '6px', fontSize: '12px' }}>
              Detail: {unavailableReason}
            </p>
          )}
        </section>
      )}

      {feedback && (
        <section
          className="panel"
          role="status"
          style={{
            borderColor: feedback.kind === 'ok' ? 'rgba(65,219,206,.45)' : 'rgba(244,105,119,.5)',
          }}
        >
          <strong>{feedback.kind === 'ok' ? 'Updated' : 'Blocked'}: </strong>
          <span>{feedback.text}</span>
        </section>
      )}

      <section className="panel diagnosisSection">
        <div className="sectionLabel">PROPOSE GUARDED SCALE PLAN</div>
        <h2 style={{ marginTop: '6px' }}>Create scale_deployment plan (dry-run verified)</h2>
        <form onSubmit={handlePropose} className="incidentFilters" style={{ marginTop: '12px' }}>
          <label>
            Incident ID
            <input
              required
              value={incidentId}
              onChange={(e) => setIncidentId(e.target.value)}
              placeholder="inc-..."
            />
          </label>
          <label>
            Namespace
            <input
              required
              value={namespace}
              onChange={(e) => setNamespace(e.target.value)}
              placeholder="payments"
            />
          </label>
          <label>
            Deployment
            <input
              required
              value={deployment}
              onChange={(e) => setDeployment(e.target.value)}
              placeholder="checkout-api"
            />
          </label>
          <label>
            Desired replicas
            <input
              required
              type="number"
              min={1}
              max={20}
              value={desiredReplicas}
              onChange={(e) => setDesiredReplicas(e.target.value)}
            />
          </label>
          <label style={{ flex: '1 1 260px' }}>
            Rationale
            <input
              required
              value={rationale}
              onChange={(e) => setRationale(e.target.value)}
              placeholder="Evidence-backed scale justification"
            />
          </label>
          <button type="submit" disabled={submitting || !remediatorAvailable}>
            {submitting ? 'Running dry-run…' : 'Propose plan'}
          </button>
        </form>
      </section>

      <section className="panel diagnosisSection">
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: '12px', flexWrap: 'wrap' }}>
          <div>
            <div className="sectionLabel">FOUR-EYES APPROVAL QUEUE</div>
            <h2 style={{ marginTop: '4px' }}>Remediation plans ({filtered.length})</h2>
          </div>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap', alignItems: 'center' }}>
            {['all', 'awaiting_approval', 'approved', 'executed', 'rejected', 'rolled_back', 'expired'].map(
              (st) => (
                <button
                  key={st}
                  type="button"
                  className="demoLink"
                  onClick={() => setStatusFilter(st)}
                  style={{
                    padding: '6px 10px',
                    border:
                      statusFilter === st
                        ? '1px solid rgba(65,219,206,.65)'
                        : '1px solid rgba(149,166,202,.2)',
                    background: statusFilter === st ? 'rgba(65,219,206,.12)' : 'transparent',
                    cursor: 'pointer',
                  }}
                >
                  {st === 'all' ? 'All' : STATUS_LABELS[st] ?? st}
                </button>
              )
            )}
            <button type="button" onClick={refreshPlans} disabled={!remediatorAvailable}>
              Refresh
            </button>
          </div>
        </div>

        <div className="incidentList" style={{ marginTop: '14px' }}>
          {filtered.map((plan) => {
            const selfApprovalBlocked = plan.requested_by === currentSubject;
            const prevReplicas =
              plan.rollback && typeof plan.rollback.previous_replicas === 'number'
                ? plan.rollback.previous_replicas
                : null;
            const isBusy = busyPlanId === plan.id;

            return (
              <article className="incidentListCard" key={plan.id}>
                <div className="evidenceMeta">
                  <span>
                    <code>{plan.id}</code> · {plan.action_type}
                  </span>
                  <span className="statusBadge">{STATUS_LABELS[plan.status] ?? plan.status}</span>
                </div>

                <h3 style={{ marginTop: '6px' }}>
                  {plan.cluster} / {plan.namespace} / {plan.deployment}{' '}
                  <small className="muted">
                    ({prevReplicas !== null ? `${prevReplicas} → ` : ''}
                    {plan.desired_replicas} replicas)
                  </small>
                </h3>
                <p>{plan.rationale}</p>

                <div className="signalRow" style={{ marginTop: '8px' }}>
                  <span>
                    Incident:{' '}
                    <a href={`/incidents/${encodeURIComponent(plan.incident_id)}`}>
                      <code>{plan.incident_id}</code>
                    </a>
                  </span>
                  <span>Requested by: {plan.requested_by}</span>
                  {plan.approved_by && <span>Approved by: {plan.approved_by}</span>}
                  <span>Expires: {plan.expires_at}</span>
                  {plan.dry_run && <span>Dry-run: verified</span>}
                </div>

                {plan.failure && (
                  <p style={{ color: '#ff8a96', marginTop: '8px', fontSize: '13px' }}>
                    Failure: {plan.failure}
                  </p>
                )}

                {(plan.status === 'awaiting_approval' ||
                  plan.status === 'approved' ||
                  plan.status === 'executed') && (
                  <div
                    style={{
                      display: 'flex',
                      gap: '8px',
                      flexWrap: 'wrap',
                      alignItems: 'center',
                      marginTop: '12px',
                    }}
                  >
                    <input
                      aria-label={`Audit note for ${plan.id}`}
                      placeholder="Optional audit note"
                      value={notes[plan.id] ?? ''}
                      onChange={(e) =>
                        setNotes((prev) => ({ ...prev, [plan.id]: e.target.value }))
                      }
                      style={{ flex: '1 1 200px' }}
                    />

                    {plan.status === 'awaiting_approval' && (
                      <>
                        <button
                          type="button"
                          disabled={isBusy || !isRemediator || selfApprovalBlocked}
                          title={
                            selfApprovalBlocked
                              ? 'Four-eyes policy: requester cannot approve their own plan'
                              : !isRemediator
                              ? 'Requires remediator role'
                              : 'Approve remediation plan'
                          }
                          onClick={() => handleAction(plan.id, 'approve')}
                        >
                          Approve (4-eyes)
                        </button>
                        <button
                          type="button"
                          disabled={isBusy || !isRemediator}
                          onClick={() => handleAction(plan.id, 'reject')}
                        >
                          Reject
                        </button>
                        {selfApprovalBlocked && (
                          <small className="muted">
                            Self-approval blocked (four-eyes requires a distinct approver).
                          </small>
                        )}
                      </>
                    )}

                    {plan.status === 'approved' && (
                      <button
                        type="button"
                        disabled={isBusy || !isRemediator}
                        onClick={() => handleAction(plan.id, 'execute')}
                      >
                        Execute scale
                      </button>
                    )}

                    {plan.status === 'executed' && (
                      <button
                        type="button"
                        disabled={isBusy || !isRemediator}
                        onClick={() => handleAction(plan.id, 'rollback')}
                      >
                        Rollback to {prevReplicas ?? 'previous'} replicas
                      </button>
                    )}
                  </div>
                )}
              </article>
            );
          })}

          {!filtered.length && (
            <p className="muted">No remediation plans match this filter.</p>
          )}
        </div>
      </section>
    </div>
  );
}
