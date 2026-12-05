<p align="center">
  <img src="docs/images/tracecroft-logo.svg" alt="Tracecroft AI — Evidence-First SRE Investigation & Guarded Remediation Platform" width="680" />
</p>

<p align="center">
  <strong>Evidence-first incident investigation and guarded remediation for Kubernetes and distributed services.</strong><br/>
  <strong>Version: <code>0.8.0-rc.3</code></strong> (<a href="VERSION">VERSION</a>) · <a href="README_PT-BR.md">Português do Brasil</a> · <a href="docs/archify/ai-sre-rca.html">Interactive Archify Architecture</a> · <a href="website/README.md">Website Source</a>
</p>

> **Brand and repository:** **Tracecroft AI** is the product name. The repository remains `ai-sre-rca` to preserve existing clone URLs, commit history, Helm/container references and integrations.

## What it solves

Incident response spans Kubernetes state, metrics, logs, traces, stateful dependencies, alert storms, recent changes and past incidents. **Tracecroft AI** brings these into one multi-tenant investigation workspace, records exact evidence provenance with SHA-256 integrity hashes, and separates observed failure mechanisms from correlations. Missing or incomplete telemetry fails closed as an inconclusive result with explicit `telemetry_coverage` hints.

## Full Hybrid Architecture (Archify)

![Tracecroft AI full hybrid platform architecture generated with Archify: SRE operator, alert webhooks, Next.js workspace, FastAPI Control Plane, deterministic RCA & agentic orchestrator, Pre-LLM secrets/PII redactor & Zero-LLM/BYOK gate, PostgreSQL/pgvector, isolated four-eyes Guarded Remediator, outbound-only read-only tracecroft-agent, and opt-in remediator-agent inside the customer Kubernetes cluster](docs/images/ai-sre-rca-archify.png)

[**Explore the interactive Archify architecture**](docs/archify/ai-sre-rca.html) (download the self-contained HTML and open it locally to inspect every component, trace routes, and switch themes) · [Archify JSON source](docs/archify/tracecroft-architecture.json) · [Expanded system diagram](docs/images/ai-sre-rca-architecture.svg)

### Architectural & security boundaries

1. **Hybrid Outbound-Only Connectivity (Zero Inbound Ports):** Customer clusters install `helm/tracecroft-agent` (read-only `ClusterRole`), which opens an outbound-only WSS connection (`tc_agt_...`) to the Control Plane Agent Gateway (`HybridToolsRouter`) supporting **24 strictly allow-listed typed RPCs** — never a raw HTTP proxy or shell. Self-hosted direct connectivity remains supported.
2. **Dynamic Multi-Tenancy & Auth:** Native OIDC Discovery + Next.js PKCE (`S256`) login, reverse-proxy header fallback (`x-auth-request-access-token`), scoped `tc_live_...` API keys, DB-backed RBAC memberships, sliding-window rate limiting, and monthly plan quotas/metering.
3. **Zero-LLM Default & Mandatory Pre-LLM Redactor:** Root-cause verdicts are **100% deterministic**. Optional LLM advisory features (hypotheses, planning advisor, Copilot prose) are configurable per tenant (`disabled` Zero-LLM, `managed`, or Fernet-encrypted `byok`) and pass through a mandatory deterministic secrets & PII redactor (PEM keys, JWTs, Bearer/AWS/GitHub/Tracecroft tokens, DB URI passwords, emails, CPF, SSN, Luhn payment cards) before any outbound request.
4. **Physically Isolated Guarded Remediation (Opt-In Four-Eyes):** Mounted exclusively on a separate FastAPI service (`app.remediation.main:app`, never on the read-only investigator). Clusters opting into scaling install a separate `helm/tracecroft-remediator-agent` release with its own `ServiceAccount`, namespace-scoped `deployments/scale` `Role`, dedicated `tc_rem_...` token, HMAC-signed four-eyes `ApprovalAttestation`, server-side dry-run, drift detection, and rollback.

## Platform capabilities

| Area | Implemented behavior |
| --- | --- |
| **Operational Web UI (`en` + `pt-BR`)** | Operational Overview (`/`), Incidents (`/incidents`, `/incidents/new`), Alert Grouping & Noise Report (`/alerts`), Cluster Onboarding, Preflight Doctor & Tenant Settings (`/clusters`), Guarded Remediation Four-Eyes Workspace (`/remediation`), Awareness Graph (`/awareness`), Ops (`/ops`), Interactive Demos (`/demo`, `/trace`, `/stateful/*`), and live `EN / PT-BR` switcher. |
| **Deterministic Multi-Root RCA** | SHA-256 evidence integrity checks, playbook scoring, Kubernetes/source precedence, independently verified multiple-root verdicts (`root_causes`), and deterministic `telemetry_coverage` reporting in degraded telemetry environments. |
| **Agentic Orchestrator & Preflight Doctor** | Bounded read-only specialist execution, PostgreSQL job leases, idempotent submission, `Last-Event-ID` SSE replay + polling fallback, query/wall-time budgets, and `doctor` CLI + API preflight diagnostics. |
| **Hybrid Cluster Agents** | `helm/tracecroft-agent` (read-only outbound WSS, 24 allow-listed RPCs) and opt-in `helm/tracecroft-remediator-agent` (separate SA, namespace-scoped `deployments/scale` Role, 4 allow-listed scale RPCs with local four-eyes/TTL/HMAC verification). |
| **Multi-Source Webhooks & Alert Noise** | Constant-time HMAC-SHA256 verified webhooks for Alertmanager, PagerDuty, Opsgenie, and Datadog; optional async processing; correlated problem grouping, flapping/short-lived noise scoring, and co-firing pairs. |
| **LLM Privacy, Zero-LLM & BYOK** | Mandatory pre-LLM redactor (`backend/app/llm/redactor.py`), per-tenant `GET/PUT /api/v1/tenants/me/llm` (Zero-LLM / Managed / Fernet-encrypted BYOK), plan quota gating, and `llm.request` usage metering with redaction counts. |
| **Governance, Persistence & Production Ops** | Alembic migrations (`0001`–`0004`), PostgreSQL + pgvector Awareness Graph & incident memory, verified JSON export, audit trail, operator SRE feedback, encrypted per-tenant Slack/PagerDuty/Webhook routes, `/readyz`, Prometheus `/metrics`, JSON logging + `X-Request-ID`, standalone retention worker, and hardened Control Plane Helm chart (`Ingress`, `HPA`, `PDB`, `ServiceMonitor`, `db-migrate` hook, `incident-retention` CronJob). |

## Independent multiple-root diagnosis

The original `root_cause` remains the primary backward-compatible verdict. The ordered `root_causes` collection reports additional **independently verified causes**, each linked to its own confirmed playbook hypothesis and SHA-256 verified evidence. Classic, Agentic, and Copilot all preserve deterministic Kubernetes precedence; models can never promote or alter a persisted verdict.

| Controlled incident | Verified causes | Outcome |
| --- | --- | --- |
| Synthetic benchmark `b002` | `container-oom` + `node-not-ready` (verified Pod and Node conditions) | Complete in Classic, Agentic and Copilot |
| Disposable Kind benchmark `l002` | `container-oom` + `trace-causal-propagation` (independent recurring trace ancestry) | Complete in all three paths; evidence integrity passed |

Unknown, stale, missing, or conflicting evidence fails closed. `resolved` means the investigation completed a verified diagnosis — not that the service recovered. See [the multi-causal report](docs/rca-benchmark-v23-multicausal-results.md) and [benchmark methodology](docs/rca-benchmark.md).

## Visual identity

[Brand guide, palette and usage](docs/tracecroft-brand.md) · [Website source](website/)

The geometric converging-prism **T** emblem distills branching service traces into a single luminous diamond nexus — representing verified evidence under explicit controls.

<p align="left">
  <img src="frontend/public/tracecroft-mark.svg" alt="Tracecroft AI geometric emblem" width="76" />
</p>

## Application screenshots — running local demo

Five screenshots were captured in Chromium on **22 October 2026** using the production-built Next.js frontend (four synthetic demo routes + one frozen, integrity-verified result from a disposable Kind telemetry investigation). None shows a production incident. Click to enlarge.

[![Tracecroft AI running locally, displaying two independently verified root causes with evidence links from controlled Kind telemetry](docs/images/app-multicausal-kind-running.png)](docs/images/app-multicausal-kind-running.png)

| Kubernetes RCA investigation | Distributed trace investigation |
| --- | --- |
| [![Running Kubernetes diagnosis showing confirmed root and evidence](docs/images/app-investigation-running.png)](docs/images/app-investigation-running.png) | [![Running trace diagnosis showing a verified downstream failure](docs/images/app-trace-running.png)](docs/images/app-trace-running.png) |
| **Stateful dependency investigation** | **Awareness and topology** |
| [![Running PostgreSQL stateful dependency analysis](docs/images/app-dependencies-running.png)](docs/images/app-dependencies-running.png) | [![Running awareness graph application view](docs/images/app-awareness-running.png)](docs/images/app-awareness-running.png) |

## Integrations and telemetry prerequisites

- **Kubernetes:** live state, events, UID ownership, authoritative inventory, HPA/KEDA/Karpenter signals.
- **Prometheus / Loki / Tempo (OpenTelemetry):** metrics, structured logs (`pod_uid`), and distributed traces. **Datadog** and **AWS CloudWatch** read-only adapters can replace or supplement them per cluster; see [telemetry backends](docs/adr/0001-telemetry-interface.md) and [operations guide](docs/operations.md).
- **Argo CD / GitHub:** deployment and revision correlation context (proximity alone never proves causality).
- **PostgreSQL, Redis, and Kafka analyzers:** live stateful dependency diagnosis linked via trace/telemetry identity.
- **Alertmanager / PagerDuty / Opsgenie / Datadog:** signed HMAC webhook ingestion + alert grouping; **Slack / PagerDuty / Webhook:** per-tenant encrypted notification routes with incident deep-links.

## Local quick start

Prerequisites: Git, Docker Engine/Desktop and Docker Compose. Run from the repository root:

```bash
cp .env.example .env
docker compose up --build
```

Open [the console](http://localhost:3000) (Operational Overview), `/demo` for the interactive Kubernetes demo, `/incidents` for saved investigations, `/alerts` for alert noise analysis, `/clusters` for cluster enrollment, doctor & LLM privacy settings, and `/remediation` for four-eyes remediation plans. OpenAPI docs are at [localhost:8080/docs](http://localhost:8080/docs).

> Compose uses demo adapters, PostgreSQL/pgvector, and local development credentials (`AUTH_ENABLED=false`, `LLM_ENABLED=false`). **It is not a secured production deployment.**

### Production deployment with Helm

Three Helm charts support both **Hybrid SaaS** and **Self-Hosted** topologies:

| Chart | Purpose |
| --- | --- |
| [`helm/ai-sre-rca/`](helm/ai-sre-rca/) | Control Plane (`backend`, `frontend`, optional isolated `remediator`, `/readyz`, non-root `SecurityContext`, optional `Ingress`, `HPA`, `PDB`, `ServiceMonitor`, `db-migrate` Alembic hook, `incident-retention` CronJob). |
| [`helm/tracecroft-agent/`](helm/tracecroft-agent/) | Outbound-only **read-only** cluster agent (`tc_agt_...`, read-only `ClusterRole`, zero inbound ports). |
| [`helm/tracecroft-remediator-agent/`](helm/tracecroft-remediator-agent/) | Opt-in outbound **remediator** agent (`tc_rem_...`, distinct `ServiceAccount`, namespace-scoped `deployments/scale` `Role` only; fails closed if `targetNamespaces` is empty). |

Key production configuration settings ([`.env.example`](.env.example), [operations guide](docs/operations.md)):

| Setting | Purpose |
| --- | --- |
| `DEMO_MODE=false`, `DATABASE_URL` | Production adapters and persistent PostgreSQL/pgvector (run `alembic upgrade head`). |
| `CONTROL_PLANE_ENCRYPTION_KEY` | Fernet key encrypting per-tenant BYOK LLM API keys and notification route targets at rest. |
| `AUTH_ENABLED=true`, `OIDC_ISSUER`, `OIDC_AUDIENCE` | OIDC Discovery + JWKS token verification, scoped `tc_live_...` API keys, and DB RBAC. |
| `METRICS_ENABLED`, `LOG_JSON`, `RATE_LIMIT_ENABLED` | Prometheus `/metrics`, structured JSON logs with `X-Request-ID`, and per-IP rate limiting. |
| `QUOTA_ENFORCEMENT_ENABLED` | Enforces monthly investigation, cluster, and LLM plan quotas per tenant. |
| `AGENTIC_EXECUTION_ENABLED=true`, `QUERY_BUDGET_*` | Read-only orchestrated specialist execution under strict call and wall-time budgets. |
| `LLM_ENABLED` (default `false`) | Global managed LLM toggle; tenants default to Zero-LLM or configure encrypted BYOK via `/clusters`. |

## Validation & quality gates

- **Backend unit & integration suite (`make test`):** **416 passed** covering deterministic RCA, multi-tenancy, OIDC/PKCE, outbound read-only & remediator agent gateways, pre-LLM redactor/BYOK, Alembic `0001`–`0004`, branding, i18n, and Helm hardening.
- **Validation harness (`make validate-harness`):** **17 passed**.
- **CI (`GitHub-first gate`):** `CI / backend`, `CI / backend-postgres` (real PostgreSQL + pgvector), `CI / frontend` (Next.js 16 + TypeScript), `CI / helm` (`helm lint --strict`), `CI / container-smoke`, and `CI / smoke` (Playwright/Chromium E2E).
- Historical controlled Kind & benchmark reports: [Real-World RCA Validation v1](docs/real-world-rca-validation-v1.md) · [Multi-Causal Benchmark v2.3](docs/rca-benchmark-v23-multicausal-results.md).

```bash
make test
make validate-harness
make test-docker
```

## Roadmap & limits

- **Development release candidate (`0.8.0-rc.3`):** Local and CI validations do not replace customer staging verification or formal compliance certifications.
- **Next (Phase 2):** Self-serve billing/Stripe webhooks, pluggable vector embeddings & runbook memory, expanded cloud/Kafka live failure coverage, and additional guarded remediation playbooks beyond `scale_deployment`. See [roadmap](docs/roadmap.md).

## Documentation

- [Architecture and API contracts](docs/architecture.md) · [Interactive Archify architecture](docs/archify/ai-sre-rca.html) · [Security boundaries](docs/images/security-boundaries.svg)
- [Agentic investigation](docs/agentic-investigation.md) · [Awareness Graph](docs/persistent-awareness-graph.md) · [Guarded remediation](docs/remediation.md)
- [Trace causality](docs/trace-causality.md) · [Stateful dependencies](docs/stateful-dependencies.md) · [Brand guide](docs/tracecroft-brand.md)
- [Operations](docs/operations.md) · [Release process](docs/github-first.md) · [MIT license](LICENSE)
