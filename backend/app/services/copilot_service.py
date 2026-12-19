"""Scoped AI Incident Copilot with fresh Hindsight recall, citation validation, and honesty guards."""

from __future__ import annotations

import re
import uuid
from typing import Any

from sqlalchemy import asc
from sqlalchemy.orm import Session

from app.db.models import CopilotMessage, Incident, Investigation, Organization
from app.services.hindsight_service import HindsightService, HindsightUnavailableError
from app.services.incident_parser import parse_incident
from app.services.llm_service import LLMNotConfiguredError, LLMService

INC_CITE_RE = re.compile(r"\b(INC-\d{3,5})\b", re.IGNORECASE)

OUT_OF_SCOPE_PATTERNS = (
    "weather",
    "stock price",
    "recipe",
    "cook",
    "movie",
    "sports",
    "football",
    "cricket",
    "poem",
    "joke",
    "horoscope",
    "politics",
    "election",
    "celebrity",
    "homework",
    "travel itinerary",
    "restaurant",
)

IN_SCOPE_TERMS = (
    "incident",
    "inc-",
    "log",
    "error",
    "503",
    "502",
    "504",
    "500",
    "401",
    "403",
    "429",
    "deploy",
    "rollback",
    "database",
    "postgres",
    "mysql",
    "pool",
    "memory",
    "hindsight",
    "band",
    "agent",
    "root cause",
    "fix",
    "restart",
    "outage",
    "latency",
    "timeout",
    "service",
    "payment",
    "auth",
    "certificate",
    "tls",
    "ssl",
    "dns",
    "network",
    "queue",
    "kafka",
    "redis",
    "cache",
    "disk",
    "cpu",
    "oom",
    "postmortem",
    "confidence",
    "match",
    "pattern",
    "remediation",
    "happening",
    "history",
    "learn",
    "check",
    "safe",
    "server",
    "kubernetes",
    "pod",
)

GENERAL_KNOWLEDGE_HINTS = (
    "what is ",
    "how do i ",
    "how to ",
    "explain ",
    "define ",
    "best practice",
    "in general",
)


def is_in_scope_question(message: str, has_incident_context: bool) -> bool:
    lower = message.strip().lower()
    if any(p in lower for p in OUT_OF_SCOPE_PATTERNS) and not any(t in lower for t in IN_SCOPE_TERMS):
        return False
    if any(t in lower for t in IN_SCOPE_TERMS):
        return True
    if has_incident_context and any(w in lower for w in ("why", "what", "how", "should", "did", "when", "can")):
        return True
    return False


def validate_and_strip_citations(
    text: str,
    valid_codes: set[str],
) -> tuple[str, list[str]]:
    """Strip any INC-XXX citations that did NOT come from recalled results or org DB."""
    cited: list[str] = []

    def _replace(match: re.Match[str]) -> str:
        code = match.group(1).upper()
        if code in valid_codes:
            if code not in cited:
                cited.append(code)
            return code
        return "[unverified-reference-removed]"

    cleaned = INC_CITE_RE.sub(_replace, text)
    return cleaned, cited


async def handle_copilot_chat(
    db: Session,
    org: Organization,
    *,
    message: str,
    incident_id: str | None = None,
    conversation_id: str | None = None,
) -> dict[str, Any]:
    conv_id = conversation_id or f"conv-{uuid.uuid4().hex[:12]}"

    inc: Incident | None = None
    latest_inv: Investigation | None = None
    if incident_id:
        inc = (
            db.query(Incident)
            .filter(
                Incident.org_id == org.id,
                (Incident.id == incident_id) | (Incident.incident_code == incident_id),
            )
            .first()
        )
        if inc is not None:
            latest_inv = (
                db.query(Investigation)
                .filter(Investigation.incident_id == inc.id, Investigation.org_id == org.id)
                .order_by(Investigation.started_at.desc())
                .first()
            )

    # Persist user message first
    db.add(
        CopilotMessage(
            conversation_id=conv_id,
            org_id=org.id,
            incident_id=inc.id if inc else None,
            role="user",
            content=message,
            cited_incidents=[],
            answer_source=None,
            recalled_count=0,
        )
    )
    db.flush()

    # 1. Scope check before any recall
    if not is_in_scope_question(message, has_incident_context=(inc is not None)):
        reply = "I can help with incidents, logs, deployments and your team's incident history."
        db.add(
            CopilotMessage(
                conversation_id=conv_id,
                org_id=org.id,
                incident_id=inc.id if inc else None,
                role="assistant",
                content=reply,
                cited_incidents=[],
                answer_source="out_of_scope",
                recalled_count=0,
                confidence_label=None,
            )
        )
        db.commit()
        return {
            "conversation_id": conv_id,
            "answer": reply,
            "cited_incidents": [],
            "answer_source": "out_of_scope",
            "confidence_label": None,
            "recalled_count": 0,
        }

    # 2. Load recent chat turns (last 10)
    history_rows = (
        db.query(CopilotMessage)
        .filter(CopilotMessage.conversation_id == conv_id, CopilotMessage.org_id == org.id)
        .order_by(asc(CopilotMessage.created_at))
        .all()
    )[-10:]

    # 3. Fresh Hindsight recall on EVERY in-scope question (expand with current incident context)
    queries = [message]
    if inc is not None:
        parsed = parse_incident(
            title=inc.title,
            description=inc.description,
            service=inc.service,
            log_evidence=inc.log_evidence,
            error_messages=inc.error_messages or [],
            deployment_changes=inc.deployment_changes or [],
            aliases=inc.aliases or [],
        )
        queries.extend(parsed.expanded_queries[:3])
        queries.append(f"{inc.service} {message}")

    explicit_codes = [c.upper() for c in INC_CITE_RE.findall(message)]
    if explicit_codes:
        queries.append(f"Incident {' '.join(explicit_codes)} root cause resolution failed fixes")

    recalled_items = []
    hindsight_error = None
    try:
        recalled_items = await HindsightService().recall_queries(
            bank_id=org.hindsight_bank_id,
            queries=queries,
            db=db,
            org_id=org.id,
            budget="mid",
            max_tokens=2048,
        )
    except HindsightUnavailableError as exc:
        hindsight_error = str(exc)

    # Valid incident codes = actually recalled codes OR explicitly loaded current/DB incidents
    recalled_codes = {
        m.source_incident_code.upper()
        for m in recalled_items
        if m.source_incident_code
    }
    for m in recalled_items:
        for found in INC_CITE_RE.findall(m.text):
            recalled_codes.add(found.upper())

    # If user explicitly named INC-xxx and it exists in org DB, load it too
    db_explicit_rows = []
    if explicit_codes:
        db_explicit_rows = (
            db.query(Incident)
            .filter(Incident.org_id == org.id, Incident.incident_code.in_(explicit_codes))
            .all()
        )

    all_org_codes = {r[0].upper() for r in db.query(Incident.incident_code).filter(Incident.org_id == org.id).all()}
    valid_citable_codes = (recalled_codes & all_org_codes) | {r.incident_code.upper() for r in db_explicit_rows}
    if inc is not None:
        valid_citable_codes.add(inc.incident_code.upper())

    # Build grounded evidence bundle, prioritizing recalled items matching user question keywords
    q_words = {w for w in re.findall(r"[a-z0-9]{4,}", message.lower()) if w not in {"what", "when", "where", "which", "with", "this", "that", "have", "were", "work", "before"}}
    prioritized_memories = sorted(
        recalled_items,
        key=lambda m: (
            -sum(1 for w in q_words if w in m.text.lower()),
            m.rank,
        ),
    )
    memory_snippets = [
        f"[{m.source_incident_code or 'MEMORY'}] {m.text[:600]}"
        for m in prioritized_memories[:10]
    ]
    for r in db_explicit_rows:
        if r.incident_code.upper() not in recalled_codes:
            memory_snippets.append(
                f"[{r.incident_code}] Service={r.service} | Title={r.title} | RootCause={r.root_cause} | "
                f"FailedFixes={r.failed_fixes} | Resolution={r.successful_resolution} | Outcome={r.outcome}"
            )

    current_context_str = "None"
    if inc is not None:
        current_context_str = (
            f"Current Incident: {inc.incident_code} | Title: {inc.title} | Service: {inc.service} | "
            f"Status: {inc.status} | Match: {inc.match_status} ({inc.match_confidence_label})\n"
            f"Logs: {(inc.log_evidence or 'None')[:800]}\n"
            f"Deployment Changes: {inc.deployment_changes or []}\n"
            f"Latest Investigation Diagnosis: {latest_inv.final_diagnosis if latest_inv else 'Not investigated yet'}"
        )

    is_general_devops = any(h in message.lower() for h in GENERAL_KNOWLEDGE_HINTS) and not recalled_items and not explicit_codes

    # Determine answer_source cleanly
    if is_general_devops:
        answer_source = "general_knowledge"
    elif recalled_items and inc is not None:
        answer_source = "mixed"
    elif recalled_items or db_explicit_rows:
        answer_source = "memory"
    elif inc is not None:
        answer_source = "current_logs"
    else:
        answer_source = "memory"

    # Generate response via LLM if configured, else honest evidence-based fallback
    llm = LLMService()
    if llm.is_configured:
        system_prompt = (
            "You are OpsRecall Incident Copilot. Answer strictly using the provided evidence.\n"
            "Rules:\n"
            "1. Cite exact incident IDs (e.g., INC-001) ONLY from the provided recalled memories/context.\n"
            "2. NEVER invent incidents, logs, or root causes.\n"
            "3. Say 'not confirmed' when current evidence is weak or logs do not confirm.\n"
            "4. If no relevant organizational memory was recalled for an organization-specific question, explicitly say 'no record in memory'.\n"
            "5. If answering from general engineering/DevOps knowledge rather than organizational memory, explicitly start or label that part with: 'General knowledge, not from organizational memory:'.\n"
            "6. Note that engineer approval is required before executing risky remediation steps."
        )
        turns_text = "\n".join(f"{t.role.upper()}: {t.content}" for t in history_rows[-6:])
        user_prompt = (
            f"Conversation history:\n{turns_text}\n\n"
            f"Current Incident Context:\n{current_context_str}\n\n"
            f"Recalled Organizational Memories ({len(recalled_items)} items):\n"
            + ("\n---\n".join(memory_snippets) if memory_snippets else "NO RELEVANT MEMORIES RECALLED")
            + f"\n\nEngineer Question: {message}"
        )
        try:
            raw_answer = await llm.complete(system_prompt, user_prompt, max_tokens=900)
        except Exception as exc:
            raw_answer = f"LLM reasoning unavailable ({exc}). Recalled {len(recalled_items)} memory items."
    else:
        # Honest deterministic summary when no LLM_API_KEY is configured
        if is_general_devops:
            raw_answer = (
                "General knowledge, not from organizational memory: "
                "Check resource saturation metrics, recent configuration diffs, and verify rollback readiness before applying disruptive changes. "
                "(Configure LLM_API_KEY for full conversational synthesis.)"
            )
        elif not memory_snippets and inc is None:
            raw_answer = (
                "There is no record in memory matching that query in organizational memory"
                + (f" (Hindsight notice: {hindsight_error})." if hindsight_error else ".")
            )
        elif not memory_snippets and inc is not None:
            raw_answer = (
                f"No record in memory matched prior incidents for {inc.incident_code}. "
                f"Based only on current logs for {inc.service}: {inc.log_evidence[:300] if inc.log_evidence else inc.description}. "
                "Root cause is not confirmed yet; engineer investigation and approval are required."
            )
        else:
            raw_answer = (
                f"Based on {len(recalled_items)} recalled organizational memories ({', '.join(sorted(valid_citable_codes)[:4])}):\n"
                + "\n".join(f"- {s[:240]}" for s in memory_snippets[:3])
                + "\nNote: Verify current logs match before applying prior fixes; engineer approval is required for disruptive actions."
            )

    cleaned_answer, cited = validate_and_strip_citations(raw_answer, valid_citable_codes)
    if answer_source == "general_knowledge" and "general knowledge, not from organizational memory" not in cleaned_answer.lower():
        cleaned_answer = f"General knowledge, not from organizational memory: {cleaned_answer}"

    conf_label = latest_inv.confidence_label if latest_inv else ("Medium" if recalled_items else "Insufficient history")

    db.add(
        CopilotMessage(
            conversation_id=conv_id,
            org_id=org.id,
            incident_id=inc.id if inc else None,
            role="assistant",
            content=cleaned_answer,
            cited_incidents=cited,
            answer_source=answer_source,
            recalled_count=len(recalled_items),
            confidence_label=conf_label,
        )
    )
    db.commit()

    return {
        "conversation_id": conv_id,
        "answer": cleaned_answer,
        "cited_incidents": cited,
        "answer_source": answer_source,
        "confidence_label": conf_label,
        "recalled_count": len(recalled_items),
        "hindsight_error": hindsight_error,
    }
