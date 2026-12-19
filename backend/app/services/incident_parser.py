"""Structured incident parser and multi-query expansion for Hindsight recall."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.log_parser import LogAnalysisResult, analyze_logs

SERVICE_ALIAS_GROUPS: list[list[str]] = [
    ["payment api", "payment gateway", "payments", "checkout-api", "billing-api", "stripe-proxy"],
    ["authentication", "auth service", "identity", "login", "oauth", "sso", "token service"],
    ["database", "postgres", "postgresql", "rds", "primary db", "aurora", "mysql"],
    ["deployment", "ci/cd", "release pipeline", "kubernetes", "k8s", "argocd", "rollout"],
    ["notification", "notifications", "email worker", "push service", "messaging", "webhook worker"],
    ["api gateway", "ingress", "nginx", "envoy", "load balancer", "edge proxy"],
    ["cache", "redis", "memcached", "session store"],
    ["search", "elasticsearch", "opensearch", "indexing"],
    ["storage", "s3", "object store", "disk", "volume"],
    ["dns", "networking", "vpc", "service mesh", "coredns"],
]

SYNONYM_HINTS: dict[str, list[str]] = {
    "503": ["503", "service unavailable", "gateway down", "upstream unavailable"],
    "502": ["502", "bad gateway", "upstream reset"],
    "504": ["504", "gateway timeout", "request timeout"],
    "401": ["401", "unauthorized", "token invalid", "authentication failure"],
    "timeout": ["timeout", "high latency", "slow response", "hang"],
    "pool": ["connection pool exhausted", "too many connections", "max_connections"],
    "oom": ["out of memory", "oomkilled", "memory exhaustion", "heap"],
    "disk": ["disk full", "no space left on device", "enospc"],
    "cert": ["ssl certificate expired", "tls handshake failure", "x509"],
    "queue": ["queue backlog", "message delay", "consumer lag"],
    "network": ["network unreachable", "dns failure", "packet loss", "no route to host"],
}


@dataclass
class ParsedIncident:
    title: str
    service: str
    service_aliases: list[str]
    symptoms: list[str]
    error_codes: list[str]
    trigger_hints: list[str]
    log_analysis: LogAnalysisResult
    expanded_queries: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "service": self.service,
            "service_aliases": self.service_aliases,
            "symptoms": self.symptoms,
            "error_codes": self.error_codes,
            "trigger_hints": self.trigger_hints,
            "detected_log_signals": self.log_analysis.detected_signals,
            "expanded_queries": self.expanded_queries,
        }


def resolve_service_aliases(service: str) -> list[str]:
    norm = service.strip().lower()
    for group in SERVICE_ALIAS_GROUPS:
        if any(norm == item or norm in item or item in norm for item in group):
            return [a for a in group if a.lower() != norm]
    return []


def extract_error_codes(text: str) -> list[str]:
    codes = set(re.findall(r"\b(400|401|403|404|408|429|500|502|503|504|OOMKilled|ENOSPC|ECONNREFUSED|ETIMEDOUT|NXDOMAIN)\b", text, re.IGNORECASE))
    return sorted({c.upper() if not c.isdigit() else c for c in codes})


def parse_incident(
    *,
    title: str,
    description: str,
    service: str,
    log_evidence: str | None = None,
    error_messages: list[str] | None = None,
    deployment_changes: list[str] | None = None,
    aliases: list[str] | None = None,
) -> ParsedIncident:
    """Extract structured signals and expand into multiple Hindsight recall queries."""
    log_res = analyze_logs(log_evidence, error_messages=error_messages, deployment_changes=deployment_changes)
    combined_text = " ".join(
        [title or "", description or "", service or "", log_evidence or "", " ".join(error_messages or [])]
    )
    error_codes = extract_error_codes(combined_text)
    svc_aliases = sorted(set(resolve_service_aliases(service) + (aliases or [])))

    symptoms: list[str] = []
    lower_all = combined_text.lower()
    for key, hints in SYNONYM_HINTS.items():
        if key in lower_all or any(h in lower_all for h in hints):
            symptoms.extend(hints[:2])
    symptoms = list(dict.fromkeys(symptoms))

    trigger_hints: list[str] = []
    if deployment_changes:
        trigger_hints.extend(deployment_changes)
    for kw in ("deploy", "deployment", "config", "release", "rollback", "upgrade", "migration", "rotation", "scaling"):
        if kw in lower_all and kw not in trigger_hints:
            trigger_hints.append(kw)

    # Multi-query expansion (Section 8B #3)
    queries: list[str] = []
    # 1. Raw semantic summary
    queries.append(f"{service} {title}: {description[:300]}")
    # 2. Service + error codes + aliases
    alias_snippet = f" ({', '.join(svc_aliases[:3])})" if svc_aliases else ""
    err_snippet = " ".join(error_codes) if error_codes else " ".join(symptoms[:3])
    queries.append(f"Historical incidents for {service}{alias_snippet} with {err_snippet}".strip())
    # 3. Log signal hypotheses
    if log_res.detected_signals:
        sig_words = " ".join(s.replace("_", " ") for s in log_res.detected_signals[:4])
        queries.append(f"Root cause and resolution for {sig_words} in {service}")
    # 4. Trigger / deployment change hypothesis
    if trigger_hints:
        queries.append(f"Incidents triggered by {' '.join(trigger_hints[:3])} on {service}")
    # 5. Failed fixes / warning check query
    queries.append(f"Failed fixes and lessons learned for {service} {err_snippet}".strip())

    dedup_queries = list(dict.fromkeys(q.strip() for q in queries if q.strip()))

    return ParsedIncident(
        title=title,
        service=service,
        service_aliases=svc_aliases,
        symptoms=symptoms,
        error_codes=error_codes,
        trigger_hints=trigger_hints,
        log_analysis=log_res,
        expanded_queries=dedup_queries,
    )
