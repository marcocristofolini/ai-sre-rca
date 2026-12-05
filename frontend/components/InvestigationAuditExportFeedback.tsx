'use client';

import { useState } from 'react';
import { getDictionary, type Locale } from '../lib/i18n';

type AuditEventItem = {
  id?: string;
  actor: string;
  action: string;
  created_at: string;
  detail?: Record<string, unknown>;
};

type FeedbackItem = {
  actor: string;
  verdict: 'accurate' | 'partially_accurate' | 'inaccurate';
  note: string;
  updated_at?: string;
};

export default function InvestigationAuditExportFeedback({
  incidentId,
  locale,
}: {
  incidentId: string;
  locale: Locale;
}) {
  const t = getDictionary(locale).investigation;
  const [exportStatus, setExportStatus] = useState<'idle' | 'ok' | 'fail' | 'error'>('idle');
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[] | null>(null);
  const [auditLoading, setAuditLoading] = useState(false);

  const [verdict, setVerdict] = useState<'accurate' | 'partially_accurate' | 'inaccurate'>('accurate');
  const [note, setNote] = useState('');
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const [feedbackMsg, setFeedbackMsg] = useState<string | null>(null);
  const [feedbackList, setFeedbackList] = useState<FeedbackItem[]>([]);

  async function handleExport() {
    setExportStatus('idle');
    try {
      const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/export`, {
        cache: 'no-store',
      });
      if (!res.ok) {
        setExportStatus('error');
        return;
      }
      const data = await res.json();
      setExportStatus(data.evidence_integrity_ok ? 'ok' : 'fail');
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `tracecroft-${incidentId}-verified-export.json`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch {
      setExportStatus('error');
    }
  }

  async function loadAuditAndFeedback() {
    setAuditLoading(true);
    try {
      const [auditRes, fbRes] = await Promise.all([
        fetch(`/api/incidents/${encodeURIComponent(incidentId)}/audit`, { cache: 'no-store' }),
        fetch(`/api/incidents/${encodeURIComponent(incidentId)}/feedback`, { cache: 'no-store' }),
      ]);
      if (auditRes.ok) {
        setAuditEvents(await auditRes.json());
      }
      if (fbRes.ok) {
        setFeedbackList(await fbRes.json());
      }
    } finally {
      setAuditLoading(false);
    }
  }

  async function handleFeedbackSubmit(e: React.FormEvent) {
    e.preventDefault();
    setFeedbackBusy(true);
    setFeedbackMsg(null);
    try {
      const res = await fetch(`/api/incidents/${encodeURIComponent(incidentId)}/feedback`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ verdict, note }),
      });
      if (res.ok) {
        const saved: FeedbackItem = await res.json();
        setFeedbackList((prev) => [saved, ...prev.filter((item) => item.actor !== saved.actor)]);
        setNote('');
        setFeedbackMsg(t.feedbackSaved);
      } else {
        const err = await res.json().catch(() => ({ detail: `HTTP ${res.status}` }));
        setFeedbackMsg(err.detail ?? `HTTP ${res.status}`);
      }
    } finally {
      setFeedbackBusy(false);
    }
  }

  return (
    <section id="governance" className="panel diagnosisSection">
      <div className="sectionLabel">09 · GOVERNANCE</div>
      <h2>{t.governanceTitle}</h2>

      <div className="tcActionRow">
        <button type="button" className="tcBtnPrimary" onClick={handleExport}>
          {t.exportBtn}
        </button>
        <button type="button" className="tcBtnSecondary" onClick={loadAuditAndFeedback} disabled={auditLoading}>
          {t.loadAuditBtn}
        </button>
        {exportStatus === 'ok' && <span className="tcBadge connected">{t.exportIntegrityOk}</span>}
        {exportStatus === 'fail' && <span className="tcBadge open">{t.exportIntegrityFail}</span>}
      </div>

      <div className="tcGovernanceGrid">
        <div>
          <h3>{t.feedbackTitle}</h3>
          <form onSubmit={handleFeedbackSubmit} className="tcFormStack">
            <div className="tcChipRow" role="radiogroup" aria-label={t.feedbackTitle}>
              {(['accurate', 'partially_accurate', 'inaccurate'] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  className={`tcBtnSecondary ${verdict === option ? 'active' : ''}`}
                  onClick={() => setVerdict(option)}
                >
                  {option === 'accurate'
                    ? t.feedbackAccurate
                    : option === 'partially_accurate'
                      ? t.feedbackPartial
                      : t.feedbackInaccurate}
                </button>
              ))}
            </div>
            <textarea
              rows={2}
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder={t.feedbackPlaceholder}
            />
            <div>
              <button type="submit" className="tcBtnPrimary" disabled={feedbackBusy}>
                {t.feedbackSubmit}
              </button>
              {feedbackMsg && <span className="muted" style={{ marginLeft: '10px' }}>{feedbackMsg}</span>}
            </div>
          </form>
          {feedbackList.length > 0 && (
            <div className="tcStackList" style={{ marginTop: '12px' }}>
              {feedbackList.map((fb, idx) => (
                <div key={`${fb.actor}-${idx}`} className="tcListCard">
                  <div className="tcListTop">
                    <strong>{fb.actor}</strong>
                    <span className="tcBadge">{fb.verdict}</span>
                  </div>
                  {fb.note && <p className="muted">{fb.note}</p>}
                </div>
              ))}
            </div>
          )}
        </div>

        <div>
          <h3>{t.auditTrailTitle}</h3>
          {auditEvents === null ? (
            <p className="muted">{t.loadAuditBtn}</p>
          ) : auditEvents.length === 0 ? (
            <p className="muted">{t.noAuditEvents}</p>
          ) : (
            <div className="tcStackList">
              {auditEvents.slice(0, 15).map((ev, idx) => (
                <div key={ev.id ?? `${ev.action}-${idx}`} className="tcListCard">
                  <div className="tcListTop">
                    <strong>{ev.action}</strong>
                    <small>{ev.actor}</small>
                  </div>
                  <small>{ev.created_at}</small>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
