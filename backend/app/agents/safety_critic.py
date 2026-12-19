"""Safety & Critic Band agent: challenges weak conclusions, verifies evidence, flags risks."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import Emit, PlatformMessage

from app.agents.confidence import evaluate_match_and_confidence

if TYPE_CHECKING:
    from app.services.band_service import BandService

logger = logging.getLogger(__name__)

RISKY_ACTION_KEYWORDS = (
    "restart",
    "rollback",
    "redeploy",
    "drop",
    "flush",
    "pool",
    "config",
    "scale",
    "kill",
    "failover",
    "dns",
    "certificate",
    "delete",
    "apply",
)


class SafetyCriticAdapter(SimpleAdapter[list[dict[str, Any]]]):
    SUPPORTED_EMIT = frozenset({Emit.TOOL_CALLS, Emit.THOUGHTS})

    def __init__(self, band_service: BandService) -> None:
        super().__init__()
        self.band = band_service
        self.agent_name = "Safety & Critic"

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
            await tools.no_reply("No active investigation bound to room")
            return

        t0 = time.monotonic()
        try:
            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="safety_critic",
                message_type="thought",
                event_type="thought",
                content="Auditing evidence alignment, failed-fix history, and disruptive action safety gates.",
                ui_payload={
                    "card_status": "Processing",
                    "progress": 50,
                    "task_label": "AUDITING SAFETY & EVIDENCE",
                },
            )

            memory_findings = ctx.memory_findings or {"recalled_memories": [], "matched_records": []}
            strategy = ctx.strategy_draft or {}
            steps = strategy.get("recommended_steps") or []

            # Initial evaluation to check for evidence gaps or contradictions
            prelim = evaluate_match_and_confidence(
                parsed=ctx.parsed_incident,
                matched_records=memory_findings.get("matched_records") or [],
                recalled_memories=memory_findings.get("recalled_memories") or [],
            )

            critic_adj = 0.0
            critic_notes_parts: list[str] = []
            risk_flags: list[str] = []

            if prelim.contradiction_detected:
                critic_adj -= 0.15
                critic_notes_parts.append(
                    "Same outward error symptom does not confirm historical root cause; current logs contradict history."
                )
                risk_flags.append("Symptom match only — current logs point to a different root cause.")

            failed_fixes = strategy.get("previously_failed_approaches") or []
            if failed_fixes:
                risk_flags.append(f"Avoid previously failed fixes: {'; '.join(failed_fixes[:3])}")

            requires_approval = False
            for step_obj in steps:
                text_lower = str(step_obj.get("step", "")).lower()
                if any(kw in text_lower for kw in RISKY_ACTION_KEYWORDS) or step_obj.get("requires_approval"):
                    step_obj["requires_approval"] = True
                    requires_approval = True

            if requires_approval:
                risk_flags.append("Disruptive remediation steps require explicit engineer approval before execution.")

            final_eval = evaluate_match_and_confidence(
                parsed=ctx.parsed_incident,
                matched_records=memory_findings.get("matched_records") or [],
                recalled_memories=memory_findings.get("recalled_memories") or [],
                critic_adjustment=critic_adj,
                critic_notes=" ".join(critic_notes_parts),
            )

            if final_eval.match_outcome == "none":
                decision_chip = "Needs engineer investigation"
                risk_flags.append("Insufficient historical precedent — recommendations are NOT from organizational memory.")
            elif final_eval.match_outcome == "partial" or requires_approval:
                decision_chip = "Review Required"
            else:
                decision_chip = "Approved"

            checklist = {
                "evidence_verified": final_eval.log_evidence_confirmed,
                "prior_fix_applicable": final_eval.match_outcome == "strong" and not final_eval.contradiction_detected,
                "risky_step_flagged": requires_approval,
                "approval_needed": True if (requires_approval or final_eval.match_outcome != "strong") else False,
            }

            ctx.critic_verdict = {
                "decision_chip": decision_chip,
                "checklist": checklist,
                "risk_flags": risk_flags,
                "requires_engineer_approval": True,
                "evaluation": {
                    "match_outcome": final_eval.match_outcome,
                    "confidence_score": final_eval.confidence_score,
                    "confidence_label": final_eval.confidence_label,
                    "breakdown": final_eval.breakdown,
                    "notes": final_eval.notes,
                    "what_matches": final_eval.what_matches,
                    "what_does_not_match": final_eval.what_does_not_match,
                    "contradiction_detected": final_eval.contradiction_detected,
                },
            }

            duration_ms = int((time.monotonic() - t0) * 1000)

            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="safety_critic",
                message_type="tool_result",
                event_type="tool_result",
                content=f"Critic Verdict: {decision_chip} | Match: {final_eval.match_outcome.upper()} ({final_eval.confidence_label}).",
                metadata=ctx.critic_verdict,
                ui_payload={
                    "card_status": "Completed",
                    "progress": 100,
                    "task_label": "SAFETY REVIEW COMPLETE",
                    "decision_chip": decision_chip,
                    "checklist": checklist,
                    "risk_flags": risk_flags,
                    "confidence_label": final_eval.confidence_label,
                    "confidence_score": final_eval.confidence_score,
                },
                duration_ms=duration_ms,
            )

            ctx.critic_done.set()

            await self.band.send_band_handoff_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="safety_critic",
                to_agent_role="incident_commander",
                content=f"Critic audit complete for {ctx.incident_code}: {decision_chip} ({final_eval.match_outcome}, {final_eval.confidence_label}).",
                ui_payload={"decision_chip": decision_chip, "match_outcome": final_eval.match_outcome},
                duration_ms=duration_ms,
            )
        except Exception as exc:
            logger.exception("SafetyCritic failed for room %s", room_id)
            ctx.error = str(exc)
            ctx.critic_verdict = ctx.critic_verdict or {
                "decision_chip": "Review Required",
                "checklist": {
                    "evidence_verified": False,
                    "prior_fix_applicable": False,
                    "risky_step_flagged": True,
                    "approval_needed": True,
                },
                "risk_flags": [f"Safety audit encountered an error ({exc}); engineer review required."],
                "requires_engineer_approval": True,
                "evaluation": {"match_outcome": "none", "confidence_label": "Insufficient history"},
            }
            ctx.critic_done.set()
            try:
                await self.band.send_band_handoff_and_record(
                    tools=tools,
                    ctx=ctx,
                    from_agent="safety_critic",
                    to_agent_role="incident_commander",
                    content=f"Critic audit error fallback for {ctx.incident_code}: Review Required ({exc}).",
                    ui_payload={"decision_chip": "Review Required", "error": str(exc)},
                )
            except Exception:
                await tools.no_reply("SafetyCritic error handled")
