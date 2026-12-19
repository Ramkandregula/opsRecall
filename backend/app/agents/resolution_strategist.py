"""Resolution Strategist Band agent: combines Memory + Log findings into remediation plan."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING, Any

from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import Emit, PlatformMessage

from app.agents.confidence import evaluate_match_and_confidence
from app.services.llm_service import LLMService

if TYPE_CHECKING:
    from app.services.band_service import BandService

logger = logging.getLogger(__name__)


def _build_deterministic_strategy(
    *,
    incident_data: dict[str, Any],
    memory_findings: dict[str, Any],
    log_findings: dict[str, Any],
    eval_preview: Any,
) -> dict[str, Any]:
    matched_records = memory_findings.get("matched_records") or []
    signals = log_findings.get("detected_signals") or []
    failed_fixes: list[str] = []
    for rec in matched_records:
        for ff in rec.get("failed_fixes") or []:
            if ff not in failed_fixes:
                failed_fixes.append(ff)

    steps: list[dict[str, Any]] = []
    if eval_preview.match_outcome == "strong" and matched_records:
        top = matched_records[0]
        likely_cause = top.get("root_cause") or f"Matches pattern observed in {top['incident_code']}"
        uncertainty_note = (
            f"Likely cause aligns with {top['incident_code']} ({', '.join(eval_preview.what_matches)}), "
            "not a confirmed root cause until engineer verifies live telemetry."
        )
        steps.append(
            {
                "step": f"Verify current telemetry matches {top['incident_code']} root cause: {likely_cause}",
                "from_memory": True,
                "requires_approval": False,
                "evidence_ref": top["incident_code"],
            }
        )
        if top.get("successful_resolution"):
            steps.append(
                {
                    "step": f"Apply verified resolution pattern from {top['incident_code']}: {top['successful_resolution']}",
                    "from_memory": True,
                    "requires_approval": True,
                    "evidence_ref": top["incident_code"],
                }
            )
    elif eval_preview.match_outcome == "partial" and matched_records:
        top = matched_records[0]
        if eval_preview.contradiction_detected:
            likely_cause = (
                f"Current logs show [{', '.join(s.replace('_', ' ') for s in signals)}] rather than "
                f"the historical root cause in {top['incident_code']} ({top.get('root_cause')})."
            )
        else:
            likely_cause = (
                f"Symptoms resemble {top['incident_code']}, but root cause is not confirmed by current logs."
            )
        uncertainty_note = (
            f"Related, not confirmed ({top['incident_code']}). "
            + "; ".join(eval_preview.what_does_not_match or ["Verify discriminating signals before applying prior fix."])
        )
        steps.append(
            {
                "step": f"Run targeted diagnostic checks to distinguish current signals ({', '.join(signals) or 'unclassified'}) from {top['incident_code']} ({top.get('root_cause')}).",
                "from_memory": True,
                "requires_approval": False,
                "evidence_ref": top["incident_code"],
            }
        )
        steps.append(
            {
                "step": "Do NOT blindly apply the historical fix until diagnostics confirm the same underlying bottleneck.",
                "from_memory": True,
                "requires_approval": True,
                "evidence_ref": top["incident_code"],
            }
        )
    else:
        sig_label = ", ".join(s.replace("_", " ") for s in signals) if signals else "reported error symptoms"
        likely_cause = f"Unconfirmed root cause — active investigation required around {sig_label} on {incident_data.get('service')}."
        uncertainty_note = "Insufficient organizational history: no sufficiently similar prior incident matched in Hindsight."
        steps = [
            {
                "step": f"Inspect live logs and service metrics for {incident_data.get('service')} focusing on {sig_label}. (Not from organizational memory)",
                "from_memory": False,
                "requires_approval": False,
                "evidence_ref": None,
            },
            {
                "step": "Review recent configuration, dependency, or infrastructure changes preceding the incident timestamp. (Not from organizational memory)",
                "from_memory": False,
                "requires_approval": False,
                "evidence_ref": None,
            },
            {
                "step": "Prepare safe rollback or traffic-isolation mitigation pending engineer verification. (Not from organizational memory)",
                "from_memory": False,
                "requires_approval": True,
                "evidence_ref": None,
            },
        ]

    return {
        "likely_cause": likely_cause,
        "uncertainty_note": uncertainty_note,
        "recommended_steps": steps,
        "previously_failed_approaches": failed_fixes,
        "llm_enhanced": False,
    }


class ResolutionStrategistAdapter(SimpleAdapter[list[dict[str, Any]]]):
    SUPPORTED_EMIT = frozenset({Emit.TOOL_CALLS, Emit.THOUGHTS})

    def __init__(self, band_service: BandService) -> None:
        super().__init__()
        self.band = band_service
        self.agent_name = "Resolution Strategist"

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

        async with ctx._strategist_lock:
            if ctx._strategist_triggered:
                await tools.no_reply("Strategist already triggered for this room")
                return
            if not (ctx.memory_done.is_set() and ctx.logs_done.is_set()):
                await tools.no_reply("Waiting for sibling specialist to complete before drafting strategy")
                return
            ctx._strategist_triggered = True

        t0 = time.monotonic()
        try:

            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="resolution_strategist",
                message_type="thought",
                event_type="thought",
                content="Combining Hindsight memory findings with Log Analyst telemetry to draft remediation plan.",
                ui_payload={
                    "card_status": "Composing",
                    "progress": 40,
                    "task_label": "DRAFTING STRATEGY",
                    "draft_version": "Draft v1",
                },
            )

            memory_findings = ctx.memory_findings or {"recalled_memories": [], "matched_records": []}
            log_findings = ctx.log_findings or {"detected_signals": []}
            eval_preview = evaluate_match_and_confidence(
                parsed=ctx.parsed_incident,
                matched_records=memory_findings.get("matched_records") or [],
                recalled_memories=memory_findings.get("recalled_memories") or [],
            )

            draft = _build_deterministic_strategy(
                incident_data=ctx.incident_data,
                memory_findings=memory_findings,
                log_findings=log_findings,
                eval_preview=eval_preview,
            )

            llm = LLMService(timeout=6.0, max_retries=0)
            if llm.is_configured:
                try:
                    prompt = (
                        f"Current Incident: {ctx.incident_data.get('title')} | Service: {ctx.incident_data.get('service')}\n"
                        f"Description: {ctx.incident_data.get('description')}\n"
                        f"Log Signals: {log_findings.get('detected_signals')}\n"
                        f"Log Summary: {log_findings.get('evidence_summary')}\n"
                        f"Preliminary Match Outcome: {eval_preview.match_outcome} ({eval_preview.notes})\n"
                        f"Matched Historical Incidents: {memory_findings.get('matched_records', [])[:3]}\n"
                        "Return strict JSON with keys: likely_cause (str), uncertainty_note (str), "
                        "recommended_steps (list of {step, from_memory, requires_approval, evidence_ref}). "
                        "Rules: if match_outcome is 'none', every step MUST have from_memory=false and end with '(Not from organizational memory)'. "
                        "If match_outcome is 'partial' or logs contradict history, do NOT prescribe the old fix as confirmed; prescribe diagnostic verification first. "
                        "The uncertainty_note MUST explicitly state that the root cause is not confirmed yet."
                    )
                    llm_json = await llm.complete_json(
                        "You are OpsRecall Resolution Strategist. Never fabricate organizational memory.",
                        prompt,
                    )
                    if isinstance(llm_json.get("recommended_steps"), list) and llm_json.get("likely_cause"):
                        draft["likely_cause"] = str(llm_json["likely_cause"])
                        note_text = str(llm_json.get("uncertainty_note") or draft["uncertainty_note"])
                        if "not" not in note_text.lower():
                            note_text = f"{note_text.rstrip('.')} — root cause is not confirmed yet."
                        draft["uncertainty_note"] = note_text
                        draft["recommended_steps"] = llm_json["recommended_steps"]
                        draft["llm_enhanced"] = True
                except Exception as exc:
                    logger.warning("LLM strategy synthesis failed, keeping deterministic evidence synthesis: %s", exc)

            ctx.strategy_draft = draft
            duration_ms = int((time.monotonic() - t0) * 1000)

            draft_markdown = (
                f"Likely Cause: {draft['likely_cause']}\n"
                f"Note: {draft['uncertainty_note']}\n\n"
                + "\n".join(f"- {s['step']}" for s in draft["recommended_steps"])
            )

            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="resolution_strategist",
                message_type="tool_result",
                event_type="tool_result",
                content=f"Drafted remediation plan ({len(draft['recommended_steps'])} steps).",
                metadata={"draft": draft},
                ui_payload={
                    "card_status": "Completed",
                    "progress": 100,
                    "task_label": "PLAN COMPOSED",
                    "draft_version": "Draft v2" if draft.get("llm_enhanced") else "Draft v1",
                    "draft_text": draft_markdown,
                    "draft": draft,
                },
                duration_ms=duration_ms,
            )

            ctx.strategy_done.set()

            await self.band.send_band_handoff_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="resolution_strategist",
                to_agent_role="safety_critic",
                content=f"Draft plan ready for safety & evidence verification on {ctx.incident_code}: {draft['likely_cause']}",
                ui_payload={"step_count": len(draft["recommended_steps"])},
                duration_ms=duration_ms,
            )
        except Exception as exc:
            logger.exception("ResolutionStrategist failed for room %s", room_id)
            ctx.error = str(exc)
            ctx.strategy_draft = ctx.strategy_draft or {
                "likely_cause": f"Unconfirmed root cause on {ctx.incident_data.get('service')}",
                "uncertainty_note": "Strategy synthesis encountered an error; root cause is not confirmed yet.",
                "recommended_steps": [],
                "previously_failed_approaches": [],
                "llm_enhanced": False,
            }
            ctx.strategy_done.set()
            try:
                await self.band.send_band_handoff_and_record(
                    tools=tools,
                    ctx=ctx,
                    from_agent="resolution_strategist",
                    to_agent_role="safety_critic",
                    content=f"Fallback strategy draft ready for safety review on {ctx.incident_code} after synthesis error: {exc}",
                    ui_payload={"error": str(exc)},
                )
            except Exception:
                await tools.no_reply("ResolutionStrategist error handled")
