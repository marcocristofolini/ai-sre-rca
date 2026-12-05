'use client';

import { useState } from 'react';
import type {
  ApiKeyPublic,
  ClusterPublic,
  DoctorReport,
  NotificationRoutePublic,
  TenantLlmConfigPublic,
} from '../lib/api';
import { getDictionary, type Locale } from '../lib/i18n';

type IssuedToken = {
  clusterName: string;
  role: string;
  token: string;
  helmCommand: string;
};

export default function ClustersWorkspace({
  initialClusters,
  initialLlm,
  initialApiKeys,
  initialRoutes,
  locale,
}: {
  initialClusters: ClusterPublic[];
  initialLlm: TenantLlmConfigPublic | null;
  initialApiKeys: ApiKeyPublic[];
  initialRoutes: NotificationRoutePublic[];
  locale: Locale;
}) {
  const t = getDictionary(locale).clusters;
  const [tab, setTab] = useState<'clusters' | 'llm' | 'access'>('clusters');

  // Clusters state
  const [clusters, setClusters] = useState<ClusterPublic[]>(initialClusters);
  const [clusterName, setClusterName] = useState('');
  const [clusterMode, setClusterMode] = useState<'agent' | 'direct'>('agent');
  const [issuedToken, setIssuedToken] = useState<IssuedToken | null>(null);
  const [copied, setCopied] = useState(false);
  const [doctorReport, setDoctorReport] = useState<DoctorReport | null>(null);
  const [clusterMsg, setClusterMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // LLM Privacy & BYOK state
  const [llm, setLlm] = useState<TenantLlmConfigPublic | null>(initialLlm);
  const [llmMode, setLlmMode] = useState<'disabled' | 'managed' | 'byok'>(initialLlm?.mode ?? 'disabled');
  const [llmBaseUrl, setLlmBaseUrl] = useState(initialLlm?.base_url ?? '');
  const [llmModel, setLlmModel] = useState(initialLlm?.model ?? '');
  const [llmApiKey, setLlmApiKey] = useState('');
  const [llmRedactPii, setLlmRedactPii] = useState(initialLlm?.redact_pii ?? true);
  const [llmMaxHyp, setLlmMaxHyp] = useState(initialLlm?.max_hypotheses ?? 4);
  const [llmMsg, setLlmMsg] = useState<string | null>(null);

  // API keys & Notifications state
  const [apiKeys, setApiKeys] = useState<ApiKeyPublic[]>(initialApiKeys);
  const [newKeyName, setNewKeyName] = useState('');
  const [newKeyRole, setNewKeyRole] = useState<'viewer' | 'investigator' | 'admin'>('investigator');
  const [createdKeySecret, setCreatedKeySecret] = useState<string | null>(null);

  const [routes, setRoutes] = useState<NotificationRoutePublic[]>(initialRoutes);
  const [routeName, setRouteName] = useState('');
  const [routeChannel, setRouteChannel] = useState<'slack' | 'pagerduty' | 'webhook'>('slack');
  const [routeClusterPattern, setRouteClusterPattern] = useState('*');
  const [routeSeverity, setRouteSeverity] = useState<'info' | 'warning' | 'error' | 'critical'>('warning');
  const [routeTarget, setRouteTarget] = useState('');
  const [accessMsg, setAccessMsg] = useState<string | null>(null);

  async function enrollCluster(e: React.FormEvent) {
    e.preventDefault();
    if (!clusterName.trim()) return;
    setBusy(true);
    setClusterMsg(null);
    try {
      const res = await fetch('/api/clusters', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: clusterName.trim(), mode: clusterMode }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setClusterMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setClusters((prev) => [data.cluster, ...prev]);
      setIssuedToken({
        clusterName: data.cluster.name,
        role: data.enrollment_token.role,
        token: data.enrollment_token.token,
        helmCommand: data.enrollment_token.helm_install_command,
      });
      setClusterName('');
      setCopied(false);
    } finally {
      setBusy(false);
    }
  }

  async function issueRemediatorToken(cluster: ClusterPublic) {
    setBusy(true);
    setClusterMsg(null);
    try {
      const res = await fetch(`/api/clusters/${encodeURIComponent(cluster.id)}/tokens`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ role: 'remediator', expires_in_days: 90 }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setClusterMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setIssuedToken({
        clusterName: cluster.name,
        role: data.role,
        token: data.token,
        helmCommand: data.helm_install_command,
      });
      setCopied(false);
    } finally {
      setBusy(false);
    }
  }

  async function deleteCluster(cluster: ClusterPublic) {
    setBusy(true);
    try {
      const res = await fetch(`/api/clusters/${encodeURIComponent(cluster.id)}`, {
        method: 'DELETE',
      });
      if (res.ok || res.status === 204) {
        setClusters((prev) => prev.filter((item) => item.id !== cluster.id));
      } else {
        const data = await res.json().catch(() => null);
        setClusterMsg(data?.detail ?? `HTTP ${res.status}`);
      }
    } finally {
      setBusy(false);
    }
  }

  async function runDoctor(name: string) {
    setBusy(true);
    setClusterMsg(null);
    try {
      const res = await fetch(`/api/system/doctor?cluster=${encodeURIComponent(name)}`, {
        cache: 'no-store',
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setClusterMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setDoctorReport(data);
    } finally {
      setBusy(false);
    }
  }

  async function copyCommand(cmd: string) {
    try {
      await navigator.clipboard.writeText(cmd);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  }

  async function saveLlmConfig(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setLlmMsg(null);
    try {
      const payload: Record<string, unknown> = {
        mode: llmMode,
        redact_pii: llmRedactPii,
        max_hypotheses: llmMaxHyp,
      };
      if (llmMode === 'byok') {
        if (llmBaseUrl.trim()) payload.base_url = llmBaseUrl.trim();
        if (llmModel.trim()) payload.model = llmModel.trim();
        if (llmApiKey.trim()) payload.api_key = llmApiKey.trim();
      } else if (llmMode === 'managed' && llmModel.trim()) {
        payload.model = llmModel.trim();
      }
      const res = await fetch('/api/control-plane/llm', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setLlmMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setLlm(data);
      setLlmApiKey('');
      setLlmMsg('OK');
    } finally {
      setBusy(false);
    }
  }

  async function createApiKey(e: React.FormEvent) {
    e.preventDefault();
    if (!newKeyName.trim()) return;
    setBusy(true);
    setAccessMsg(null);
    try {
      const res = await fetch('/api/control-plane/api-keys', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: newKeyName.trim(),
          roles: [newKeyRole],
          allowed_clusters: ['*'],
          expires_in_days: 90,
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setAccessMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setApiKeys((prev) => [data, ...prev]);
      setCreatedKeySecret(data.api_key);
      setNewKeyName('');
    } finally {
      setBusy(false);
    }
  }

  async function revokeApiKey(keyId: string) {
    setBusy(true);
    try {
      const res = await fetch(`/api/control-plane/api-keys/${encodeURIComponent(keyId)}`, {
        method: 'DELETE',
      });
      if (res.ok || res.status === 204) {
        setApiKeys((prev) => prev.map((k) => (k.id === keyId ? { ...k, revoked_at: new Date().toISOString() } : k)));
      }
    } finally {
      setBusy(false);
    }
  }

  async function createRoute(e: React.FormEvent) {
    e.preventDefault();
    if (!routeName.trim() || !routeTarget.trim()) return;
    setBusy(true);
    setAccessMsg(null);
    try {
      const res = await fetch('/api/control-plane/notifications', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: routeName.trim(),
          channel: routeChannel,
          cluster_pattern: routeClusterPattern.trim() || '*',
          min_severity: routeSeverity,
          target: routeTarget.trim(),
          enabled: true,
        }),
      });
      const data = await res.json().catch(() => null);
      if (!res.ok) {
        setAccessMsg(data?.detail ?? `HTTP ${res.status}`);
        return;
      }
      setRoutes((prev) => [data, ...prev]);
      setRouteName('');
      setRouteTarget('');
    } finally {
      setBusy(false);
    }
  }

  async function deleteRoute(routeId: string) {
    setBusy(true);
    try {
      const res = await fetch(`/api/control-plane/notifications/${encodeURIComponent(routeId)}`, {
        method: 'DELETE',
      });
      if (res.ok || res.status === 204) {
        setRoutes((prev) => prev.filter((r) => r.id !== routeId));
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="tcWorkspace">
      <div className="tcTabRow" role="tablist">
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'clusters'}
          className={`tcBtnSecondary ${tab === 'clusters' ? 'active' : ''}`}
          onClick={() => setTab('clusters')}
        >
          {t.tabClusters}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'llm'}
          className={`tcBtnSecondary ${tab === 'llm' ? 'active' : ''}`}
          onClick={() => setTab('llm')}
        >
          {t.tabLlm}
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={tab === 'access'}
          className={`tcBtnSecondary ${tab === 'access' ? 'active' : ''}`}
          onClick={() => setTab('access')}
        >
          {t.tabAccess}
        </button>
      </div>

      {tab === 'clusters' && (
        <>
          <section className="panel wideSection">
            <div className="sectionLabel">ONBOARDING</div>
            <h2>{t.enrollTitle}</h2>
            <form onSubmit={enrollCluster} className="tcFilterForm">
              <input
                type="text"
                value={clusterName}
                onChange={(e) => setClusterName(e.target.value)}
                placeholder={t.clusterNamePlaceholder}
                required
              />
              <select value={clusterMode} onChange={(e) => setClusterMode(e.target.value as 'agent' | 'direct')}>
                <option value="agent">Hybrid Agent (Outbound WSS)</option>
                <option value="direct">Direct (Self-Hosted)</option>
              </select>
              <button type="submit" className="tcBtnPrimary" disabled={busy}>
                {t.enrollBtn}
              </button>
            </form>
            {clusterMsg && <p className="muted" style={{ marginTop: '8px' }}>{clusterMsg}</p>}

            {issuedToken && (
              <div className="tcSecretBox">
                <div className="tcListTop">
                  <strong>{issuedToken.clusterName} · {issuedToken.role}</strong>
                  <button
                    type="button"
                    className="tcBtnSecondary"
                    onClick={() => copyCommand(issuedToken.helmCommand)}
                  >
                    {copied ? t.copied : t.copyHelmBtn}
                  </button>
                </div>
                <p className="muted">{t.oneTimeSecretNote}</p>
                <pre>{issuedToken.helmCommand}</pre>
              </div>
            )}
          </section>

          <section className="panel wideSection">
            <div className="sectionLabel">FLEET</div>
            <div className="tcStackList">
              {clusters.map((c) => (
                <div key={c.id} className="tcListCard">
                  <div className="tcListTop">
                    <div>
                      <strong>{c.name}</strong>{' '}
                      <span className={`tcBadge ${c.agent_status}`}>{c.agent_status}</span>{' '}
                      <small>mode: {c.mode}{c.agent_version ? ` · v${c.agent_version}` : ''}</small>
                    </div>
                    <div className="tcChipRow">
                      <button type="button" className="tcBtnSecondary" disabled={busy} onClick={() => runDoctor(c.name)}>
                        {t.runDoctorBtn}
                      </button>
                      <button type="button" className="tcBtnSecondary" disabled={busy} onClick={() => issueRemediatorToken(c)}>
                        {t.issueRemediatorTokenBtn}
                      </button>
                      <button type="button" className="tcBtnSecondary" disabled={busy} onClick={() => deleteCluster(c)}>
                        {t.deleteClusterBtn}
                      </button>
                    </div>
                  </div>
                </div>
              ))}
              {clusters.length === 0 && (
                <p className="muted">No clusters enrolled yet.</p>
              )}
            </div>
          </section>

          {doctorReport && (
            <section className="panel wideSection">
              <div className="tcSectionHead">
                <div>
                  <div className="sectionLabel">PREFLIGHT DOCTOR</div>
                  <h2>{t.doctorTitle}: {doctorReport.cluster}</h2>
                </div>
                <span className={`tcBadge ${doctorReport.overall_status === 'healthy' ? 'connected' : doctorReport.overall_status === 'degraded' ? 'warn' : 'open'}`}>
                  {doctorReport.overall_status} · {doctorReport.cluster_mode}
                </span>
              </div>
              <div className="capabilityGrid">
                {doctorReport.checks.map((chk) => (
                  <article className={`capabilityCard ${chk.status === 'pass' ? 'healthy' : chk.status === 'warn' ? 'degraded' : 'unavailable'}`} key={chk.name}>
                    <div className="capabilityTop">
                      <strong>{chk.name}</strong>
                      <span>{chk.status}</span>
                    </div>
                    <div className="capabilityDetail">{chk.detail}</div>
                    {chk.hint && <small className="muted">{chk.hint}</small>}
                    {chk.latency_ms != null && <div className="capabilityMeta">{chk.latency_ms.toFixed(1)} ms</div>}
                  </article>
                ))}
              </div>
            </section>
          )}
        </>
      )}

      {tab === 'llm' && (
        <section className="panel wideSection">
          <div className="tcSectionHead">
            <div>
              <div className="sectionLabel">PRIVACY &amp; ZERO-LLM</div>
              <h2>{t.llmTitle}</h2>
            </div>
            <span className={`tcBadge ${llm?.zero_llm_enforced ?? true ? 'connected' : 'warn'}`}>
              {llm?.zero_llm_enforced ?? true ? t.zeroLlmBadge : t.llmActiveBadge}
            </span>
          </div>
          <p className="muted">{t.llmSubtitle}</p>

          <form onSubmit={saveLlmConfig} className="tcFormStack" style={{ maxWidth: '640px', marginTop: '14px' }}>
            <label>
              Mode
              <select value={llmMode} onChange={(e) => setLlmMode(e.target.value as 'disabled' | 'managed' | 'byok')}>
                <option value="disabled">Zero-LLM (Disabled — 100% deterministic)</option>
                <option value="managed">Managed Control Plane LLM (Redacted)</option>
                <option value="byok">BYOK (OpenAI-compatible endpoint + encrypted key)</option>
              </select>
            </label>

            {llmMode === 'byok' && (
              <>
                <label>
                  Base URL (https://...)
                  <input
                    type="url"
                    value={llmBaseUrl}
                    onChange={(e) => setLlmBaseUrl(e.target.value)}
                    placeholder="https://llm.internal.company/v1"
                    required
                  />
                </label>
                <label>
                  Model
                  <input
                    type="text"
                    value={llmModel}
                    onChange={(e) => setLlmModel(e.target.value)}
                    placeholder="llama-3.3-70b-instruct"
                    required
                  />
                </label>
                <label>
                  API Key ({llm?.has_api_key ? `stored: ${llm.api_key_fingerprint}` : 'optional, encrypted at rest'})
                  <input
                    type="password"
                    value={llmApiKey}
                    onChange={(e) => setLlmApiKey(e.target.value)}
                    placeholder={llm?.has_api_key ? 'Leave blank to preserve existing encrypted key' : 'sk-...'}
                  />
                </label>
              </>
            )}

            {llmMode === 'managed' && (
              <label>
                Model override (optional)
                <input
                  type="text"
                  value={llmModel}
                  onChange={(e) => setLlmModel(e.target.value)}
                  placeholder="default managed model"
                />
              </label>
            )}

            <label className="tcCheckLabel">
              <input
                type="checkbox"
                checked={llmRedactPii}
                onChange={(e) => setLlmRedactPii(e.target.checked)}
              />
              Redact PII (emails, CPF, SSN, Luhn payment cards) in addition to mandatory secret scrubbing
            </label>

            <label>
              Max advisory hypotheses (1–12)
              <input
                type="number"
                min={1}
                max={12}
                value={llmMaxHyp}
                onChange={(e) => setLlmMaxHyp(Number(e.target.value))}
              />
            </label>

            <div>
              <button type="submit" className="tcBtnPrimary" disabled={busy}>
                {t.saveLlmBtn}
              </button>
              {llmMsg && <span className="muted" style={{ marginLeft: '10px' }}>{llmMsg}</span>}
            </div>
          </form>
        </section>
      )}

      {tab === 'access' && (
        <div className="tcTwoCol">
          <section className="panel">
            <div className="sectionLabel">PROGRAMMATIC ACCESS</div>
            <h2>{t.apiKeysTitle}</h2>
            <form onSubmit={createApiKey} className="tcFilterForm">
              <input
                type="text"
                value={newKeyName}
                onChange={(e) => setNewKeyName(e.target.value)}
                placeholder="CI / PagerDuty automation"
                required
              />
              <select value={newKeyRole} onChange={(e) => setNewKeyRole(e.target.value as 'viewer' | 'investigator' | 'admin')}>
                <option value="viewer">viewer</option>
                <option value="investigator">investigator</option>
                <option value="admin">admin</option>
              </select>
              <button type="submit" className="tcBtnPrimary" disabled={busy}>
                {t.createKeyBtn}
              </button>
            </form>
            {createdKeySecret && (
              <div className="tcSecretBox">
                <p className="muted">{t.oneTimeSecretNote}</p>
                <pre>{createdKeySecret}</pre>
              </div>
            )}
            <div className="tcStackList" style={{ marginTop: '12px' }}>
              {apiKeys.map((k) => (
                <div key={k.id} className="tcListCard">
                  <div className="tcListTop">
                    <div>
                      <strong>{k.name}</strong> <code>{k.key_prefix}…</code>
                    </div>
                    {k.revoked_at ? (
                      <span className="tcBadge open">revoked</span>
                    ) : (
                      <button type="button" className="tcBtnSecondary" disabled={busy} onClick={() => revokeApiKey(k.id)}>
                        {t.revokeBtn}
                      </button>
                    )}
                  </div>
                  <small>roles: {k.roles.join(', ')}</small>
                </div>
              ))}
            </div>
          </section>

          <section className="panel">
            <div className="sectionLabel">NOTIFICATIONS</div>
            <h2>{t.notificationsTitle}</h2>
            <form onSubmit={createRoute} className="tcFormStack">
              <input
                type="text"
                value={routeName}
                onChange={(e) => setRouteName(e.target.value)}
                placeholder="SRE Slack #incidents"
                required
              />
              <div className="tcFilterForm">
                <select value={routeChannel} onChange={(e) => setRouteChannel(e.target.value as 'slack' | 'pagerduty' | 'webhook')}>
                  <option value="slack">Slack</option>
                  <option value="pagerduty">PagerDuty</option>
                  <option value="webhook">Webhook</option>
                </select>
                <select value={routeSeverity} onChange={(e) => setRouteSeverity(e.target.value as 'info' | 'warning' | 'error' | 'critical')}>
                  <option value="info">info+</option>
                  <option value="warning">warning+</option>
                  <option value="error">error+</option>
                  <option value="critical">critical</option>
                </select>
                <input
                  type="text"
                  value={routeClusterPattern}
                  onChange={(e) => setRouteClusterPattern(e.target.value)}
                  placeholder="prod-*"
                />
              </div>
              <input
                type="text"
                value={routeTarget}
                onChange={(e) => setRouteTarget(e.target.value)}
                placeholder="https://hooks.slack.com/services/... (encrypted at rest)"
                required
              />
              <button type="submit" className="tcBtnPrimary" disabled={busy}>
                {t.createRouteBtn}
              </button>
            </form>
            {accessMsg && <p className="muted" style={{ marginTop: '8px' }}>{accessMsg}</p>}
            <div className="tcStackList" style={{ marginTop: '12px' }}>
              {routes.map((r) => (
                <div key={r.id} className="tcListCard">
                  <div className="tcListTop">
                    <div>
                      <strong>{r.name}</strong> <span className="tcBadge">{r.channel}</span>
                    </div>
                    <button type="button" className="tcBtnSecondary" disabled={busy} onClick={() => deleteRoute(r.id)}>
                      {t.deleteClusterBtn}
                    </button>
                  </div>
                  <small>cluster: {r.cluster_pattern} · min: {r.min_severity} · target: {r.target_fingerprint}</small>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
