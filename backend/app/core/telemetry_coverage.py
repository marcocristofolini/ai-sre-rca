from __future__ import annotations

from app.config import Settings
from app.schemas import HypothesisStatus, InvestigationResult, TelemetryCoverage


_SOURCE_FAMILIES = {
    "kubernetes": "kubernetes",
    "karpenter": "kubernetes",
    "prometheus": "metrics",
    "datadog_metrics": "metrics",
    "cloudwatch_metrics": "metrics",
    "loki": "logs",
    "datadog_logs": "logs",
    "cloudwatch_logs": "logs",
    "tempo": "traces",
    "datadog_traces": "traces",
    "argocd": "changes",
    "github": "changes",
    "postgresql": "stateful",
    "kafka": "stateful",
    "redis": "stateful",
}


def assess_telemetry_coverage(
    result: InvestigationResult,
    *,
    settings: Settings | None = None,
) -> TelemetryCoverage:
    """Deterministically assess telemetry completeness without weakening fail-closed RCA."""
    available: set[str] = set()
    missing: list[str] = []
    hints: list[str] = []

    for ev in result.evidence:
        family = _SOURCE_FAMILIES.get(ev.source.lower())
        if family:
            available.add(family)

    if result.trace_analyses:
        available.add("traces")
    if result.stateful_dependencies:
        available.add("stateful")

    incident = result.incident
    if not incident.namespace or (not incident.pod and not incident.service and not incident.node):
        missing.append("telemetry_identity")
        hints.append(
            "Include namespace plus pod, service, or node labels in alerts for complete Kubernetes and trace correlation."
        )

    if "kubernetes" not in available and (incident.pod or incident.node):
        missing.append("kubernetes")
        hints.append(
            "Verify read-only Kubernetes API permissions (pods, events, nodes, deployments) using `python -m app.doctor`."
        )

    if "metrics" not in available:
        missing.append("metrics")
        hints.append(
            "Connect Prometheus, Datadog, or CloudWatch metrics to validate resource saturation and dependency thresholds."
        )

    if "logs" not in available:
        missing.append("logs")
        hints.append(
            "Connect Loki, Datadog Logs, or CloudWatch Logs to capture container crash and application error evidence."
        )

    trace_expected = (settings.trace_analysis_enabled if settings is not None else True) and bool(
        incident.service or incident.pod
    )
    if trace_expected and "traces" not in available:
        missing.append("traces")
        hints.append(
            "Enable OpenTelemetry traces (Tempo or Datadog APM) with service.name resource attributes for downstream causal propagation."
        )

    # Check agentic specialist failures/skips when present
    if result.agentic is not None:
        for spec in result.agentic.specialists:
            if spec.status in {"failed", "error", "degraded", "budget_exceeded"}:
                label = f"specialist:{spec.specialist}"
                if label not in missing:
                    missing.append(label)
                hints.append(
                    f"Specialist '{spec.specialist}' finished with status '{spec.status}': {spec.reason or 'check source connectivity'}."
                )

    unassessed = [
        h.id
        for h in result.hypotheses
        if h.status == HypothesisStatus.INCONCLUSIVE and h.required_checks
    ]
    if not unassessed and result.status == "inconclusive":
        unassessed = [h.id for h in result.hypotheses if h.status == HypothesisStatus.INCONCLUSIVE]

    # Mode is degraded if any core signal family or identity is missing, or a specialist degraded.
    degraded = bool(missing) or (result.status == "inconclusive" and not available)
    return TelemetryCoverage(
        mode="degraded" if degraded else "complete",
        available_sources=sorted(available),
        missing_sources=missing,
        unassessed_hypotheses=unassessed,
        onboarding_hints=list(dict.fromkeys(hints)),
    )
