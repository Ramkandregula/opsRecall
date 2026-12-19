"""Band AI multi-agent collaboration layer: rooms, registrations, mentions, events, and live stream."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from band.agent import Agent
from band.client.rest import (
    DEFAULT_REQUEST_OPTIONS,
    AsyncRestClient,
    ChatEventRequest,
    ChatMessageRequest,
    ChatMessageRequestMentionsItem,
    ChatRoomRequest,
    ParticipantRequest,
)
from band.core.protocols import AgentToolsProtocol
from band.core.simple_adapter import SimpleAdapter
from band.core.types import ConflictPolicy
from band.platform.posting import post_event, post_message
from band.runtime.agentconfig import AgentConfig
from band_rest.human_api_chats.types.create_my_chat_room_request_chat import (
    CreateMyChatRoomRequestChat,
)
from band_rest.types.agent_register_request import AgentRegisterRequest
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import AgentEvent, Incident, Investigation
from app.db.session import get_session_factory
from app.services.incident_parser import ParsedIncident

logger = logging.getLogger(__name__)


class BandUnavailableError(RuntimeError):
    """Raised when Band AI credentials are missing or the Band platform is unreachable."""


@dataclass(frozen=True)
class BandAgentSpec:
    role: str
    display_name: str
    description: str
    accent_color: str


BAND_AGENT_SPECS: dict[str, BandAgentSpec] = {
    "incident_commander": BandAgentSpec(
        role="incident_commander",
        display_name="Incident Commander",
        description="Coordinates incident rooms, delegates specialist analysis, and synthesizes final diagnosis.",
        accent_color="purple",
    ),
    "memory_investigator": BandAgentSpec(
        role="memory_investigator",
        display_name="Memory Investigator",
        description="Queries Hindsight organizational memory to surface historical incidents, fixes, and failed attempts.",
        accent_color="green",
    ),
    "log_analyst": BandAgentSpec(
        role="log_analyst",
        display_name="Log Analyst",
        description="Analyzes raw production logs, error distributions, and recent deployment changes.",
        accent_color="yellow",
    ),
    "resolution_strategist": BandAgentSpec(
        role="resolution_strategist",
        display_name="Resolution Strategist",
        description="Combines Memory Investigator and Log Analyst findings into an evidence-backed remediation plan.",
        accent_color="blue",
    ),
    "safety_critic": BandAgentSpec(
        role="safety_critic",
        display_name="Safety & Critic",
        description="Challenges weak assumptions, validates evidence alignment, flags risks, and enforces approval gates.",
        accent_color="orange",
    ),
}


@dataclass
class AgentCredentials:
    role: str
    display_name: str
    agent_id: str
    api_key: str
    handle: str | None = None


@dataclass
class InvestigationRunContext:
    """Shared execution context keyed by Band room ID for one investigation."""

    investigation_id: str
    incident_id: str
    incident_code: str
    org_id: str
    bank_id: str
    band_room_id: str
    incident_data: dict[str, Any]
    parsed_incident: ParsedIncident
    previous_status: str = "active"
    started_monotonic: float = field(default_factory=time.monotonic)

    # Inter-agent Band outputs captured as each agent completes its Band turn
    memory_findings: dict[str, Any] | None = None
    log_findings: dict[str, Any] | None = None
    strategy_draft: dict[str, Any] | None = None
    critic_verdict: dict[str, Any] | None = None
    final_diagnosis: dict[str, Any] | None = None
    error: str | None = None

    commander_started: asyncio.Event = field(default_factory=asyncio.Event)
    memory_done: asyncio.Event = field(default_factory=asyncio.Event)
    logs_done: asyncio.Event = field(default_factory=asyncio.Event)
    strategy_done: asyncio.Event = field(default_factory=asyncio.Event)
    critic_done: asyncio.Event = field(default_factory=asyncio.Event)
    completed_event: asyncio.Event = field(default_factory=asyncio.Event)
    _strategist_triggered: bool = False
    _strategist_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


class BandEventBus:
    """In-process pub/sub fanning out persisted Band AgentEvents to live SSE/WebSocket clients."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    def subscribe(self, investigation_id: str) -> asyncio.Queue[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=256)
        self._subscribers[investigation_id].append(q)
        return q

    def unsubscribe(self, investigation_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(investigation_id, [])
        if queue in subs:
            subs.remove(queue)
        if not subs and investigation_id in self._subscribers:
            self._subscribers.pop(investigation_id, None)

    async def publish(self, investigation_id: str, event_dict: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(investigation_id, [])):
            try:
                q.put_nowait(event_dict)
            except asyncio.QueueFull:
                logger.warning("Dropping live SSE/WS event for investigation %s (slow consumer)", investigation_id)


def serialize_agent_event(evt: AgentEvent) -> dict[str, Any]:
    return {
        "id": evt.id,
        "investigation_id": evt.investigation_id,
        "from_agent": evt.from_agent,
        "to_agent": evt.to_agent,
        "event_type": evt.event_type,
        "payload": evt.payload,
        "band_event_id": evt.band_event_id,
        "duration_ms": evt.duration_ms,
        "created_at": evt.created_at.isoformat() if evt.created_at else datetime.now(timezone.utc).isoformat(),
    }


_ROLE_ENV_KEYS: dict[str, tuple[str, str]] = {
    "incident_commander": ("BAND_COMMANDER_AGENT_ID", "BAND_COMMANDER_API_KEY"),
    "memory_investigator": ("BAND_MEMORY_AGENT_ID", "BAND_MEMORY_API_KEY"),
    "log_analyst": ("BAND_LOG_AGENT_ID", "BAND_LOG_API_KEY"),
    "resolution_strategist": ("BAND_STRATEGIST_AGENT_ID", "BAND_STRATEGIST_API_KEY"),
    "safety_critic": ("BAND_CRITIC_AGENT_ID", "BAND_CRITIC_API_KEY"),
}


class BandService:
    """Manages Band agent registrations, live WebSocket Agent runtimes, rooms, and Band event persistence."""

    def __init__(self) -> None:
        self.event_bus = BandEventBus()
        self.credentials: dict[str, AgentCredentials] = {}
        self.agents: dict[str, Agent] = {}
        self.adapters: dict[str, SimpleAdapter] = {}
        self.active_runs: dict[str, InvestigationRunContext] = {}  # band_room_id -> ctx
        self._watchdog_tasks: set[asyncio.Task[None]] = set()
        self._started = False

    @staticmethod
    def _is_agent_connected(agent: Agent) -> bool:
        if not getattr(agent, "is_running", False):
            return False
        runtime = getattr(agent, "_runtime", None)
        link = getattr(runtime, "_link", None) if runtime is not None else None
        if link is not None and not getattr(link, "is_connected", True):
            return False
        return True

    @staticmethod
    async def _wait_for_room_subscription(agent: Agent, room_id: str, *, timeout: float = 2.5) -> None:
        runtime = getattr(agent, "_runtime", None)
        link = getattr(runtime, "_link", None) if runtime is not None else None
        checker = getattr(link, "is_room_subscribed", None) if link is not None else None
        if not callable(checker):
            return
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if checker(room_id):
                    return
            except Exception:
                return
            await asyncio.sleep(0.05)

    def load_credentials_from_settings(self) -> dict[str, AgentCredentials]:
        settings = get_settings()
        creds: dict[str, AgentCredentials] = {}
        for role, (id_key, secret_key) in _ROLE_ENV_KEYS.items():
            aid = getattr(settings, id_key.lower(), "")
            key = getattr(settings, secret_key.lower(), "")
            if aid and key:
                spec = BAND_AGENT_SPECS[role]
                creds[role] = AgentCredentials(
                    role=role,
                    display_name=spec.display_name,
                    agent_id=aid,
                    api_key=key,
                )
        self.credentials = creds
        return creds

    @staticmethod
    def _persist_credentials_to_env(new_creds: dict[str, AgentCredentials]) -> None:
        """Persist newly registered Band agent credentials into .env so one-time keys survive restarts."""
        if not new_creds:
            return
        updates: dict[str, str] = {}
        for role, cred in new_creds.items():
            pair = _ROLE_ENV_KEYS.get(role)
            if not pair:
                continue
            updates[pair[0]] = cred.agent_id
            updates[pair[1]] = cred.api_key
            os.environ[pair[0]] = cred.agent_id
            os.environ[pair[1]] = cred.api_key
        if not updates:
            return

        for candidate in (Path(".env"), Path("../.env")):
            if not candidate.is_file():
                continue
            lines = candidate.read_text(encoding="utf-8").splitlines()
            seen: set[str] = set()
            out_lines: list[str] = []
            for line in lines:
                stripped = line.strip()
                if "=" in line and not stripped.startswith("#"):
                    key = line.split("=", 1)[0].strip()
                    if key in updates:
                        out_lines.append(f"{key}={updates[key]}")
                        seen.add(key)
                        continue
                out_lines.append(line)
            for key, val in updates.items():
                if key not in seen:
                    out_lines.append(f"{key}={val}")
            candidate.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
            get_settings.cache_clear()
            break

    async def register_missing_agents(self) -> dict[str, AgentCredentials]:
        """Register any missing OpsRecall Band agents using BAND_USER_API_KEY."""
        settings = get_settings()
        self.load_credentials_from_settings()
        if len(self.credentials) == 5:
            return self.credentials
        if not settings.band_user_api_key:
            raise BandUnavailableError(
                "Band agent credentials are not fully configured and BAND_USER_API_KEY is missing. "
                "Set all 5 BAND_*_AGENT_ID/API_KEY values or BAND_USER_API_KEY in .env."
            )

        human_rest = AsyncRestClient(
            api_key=settings.band_user_api_key,
            base_url=settings.band_rest_url,
        )
        try:
            existing_resp = await human_rest.human_api_agents.list_my_agents(
                limit=100,
                request_options=DEFAULT_REQUEST_OPTIONS,
            )
            existing_by_name = {
                a.name: a for a in (getattr(existing_resp, "data", None) or [])
            }
            newly_registered: dict[str, AgentCredentials] = {}
            for role, spec in BAND_AGENT_SPECS.items():
                if role in self.credentials:
                    continue
                if spec.display_name in existing_by_name:
                    # Existing agent found, but API key is only shown once at creation.
                    existing_agent = existing_by_name[spec.display_name]
                    raise BandUnavailableError(
                        f"Band agent '{spec.display_name}' (id={existing_agent.id}) already exists on Band, "
                        "but its API key is not set in environment variables. Supply its BAND_*_API_KEY or delete it on Band to re-register."
                    )
                reg = await human_rest.human_api_agents.register_my_agent(
                    agent=AgentRegisterRequest(
                        name=spec.display_name,
                        description=spec.description,
                    ),
                    request_options=DEFAULT_REQUEST_OPTIONS,
                )
                cred = AgentCredentials(
                    role=role,
                    display_name=spec.display_name,
                    agent_id=reg.data.agent.id,
                    api_key=reg.data.credentials.api_key,
                )
                self.credentials[role] = cred
                newly_registered[role] = cred
                logger.warning(
                    "Registered Band agent '%s': id=%s",
                    spec.display_name,
                    cred.agent_id,
                )
            self._persist_credentials_to_env(newly_registered)
        finally:
            await human_rest._client_wrapper.httpx_client.httpx_client.aclose()
        return self.credentials

    def attach_adapters(self, adapters: dict[str, SimpleAdapter]) -> None:
        self.adapters = adapters

    async def start_agents(self) -> None:
        """Connect all 5 OpsRecall agents to Band via WebSocket."""
        settings = get_settings()
        self.load_credentials_from_settings()
        if len(self.credentials) < 5:
            if settings.band_user_api_key:
                try:
                    await self.register_missing_agents()
                except Exception as exc:
                    logger.warning("Band auto-registration incomplete: %s", exc)
                    return
            else:
                logger.info("Band credentials not configured; agents will stay offline until configured.")
                return

        if not self.adapters:
            logger.warning("No Band adapters attached yet; skipping agent start.")
            return

        for role, adapter in self.adapters.items():
            cred = self.credentials.get(role)
            if not cred:
                continue
            if role in self.agents and self.agents[role].is_running:
                continue
            agent = Agent.create(
                adapter=adapter,
                agent_id=cred.agent_id,
                api_key=cred.api_key,
                ws_url=settings.band_ws_url,
                rest_url=settings.band_rest_url,
                config=AgentConfig(conflict_policy=ConflictPolicy.SUPERSEDE),
            )
            await agent.start()
            self.agents[role] = agent
        self._started = len(self.agents) == 5

    async def stop_agents(self) -> None:
        for task in list(self._watchdog_tasks):
            task.cancel()
        self._watchdog_tasks.clear()
        for role, agent in list(self.agents.items()):
            try:
                if agent.is_running:
                    await agent.stop()
            except Exception as exc:
                logger.warning("Error stopping Band agent %s: %s", role, exc)
        self.agents.clear()
        self._started = False

    async def check_health(self) -> dict[str, Any]:
        settings = get_settings()
        self.load_credentials_from_settings()
        configured = len(self.credentials) == 5 or bool(settings.band_user_api_key)
        online_roles = [role for role, ag in self.agents.items() if self._is_agent_connected(ag)]

        rest_reachable = False
        error: str | None = None
        if self.credentials:
            first_cred = next(iter(self.credentials.values()))
            client = AsyncRestClient(api_key=first_cred.api_key, base_url=settings.band_rest_url)
            try:
                await asyncio.wait_for(
                    client.agent_api_identity.get_agent_me(request_options=DEFAULT_REQUEST_OPTIONS),
                    timeout=5.0,
                )
                rest_reachable = True
            except Exception as exc:
                error = str(exc)
            finally:
                await client._client_wrapper.httpx_client.httpx_client.aclose()
        elif settings.band_user_api_key:
            client = AsyncRestClient(api_key=settings.band_user_api_key, base_url=settings.band_rest_url)
            try:
                await asyncio.wait_for(
                    client.human_api_agents.list_my_agents(limit=1, request_options=DEFAULT_REQUEST_OPTIONS),
                    timeout=5.0,
                )
                rest_reachable = True
            except Exception as exc:
                error = str(exc)
            finally:
                await client._client_wrapper.httpx_client.httpx_client.aclose()
        else:
            error = "Band credentials not configured"

        return {
            "configured": configured,
            "connected": rest_reachable and len(online_roles) == 5,
            "rest_reachable": rest_reachable,
            "rest_url": settings.band_rest_url,
            "ws_url": settings.band_ws_url,
            "agents_online": online_roles,
            "agents_online_count": len(online_roles),
            "error": error,
        }

    async def record_event(
        self,
        *,
        investigation_id: str,
        org_id: str,
        from_agent: str,
        to_agent: str | None,
        event_type: str,
        payload: dict[str, Any],
        band_event_id: str | None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        """Persist a real Band event to PostgreSQL and broadcast it to live UI streams."""
        session_factory = get_session_factory()
        with session_factory() as db:
            evt = AgentEvent(
                org_id=org_id,
                investigation_id=investigation_id,
                from_agent=from_agent,
                to_agent=to_agent,
                event_type=event_type,
                payload=payload,
                band_event_id=band_event_id,
                duration_ms=duration_ms,
            )
            db.add(evt)
            db.commit()
            db.refresh(evt)
            serialized = serialize_agent_event(evt)

        await self.event_bus.publish(investigation_id, serialized)
        return serialized

    async def post_band_event_and_record(
        self,
        *,
        tools: AgentToolsProtocol,
        ctx: InvestigationRunContext,
        from_agent: str,
        message_type: str,
        event_type: str,
        content: str,
        metadata: dict[str, Any] | None = None,
        ui_payload: dict[str, Any] | None = None,
        duration_ms: int | None = None,
        to_agent: str | None = None,
    ) -> dict[str, Any]:
        """Emit an event on Band via AgentToolsProtocol and record its real band_event_id."""
        resp = await tools.send_event(
            content=content,
            message_type=message_type,
            metadata=metadata or {},
        )
        band_event_id = str(getattr(resp, "id", "")) or None
        payload = {
            "content": content,
            "metadata": metadata or {},
            **(ui_payload or {}),
        }
        return await self.record_event(
            investigation_id=ctx.investigation_id,
            org_id=ctx.org_id,
            from_agent=from_agent,
            to_agent=to_agent,
            event_type=event_type,
            payload=payload,
            band_event_id=band_event_id,
            duration_ms=duration_ms,
        )

    async def send_band_handoff_and_record(
        self,
        *,
        tools: AgentToolsProtocol,
        ctx: InvestigationRunContext,
        from_agent: str,
        to_agent_role: str,
        content: str,
        ui_payload: dict[str, Any] | None = None,
        duration_ms: int | None = None,
    ) -> dict[str, Any]:
        """Send a real Band @mention handoff message to a sibling specialist and persist the Band receipt."""
        target_cred = self.credentials.get(to_agent_role)
        target_spec = BAND_AGENT_SPECS[to_agent_role]
        try:
            await tools.get_participants()
        except Exception:
            pass
        mentions_arg: list[dict[str, str]] | list[str]
        if target_cred and target_cred.handle:
            mentions_arg = [{"id": target_cred.agent_id, "handle": target_cred.handle}]
        elif target_cred:
            mentions_arg = [target_cred.agent_id]
        else:
            mentions_arg = [target_spec.display_name]

        mention_text = f"@{target_spec.display_name} {content}"
        resp = await tools.send_message(content=mention_text, mentions=mentions_arg)
        band_event_id = str(getattr(resp, "id", "")) or None
        payload = {
            "content": mention_text,
            "target_role": to_agent_role,
            "target_name": target_spec.display_name,
            **(ui_payload or {}),
        }
        return await self.record_event(
            investigation_id=ctx.investigation_id,
            org_id=ctx.org_id,
            from_agent=from_agent,
            to_agent=to_agent_role,
            event_type="handoff",
            payload=payload,
            band_event_id=band_event_id,
            duration_ms=duration_ms,
        )

    async def mark_investigation_failed(
        self,
        ctx: InvestigationRunContext,
        reason: str,
        *,
        task_label: str = "INVESTIGATION FAILED",
    ) -> None:
        """Persist investigation failure state, restore incident status, and broadcast an error event."""
        ctx.error = reason
        session_factory = get_session_factory()
        with session_factory() as db:
            inv = db.query(Investigation).filter(Investigation.id == ctx.investigation_id).first()
            if inv is not None and inv.status not in ("completed", "failed"):
                inv.status = "failed"
                inv.completed_at = datetime.now(timezone.utc)
                inv.confidence_notes = reason[:1500]
            inc = db.query(Incident).filter(Incident.id == ctx.incident_id).first()
            if inc is not None and inc.status == "investigating":
                inc.status = ctx.previous_status
            db.commit()

        await self.record_event(
            investigation_id=ctx.investigation_id,
            org_id=ctx.org_id,
            from_agent="system",
            to_agent="incident_commander",
            event_type="error",
            payload={
                "content": reason,
                "card_status": "Error",
                "progress": 100,
                "task_label": task_label,
                "band_room_id": ctx.band_room_id,
            },
            band_event_id=ctx.band_room_id or None,
            duration_ms=int((time.monotonic() - ctx.started_monotonic) * 1000),
        )
        ctx.completed_event.set()

    def _spawn_startup_watchdog(self, ctx: InvestigationRunContext, *, timeout_seconds: float = 18.0) -> None:
        async def _watch() -> None:
            try:
                await asyncio.wait_for(ctx.commander_started.wait(), timeout=timeout_seconds)
                return
            except asyncio.TimeoutError:
                pass
            if ctx.completed_event.is_set() or ctx.commander_started.is_set():
                return
            disconnected = [
                role for role, ag in self.agents.items() if not self._is_agent_connected(ag)
            ]
            if disconnected:
                reason = (
                    f"Band WebSocket disconnected for {', '.join(disconnected)}. "
                    "Ensure no other OpsRecall backend instance is sharing the same BAND_*_API_KEY credentials, then retry."
                )
            else:
                reason = (
                    f"Incident Commander did not start within {int(timeout_seconds)}s for Band room {ctx.band_room_id}. "
                    "If another machine or backend process is connected with the same Band agent keys, stop it and retry."
                )
            logger.warning("Startup watchdog failing investigation %s: %s", ctx.investigation_id, reason)
            try:
                await self.mark_investigation_failed(
                    ctx,
                    reason,
                    task_label="BAND HANDOFF TIMEOUT",
                )
            except Exception:
                logger.exception("Startup watchdog failed while recording error for %s", ctx.investigation_id)

        task = asyncio.create_task(_watch(), name=f"watchdog-{ctx.investigation_id}")
        self._watchdog_tasks.add(task)
        task.add_done_callback(self._watchdog_tasks.discard)

    async def _prepare_room_context(
        self,
        *,
        ctx: InvestigationRunContext,
        db: Session,
        room_id: str,
        initial_prompt: str,
    ) -> None:
        """Bind room context, persist running state, wait for Commander subscription, and record init event."""
        ctx.band_room_id = room_id
        self.active_runs[room_id] = ctx

        inv = db.query(Investigation).filter(Investigation.id == ctx.investigation_id).first()
        if inv is not None:
            inv.band_room_id = room_id
            inv.status = "running"
            db.commit()

        await self._wait_for_room_subscription(
            self.agents["incident_commander"], room_id, timeout=2.5
        )

        await self.record_event(
            investigation_id=ctx.investigation_id,
            org_id=ctx.org_id,
            from_agent="system",
            to_agent="incident_commander",
            event_type="task_start",
            payload={
                "band_room_id": room_id,
                "content": initial_prompt,
                "card_status": "Active",
                "progress": 10,
                "task_label": "ROOM INITIALIZED",
            },
            band_event_id=room_id,
            duration_ms=0,
        )

    async def create_room_and_launch(
        self,
        *,
        ctx: InvestigationRunContext,
        db: Session,
    ) -> str:
        """Create a dedicated Band room for this investigation, add all 5 agents, and trigger Incident Commander."""
        settings = get_settings()
        self.load_credentials_from_settings()
        if len(self.credentials) < 5:
            await self.register_missing_agents()

        if (
            not self._started
            or len(self.agents) < 5
            or not all(self._is_agent_connected(a) for a in self.agents.values())
        ):
            if self.agents:
                await self.stop_agents()
            await self.start_agents()

        if len(self.agents) < 5 or not all(self._is_agent_connected(a) for a in self.agents.values()):
            raise BandUnavailableError(
                "Band agents are not connected. Ensure BAND_* credentials are valid and no duplicate instance is superseding the WebSocket."
            )

        commander_cred = self.credentials["incident_commander"]
        specialist_roles = ["memory_investigator", "log_analyst", "resolution_strategist", "safety_critic"]
        room_id: str

        initial_prompt = (
            f"New Incident Alert [{ctx.incident_code}] on service '{ctx.incident_data.get('service')}': "
            f"{ctx.incident_data.get('title')}. Severity: {ctx.incident_data.get('severity')}. "
            f"Description: {str(ctx.incident_data.get('description', ''))[:400]}"
        )

        if settings.band_user_api_key:
            human_rest = AsyncRestClient(
                api_key=settings.band_user_api_key,
                base_url=settings.band_rest_url,
            )
            try:
                participants = [
                    ParticipantRequest(participant_id=self.credentials[role].agent_id, role="member")
                    for role in ["incident_commander", *specialist_roles]
                ]
                room_resp = await human_rest.human_api_chats.create_my_chat_room(
                    chat=CreateMyChatRoomRequestChat(
                        title=f"OpsRecall {ctx.incident_code}: {str(ctx.incident_data.get('title', ''))[:70]}",
                        participants=participants,
                    ),
                    request_options=DEFAULT_REQUEST_OPTIONS,
                )
                room_id = room_resp.data.id
                await self._prepare_room_context(
                    ctx=ctx,
                    db=db,
                    room_id=room_id,
                    initial_prompt=initial_prompt,
                )
                await human_rest.human_api_messages.send_my_chat_message(
                    room_id,
                    message=ChatMessageRequest(
                        content=f"@{commander_cred.display_name} {initial_prompt}",
                        mentions=[
                            ChatMessageRequestMentionsItem(
                                id=commander_cred.agent_id,
                                name=commander_cred.display_name,
                            )
                        ],
                    ),
                    request_options=DEFAULT_REQUEST_OPTIONS,
                )
            except BandUnavailableError:
                raise
            except Exception as exc:
                self.active_runs.pop(ctx.band_room_id, None)
                raise BandUnavailableError(f"Failed to launch Band investigation room: {exc}") from exc
            finally:
                await human_rest._client_wrapper.httpx_client.httpx_client.aclose()
        else:
            # Create room owned by Incident Commander and trigger via Safety Critic initial alert message
            commander_rest = AsyncRestClient(
                api_key=commander_cred.api_key,
                base_url=settings.band_rest_url,
            )
            try:
                room_resp = await commander_rest.agent_api_chats.create_agent_chat(
                    chat=ChatRoomRequest(),
                    request_options=DEFAULT_REQUEST_OPTIONS,
                )
                room_id = room_resp.data.id
                for role in specialist_roles:
                    await commander_rest.agent_api_participants.add_agent_chat_participant(
                        chat_id=room_id,
                        participant=ParticipantRequest(
                            participant_id=self.credentials[role].agent_id,
                            role="member",
                        ),
                        request_options=DEFAULT_REQUEST_OPTIONS,
                    )
            except Exception as exc:
                raise BandUnavailableError(f"Failed to create Band agent room: {exc}") from exc
            finally:
                await commander_rest._client_wrapper.httpx_client.httpx_client.aclose()

            await self._prepare_room_context(
                ctx=ctx,
                db=db,
                room_id=room_id,
                initial_prompt=initial_prompt,
            )

            # Have safety_critic relay the incoming alert mentioning IncidentCommander so Band delivers the WebSocket turn
            critic_cred = self.credentials["safety_critic"]
            critic_rest = AsyncRestClient(api_key=critic_cred.api_key, base_url=settings.band_rest_url)
            try:
                await post_message(
                    rest=critic_rest,
                    room_id=room_id,
                    request=ChatMessageRequest(
                        content=f"@{commander_cred.display_name} {initial_prompt}",
                        mentions=[
                            ChatMessageRequestMentionsItem(
                                id=commander_cred.agent_id,
                                name=commander_cred.display_name,
                            )
                        ],
                    ),
                )
            except Exception as exc:
                self.active_runs.pop(room_id, None)
                raise BandUnavailableError(f"Failed to send Band trigger message: {exc}") from exc
            finally:
                await critic_rest._client_wrapper.httpx_client.httpx_client.aclose()

        self._spawn_startup_watchdog(ctx)
        return room_id


_band_service: BandService | None = None


def get_band_service() -> BandService:
    global _band_service
    if _band_service is None:
        _band_service = BandService()
    return _band_service
