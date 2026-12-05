export type Locale = 'en' | 'pt-BR';

export const LOCALE_COOKIE = 'tc_locale';

export function normalizeLocale(raw?: string | null): Locale {
  if (!raw) return 'en';
  return raw.toLowerCase().startsWith('pt') ? 'pt-BR' : 'en';
}

export type Dictionary = {
  nav: {
    overview: string;
    incidents: string;
    startInvestigation: string;
    alerts: string;
    clusters: string;
    remediation: string;
    graph: string;
    ops: string;
    demos: string;
  };
  overview: {
    kicker: string;
    title: string;
    subtitle: string;
    startBtn: string;
    connectClusterBtn: string;
    demosBtn: string;
    planLabel: string;
    investigationsMonth: string;
    webhooksMonth: string;
    llmRequestsMonth: string;
    connectedClusters: string;
    openAlertProblems: string;
    noiseCandidates: string;
    recentIncidents: string;
    noIncidents: string;
    viewAllIncidents: string;
    clusterFleet: string;
    noClusters: string;
    manageClusters: string;
    alertHealth: string;
    openNoiseReport: string;
    demoQuickLinks: string;
    k8sDemo: string;
    traceDemo: string;
    pgDemo: string;
    kafkaDemo: string;
    redisDemo: string;
  };
  alerts: {
    kicker: string;
    title: string;
    subtitle: string;
    occurrences: string;
    problems: string;
    openProblems: string;
    noiseCandidates: string;
    groupedProblems: string;
    noiseTableTitle: string;
    coFiringTitle: string;
    clusterPlaceholder: string;
    windowLabel: string;
    applyFilter: string;
    investigateCta: string;
    openBadge: string;
    resolvedBadge: string;
    noiseBadge: string;
    signalBadge: string;
    noProblems: string;
    noNoise: string;
    noCoFiring: string;
    disabledNotice: string;
  };
  clusters: {
    kicker: string;
    title: string;
    subtitle: string;
    tabClusters: string;
    tabLlm: string;
    tabAccess: string;
    enrollTitle: string;
    clusterNamePlaceholder: string;
    enrollBtn: string;
    runDoctorBtn: string;
    issueRemediatorTokenBtn: string;
    revokeBtn: string;
    deleteClusterBtn: string;
    copyHelmBtn: string;
    copied: string;
    oneTimeSecretNote: string;
    doctorTitle: string;
    llmTitle: string;
    llmSubtitle: string;
    zeroLlmBadge: string;
    llmActiveBadge: string;
    saveLlmBtn: string;
    apiKeysTitle: string;
    createKeyBtn: string;
    notificationsTitle: string;
    createRouteBtn: string;
  };
  investigation: {
    skipToDiagnosis: string;
    breadcrumbRoot: string;
    demoLabel: string;
    savedLabel: string;
    demoData: string;
    persistedData: string;
    readOnly: string;
    inThisInvestigation: string;
    secAlert: string;
    secEntities: string;
    secHypotheses: string;
    secAgentic: string;
    secRuntime: string;
    secEvidence: string;
    secTimeline: string;
    secFinalRca: string;
    secRemediation: string;
    secGovernance: string;
    evidenceFirstNote: string;
    openSaved: string;
    diagnosisLabel: string;
    confirmedPill: string;
    investigatingPill: string;
    inconclusivePill: string;
    strengthLabel: string;
    supportingSignals: string;
    contradictingSignals: string;
    viewConclusionLink: string;
    telemetryDegradedTitle: string;
    telemetryCompleteTitle: string;
    availableSources: string;
    missingSources: string;
    unassessedHypotheses: string;
    onboardingHints: string;
    governanceTitle: string;
    exportBtn: string;
    exportIntegrityOk: string;
    exportIntegrityFail: string;
    auditTrailTitle: string;
    loadAuditBtn: string;
    noAuditEvents: string;
    feedbackTitle: string;
    feedbackAccurate: string;
    feedbackPartial: string;
    feedbackInaccurate: string;
    feedbackPlaceholder: string;
    feedbackSubmit: string;
    feedbackSaved: string;
  };
};

const en: Dictionary = {
  nav: {
    overview: 'Overview',
    incidents: 'Incidents',
    startInvestigation: 'Investigate',
    alerts: 'Alerts',
    clusters: 'Clusters',
    remediation: 'Remediation',
    graph: 'Graph',
    ops: 'Ops',
    demos: 'Demos',
  },
  overview: {
    kicker: 'TRACECROFT AI · OPERATIONAL CONTROL PLANE',
    title: 'Evidence-first incident operations',
    subtitle:
      'Deterministic root-cause investigations across Kubernetes, telemetry, traces, and stateful dependencies — with outbound-only cluster agents and explicit human controls.',
    startBtn: 'Start investigation',
    connectClusterBtn: 'Connect cluster',
    demosBtn: 'Interactive demos',
    planLabel: 'Active plan',
    investigationsMonth: 'Investigations (month)',
    webhooksMonth: 'Webhooks accepted',
    llmRequestsMonth: 'LLM requests (month)',
    connectedClusters: 'Enrolled clusters',
    openAlertProblems: 'Open alert problems',
    noiseCandidates: 'Noise candidates',
    recentIncidents: 'Recent investigations',
    noIncidents: 'No persisted investigations yet. Start one or explore an interactive demo scenario.',
    viewAllIncidents: 'View all incidents →',
    clusterFleet: 'Cluster fleet & agents',
    noClusters: 'No clusters enrolled yet. Register a cluster to get your outbound Helm install command.',
    manageClusters: 'Manage clusters & doctor →',
    alertHealth: 'Alert grouping & noise',
    openNoiseReport: 'Open alert noise report →',
    demoQuickLinks: 'Deterministic demo scenarios',
    k8sDemo: 'Kubernetes OOM / Rollout',
    traceDemo: 'Distributed Traces',
    pgDemo: 'PostgreSQL Pool',
    kafkaDemo: 'Kafka Consumer Lag',
    redisDemo: 'Redis Evictions',
  },
  alerts: {
    kicker: 'ALERT GROUPING & NOISE REPORT',
    title: 'Correlated alert problems & flapping candidates',
    subtitle:
      'Read-only analysis of incoming Alertmanager, PagerDuty, Opsgenie, and Datadog alerts grouped by target and correlation window.',
    occurrences: 'Alert occurrences',
    problems: 'Grouped problems',
    openProblems: 'Open problems',
    noiseCandidates: 'Noise candidates',
    groupedProblems: 'Grouped problems',
    noiseTableTitle: 'Short-lived & noisy alerts',
    coFiringTitle: 'Co-firing alert pairs',
    clusterPlaceholder: 'All clusters (optional)',
    windowLabel: 'Window',
    applyFilter: 'Apply filter',
    investigateCta: 'Investigate →',
    openBadge: 'Firing',
    resolvedBadge: 'Resolved',
    noiseBadge: 'Noise candidate',
    signalBadge: 'Actionable',
    noProblems: 'No alert groups recorded in the selected time window.',
    noNoise: 'No alert occurrences available to score noise candidates.',
    noCoFiring: 'No co-firing alert pairs observed in this window.',
    disabledNotice: 'Alert grouping is disabled on the backend (ALERT_GROUPING_ENABLED=false).',
  },
  clusters: {
    kicker: 'CONTROL PLANE · CLUSTERS, LLM PRIVACY & ACCESS',
    title: 'Cluster onboarding, preflight doctor & tenant settings',
    subtitle:
      'Enroll outbound-only cluster agents, run preflight diagnostics, enforce Zero-LLM / BYOK privacy policies, and manage scoped API keys and notification routes.',
    tabClusters: 'Clusters & Doctor',
    tabLlm: 'LLM Privacy & BYOK',
    tabAccess: 'API Keys & Notifications',
    enrollTitle: 'Enroll new cluster',
    clusterNamePlaceholder: 'e.g. prod-us-east-1',
    enrollBtn: 'Enroll cluster',
    runDoctorBtn: 'Run doctor',
    issueRemediatorTokenBtn: 'Issue remediator token',
    revokeBtn: 'Revoke',
    deleteClusterBtn: 'Delete',
    copyHelmBtn: 'Copy Helm command',
    copied: 'Copied',
    oneTimeSecretNote: 'Save this token now — it is only shown once and stored hashed.',
    doctorTitle: 'Preflight doctor report',
    llmTitle: 'Per-tenant LLM policy (Zero-LLM / Managed / BYOK)',
    llmSubtitle:
      'All outbound LLM requests pass through the deterministic secrets & PII redactor. Root-cause verdicts always remain deterministic.',
    zeroLlmBadge: 'Zero-LLM Enforced (0 outbound calls)',
    llmActiveBadge: 'LLM Advisory Active (Redacted)',
    saveLlmBtn: 'Save LLM configuration',
    apiKeysTitle: 'Scoped tenant API keys',
    createKeyBtn: 'Create API key',
    notificationsTitle: 'Per-tenant notification routes',
    createRouteBtn: 'Add notification route',
  },
  investigation: {
    skipToDiagnosis: 'Skip to diagnosis',
    breadcrumbRoot: 'Investigations',
    demoLabel: 'Demo',
    savedLabel: 'Saved incident',
    demoData: 'Demo data',
    persistedData: 'Persisted investigation',
    readOnly: 'Read-only',
    inThisInvestigation: 'In this investigation',
    secAlert: 'Alert details',
    secEntities: 'Entities & relations',
    secHypotheses: 'Hypotheses',
    secAgentic: 'Agentic execution',
    secRuntime: 'Telemetry & traces',
    secEvidence: 'Evidence',
    secTimeline: 'Timeline',
    secFinalRca: 'Final RCA',
    secRemediation: 'Remediation',
    secGovernance: 'Audit, export & feedback',
    evidenceFirstNote: 'This diagnosis preserves the exact states and evidence links verified by the deterministic engine.',
    openSaved: 'Open saved investigation ↗',
    diagnosisLabel: 'Diagnosis',
    confirmedPill: 'Root cause verified by engine',
    investigatingPill: 'Investigation in progress',
    inconclusivePill: 'Inconclusive diagnosis',
    strengthLabel: 'Strength',
    supportingSignals: 'supporting signals',
    contradictingSignals: 'contradicting signals',
    viewConclusionLink: 'Jump to conclusion & evidence →',
    telemetryDegradedTitle: 'Degraded telemetry coverage — partial visibility',
    telemetryCompleteTitle: 'Complete telemetry coverage',
    availableSources: 'Available sources',
    missingSources: 'Missing sources',
    unassessedHypotheses: 'Unassessed hypotheses due to missing telemetry',
    onboardingHints: 'Recommended telemetry onboarding hints',
    governanceTitle: 'Audit trail, verified export & SRE feedback',
    exportBtn: 'Export verified JSON',
    exportIntegrityOk: 'SHA-256 evidence integrity verified',
    exportIntegrityFail: 'Evidence integrity mismatch detected',
    auditTrailTitle: 'Audit trail',
    loadAuditBtn: 'Load audit events',
    noAuditEvents: 'No audit events recorded for this investigation.',
    feedbackTitle: 'Operator RCA feedback',
    feedbackAccurate: 'Accurate',
    feedbackPartial: 'Partially accurate',
    feedbackInaccurate: 'Inaccurate',
    feedbackPlaceholder: 'Optional note on root cause accuracy or missing signal...',
    feedbackSubmit: 'Submit feedback',
    feedbackSaved: 'Feedback saved and audited.',
  },
};

const ptBR: Dictionary = {
  nav: {
    overview: 'Visão Geral',
    incidents: 'Incidentes',
    startInvestigation: 'Investigar',
    alerts: 'Alertas',
    clusters: 'Clusters',
    remediation: 'Remediação',
    graph: 'Grafo',
    ops: 'Operação',
    demos: 'Demos',
  },
  overview: {
    kicker: 'TRACECROFT AI · PAINEL OPERACIONAL',
    title: 'Operações de incidentes orientadas a evidências',
    subtitle:
      'Investigações determinísticas de causa raiz em Kubernetes, telemetria, traces e dependências stateful — com agentes outbound-only e controle humano explícito.',
    startBtn: 'Iniciar investigação',
    connectClusterBtn: 'Conectar cluster',
    demosBtn: 'Demos interativas',
    planLabel: 'Plano ativo',
    investigationsMonth: 'Investigações (mês)',
    webhooksMonth: 'Webhooks aceitos',
    llmRequestsMonth: 'Chamadas LLM (mês)',
    connectedClusters: 'Clusters registrados',
    openAlertProblems: 'Problemas de alerta abertos',
    noiseCandidates: 'Candidatos a ruído',
    recentIncidents: 'Investigações recentes',
    noIncidents: 'Nenhuma investigação persistida ainda. Inicie uma nova ou explore uma demo interativa.',
    viewAllIncidents: 'Ver todos os incidentes →',
    clusterFleet: 'Frota de clusters e agentes',
    noClusters: 'Nenhum cluster registrado ainda. Cadastre um cluster para obter o comando Helm do agente outbound.',
    manageClusters: 'Gerenciar clusters e doctor →',
    alertHealth: 'Agrupamento e ruído de alertas',
    openNoiseReport: 'Abrir relatório de ruído →',
    demoQuickLinks: 'Cenários determinísticos de demonstração',
    k8sDemo: 'Kubernetes OOM / Rollout',
    traceDemo: 'Traces Distribuídos',
    pgDemo: 'PostgreSQL Pool',
    kafkaDemo: 'Kafka Consumer Lag',
    redisDemo: 'Redis Evictions',
  },
  alerts: {
    kicker: 'AGRUPAMENTO E RUÍDO DE ALERTAS',
    title: 'Problemas correlacionados e alertas ruidosos',
    subtitle:
      'Análise somente leitura de alertas recebidos via Alertmanager, PagerDuty, Opsgenie e Datadog agrupados por alvo e janela de correlação.',
    occurrences: 'Ocorrências de alerta',
    problems: 'Problemas agrupados',
    openProblems: 'Problemas abertos',
    noiseCandidates: 'Candidatos a ruído',
    groupedProblems: 'Problemas agrupados',
    noiseTableTitle: 'Alertas curtos e ruidosos',
    coFiringTitle: 'Pares de alertas simultâneos',
    clusterPlaceholder: 'Todos os clusters (opcional)',
    windowLabel: 'Janela',
    applyFilter: 'Aplicar filtro',
    investigateCta: 'Investigar →',
    openBadge: 'Ativo',
    resolvedBadge: 'Resolvido',
    noiseBadge: 'Candidato a ruído',
    signalBadge: 'Acionável',
    noProblems: 'Nenhum grupo de alertas registrado na janela selecionada.',
    noNoise: 'Nenhuma ocorrência disponível para pontuar ruído.',
    noCoFiring: 'Nenhum par de alertas simultâneos observado nesta janela.',
    disabledNotice: 'O agrupamento de alertas está desabilitado no backend (ALERT_GROUPING_ENABLED=false).',
  },
  clusters: {
    kicker: 'CONTROL PLANE · CLUSTERS, PRIVACIDADE LLM E ACESSO',
    title: 'Onboarding de clusters, preflight doctor e configurações do tenant',
    subtitle:
      'Cadastre agentes outbound-only, execute diagnósticos preflight, configure Zero-LLM / BYOK com redator de PII e gerencie API keys e rotas de notificação.',
    tabClusters: 'Clusters e Doctor',
    tabLlm: 'Privacidade LLM e BYOK',
    tabAccess: 'API Keys e Notificações',
    enrollTitle: 'Registrar novo cluster',
    clusterNamePlaceholder: 'ex.: prod-us-east-1',
    enrollBtn: 'Registrar cluster',
    runDoctorBtn: 'Executar doctor',
    issueRemediatorTokenBtn: 'Emitir token remediador',
    revokeBtn: 'Revogar',
    deleteClusterBtn: 'Remover',
    copyHelmBtn: 'Copiar comando Helm',
    copied: 'Copiado',
    oneTimeSecretNote: 'Guarde este token agora — ele é exibido apenas uma vez e armazenado como hash.',
    doctorTitle: 'Relatório do preflight doctor',
    llmTitle: 'Política de LLM do tenant (Zero-LLM / Managed / BYOK)',
    llmSubtitle:
      'Todas as chamadas LLM passam pelo redator determinístico de segredos e PII. O veredito de causa raiz permanece sempre determinístico.',
    zeroLlmBadge: 'Zero-LLM Ativo (0 chamadas externas)',
    llmActiveBadge: 'LLM Consultivo Ativo (Redatado)',
    saveLlmBtn: 'Salvar configuração LLM',
    apiKeysTitle: 'API keys com escopo do tenant',
    createKeyBtn: 'Criar API key',
    notificationsTitle: 'Rotas de notificação do tenant',
    createRouteBtn: 'Adicionar rota',
  },
  investigation: {
    skipToDiagnosis: 'Ir para o diagnóstico',
    breadcrumbRoot: 'Investigações',
    demoLabel: 'Demonstração',
    savedLabel: 'Incidente salvo',
    demoData: 'Dados de demonstração',
    persistedData: 'Investigação persistida',
    readOnly: 'Somente leitura',
    inThisInvestigation: 'Nesta investigação',
    secAlert: 'Informações do alerta',
    secEntities: 'Entidades e relações',
    secHypotheses: 'Hipóteses',
    secAgentic: 'Execução agentic',
    secRuntime: 'Telemetria e traces',
    secEvidence: 'Evidências',
    secTimeline: 'Linha do tempo',
    secFinalRca: 'RCA final',
    secRemediation: 'Remediação',
    secGovernance: 'Auditoria, export e feedback',
    evidenceFirstNote: 'O diagnóstico mantém os estados e vínculos verificados pelo motor determinístico.',
    openSaved: 'Abrir investigação salva ↗',
    diagnosisLabel: 'Diagnóstico',
    confirmedPill: 'Causa confirmada pelo motor',
    investigatingPill: 'Investigação em andamento',
    inconclusivePill: 'Diagnóstico inconclusivo',
    strengthLabel: 'Força',
    supportingSignals: 'sinais de suporte',
    contradictingSignals: 'sinais contrários',
    viewConclusionLink: 'Consultar conclusão e evidências →',
    telemetryDegradedTitle: 'Cobertura de telemetria degradada — visibilidade parcial',
    telemetryCompleteTitle: 'Cobertura de telemetria completa',
    availableSources: 'Fontes disponíveis',
    missingSources: 'Fontes ausentes',
    unassessedHypotheses: 'Hipóteses não avaliadas por falta de telemetria',
    onboardingHints: 'Recomendações para ativar telemetria',
    governanceTitle: 'Trilha de auditoria, export verificado e feedback SRE',
    exportBtn: 'Exportar JSON verificado',
    exportIntegrityOk: 'Integridade SHA-256 das evidências verificada',
    exportIntegrityFail: 'Divergência de integridade detectada nas evidências',
    auditTrailTitle: 'Trilha de auditoria',
    loadAuditBtn: 'Carregar eventos de auditoria',
    noAuditEvents: 'Nenhum evento de auditoria registrado para esta investigação.',
    feedbackTitle: 'Feedback do operador sobre o RCA',
    feedbackAccurate: 'Preciso',
    feedbackPartial: 'Parcialmente preciso',
    feedbackInaccurate: 'Impreciso',
    feedbackPlaceholder: 'Nota opcional sobre precisão da causa raiz ou sinal faltante...',
    feedbackSubmit: 'Enviar feedback',
    feedbackSaved: 'Feedback salvo e auditado.',
  },
};

export function getDictionary(locale: Locale): Dictionary {
  return locale === 'pt-BR' ? ptBR : en;
}
