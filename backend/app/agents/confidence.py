"""Transparent confidence scoring and Strong / Partial / No Match classification."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.config import get_settings
from app.services.incident_parser import ParsedIncident

# Map root-cause concepts to expected log signals so we verify whether current logs support historical cause
CAUSE_TO_SIGNALS: dict[str, set[str]] = {
    "connection_pool": {"connection_pool_exhaustion", "db_connection_timeout"},
    "database_latency": {"db_latency_or_lock", "db_connection_timeout"},
    "network": {"network_connectivity"},
    "auth_token": {"auth_token_failure"},
    "deployment": {"deployment_regression"},
    "queue": {"queue_backlog"},
    "memory_cpu": {"memory_cpu_saturation"},
    "disk": {"disk_exhaustion"},
    "ssl_tls": {"ssl_certificate_expiry"},
    "cache": {"cache_failure"},
    "gateway_routing": {"network_connectivity", "deployment_regression"},
}


def infer_cause_categories(text: str) -> set[str]:
    lower = (text or "").lower()
    cats: set[str] = set()
    if any(k in lower for k in ("connection pool", "pool exhaustion", "max_connections", "pgbouncer", "hikari")):
        cats.add("connection_pool")
    if any(k in lower for k in ("slow query", "deadlock", "lock wait", "query latency", "index")):
        cats.add("database_latency")
    if any(k in lower for k in ("network", "dns", "no route", "bgp", "vpc", "packet loss", "nat gateway", "unreachable")):
        cats.add("network")
    if any(k in lower for k in ("signing key", "jwt", "token", "jwks", "oauth", "401", "ssh", "auth")):
        cats.add("auth_token")
    if any(k in lower for k in ("dependency", "release", "rollback", "version", "crashloop", "migration", "helm", "secret", "manifest")):
        cats.add("deployment")
    if any(k in lower for k in ("queue", "kafka", "rabbitmq", "sqs", "consumer lag", "worker", "delayed")):
        cats.add("queue")
    if any(k in lower for k in ("memory", "oom", "heap", "cpu", "throttl", "gc ")):
        cats.add("memory_cpu")
    if any(k in lower for k in ("disk", "enospc", "no space", "inode", "volume")):
        cats.add("disk")
    if any(k in lower for k in ("certificate", "ssl", "tls", "x509", "expired")):
        cats.add("ssl_tls")
    if any(k in lower for k in ("redis", "memcached", "cache")):
        cats.add("cache")
    if any(k in lower for k in ("envoy", "virtualhost", "ingress", "route rewrite", "prefix rewrite", "upstream port")):
        cats.add("gateway_routing")
    return cats


def _tokenize(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9_]+", (text or "").lower())
        if len(tok) > 2 and tok not in {"the", "and", "for", "with", "from", "that", "this", "was", "are"}
    }


@dataclass
class ConfidenceEvaluation:
    match_outcome: str  # strong | partial | none
    confidence_score: float | None
    confidence_label: str  # High | Medium | Low | Insufficient history
    breakdown: dict[str, Any]
    notes: str
    log_evidence_confirmed: bool
    what_matches: list[str] = field(default_factory=list)
    what_does_not_match: list[str] = field(default_factory=list)
    contradiction_detected: bool = False


def evaluate_match_and_confidence(
    *,
    parsed: ParsedIncident,
    matched_records: list[dict[str, Any]],
    recalled_memories: list[dict[str, Any]],
    critic_adjustment: float = 0.0,
    critic_notes: str = "",
) -> ConfidenceEvaluation:
    """Compute a transparent, evidence-backed confidence score and match outcome (A/B/C)."""
    settings = get_settings()

    if not recalled_memories and not matched_records:
        return ConfidenceEvaluation(
            match_outcome="none",
            confidence_score=None,
            confidence_label="Insufficient history",
            breakdown={
                "retrieval_strength": 0.0,
                "symptom_error_overlap": 0.0,
                "log_evidence_alignment": 0.0,
                "context_alignment": 0.0,
                "pattern_support": 0.0,
                "contradiction_penalty": 0.0,
                "critic_adjustment": 0.0,
                "hindsight_score_provided": False,
                "formula_note": "No sufficiently similar historical incidents found in Hindsight.",
            },
            notes="No sufficiently similar historical incident found in organizational memory.",
            log_evidence_confirmed=False,
            what_matches=[],
            what_does_not_match=["No historical incident in organizational memory matched the current failure signature."],
            contradiction_detected=False,
        )

    # Top recalled memory & corresponding structured incident record (if matched)
    top_mem = recalled_memories[0] if recalled_memories else {}
    top_score = top_mem.get("score")
    hindsight_score_provided = top_score is not None

    # 1. Retrieval strength (max 0.25)
    if hindsight_score_provided:
        # Hindsight reranker/final scores are typically [0, 1] (or positive floats)
        norm_score = max(0.0, min(1.0, float(top_score)))
        retrieval_strength = round(norm_score * 0.25, 4)
    else:
        # Rank presence only when Hindsight did not emit a numeric score
        matched_q_count = len(top_mem.get("matched_queries") or [])
        rank_factor = min(1.0, 0.5 + 0.15 * matched_q_count) if recalled_memories else 0.0
        retrieval_strength = round(rank_factor * 0.20, 4)

    # Evaluate best matched incident record (or memory text directly if record absent)
    best_record = matched_records[0] if matched_records else {}
    current_tokens = _tokenize(
        " ".join(
            [
                parsed.title,
                parsed.service,
                " ".join(parsed.service_aliases),
                " ".join(parsed.error_codes),
                " ".join(parsed.symptoms),
                " ".join(parsed.log_analysis.detected_signals),
            ]
        )
    )
    hist_text = " ".join(
        [
            str(best_record.get("title", "")),
            str(best_record.get("service", "")),
            " ".join(best_record.get("aliases") or []),
            str(best_record.get("description", "")),
            " ".join(best_record.get("error_messages") or []),
            str(best_record.get("root_cause", "")),
            str(top_mem.get("text", "")),
        ]
    )
    hist_tokens = _tokenize(hist_text)

    # 2. Symptom / error / service overlap (max 0.25)
    what_matches: list[str] = []
    what_does_not_match: list[str] = []

    hist_service = str(best_record.get("service", "")).lower()
    hist_aliases = [str(a).lower() for a in (best_record.get("aliases") or [])]
    curr_services = {parsed.service.lower()} | {a.lower() for a in parsed.service_aliases}
    service_match = bool(
        hist_service
        and (
            hist_service in curr_services
            or any(hist_service in cs or cs in hist_service for cs in curr_services)
            or any(ha in curr_services for ha in hist_aliases)
        )
    )
    if service_match:
        what_matches.append(f"Affected service matches ({best_record.get('service', parsed.service)})")
    elif hist_service:
        what_does_not_match.append(
            f"Different service: current is '{parsed.service}', historical record was '{best_record.get('service')}'"
        )

    overlap_tokens = current_tokens & hist_tokens
    union_tokens = current_tokens | hist_tokens
    token_jaccard = (len(overlap_tokens) / len(union_tokens)) if union_tokens else 0.0

    hist_codes = {
        c.upper()
        for c in re.findall(
            r"\b(400|401|403|404|408|429|500|502|503|504|OOMKilled|ENOSPC|ECONNREFUSED|ETIMEDOUT|NXDOMAIN)\b",
            hist_text,
            re.IGNORECASE,
        )
    }
    curr_codes = {c.upper() for c in parsed.error_codes}
    code_overlap = bool(curr_codes & hist_codes)
    if code_overlap:
        what_matches.append(f"Shared error code(s): {', '.join(sorted(curr_codes & hist_codes))}")

    symptom_score_raw = (0.45 if service_match else 0.0) + (0.30 if code_overlap else 0.0) + min(0.25, token_jaccard * 1.4)
    symptom_error_overlap = round(min(1.0, symptom_score_raw) * 0.25, 4)

    # 3. Log-evidence alignment (max 0.25) and contradiction detection
    curr_signals = set(parsed.log_analysis.detected_signals)
    hist_cause_text = f"{best_record.get('root_cause', '')} {best_record.get('description', '')} {top_mem.get('text', '')}"
    hist_cause_cats = infer_cause_categories(str(best_record.get("root_cause") or top_mem.get("text") or ""))
    expected_signals: set[str] = set()
    for cat in hist_cause_cats:
        expected_signals |= CAUSE_TO_SIGNALS.get(cat, set())

    # Filter out generic HTTP status signal when checking specific root-cause log confirmation
    specific_curr_signals = curr_signals - {"http_503_unavailable"}
    log_evidence_confirmed = False
    contradiction_detected = False
    log_evidence_alignment = 0.0
    contradiction_penalty = 0.0

    if expected_signals and specific_curr_signals:
        if expected_signals & specific_curr_signals:
            log_evidence_confirmed = True
            log_evidence_alignment = 0.25
            matched_sigs = ", ".join(s.replace("_", " ") for s in sorted(expected_signals & specific_curr_signals))
            what_matches.append(f"Current logs confirm expected root-cause signals: {matched_sigs}")
        else:
            # Same error symptom (e.g. 503) but current logs point to a DIFFERENT cause!
            contradiction_detected = True
            contradiction_penalty = -0.25
            curr_sig_str = ", ".join(s.replace("_", " ") for s in sorted(specific_curr_signals))
            exp_sig_str = ", ".join(s.replace("_", " ") for s in sorted(expected_signals))
            what_does_not_match.append(
                f"Root cause mismatch: historical incident pointed to [{exp_sig_str}], "
                f"but current logs indicate [{curr_sig_str}]"
            )
    elif expected_signals and not specific_curr_signals:
        # Logs lacked specific root-cause indicators to confirm history
        log_evidence_alignment = 0.05
        exp_sig_str = ", ".join(s.replace("_", " ") for s in sorted(expected_signals))
        what_does_not_match.append(
            f"Current logs do not yet confirm [{exp_sig_str}]; additional diagnostic verification required"
        )
    elif specific_curr_signals & set(best_record.get("pattern_tags") or []):
        log_evidence_confirmed = True
        log_evidence_alignment = 0.20
    else:
        # Very sparse logs or generic memory
        log_evidence_alignment = 0.08 if curr_signals else 0.0

    # 4. Context / trigger alignment (max 0.10)
    hist_changes = " ".join(str(c) for c in (best_record.get("deployment_changes") or []))
    curr_changes = " ".join(parsed.trigger_hints)
    context_alignment = 0.0
    if hist_changes and curr_changes:
        chg_overlap = _tokenize(hist_changes) & _tokenize(curr_changes)
        if chg_overlap:
            context_alignment = 0.10
            what_matches.append("Similar deployment/config trigger context")
        else:
            context_alignment = 0.04
    elif best_record.get("deployment_changes") and parsed.trigger_hints:
        context_alignment = 0.05

    # 5. Pattern support (max 0.15)
    support_count = max(len(matched_records), len(recalled_memories))
    pattern_support = round(min(1.0, support_count / 3.0) * 0.15, 4)

    # Failed-fix penalty note
    failed_fixes = best_record.get("failed_fixes") or []
    if failed_fixes and contradiction_penalty == 0.0:
        contradiction_penalty = -0.05

    raw_total = (
        retrieval_strength
        + symptom_error_overlap
        + log_evidence_alignment
        + context_alignment
        + pattern_support
        + contradiction_penalty
        + critic_adjustment
    )
    composite_score = round(max(0.0, min(1.0, raw_total)), 3)

    # Guard against weak noise matching into partial when overlap & retrieval are minimal
    if not service_match and not code_overlap and token_jaccard < 0.08 and (not hindsight_score_provided or float(top_score) < 0.35):
        return ConfidenceEvaluation(
            match_outcome="none",
            confidence_score=None,
            confidence_label="Insufficient history",
            breakdown={
                "retrieval_strength": retrieval_strength,
                "symptom_error_overlap": symptom_error_overlap,
                "log_evidence_alignment": log_evidence_alignment,
                "context_alignment": context_alignment,
                "pattern_support": pattern_support,
                "contradiction_penalty": contradiction_penalty,
                "critic_adjustment": critic_adjustment,
                "hindsight_score_provided": hindsight_score_provided,
                "composite_raw": composite_score,
            },
            notes="Recalled candidates did not share enough service, error, or log evidence to qualify as a match.",
            log_evidence_confirmed=False,
            what_matches=what_matches,
            what_does_not_match=what_does_not_match or ["Low symptom and service overlap with recalled memories."],
            contradiction_detected=contradiction_detected,
        )

    # Classify A (strong), B (partial), or C (none)
    if composite_score >= settings.match_strong and log_evidence_confirmed and not contradiction_detected:
        match_outcome = "strong"
        confidence_label = "High" if composite_score >= 0.80 else "Medium"
        notes = "Historical symptoms and current log evidence align; verification still recommended before disruptive fixes."
    elif composite_score >= settings.match_partial or service_match or code_overlap:
        match_outcome = "partial"
        confidence_label = "Medium" if composite_score >= 0.55 else "Low"
        if composite_score >= settings.match_strong and not log_evidence_confirmed:
            notes = (
                "Downgraded from Strong to Partial match because current log evidence did not conclusively "
                "confirm the historical root cause."
            )
        elif contradiction_detected:
            notes = (
                "Partial match only: similar outward symptoms, but current logs point away from the historical root cause."
            )
        else:
            notes = "Related historical incident(s) found, but current evidence only partially aligns."
    else:
        match_outcome = "none"
        confidence_label = "Insufficient history"
        composite_score_out: float | None = None
        return ConfidenceEvaluation(
            match_outcome=match_outcome,
            confidence_score=composite_score_out,
            confidence_label=confidence_label,
            breakdown={
                "retrieval_strength": retrieval_strength,
                "symptom_error_overlap": symptom_error_overlap,
                "log_evidence_alignment": log_evidence_alignment,
                "context_alignment": context_alignment,
                "pattern_support": pattern_support,
                "contradiction_penalty": contradiction_penalty,
                "critic_adjustment": critic_adjustment,
                "hindsight_score_provided": hindsight_score_provided,
            },
            notes="Match score below MATCH_PARTIAL threshold; treated as no prior match.",
            log_evidence_confirmed=False,
            what_matches=what_matches,
            what_does_not_match=what_does_not_match,
            contradiction_detected=contradiction_detected,
        )

    if critic_notes:
        notes = f"{notes} Critic note: {critic_notes}"

    return ConfidenceEvaluation(
        match_outcome=match_outcome,
        confidence_score=composite_score,
        confidence_label=confidence_label,
        breakdown={
            "retrieval_strength": retrieval_strength,
            "symptom_error_overlap": symptom_error_overlap,
            "log_evidence_alignment": log_evidence_alignment,
            "context_alignment": context_alignment,
            "pattern_support": pattern_support,
            "contradiction_penalty": contradiction_penalty,
            "critic_adjustment": critic_adjustment,
            "hindsight_score_provided": hindsight_score_provided,
            "thresholds": {"strong": settings.match_strong, "partial": settings.match_partial},
        },
        notes=notes,
        log_evidence_confirmed=log_evidence_confirmed,
        what_matches=what_matches,
        what_does_not_match=what_does_not_match,
        contradiction_detected=contradiction_detected,
    )
