<p align="center">
  <img src="docs/images/tracecroft-logo.svg" alt="Tracecroft AI — Plataforma de Investigação SRE Baseada em Evidências e Remediação Controlada" width="680" />
</p>

<p align="center">
  <strong>Investigação de incidentes baseada em evidências e remediação controlada para Kubernetes e serviços distribuídos.</strong><br/>
  <strong>Versão: <code>0.8.0-rc.3</code></strong> (<a href="VERSION">VERSION</a>) · <a href="README.md">English</a> · <a href="docs/archify/ai-sre-rca.html">Arquitetura Archify Interativa</a> · <a href="website/README.md">Código do Website</a>
</p>

> **Marca e repositório:** **Tracecroft AI** é o nome do produto. O repositório continua `ai-sre-rca` para preservar URLs, histórico, referências Helm/container e integrações.

## Problemas que resolve

Responder a um incidente exige cruzar estado do Kubernetes, métricas, logs, traces, dependências stateful, tempestades de alertas, mudanças recentes e incidentes anteriores. O **Tracecroft AI** reúne essas informações em um workspace multi-tenant, registra a origem exata de cada evidência com hash SHA-256 e diferencia mecanismos de falha observados de correlações. Telemetria ausente ou incompleta falha de modo seguro (*fail-closed*) com relatório determinístico de `telemetry_coverage`.

## Arquitetura Híbrida Completa (Archify)

![Arquitetura híbrida completa da Tracecroft AI gerada com Archify: operador SRE, webhooks de alerta, workspace Next.js, Control Plane FastAPI, RCA determinístico e orquestrador agentic, redator pré-LLM de segredos/PII e gate Zero-LLM/BYOK, PostgreSQL/pgvector, Guarded Remediator isolado four-eyes, tracecroft-agent somente leitura outbound e remediator-agent opt-in no cluster do cliente](docs/images/ai-sre-rca-archify.png)

[**Explore a arquitetura interativa do Archify**](docs/archify/ai-sre-rca.html) (baixe o HTML autossuficiente e abra localmente para inspecionar cada componente, rastrear fluxos e alternar temas) · [Especificação JSON Archify](docs/archify/tracecroft-architecture.json) · [Diagrama expandido](docs/images/ai-sre-rca-architecture.svg)

### Fronteiras de arquitetura e segurança

1. **Conectividade Híbrida Outbound-Only (Zero Portas de Entrada):** Os clusters do cliente instalam `helm/tracecroft-agent` (`ClusterRole` somente leitura), que abre conexão WSS apenas de saída (`tc_agt_...`) para o Agent Gateway do Control Plane com **24 RPCs tipados em allow-list** — nunca proxy HTTP aberto ou shell. O modo self-hosted direto permanece suportado.
2. **Multi-Tenancy Dinâmico e Autenticação:** OIDC Discovery + login nativo Next.js PKCE (`S256`), fallback por header de reverse-proxy, API keys com escopo (`tc_live_...`), RBAC em banco, rate limiting e quotas/metering mensais por tenant.
3. **Zero-LLM por Padrão e Redator Pré-LLM Obrigatório:** Os vereditos de causa raiz são **100% determinísticos**. Recursos opcionais de LLM (hipóteses, planejador consultivo e Copilot) são configuráveis por tenant (`disabled` Zero-LLM, `managed` ou `byok` cifrado com Fernet) e passam sempre pelo redator determinístico de segredos e PII (chaves PEM, JWTs, tokens Bearer/AWS/GitHub/Tracecroft, senhas em URIs, e-mails, CPF, SSN e cartões Luhn).
4. **Remediação Controlada Fisicamente Isolada (Opt-In Four-Eyes):** Serviço FastAPI separado (`app.remediation.main:app`, nunca montado no investigador somente leitura). Clusters que optarem por escalonamento instalam o chart separado `helm/tracecroft-remediator-agent` com `ServiceAccount` próprio, `Role` por namespace apenas para `deployments/scale`, token dedicado `tc_rem_...`, atestado HMAC *four-eyes*, dry-run, detecção de drift e rollback.

## Capacidades da plataforma

| Área | Comportamento implementado |
| --- | --- |
| **Interface Web Operacional (`en` + `pt-BR`)** | Visão Geral (`/`), Incidentes (`/incidents`, `/incidents/new`), Agrupamento e Ruído de Alertas (`/alerts`), Onboarding de Clusters, Doctor e Configurações (`/clusters`), Remediação Controlada Four-Eyes (`/remediation`), Grafo (`/awareness`), Operação (`/ops`), Demos (`/demo`, `/trace`, `/stateful/*`) e seletor `EN / PT-BR`. |
| **RCA Determinístico Multicausal** | Integridade SHA-256 de evidências, playbooks com precedência Kubernetes, múltiplas causas raiz independentes (`root_causes`) e cobertura determinística (`telemetry_coverage`) em modo degradado. |
| **Orquestrador Agentic & Preflight Doctor** | Especialistas somente leitura sob orçamento de chamadas/tempo, leases em PostgreSQL, SSE com replay (`Last-Event-ID`) + polling e diagnósticos `doctor` via CLI e API. |
| **Agentes Híbridos** | `helm/tracecroft-agent` (somente leitura outbound WSS, 24 RPCs) e `helm/tracecroft-remediator-agent` opt-in (SA separado, `Role` de `deployments/scale`, validação local de HMAC/TTL/4-eyes). |
| **Webhooks Multi-Fonte & Ruído de Alertas** | Webhooks assinados com HMAC-SHA256 para Alertmanager, PagerDuty, Opsgenie e Datadog; processamento assíncrono opcional; agrupamento de problemas e pontuação de alertas ruidosos. |
| **Privacidade LLM, Zero-LLM & BYOK** | Redator pré-LLM obrigatório, API `GET/PUT /api/v1/tenants/me/llm`, bloqueio por plano/quota e metering `llm.request` com contagem de redações. |
| **Governança & Operação em Produção** | Migrations Alembic (`0001`–`0004`), PostgreSQL + pgvector, export JSON verificado, trilha de auditoria, feedback SRE, rotas de notificação cifradas, `/readyz`, `/metrics`, JSON logs + `X-Request-ID`, worker de retenção e Helm Chart `helm/ai-sre-rca/` endurecido (`Ingress`, `HPA`, `PDB`, `ServiceMonitor`, hook `db-migrate`, CronJob de retenção). |

## Identidade visual Tracecroft AI

[Guia da marca, cores e aplicações](docs/tracecroft-brand.md) · [Código do website](website/) · [Capturas verificadas](#imagens-da-aplicação-em-funcionamento--demonstração-local)

O emblema geométrico **T** em prisma convergente sintetiza fluxos de telemetria distribuída em um losango central luminoso — simbolizando causa raiz verificada por evidências sob controle humano explícito.

<p align="left">
  <img src="frontend/public/tracecroft-mark.svg" alt="Emblema geométrico Tracecroft AI" width="76" />
</p>

## Diagnóstico de múltiplas causas independentes

O campo original `root_cause` permanece como causa primária, preservando a compatibilidade. A coleção opcional e ordenada `root_causes` apresenta outras **causas verificadas de forma independente**, cada uma vinculada a uma hipótese de playbook confirmada e evidências com integridade validada. Classic, Agentic opcional e Copilot preservam a precedência determinística do Kubernetes; modelos e pareceres isolados dos especialistas não podem promover causas à conclusão persistida.

| Incidente controlado | Causas verificadas | Resultado |
| --- | --- | --- |
| Benchmark sintético `b002` | `container-oom` + `node-not-ready` (condições verificadas de Pod e Node) | Completo em Classic, Agentic e Copilot |
| Benchmark Kind descartável `l002` | `container-oom` + `trace-causal-propagation` (ancestralidade independente e recorrente de traces) | Completo nos três caminhos; integridade aprovada |

Evidência desconhecida, desatualizada, ausente ou conflitante impede afirmações injustificadas. `resolved` significa que o diagnóstico foi concluído, **não** que o serviço se recuperou. Veja o [relatório multicausal](docs/rca-benchmark-v23-multicausal-results.md) e a [metodologia do benchmark](docs/rca-benchmark.md).

## Imagens da aplicação em funcionamento — demonstração local

Cinco imagens foram capturadas no Chromium em **22 de outubro de 2026** com o frontend Next.js compilado para produção. Quatro rotas utilizaram um **backend FastAPI demonstrativo com adaptadores sintéticos**, todas com HTTP 200 e sem erros de página. A quinta exibe um **resultado congelado e com integridade validada de uma investigação controlada no Kind descartável**, reproduzido em modo somente leitura. Nenhuma representa incidente em produção. Clique para ampliar.

[![Tracecroft AI em execução local exibindo duas causas raiz independentes verificadas e links para evidências do ambiente Kind](docs/images/app-multicausal-kind-running.png)](docs/images/app-multicausal-kind-running.png)

| Investigação RCA de Kubernetes | Investigação de traces distribuídos |
| --- | --- |
| [![Aplicação em execução com diagnóstico Kubernetes e evidências](docs/images/app-investigation-running.png)](docs/images/app-investigation-running.png) | [![Aplicação em execução mostrando uma falha propagada em traces](docs/images/app-trace-running.png)](docs/images/app-trace-running.png) |
| **Investigação de dependências stateful** | **Awareness Graph e topologia** |
| [![Aplicação em execução investigando dependência PostgreSQL](docs/images/app-dependencies-running.png)](docs/images/app-dependencies-running.png) | [![Aplicação em execução com a visualização do grafo de awareness](docs/images/app-awareness-running.png)](docs/images/app-awareness-running.png) |

## Integrações e pré-requisitos de telemetria

- **Kubernetes:** estado atual, eventos, propriedade por UID, inventário e sinais de HPA/KEDA/Karpenter.
- **Prometheus:** métricas de serviços, Kubernetes e dependências; **Loki:** logs estruturados com escopo; **Tempo/OpenTelemetry:** traces e propagação causal. O **Datadog** (métricas, logs e traces APM, somente leitura) e o **CloudWatch** (métricas do Container Insights e Logs Insights, pela cadeia padrão de credenciais da AWS) podem substituí-los por cluster; veja os [backends de telemetria](docs/adr/0001-telemetry-interface.md) e o [guia de operações](docs/operations.pt-BR.md#backend-datadog-métricas-logs-e-traces). A evidência é rotulada com o backend que a produziu.
- **Argo CD / GitHub:** contexto coletado de implantação e revisão; proximidade temporal não comprova causalidade.
- **Analisadores de PostgreSQL, Redis e Kafka:** exigem telemetria atual correspondente à identidade da dependência obtida dos traces. A validação real de falha e recuperação do Kafka está pendente.
- **Alertmanager:** ingestão; **Slack/PagerDuty:** notificações opcionais após persistência.

O escopo dinâmico exige inventário autoritativo recente e completo, com relações verificadas entre UIDs de controladores e Pods. Escopos de workload e Service exigem mapeamento explícito de identidade de telemetria (`ai-sre.io/telemetry-service`); nomes e seletores isolados não provam propriedade. Consultas de logs de controladores exigem rótulos Loki `pod_uid` confiáveis e correspondentes aos Pods selecionados. Esses rótulos não devem ser derivados de conteúdo não confiável dos logs.

A disponibilidade de Prometheus/Loki e, quando aplicável, Kubernetes é verificada antes da criação do job dinâmico. Traces exigem instrumentação e propagação correta de contexto. Identidades ambíguas, inventário desatualizado/incompleto, telemetria obrigatória indisponível e mudanças de membros são rejeitados. Rolling updates incluem todos os ReplicaSets verificados; zero réplicas fornece contexto sem inventar telemetria de Pods.

## Início rápido local

Pré-requisitos: Git, Docker Engine/Desktop e Docker Compose. Na raiz do repositório:

```bash
cp .env.example .env
docker compose up --build
```

Abra [o console](http://localhost:3000), `/incidents` para consultar investigações salvas e `/incidents/new` para iniciar uma. A documentação da API fica em [localhost:8080/docs](http://localhost:8080/docs).

O Compose utiliza adaptadores de demonstração, PostgreSQL/pgvector e credenciais locais de desenvolvimento; autenticação e chamadas a LLM ficam desativadas por padrão. **Não é uma implantação segura para produção.** O ambiente do backend está declarado diretamente no Compose: editar apenas `.env` não substitui esses valores.

Para fontes reais, configure o ambiente do backend/valores Helm conforme [.env.example](.env.example) e o [guia operacional](docs/operations.pt-BR.md):

| Configuração | Finalidade |
| --- | --- |
| `DEMO_MODE=false`, `DATABASE_URL` | Adaptadores reais e PostgreSQL/pgvector persistente; sem banco, o repositório funciona em memória. |
| `AUTH_ENABLED=true`, `OIDC_ISSUER`, `OIDC_AUDIENCE`, `OIDC_JWKS_URL` | Validação de tokens; mapeie claims de papel, tenant e clusters nas configurações `OIDC_*_CLAIM`. |
| `CLUSTER_CONFIG_JSON` | Endpoints/credenciais confiáveis por cluster para Kubernetes, Prometheus, Loki e Tempo, e seleção por cluster de `metrics_backend` / `logs_backend` / `traces_backend`. |
| `DATADOG_API_KEY`, `DATADOG_APP_KEY`, `DATADOG_SITE` | Credenciais opcionais do backend Datadog; somente ambiente. |
| `AWS_REGION` | Região padrão opcional do backend CloudWatch; as credenciais vêm da cadeia padrão da AWS (IRSA/Pod Identity), nunca de settings. |
| `AWARENESS_INVENTORY_CLUSTERS`, `AWARENESS_INVENTORY_TENANT_ID` | Escopo explícito do coletor autoritativo; consulte o [guia do grafo](docs/persistent-awareness-graph.pt-BR.md). |
| `AGENTIC_EXECUTION_ENABLED=true` | Ativa investigações orquestradas somente leitura e propostas do Copilot. |
| `QUERY_BUDGET_*` | Limites globais de chamadas, chamadas por fonte e tempo; escopo dinâmico exige orçamentos positivos e ativos. |
| `LLM_ENABLED`, `LLM_BASE_URL`, `LLM_MODEL`, `LLM_API_KEY` | Provedor opcional de chat compatível; o padrão é resposta determinística. |

Não versione credenciais. Restrinja credenciais de leitura ao cluster pretendido e configure as de remediação separadamente.

### Uso

Com a configuração local de demonstração do Compose:

```bash
curl -fsS http://localhost:8080/api/v1/incidents/demo
curl -fsS http://localhost:8080/api/v1/incidents
```

Abra um incidente salvo e pergunte “Quais evidências sustentam a causa raiz?”. Confira as citações. Com execução agentic e inventário válido, selecione alvo/período, solicite uma proposta, revise o escopo compilado e confirme explicitamente. Acompanhe o SSE e faça perguntas após a conclusão. O estado Kubernetes é atual; o período histórico se aplica à telemetria. A janela usa minutos inteiros, termina no passado e tem máximo de 60 minutos; o mínimo efetivo padrão é 15 minutos.

Ambientes autenticados exigem bearer token válido; a API continua sendo a autoridade sobre escopo. Consulte [contratos e falhas](docs/architecture.pt-BR.md#contratos-de-api).

## Validação local: resultados registrados

O [relatório Real-World RCA Validation v1](docs/real-world-rca-validation-v1.md), registrado na base `3bec577`, informa:

| Verificação | Resultado local |
| --- | --- |
| RCA real controlado | **6/6 casos com escopo corresponderam ao esperado**, incluindo os casos negativos de recuperação e zero réplicas |
| Backend e harness com Docker/PostgreSQL | **325 passaram**, nenhum ignorado; cinco subtestes adicionais e um aviso de descontinuação existente |
| Telemetria dos workloads | **8 passaram**; HTTP local e exportação OTLP simulada |
| Verificações de navegador | **50 passaram**: 44 regressões independentes + 6 verificações reais com adaptadores de produção |
| Build de produção Next.js | **Passou**, incluindo TypeScript e assets standalone |

Os casos usaram workloads descartáveis no Kind e Kubernetes, Prometheus, Loki e Tempo reais: timeout downstream investigado por Deployment e StatefulSet, saída de processo após rollout, OOMKilled, recuperação e zero réplicas. O resultado do rollout comprova o mecanismo de saída do processo, não causalidade da revisão Git. São resultados locais controlados, **não confiabilidade de produção, acurácia geral de RCA ou certificação de release**. Relatórios e logs brutos permanecem locais, fora do Git; o resumo versionado está no link acima. Esta atualização documental não reexecuta essas suítes da aplicação.

### 22 de outubro de 2026: validação local multicausal

O [relatório de RCA multicausal](docs/rca-benchmark-v23-multicausal-results.md) registra estas **novas verificações executadas localmente**, separadas da validação histórica acima:

| Verificação | Resultado local observado |
| --- | --- |
| Regressão completa de backend/PostgreSQL | **306/306 testes aprovados**; um aviso Starlette preexistente |
| Testes unitários de benchmark e harness | **51 aprovados** |
| Benchmark sintético cego: 8 casos × 3 caminhos | **PASS**: 2 completos, 5 abstenções corretas e 1 rejeição correta *por caminho*; sem diagnósticos incorretos, erros ou confirmações falsas |
| Benchmark controlado no Kind: 3 casos × 3 caminhos | **PASS**: 1 completo e 2 abstenções corretas *por caminho*; **9/9** verificações de integridade aprovadas e nenhum erro de fonte |
| Regressões controladas do Copilot | **6 cenários aprovados** durante o estágio Kind do benchmark |
| Build Docker de produção do Next.js | **Aprovado** |
| Capturas Chromium | **4 rotas de demonstração + 1 resultado Kind `l002`**, todas com HTTP 200 e sem erros de página; a última exibiu duas causas e link para evidência |

A nova execução Kind cobriu o **estágio completo do benchmark-v2** e suas regressões do Copilot, **não todas as suítes históricas independentes de full-stack, PostgreSQL/Redis, Awareness Graph ou Playwright**. Seções não executadas não representam testes aprovados. O uso de LLM/planejamento por modelo estava desativado; os casos controlados não certificam acurácia em produção nem release. O cluster e os containers descartáveis foram removidos.

### Reproduzir a validação com Docker

```bash
make test-docker
# Exige Kind e kubectl; cria somente ambiente descartável de validação:
sh validation/run-docker.sh --copilot --cluster-name ai-sre-real-validation-local
```

Reutilize imagens em cache. Consulte [pré-requisitos e relatórios](validation/README.md) para o harness completo, configuração PostgreSQL e pontos de entrada independentes de navegador. As suítes permanecem separadas: `validate-diagnosis-ui.py`, `validate-copilot-ui.py`, `validate-copilot-v2-ui.py`, `validate-copilot-scope-ui.py` e a real `validate-real-copilot-ui.py`, em `scripts/`. Os runners exigem as fixtures de API documentadas e frontend standalone compilado com `.next/static` e `public`. Não use Python no host nem crie venv.

## Limitações e próximos trabalhos

- Release candidate em desenvolvimento; validação local não substitui os controles preservados de release/segurança. Não implica implantação em produção.
- Completude, atualidade, quantidade limitada de membros e identidades explícitas de telemetria são obrigatórias; escopos não suportados ou grandes demais são rejeitados.
- Replay depende da retenção de eventos e jobs; clientes precisam tratar lacunas. `resolved` significa diagnóstico concluído, não recuperação confirmada.
- Planejamento assistido por modelo é experimental; a resposta determinística atual usa português mesmo na UI em inglês. Não há ferramentas arbitrárias, shell ou remediação autônoma.
- Cobertura maior de falhas, validação real do Kafka, configuração de telemetria e avaliação de escala/concorrência seguem pendentes. Consulte o [roadmap](docs/roadmap.md).

## Documentação

- [Arquitetura e contratos](docs/architecture.pt-BR.md) · [ciclo da investigação](docs/images/investigation-pipeline.svg) · [limites de segurança](docs/images/security-boundaries.svg)
- [Investigação agentic](docs/agentic-investigation.pt-BR.md) · [Awareness Graph](docs/persistent-awareness-graph.pt-BR.md)
- [Causalidade por traces](docs/trace-causality.pt-BR.md) · [dependências stateful](docs/stateful-dependencies.pt-BR.md)
- [Operação](docs/operations.pt-BR.md) · [resultados reais controlados](docs/real-world-rca-validation-v1.md) · [validação histórica de workloads](docs/copilot-workload-validation.md)
- [Processo de release](docs/github-first.pt-BR.md) · [ambiente de testes](docs/test-environment.pt-BR.md) · [licença MIT](LICENSE)

Capturas históricas de demonstração (`v0.8.0-rc.1`, não são validação real): [Kubernetes](docs/images/investigator-k8s.png), [traces](docs/images/trace-aware-rca.png), [PostgreSQL](docs/images/stateful-postgresql.png), [grafo](docs/images/awareness-explorer.png), [saúde das integrações](docs/images/operations.png).
