"""Log Analyst Band agent: extracts technical signals and telemetry from current logs."""

from __future__ import annotations

import logging
import time
from typing import TYPE_CHECKING, Any

from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import Emit, PlatformMessage

if TYPE_CHECKING:
    from app.services.band_service import BandService

logger = logging.getLogger(__name__)


class LogAnalystAdapter(SimpleAdapter[list[dict[str, Any]]]):
    SUPPORTED_EMIT = frozenset({Emit.TOOL_CALLS, Emit.THOUGHTS})

    def __init__(self, band_service: BandService) -> None:
        super().__init__()
        self.band = band_service
        self.agent_name = "Log Analyst"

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
                from_agent="log_analyst",
                message_type="tool_call",
                event_type="tool_call",
                content="Parsing current log evidence, HTTP error distributions, and deployment deltas.",
                metadata={"function": {"name": "analyze_logs", "arguments": {"service": ctx.parsed_incident.service}}},
                ui_payload={
                    "card_status": "Processing",
                    "progress": 45,
                    "task_label": "ANALYZING LOGS",
                },
            )

            log_dict = ctx.parsed_incident.log_analysis.to_dict()
            ctx.log_findings = log_dict
            duration_ms = int((time.monotonic() - t0) * 1000)

            await self.band.post_band_event_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="log_analyst",
                message_type="tool_result",
                event_type="tool_result",
                content=log_dict["evidence_summary"],
                metadata={
                    "detected_signals": log_dict["detected_signals"],
                    "error_lines": log_dict["error_lines"],
                },
                ui_payload={
                    "card_status": "Completed",
                    "progress": 100,
                    "task_label": "LOG ANALYSIS COMPLETE",
                    "log_analysis": log_dict,
                },
                duration_ms=duration_ms,
            )

            ctx.logs_done.set()

            await self.band.send_band_handoff_and_record(
                tools=tools,
                ctx=ctx,
                from_agent="log_analyst",
                to_agent_role="resolution_strategist",
                content=f"Log telemetry for {ctx.incident_code}: {log_dict['evidence_summary']}",
                ui_payload={"detected_signals": log_dict["detected_signals"]},
                duration_ms=duration_ms,
            )
        except Exception as exc:
            logger.exception("LogAnalyst failed for room %s", room_id)
            ctx.log_findings = {"detected_signals": [], "error": str(exc)}
            ctx.logs_done.set()
            try:
                await self.band.send_band_handoff_and_record(
                    tools=tools,
                    ctx=ctx,
                    from_agent="log_analyst",
                    to_agent_role="resolution_strategist",
                    content=f"Log analysis encountered an error for {ctx.incident_code}: {exc}",
                    ui_payload={"detected_signals": [], "error": str(exc)},
                )
            except Exception:
                await tools.no_reply("LogAnalyst error handled")
