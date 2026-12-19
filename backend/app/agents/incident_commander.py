"""Incident Commander Band agent: orchestrates room handoffs and finalizes diagnosis."""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import Emit, PlatformMessage

from app.db.models import Incident, Investigation, Recommendation
from app.db.session import get_session_factory
from app.services.hindsight_service import HindsightService

if TYPE_CHECKING:
    from app.services.band_service import BandService, InvestigationRunContext

logger = logging.getLogger(__name__)


class IncidentCommanderAdapter(SimpleAdapter[list[dict[str, Any]]]):
    SUPPORTED_EMIT = frozenset({Emit.TOOL_CALLS, Emit.THOUGHTS})

    def __init__(self, band_service: BandService) -> None:
        super().__init__()
        self.band = band_service
        self.agent_name = "Incident Commander"

    async def on_message(
        self,
        msg: PlatformMessage,
        tools: AgentToolsProtocol,
        history: list[dict[str, Any]],
        participants_msg: str | None,
        contacts_msg: str | None,
        *,
        is_session_bootstrap: bool,
        room_id: str,
    ) -> None:
        ctx = self.band.active_runs.get(room_id)
        if ctx is None:
            logger.warning(
                "IncidentCommander received Band message for unbound room %s (active_runs=%d)",
                room_id,
                len(self.band.active_runs),
            )
            await tools.no_reply("No active investigation bound to room")
            return

        try:
            # Phase A: initial trigger before critic verdict is ready -> assign Memory + Log specialists
            if not ctx.critic_done.is_set():
                await self._start_specialist_delegation(tools, ctx)
                return

            # Phase B: final synthesis once Safety & Critic hands back verdict
            await self._finalize_investigation(tools, ctx)
        except Exception as exc:
            logger.exception("IncidentCommander failed for room %s", room_id)
            try:
                await self.band.mark_investigation_failed(
                    ctx, f"Incident Commander error: {exc}"
                )
            except Exception:
                ctx.completed_event.set()
            await tools.no_reply("IncidentCommander error handled")

    async def _start_specialist_delegation(
        self,
        tools: AgentToolsProtocol,
        ctx: InvestigationRunContext,
    ) -> None:
        ctx.commander_started.set()
        t0 = time.monotonic()
        await self.band.post_band_event_and_record(
            tools=tools,
            ctx=ctx,
            from_agent="incident_commander",
            message_type="task",
            event_type="task_start",
            content=f"Commanding investigation {ctx.incident_code}: assigning Memory Investigator and Log Analyst in parallel.",
            metadata={"incident_code": ctx.incident_code, "service": ctx.parsed_incident.service},
            ui_payload={
                "card_status": "Active",
                "progress": 25,
                "task_label": "DISPATCHING SPECIALISTS",
            },
        )

        # Handoff 1 -> Memory Investigator
        await self.band.send_band_handoff_and_record(
            tools=tools,
            ctx=ctx,
            from_agent="incident_commander",
            to_agent_role="memory_investigator",
            content=(
                f"Search Hindsight organizational memory for {ctx.incident_code} "
                f"({ctx.parsed_incident.service}): {ctx.incident_data.get('title')}"
            ),
            ui_payload={"queries": ctx.parsed_incident.expanded_queries},
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

        # Handoff 2 -> Log Analyst
        await self.band.send_band_handoff_and_record(
            tools=tools,
            ctx=ctx,
            from_agent="incident_commander",
            to_agent_role="log_analyst",
            content=(
                f"Analyze current log evidence and deployment deltas for {ctx.incident_code} "
                f"({ctx.parsed_incident.service})."
            ),
            ui_payload={"log_lines": ctx.parsed_incident.log_analysis.total_lines},
            duration_ms=int((time.monotonic() - t0) * 1000),
        )

    async def _finalize_investigation(
        self,
        tools: AgentToolsProtocol,
        ctx: InvestigationRunContext,
    ) -> None:
        t0 = time.monotonic()
        memory_findings = ctx.memory_findings or {"recalled_memories": [], "matched_records": [], "matched_codes": []}
        log_findings = ctx.log_findings or {}
        strategy = ctx.strategy_draft or {}
        verdict = ctx.critic_verdict or {}
        eval_info = verdict.get("evaluation") or {}

        match_outcome = eval_info.get("match_outcome", "none")
        confidence_score = eval_info.get("confidence_score")
        confidence_label = eval_info.get("confidence_label", "Insufficient history")
        matched_codes = memory_findings.get("matched_codes") or []
        matched_ids = [r["id"] for r in (memory_findings.get("matched_records") or [])]

        supporting_evidence = []
        if log_findings.get("evidence_summary"):
            supporting_evidence.append(
                {
                    "source": "current_logs",
                    "summary": log_findings["evidence_summary"],
                    "signals": log_findings.get("detected_signals", []),
                }
            )
        for rec in (memory_findings.get("matched_records") or [])[:4]:
            supporting_evidence.append(
                {
                    "source": rec["incident_code"],
                    "title": rec["title"],
                    "service": rec["service"],
                    "root_cause": rec["root_cause"],
                    "successful_resolution": rec["successful_resolution"],
                    "failed_fixes": rec["failed_fixes"],
                    "outcome": rec["outcome"],
                    "data_origin": rec["data_origin"],
                }
            )

        steps = strategy.get("recommended_steps") or []
        final_diagnosis = {
            "incident_code": ctx.incident_code,
            "severity": ctx.incident_data.get("severity", "high"),
            "title": ctx.incident_data.get("title"),
            "service": ctx.incident_data.get("service"),
            "likely_cause": strategy.get("likely_cause", "Unconfirmed — needs investigation"),
            "uncertainty_note": strategy.get("uncertainty_note", "Not confirmed yet."),
            "match_outcome": match_outcome,
            "confidence_score": confidence_score,
            "confidence_label": confidence_label,
            "confidence_breakdown": eval_info.get("breakdown"),
            "what_matches": eval_info.get("what_matches", []),
            "what_does_not_match": eval_info.get("what_does_not_match", []),
            "supporting_evidence": supporting_evidence,
            "recommended_investigation_steps": steps,
            "related_incidents_count": len(matched_codes),
            "matched_incident_codes": matched_codes,
            "previously_failed_approaches": strategy.get("previously_failed_approaches", []),
            "evidence_sources": {
                "hindsight_memories": len(memory_findings.get("recalled_memories") or []),
                "log_lines_analyzed": log_findings.get("total_lines", 0),
                "band_room_id": ctx.band_room_id,
            },
            "risk_flags": verdict.get("risk_flags", []),
            "requires_engineer_approval": True,
            "critic_decision": verdict.get("decision_chip", "Review Required"),
            "new_memory_added": False,
        }

        # Outcome C: immediately retain the unmatched incident as NEW knowledge in Hindsight!
        hindsight_ref: str | None = None
        if match_outcome == "none":
            session_factory = get_session_factory()
            with session_factory() as db:
                try:
                    inc_payload = {
                        **ctx.incident_data,
                        "incident_code": ctx.incident_code,
                        "status": "open",
                        "outcome": "unknown",
                        "no_prior_match": True,
                    }
                    hindsight_ref = await HindsightService().retain_incident(
                        bank_id=ctx.bank_id,
                        incident=inc_payload,
                        db=db,
                        org_id=ctx.org_id,
                    )
                    db.commit()
                    final_diagnosis["new_memory_added"] = True
                except Exception as exc:
                    logger.warning("Failed to retain no-match incident %s in Hindsight: %s", ctx.incident_code, exc)

        # Persist Investigation, Recommendations, and updated Incident
        session_factory = get_session_factory()
        with session_factory() as db:
            inv = db.query(Investigation).filter(Investigation.id == ctx.investigation_id).first()
            if inv is not None:
                inv.status = "completed"
                inv.completed_at = datetime.now(timezone.utc)
                inv.final_diagnosis = final_diagnosis
                inv.match_outcome = match_outcome
                inv.confidence_score = confidence_score
                inv.confidence_label = confidence_label
                inv.confidence_breakdown = eval_info.get("breakdown")
                inv.matched_incident_ids = matched_codes
                inv.confidence_notes = eval_info.get("notes")

            for step_obj in steps:
                rec = Recommendation(
                    org_id=ctx.org_id,
                    investigation_id=ctx.investigation_id,
                    text=str(step_obj.get("step", "")),
                    supporting_evidence=[step_obj.get("evidence_ref")] if step_obj.get("evidence_ref") else [],
                    risk_flags=verdict.get("risk_flags", []) if step_obj.get("requires_approval") else [],
                    requires_approval=bool(step_obj.get("requires_approval", True)),
                    from_memory=bool(step_obj.get("from_memory", match_outcome != "none")),
                )
                db.add(rec)

            inc = db.query(Incident).filter(Incident.id == ctx.incident_id).first()
            if inc is not None:
                inc.match_status = match_outcome
                inc.match_confidence_label = confidence_label
                inc.related_incident_ids = matched_ids
                if match_outcome == "none":
                    inc.status = "open"
                    inc.no_prior_match = True
                    if hindsight_ref:
                        inc.retained_in_hindsight = True
                        inc.hindsight_ref = hindsight_ref
                else:
                    inc.status = "investigating"
                    inc.no_prior_match = False

            db.commit()

        ctx.final_diagnosis = final_diagnosis
        duration_ms = int((time.monotonic() - t0) * 1000)

        await self.band.post_band_event_and_record(
            tools=tools,
            ctx=ctx,
            from_agent="incident_commander",
            message_type="task",
            event_type="task_complete",
            content=(
                f"Investigation complete for {ctx.incident_code}: {match_outcome.upper()} match "
                f"({confidence_label}). {final_diagnosis['likely_cause']}"
            ),
            metadata={"final_diagnosis": final_diagnosis},
            ui_payload={
                "card_status": "Completed",
                "progress": 100,
                "task_label": "DIAGNOSIS READY",
                "match_outcome": match_outcome,
                "confidence_label": confidence_label,
                "confidence_score": confidence_score,
                "new_memory_added": final_diagnosis["new_memory_added"],
                "final_diagnosis": final_diagnosis,
            },
            duration_ms=duration_ms,
        )
        ctx.completed_event.set()
        await tools.no_reply("Investigation finalized via Band task_complete event")
