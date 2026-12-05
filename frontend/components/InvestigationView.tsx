import type { Investigation } from '../lib/api';
import { getDictionary, type Locale } from '../lib/i18n';
import IncidentGraph from './IncidentGraph';
import AgenticExecution from './AgenticExecution';
import OrchestrationProgress from './OrchestrationProgress';
import LocaleSwitcher from './LocaleSwitcher';
import InvestigationAuditExportFeedback from './InvestigationAuditExportFeedback';

type Evidence = Investigation['evidence'][number];
type StatefulSignal = Investigation['stateful_dependencies'][number]['signals'][number];

const statusLabelPt: Record<string, string> = {
  confirmed: 'Confirmada', ruled_out: 'Descartada', testing: 'Em análise',
  proposed: 'Proposta', inconclusive: 'Inconclusiva',
};
const statusLabelEn: Record<string, string> = {
  confirmed: 'Confirmed', ruled_out: 'Ruled out', testing: 'Testing',
  proposed: 'Proposed', inconclusive: 'Inconclusive',
};
const decisionLabelPt: Record<string, string> = { selected: 'Selecionada como causa raiz', supported: 'Sustentada pelas evidências', testing: 'Em análise', ruled_out: 'Descartada', inconclusive: 'Inconclusiva', blocked_by_precedence: 'Bloqueada por precedência', blocked_by_incomplete_context: 'Bloqueada por contexto incompleto', invalid_evidence: 'Evidência inválida' };
const decisionLabelEn: Record<string, string> = { selected: 'Selected as root cause', supported: 'Supported by evidence', testing: 'Testing', ruled_out: 'Ruled out', inconclusive: 'Inconclusive', blocked_by_precedence: 'Blocked by precedence', blocked_by_incomplete_context: 'Blocked by incomplete context', invalid_evidence: 'Invalid evidence' };
const strengthLabelPt: Record<string, string> = { strong: 'Forte', medium: 'Moderada', weak: 'Fraca' };
const strengthLabelEn: Record<string, string> = { strong: 'Strong', medium: 'Medium', weak: 'Weak' };
const statusSymbol: Record<string, string> = { confirmed: '✓', ruled_out: '×', testing: '…', proposed: '?', inconclusive: '?' };

function dateLabel(value?: string): string {
  if (!value || !Number.isFinite(Date.parse(value))) return 'n/a';
  const date = new Date(value);
  const pad = (part: number) => String(part).padStart(2, '0');
  return `${pad(date.getUTCDate())}/${pad(date.getUTCMonth() + 1)}/${String(date.getUTCFullYear()).slice(-2)}, ${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())} UTC`;
}

function formatSignalValue(signal: StatefulSignal): string {
  if (signal.value === undefined || signal.value === null || !Number.isFinite(signal.value)) return 'n/a';
  if (signal.unit === 'ratio') return `${(signal.value * 100).toFixed(1)}%`;
  if (signal.unit === 'bytes') {
    if (signal.value >= 1024 ** 3) return `${(signal.value / 1024 ** 3).toFixed(1)} GiB`;
    return `${(signal.value / 1024 ** 2).toFixed(1)} MiB`;
  }
  if (signal.unit === 'seconds') return signal.value < 1 ? `${(signal.value * 1000).toFixed(1)} ms` : `${signal.value.toFixed(1)} s`;
  return `${Number.isInteger(signal.value) ? signal.value.toFixed(0) : signal.value.toFixed(2)}${signal.unit ? ` ${signal.unit}` : ''}`;
}

function EvidenceDetail({ item, locale = 'en' }: { item: Evidence; locale?: Locale }) {
  const pt = locale === 'pt-BR';
  const strength = pt ? strengthLabelPt : strengthLabelEn;
  return (
    <details className="diagnosisEvidenceDetail">
      <summary>{pt ? 'Consultar fatos e consulta de origem' : 'Inspect facts & source query'}</summary>
      <dl className="evidenceProvenance">
        <div><dt>ID</dt><dd>{item.id}</dd></div>
        <div><dt>{pt ? 'Observada em' : 'Observed at'}</dt><dd>{dateLabel(item.observed_at)}</dd></div>
        <div><dt>{pt ? 'Força' : 'Strength'}</dt><dd>{strength[item.strength] ?? item.strength}</dd></div>
        {item.raw_reference && <div><dt>{pt ? 'Referência' : 'Reference'}</dt><dd>{item.raw_reference}</dd></div>}
        {item.integrity_sha256 && <div><dt>{pt ? 'SHA-256 registrado' : 'SHA-256'}</dt><dd><code>{item.integrity_sha256}</code></dd></div>}
      </dl>
      {item.query && <div><h4>{pt ? 'Consulta executada' : 'Query'}</h4><pre>{item.query}</pre></div>}
      <h4>{pt ? 'Fatos coletados' : 'Collected facts'}</h4>
      <pre>{JSON.stringify(item.facts, null, 2)}</pre>
    </details>
  );
}

function EvidenceRefs({ ids, evidence, label, locale = 'en' }: {
  ids: string[]; evidence: Map<string, Evidence>; label: string; locale?: Locale;
}) {
  const pt = locale === 'pt-BR';
  if (!ids.length) return null;
  return (
    <div className="hypothesisEvidence">
      <h4>{label}</h4>
      {ids.map((id) => {
        const item = evidence.get(id);
        return item ? (
          <article className="linkedEvidence" key={id}>
            <div className="evidenceMeta"><span>{item.source} · {item.category}</span><a href={`#evidence-${encodeURIComponent(id)}`}>{pt ? 'Ver evidência' : 'View evidence'}</a></div>
            <p>{item.summary}</p>
            <EvidenceDetail item={item} locale={locale} />
          </article>
        ) : <p className="muted" key={id}>{pt ? `Evidência ${id} não disponível neste resultado.` : `Evidence ${id} unavailable in this result.`}</p>;
      })}
    </div>
  );
}

export default function InvestigationView({ data, mode = 'demo', jobId, locale = 'en' }: {
  data: Investigation; mode?: 'demo' | 'persisted'; jobId?: string; locale?: Locale;
}) {
  const dict = getDictionary(locale);
  const t = dict.investigation;
  const statusLabel = locale === 'pt-BR' ? statusLabelPt : statusLabelEn;
  const decisionLabel = locale === 'pt-BR' ? decisionLabelPt : decisionLabelEn;
  const strengthLabel = locale === 'pt-BR' ? strengthLabelPt : strengthLabelEn;
  const evidence = new Map(data.evidence.map((item) => [item.id, item]));
  const entities = new Map(data.entities.map((item) => [item.id, item]));
  const rootHypothesis = data.hypotheses.find((item) => item.id === data.root_cause.hypothesis_id);
  const rootDecision = data.agentic?.decisions.find((item) => item.hypothesis_id === rootHypothesis?.id);
  const hasConfirmedRoot = data.status === 'resolved' && rootHypothesis?.status === 'confirmed' && rootHypothesis.origin !== 'llm' && (!data.agentic || (data.agentic.evidence_integrity_ok && rootDecision?.decision === 'selected'));
  const groups = new Map<string, Investigation['entities']>();
  for (const entity of data.entities) groups.set(entity.kind, [...(groups.get(entity.kind) ?? []), entity]);
  const observedServices = new Set([
    ...(data.incident.service ? [data.incident.service] : []),
    ...data.trace_analyses.flatMap((trace) => trace.services),
  ]);
  const sortedHypotheses = [...data.hypotheses].sort((a, b) => {
    if (a.id === rootHypothesis?.id) return -1;
    if (b.id === rootHypothesis?.id) return 1;
    return b.score - a.score;
  });

  return (
    <main className="diagnosis" lang={locale}>
      <a className="diagnosisSkip" href="#diagnosis-content">{t.skipToDiagnosis}</a>
      <header className="topbar">
        <a className="brand" href="/"><span className="brandMark"><img src="/tracecroft-mark.svg" alt="" width="30" height="30" /></span><span>Tracecroft <span className="brandNameAI">AI</span></span></a>
        <nav className="topActions" aria-label="Tracecroft AI">
          <a className="demoLink" href="/">{dict.nav.overview}</a>
          <a className="demoLink" href="/incidents">{dict.nav.incidents}</a>
          <a className="demoLink" href="/alerts">{dict.nav.alerts}</a>
          <a className="demoLink" href="/clusters">{dict.nav.clusters}</a>
          <a className="demoLink" href="/remediation">{dict.nav.remediation}</a>
          <a className="demoLink" href="/awareness">{dict.nav.graph}</a>
          <a className="demoLink" href="/ops">{dict.nav.ops}</a>
          <a className="demoLink" href="/demo">{dict.nav.demos}</a>
          <LocaleSwitcher locale={locale} />
        </nav>
      </header>
      <div className="diagnosisBreadcrumb">{t.breadcrumbRoot} <span>/</span> {mode === 'demo' ? t.demoLabel : t.savedLabel} <span>/</span> <code>{data.incident_id}</code></div>
      <section className="diagnosisHero">
        <div className="diagnosisKicker"><span className={`diagnosisSeverity ${data.incident.severity}`}>{data.incident.severity}</span><span>{mode === 'demo' ? t.demoData : t.persistedData}</span><span>{t.readOnly}</span></div>
        <h1>{data.incident.title}</h1>
        <p className="muted">{[data.incident.cluster, data.incident.namespace, data.incident.pod ?? data.incident.service].filter(Boolean).join(' / ')}</p>
      </section>
      {jobId && <OrchestrationProgress jobId={jobId} />}
      <div className="diagnosisLayout">
        <aside className="diagnosisSidebar">
          <nav aria-label="Diagnosis sections">
            <span className="sectionLabel">{t.inThisInvestigation}</span>
            <a href="#alert-info">{t.secAlert}</a>
            <a href="#entities">{t.secEntities}</a>
            <a href="#hypotheses">{t.secHypotheses}</a>
            {data.agentic && <a href="#agentic-execution">{t.secAgentic}</a>}
            <a href="#runtime">{t.secRuntime}</a>
            <a href="#evidence">{t.secEvidence}</a>
            <a href="#timeline">{t.secTimeline}</a>
            <a href="#final-rca">{t.secFinalRca}</a>
            <a href="#remediation">{t.secRemediation}</a>
            {mode === 'persisted' && <a href="#governance">{t.secGovernance}</a>}
          </nav>
          <div className="diagnosisSidebarNote"><strong>Evidence-first</strong><p>{t.evidenceFirstNote}</p></div>
          {mode === 'demo' && <a className="diagnosisSavedLink" href={`/incidents/${encodeURIComponent(data.incident_id)}`}>{t.openSaved}</a>}
        </aside>
        <div id="diagnosis-content" className="diagnosisContent">
          <section className={`panel diagnosisConclusion ${hasConfirmedRoot ? 'confirmed' : 'inconclusive'}`} aria-label={t.diagnosisLabel}>
            <div className="diagnosisConclusionTop"><span className="sectionLabel">{t.diagnosisLabel}</span><span className="diagnosisPill">{hasConfirmedRoot ? t.confirmedPill : data.status === 'investigating' ? t.investigatingPill : t.inconclusivePill}</span></div>
            <h2>{data.root_cause.title}</h2><p>{data.root_cause.summary}</p>
            {hasConfirmedRoot && (data.root_causes?.length ?? 0) > 1 && (
              <div aria-label="Independent verified root causes" className="hypothesisEvidence">
                <h3>{data.root_causes?.length} independent verified causes</h3>
                {data.root_causes?.slice(1).map((cause) => {
                  const hypothesis = data.hypotheses.find((h) => h.id === cause.hypothesis_id);
                  const decision = data.agentic?.decisions.find((d) => d.hypothesis_id === cause.hypothesis_id);
                  if (!hypothesis || hypothesis.status !== 'confirmed' || hypothesis.origin !== 'playbook' ||
                      !hypothesis.supporting_evidence.length ||
                      hypothesis.supporting_evidence.some((id) => !evidence.has(id)) ||
                      (data.agentic && (decision?.decision !== 'supported' || !data.agentic.evidence_integrity_ok))) {
                    return null;
                  }
                  return <article className="linkedEvidence" key={cause.hypothesis_id}>
                    <h4>{cause.title}</h4><p>{cause.summary}</p>
                    <a href={`#evidence-${encodeURIComponent(hypothesis.supporting_evidence[0])}`}>View evidence →</a>
                  </article>;
                })}
              </div>
            )}
            <div className="signalRow"><span>{t.strengthLabel}: <b>{strengthLabel[data.root_cause.evidence_strength] ?? data.root_cause.evidence_strength}</b></span><span>{data.root_cause.supporting_signals} {t.supportingSignals}</span><span>{data.root_cause.contradicting_signals} {t.contradictingSignals}</span></div>
            <a className="diagnosisTextLink" href="#final-rca">{t.viewConclusionLink}</a>
          </section>
          {data.telemetry_coverage && (
            <section className={`panel tcCoverageBanner ${data.telemetry_coverage.mode}`} aria-label="Telemetry coverage">
              <div className="tcListTop">
                <strong>
                  {data.telemetry_coverage.mode === 'degraded'
                    ? t.telemetryDegradedTitle
                    : t.telemetryCompleteTitle}
                </strong>
                <span className={`tcBadge ${data.telemetry_coverage.mode === 'degraded' ? 'warn' : 'connected'}`}>
                  {data.telemetry_coverage.mode}
                </span>
              </div>
              <div className="tcCoverageMeta">
                <div>
                  <span className="sectionLabel">{t.availableSources}</span>
                  <p>{data.telemetry_coverage.available_sources.join(', ') || 'none'}</p>
                </div>
                {data.telemetry_coverage.missing_sources.length > 0 && (
                  <div>
                    <span className="sectionLabel">{t.missingSources}</span>
                    <p>{data.telemetry_coverage.missing_sources.join(', ')}</p>
                  </div>
                )}
              </div>
              {data.telemetry_coverage.unassessed_hypotheses.length > 0 && (
                <div>
                  <span className="sectionLabel">{t.unassessedHypotheses}</span>
                  <p className="muted">{data.telemetry_coverage.unassessed_hypotheses.join(', ')}</p>
                </div>
              )}
              {data.telemetry_coverage.onboarding_hints.length > 0 && (
                <ul className="tcHintList">
                  {data.telemetry_coverage.onboarding_hints.map((hint, idx) => (
                    <li key={idx}>{hint}</li>
                  ))}
                </ul>
              )}
            </section>
          )}
          <section id="alert-info" className="panel diagnosisSection">
            <div className="sectionLabel">01 · Contexto</div><h2>Informações do alerta</h2>
            <dl className="diagnosisAlertGrid">
              <div><dt>Severidade</dt><dd>{data.incident.severity}</dd></div>
              <div><dt>Alerta</dt><dd>{data.incident.alert_name}</dd></div>
              <div><dt>Cluster</dt><dd>{data.incident.cluster}</dd></div>
              <div><dt>Detectado em</dt><dd>{dateLabel(data.incident.starts_at)}</dd></div>
              <div><dt>Serviço / Pod</dt><dd>{data.incident.pod ?? data.incident.service ?? 'Não informado'}</dd></div>
              <div><dt>Namespace</dt><dd>{data.incident.namespace ?? 'Não informado'}</dd></div>
              <div><dt>Tenant</dt><dd>{data.incident.tenant_id}</dd></div>
              <div><dt>Investigação registrada</dt><dd>{dateLabel(data.created_at)}</dd></div>
            </dl>
            <div className="diagnosisStats"><div><strong>{data.evidence.length}</strong><span>Evidências coletadas</span></div><div><strong>{data.hypotheses.length}</strong><span>Hipóteses avaliadas</span></div><div><strong>{observedServices.size}</strong><span>Serviços observados</span></div><div><strong>{data.entities.length}</strong><span>Entidades identificadas</span></div></div>
            <p className="diagnosisNote">Serviços e entidades representam o contexto observado. Essa contagem não mede indisponibilidade nem blast radius confirmado.</p>
          </section>
          <section id="entities" className="panel diagnosisSection">
            <div className="sectionLabel">02 · Topologia</div><h2>Entidades identificadas</h2>
            <div className="diagnosisEntityGroups">{[...groups].map(([kind, items]) => (
              <div className="diagnosisEntityGroup" key={kind}><h3>{kind}</h3>{items.map((entity) => (
                <details className="diagnosisEntity" key={entity.id}><summary><strong>{entity.name}</strong>{entity.namespace && <small>{entity.namespace}</small>}</summary><pre>{JSON.stringify(entity.metadata, null, 2)}</pre></details>
              ))}</div>
            ))}</div>
            {!data.entities.length && <p className="muted">Nenhuma entidade identificada nesta investigação.</p>}
            <h3>Como se relacionam</h3>
            <IncidentGraph data={data} />
            {!!data.graph_edges.length && <details className="diagnosisRelationsText"><summary>Consultar relações em texto</summary>
            <div className="entityGraph">{data.graph_edges.map((edge, index) => (
              <div className="graphEdge" key={`${edge.source}-${edge.relationship}-${edge.target}-${index}`}>
                <div className="graphNode"><span>{entities.get(edge.source)?.kind ?? 'Entidade'}</span><strong>{entities.get(edge.source)?.name ?? edge.source}</strong></div>
                <div className="edgeArrow"><small>{edge.relationship}</small><b aria-hidden="true">→</b></div>
                <div className="graphNode"><span>{entities.get(edge.target)?.kind ?? 'Entidade'}</span><strong>{entities.get(edge.target)?.name ?? edge.target}</strong></div>
              </div>
            ))}</div>
            </details>}
            {!data.graph_edges.length && <p className="muted">Nenhuma relação retornada pelo motor.</p>}
          </section>
          {data.agentic && <AgenticExecution data={data.agentic} />}
          <section id="hypotheses" className="panel diagnosisSection">
            <div className="sectionLabel">03 · Caminhos da investigação</div><h2>Hipóteses e verificações</h2>
            <p className="muted">Abra uma hipótese para consultar o raciocínio, os sinais de suporte e as evidências que a contradizem.</p>
            <div className="diagnosisHypothesisTree">{sortedHypotheses.map((h) => {
              const decision = data.agentic?.decisions.find((item) => item.hypothesis_id === h.id);
              const blocked = decision && ['blocked_by_precedence', 'blocked_by_incomplete_context', 'invalid_evidence'].includes(decision.decision);
              const status = h.origin === 'llm' ? 'proposed' : blocked ? 'inconclusive' : h.status;
              const isRoot = hasConfirmedRoot && h.id === rootHypothesis?.id;
              return (
                <details className={`diagnosisHypothesis ${status} ${isRoot ? 'rootHypothesis' : ''}`} key={h.id} open={status !== 'ruled_out'}>
                  <summary><span className="diagnosisHypothesisSymbol" aria-hidden="true">{statusSymbol[status] ?? '?'}</span><strong>{h.statement}</strong><span className={`diagnosisHypothesisStatus ${status}`}>{isRoot ? 'Causa raiz' : statusLabel[status] ?? status}</span></summary>
                  <div className="diagnosisHypothesisBody">{!decision && <p>{h.rationale || 'Sem justificativa registrada.'}</p>}
                    <div className="diagnosisNote">{h.origin === 'llm' ? 'Proposta do LLM. Requer validação independente.' : `Avaliada pelo ${data.agentic ? 'avaliador determinístico' : 'playbook'} · score ${h.score.toFixed(1)} (não é probabilidade)`}</div>
                    {decision && <div className="agenticDecision"><h4>{decisionLabel[decision.decision] ?? decision.decision}</h4><p>Especialista: {decision.specialist}</p>{!!decision.reasons.length && <ul>{decision.reasons.map((reason, i) => <li key={i}>{reason}</li>)}</ul>}</div>}
                    <EvidenceRefs ids={h.supporting_evidence} evidence={evidence} label={locale === 'pt-BR' ? 'Evidências de suporte' : 'Supporting evidence'} locale={locale} />
                    <EvidenceRefs ids={h.contradicting_evidence} evidence={evidence} label={locale === 'pt-BR' ? 'Evidências contrárias' : 'Contradicting evidence'} locale={locale} />
                    {!!h.required_checks.length && <div><h4>Verificações necessárias</h4><ul>{h.required_checks.map((check, i) => <li key={`${h.id}-${i}`}>{check}</li>)}</ul></div>}
                    {!h.supporting_evidence.length && !h.contradicting_evidence.length && <p className="muted">Sem evidências vinculadas a esta hipótese.</p>}
                  </div>
                </details>
              );
            })}</div>
            {!data.hypotheses.length && <p className="muted">Nenhuma hipótese retornada. Não há causa confirmada para apresentar.</p>}
          </section>
          <section id="runtime" className="panel diagnosisSection">
            <div className="sectionLabel">04 · Execução observada</div><h2>Telemetria e propagação causal</h2>
      {!!data.stateful_dependencies.length && (
        <section className="panel wideSection statefulSection">
          <div className="statefulHeader">
            <div>
              <div className="sectionLabel">DEPENDÊNCIAS STATEFUL</div>
              <h2>Diagnóstico das dependências</h2>
              <p className="muted">A origem nos traces é confrontada com a telemetria atual da dependência.</p>
            </div>
            <div className="statefulDemoNav">
              <a href="/stateful/postgresql">POSTGRESQL</a>
              <a href="/stateful/kafka">KAFKA</a>
              <a href="/stateful/redis">REDIS</a>
            </div>
          </div>

          <div className="dependencyGrid">
            {data.stateful_dependencies.map((dependency) => (
              <article className={`dependencyCard ${dependency.health}`} key={dependency.dependency_id}>
                <div className="dependencyTop">
                  <div>
                    <span className="dependencyKind">{dependency.kind}</span>
                    <h3>{dependency.name}</h3>
                  </div>
                  <div className={`dependencyHealth ${dependency.health}`}>{dependency.health}</div>
                </div>

                <div className="dependencyMeta">
                  <span>role: <b>{dependency.causal_role}</b></span>
                  {dependency.target && <span>target: <b>{dependency.target}</b></span>}
                  <span>evidence: <b>{dependency.cause_strength}</b></span>
                </div>

                {dependency.cause && (
                  <div className="dependencyCause">
                    <span>Diagnóstico da dependência</span>
                    <strong>{dependency.cause}</strong>
                  </div>
                )}

                <div className="dependencySignals">
                  {dependency.signals.map((signal) => (
                    <div className={`dependencySignal ${signal.status}`} key={`${dependency.dependency_id}-${signal.name}`}>
                      <div>
                        <span>{signal.name.replaceAll('_', ' ')}</span>
                        <strong>{formatSignalValue(signal)}</strong>
                      </div>
                      <small>
                        {signal.status}
                        {signal.threshold !== undefined && signal.threshold !== null
                          ? ` · threshold ${formatSignalValue({ ...signal, value: signal.threshold })}`
                          : ''}
                      </small>
                    </div>
                  ))}
                </div>
              </article>
            ))}
          </div>
        </section>
      )}

      {!!data.trace_analyses.length && (
        <section className="panel wideSection traceSection">
          <div className="traceSectionHeader">
            <div>
              <div className="sectionLabel">PROPAGAÇÃO CAUSAL NOS TRACES</div>
              <h2>Traces representativos e origem da falha</h2>
            </div>
            <div className="traceCount">{data.trace_analyses.length} traces analisados</div>
          </div>
          <div className="traceGrid">
            {data.trace_analyses.map((trace) => (
              <article className="traceCard" key={trace.trace_id}>
                <div className="traceMeta">
                  <span>{trace.trace_id.slice(0, 16)}</span>
                  <span>{trace.duration_ms.toFixed(0)} ms</span>
                  <span>{trace.error_count} erros</span>
                </div>
                <div className="traceRoot">
                  <strong>{trace.root_service}</strong>
                  <span>{trace.root_operation}</span>
                </div>
                <div className="causalChain">
                  {trace.causal_chain.map((hop, index) => (
                    <div className={`causalHop ${hop.role} ${hop.status}`} key={`${trace.trace_id}-${hop.span_id}`}>
                      <div className="hopIndex">{index + 1}</div>
                      <div className="hopBody">
                        <div className="hopTop">
                          <strong>{hop.service}</strong>
                          <span>{hop.role}</span>
                        </div>
                        <div className="hopOperation">{hop.operation}</div>
                        <div className="hopSignals">
                          <span>{hop.kind}</span>
                          <span>{hop.status}</span>
                          <span>{hop.duration_ms.toFixed(1)} ms</span>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
                {trace.candidate_service && (
                  <div className="traceCandidate">
                    <span>Origem candidata</span>
                    <strong>{trace.candidate_service}</strong>
                    <small>{trace.candidate_operation} · {trace.candidate_reason}</small>
                  </div>
                )}
              </article>
            ))}
          </div>
        </section>
      )}

            {!data.stateful_dependencies.length && !data.trace_analyses.length && <p className="muted">Nenhuma análise stateful ou trace disponível para este incidente.</p>}
          </section>
          <section id="evidence" className="panel diagnosisSection">
            <div className="sectionLabel">05 · Fatos coletados</div><h2>Evidências</h2>
            <div className="evidenceGrid">{data.evidence.map((item) => (
              <article id={`evidence-${encodeURIComponent(item.id)}`} className="evidenceCard" key={item.id}>
                <div className="evidenceMeta"><span>{item.source}</span><span>{strengthLabel[item.strength] ?? item.strength}</span></div>
                <h3>{item.category}</h3><p>{item.summary}</p><EvidenceDetail item={item} locale={locale} />
              </article>
            ))}</div>
            {!data.evidence.length && <p className="muted">Nenhuma evidência coletada.</p>}
            <p className="diagnosisNote">O hash exibido é o registro retornado pela API. A exibição não realiza uma nova verificação de integridade.</p>
          </section>
          <section id="timeline" className="panel diagnosisSection">
            <div className="sectionLabel">06 · Sequência observada</div><h2>Linha do tempo</h2>
            {[...data.timeline].sort((a, b) => Date.parse(a.timestamp) - Date.parse(b.timestamp)).map((t, index) => (
              <div className="timeline" key={`${t.timestamp}-${index}`}><time dateTime={t.timestamp}>{dateLabel(t.timestamp)}</time><div><b>{t.source}</b><p>{t.message}</p></div></div>
            ))}
            {!data.timeline.length && <p className="muted">Nenhum evento registrado.</p>}
          </section>
          <section id="final-rca" className={`panel diagnosisSection diagnosisFinal ${hasConfirmedRoot ? 'confirmed' : 'inconclusive'}`}>
            <div className="sectionLabel">07 · Conclusão</div><h2>{hasConfirmedRoot ? 'RCA final' : 'RCA inconclusivo'}</h2>
            <h3>{data.root_cause.title}</h3><p>{data.root_cause.summary}</p>
            {hasConfirmedRoot && rootHypothesis ? <EvidenceRefs ids={rootHypothesis.supporting_evidence} evidence={evidence} label={locale === 'pt-BR' ? 'Evidências que sustentam a conclusão' : 'Evidence supporting conclusion'} locale={locale} /> : <p className="diagnosisNote">{locale === 'pt-BR' ? 'Nenhuma causa raiz confirmada pelo motor neste resultado. Hipóteses e lacunas permanecem disponíveis para revisão.' : 'No root cause confirmed by the deterministic engine in this result. Hypotheses and gaps remain available for review.'}</p>}
          </section>
          <section id="remediation" className="panel diagnosisSection">
            <div className="sectionLabel">08 · Próximas ações</div><h2>Remediação recomendada</h2>
            <p className="muted">Recomendações retornadas pelo motor para revisão do operador.</p>
            {data.remediation.map((r, index) => (
              <article className="remediation" key={`${r.priority}-${index}`}><span>{r.priority}</span><div><strong>{r.action}</strong><p>{r.reason}</p><small>{r.requires_approval === false ? 'Recomendação informativa' : 'Requer aprovação'}</small></div></article>
            ))}
            {!data.remediation.length && <p className="muted">Nenhuma recomendação registrada.</p>}
          </section>
          {!!data.similar_incidents.length && <section className="panel diagnosisSection">
            <div className="sectionLabel">Contexto histórico</div><h2>Incidentes semelhantes</h2>
            <div className="memoryGrid">{data.similar_incidents.map((item) => (
              <article className="memoryCard" key={item.incident_id}><div className="memoryScore">{Math.round(item.similarity * 100)}% de similaridade</div><a href={`/incidents/${encodeURIComponent(item.incident_id)}`}><strong>{item.title}</strong></a><p>{item.root_cause}</p><small>{item.cluster} · {dateLabel(item.occurred_at)}</small></article>
            ))}</div><p className="diagnosisNote">Incidentes históricos oferecem contexto. A conclusão exige evidências do incidente atual.</p>
          </section>}
          {mode === 'persisted' && (
            <InvestigationAuditExportFeedback incidentId={data.incident_id} locale={locale} />
          )}
          <footer>
            {locale === 'pt-BR'
              ? `Incidente ${data.incident_id} · ${data.query_budget.total_calls ?? 0} consultas · ${data.query_budget.denied?.length ?? 0} consultas negadas pelo budget · RCA determinístico`
              : `Incident ${data.incident_id} · ${data.query_budget.total_calls ?? 0} queries · ${data.query_budget.denied?.length ?? 0} budget-denied · Deterministic RCA`}
          </footer>
        </div>
      </div>
    </main>
  );
}
