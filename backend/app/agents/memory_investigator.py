"""Memory Investigator Band agent: retrieves historical experiences from Hindsight."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import TYPE_CHECKING, Any

from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import Emit, PlatformMessage

from app.db.models import Incident, RetrievedMemory
from app.db.session import get_session_factory
from app.services.hindsight_service import HindsightService, HindsightUnavailableError

if TYPE_CHECKING:
    from app.services.band_service import BandService

logger = logging.getLogger(__name__)
INC_CODE_RE = re.compile(r"\bINC-\d{3,5}\b", re.IGNORECASE)


def _incident_to_record_dict(inc: Incident) -> dict[str, Any]:
    return {
        "id": inc.id,
        "incident_code": inc.incident_code,
        "title": inc.title,
        "description": inc.description,
        "severity": inc.severity,
        "status": inc.status,
        "service": inc.service,
        "aliases": inc.aliases or [],
        "error_messages": inc.error_messages or [],
        "deployment_changes": inc.deployment_changes or [],
        "root_cause": inc.root_cause,
        "investigation_steps": inc.investigation_steps or [],
        "failed_fixes": inc.failed_fixes or [],
        "successful_resolution": inc.successful_resolution,
        "outcome": inc.outcome,
        "pattern_tags": inc.pattern_tags or [],
        "data_origin": inc.data_origin,
        "verification_status": inc.verification_status,
        "source_url": inc.source_url,
    }


class MemoryInvestigatorAdapter(SimpleAdapter[list[dict[str, Any]]]):
    SUPPORTED_EMIT = frozenset({Emit.TOOL_CALLS, Emit.THOUGHTS})

    def __init__(self, band_service: BandService) -> None:
        super().__init__()
        self.band = band_service
        self.agent_name = "Memory Investigator"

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
            queries = (ctx.parsed_incident.expanded_queries or [])[:3]
            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="memory_investigator",
                message_type="tool_call",
                event_type="tool_call",
                content=f"Searching Hindsight bank '{ctx.bank_id}' with {len(queries)} expanded queries.",
                metadata={"function": {"name": "hindsight_recall", "arguments": {"queries": queries}}},
                ui_payload={
                    "card_status": "Processing",
                    "progress": 35,
                    "task_label": "SEARCHING MEMORY",
                    "queries": queries,
                },
            )

            hindsight = HindsightService(timeout=25.0)
            session_factory = get_session_factory()
            with session_factory() as db:
                recalled_items = await hindsight.recall_queries(
                    bank_id=ctx.bank_id,
                    queries=queries,
                    db=db,
                    org_id=ctx.org_id,
                    budget="low",
                    max_tokens=1536,
                    include_entities=False,
                )

                # Resolve recalled items back to structured DB incidents (scoped by org_id)
                recalled_codes: list[str] = []
                serialized_memories: list[dict[str, Any]] = []
                for item in recalled_items:
                    code = item.source_incident_code
                    if not code:
                        m = INC_CODE_RE.search(item.text)
                        if m:
                            code = m.group(0).upper()
                    if code and code not in recalled_codes:
                        recalled_codes.append(code)

                    rm = RetrievedMemory(
                        org_id=ctx.org_id,
                        investigation_id=ctx.investigation_id,
                        memory_text=item.text,
                        source_incident_code=code,
                        rank=item.rank,
                        score=item.score,
                        hindsight_ref=item.document_id or item.id,
                    )
                    db.add(rm)
                    serialized_memories.append(
                        {
                            "id": item.id,
                            "text": item.text,
                            "source_incident_code": code,
                            "rank": item.rank,
                            "score": item.score,
                            "scores_detail": item.scores_detail,
                            "matched_queries": item.matched_queries,
                            "entities": item.entities,
                            "tags": item.tags,
                            "metadata": item.metadata,
                        }
                    )

                matched_records: list[dict[str, Any]] = []
                if recalled_codes:
                    rows = (
                        db.query(Incident)
                        .filter(
                            Incident.org_id == ctx.org_id,
                            Incident.incident_code.in_(recalled_codes),
                        )
                        .all()
                    )
                    by_code = {r.incident_code: r for r in rows}
                    for code in recalled_codes:
                        if code in by_code and by_code[code].id != ctx.incident_id:
                            matched_records.append(_incident_to_record_dict(by_code[code]))

                reflect_summary = ""
                db.commit()

            duration_ms = int((time.monotonic() - t0) * 1000)
            ctx.memory_findings = {
                "recalled_memories": serialized_memories,
                "matched_records": matched_records,
                "matched_codes": [r["incident_code"] for r in matched_records],
                "reflect_summary": reflect_summary,
                "queries_executed": queries,
            }

            if matched_records:
                result_summary = (
                    f"Retrieved {len(serialized_memories)} memory items across {len(matched_records)} historical "
                    f"incidents ({', '.join(r['incident_code'] for r in matched_records[:4])})."
                )
            else:
                result_summary = "No sufficiently similar historical incident found in organizational memory."

            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="memory_investigator",
                message_type="tool_result",
                event_type="tool_result",
                content=result_summary,
                metadata={"matched_codes": ctx.memory_findings["matched_codes"], "count": len(serialized_memories)},
                ui_payload={
                    "card_status": "Completed",
                    "progress": 100,
                    "task_label": "MEMORY RECALL COMPLETE",
                    "memories_scanned": len(serialized_memories),
                    "matched_incidents": [
                        {
                            "incident_code": r["incident_code"],
                            "title": r["title"],
                            "service": r["service"],
                            "root_cause": r["root_cause"],
                            "failed_fixes": r["failed_fixes"],
                            "outcome": r["outcome"],
                        }
                        for r in matched_records[:5]
                    ],
                },
                duration_ms=duration_ms,
            )

            ctx.memory_done.set()

            await self.band.send_band_handoff_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="memory_investigator",
                to_agent_role="resolution_strategist",
                content=f"Memory findings for {ctx.incident_code}: {result_summary}",
                ui_payload={"matched_codes": ctx.memory_findings["matched_codes"]},
                duration_ms=duration_ms,
            )
        except Exception as exc:
            logger.exception("MemoryInvestigator failed for room %s", room_id)
            ctx.error = str(exc)
            ctx.memory_findings = {"recalled_memories": [], "matched_records": [], "matched_codes": [], "error": str(exc)}
            duration_ms = int((time.monotonic() - t0) * 1000)
            try:
                await self.band.post_band_event_and_record(
                    tools=tools,
                    ctx=ctx,
                    from_agent="memory_investigator",
                    message_type="error",
                    event_type="error",
                    content=f"Memory recall error: {exc}",
                    ui_payload={"card_status": "Error", "progress": 100, "task_label": "MEMORY ERROR"},
                    duration_ms=duration_ms,
                )
            except Exception:
                logger.warning("Failed to post MemoryInvestigator error event for %s", room_id)
            ctx.memory_done.set()
            try:
                await self.band.send_band_handoff_and_record(
                    tools=tools,
                    ctx=ctx,
                    from_agent="memory_investigator",
                    to_agent_role="resolution_strategist",
                    content=f"Memory recall unavailable for {ctx.incident_code}: {exc}. Proceed with current logs only.",
                    ui_payload={"matched_codes": [], "error": str(exc)},
                    duration_ms=duration_ms,
                )
            except Exception:
                await tools.no_reply("MemoryInvestigator error handled")
