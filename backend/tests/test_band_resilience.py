"""Tests for Band turn settlement, connection health checks, error handoff recovery, and startup watchdog."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from band.core.types import PlatformMessage
from band.testing import FakeAgentTools
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agents import build_agent_adapters
from app.db import session as db_session
from app.db.models import AgentEvent, Base, Incident, Investigation, Organization
from app.services.band_service import BAND_AGENT_SPECS, BandService, InvestigationRunContext
from app.services.hindsight_service import HindsightUnavailableError
from app.services.incident_parser import parse_incident


@pytest.fixture()
def resilience_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, expire_on_commit=False, bind=engine)
    db_session._engine = engine
    db_session._SessionLocal = TestingSessionLocal
    yield TestingSessionLocal
    Base.metadata.drop_all(engine)
    db_session.reset_engine()


def _make_tools(room_id: str) -> FakeAgentTools:
    participants = [
        {"id": f"agent-{role}", "name": spec.display_name, "handle": f"acme/{role}", "type": "Agent", "role": "member", "status": "active"}
        for role, spec in BAND_AGENT_SPECS.items()
    ]
    return FakeAgentTools(room_id=room_id, participants=participants)


def test_is_agent_connected_respects_websocket_link_state():
    fake_disconnected = SimpleNamespace(
        is_running=True,
        _runtime=SimpleNamespace(_link=SimpleNamespace(is_connected=False)),
    )
    fake_connected = SimpleNamespace(
        is_running=True,
        _runtime=SimpleNamespace(_link=SimpleNamespace(is_connected=True)),
    )
    assert BandService._is_agent_connected(fake_disconnected) is False
    assert BandService._is_agent_connected(fake_connected) is True


@pytest.mark.asyncio
async def test_incident_commander_settles_final_turn_with_no_reply(resilience_db):
    with resilience_db() as db:
        org = Organization(name="Acme", hindsight_bank_id="acme-resilience")
        db.add(org)
        db.flush()
        inc = Incident(
            org_id=org.id,
            incident_code="INC-901",
            title="Test finalization",
            description="Test",
            severity="high",
            status="investigating",
            service="Payment API",
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(inc)
        db.flush()
        inv = Investigation(org_id=org.id, incident_id=inc.id, band_room_id="room-fin-1", status="running")
        db.add(inv)
        db.commit()
        ids = (org.id, org.hindsight_bank_id, inc.id, inv.id)

    band = BandService()
    adapters = build_agent_adapters(band)
    room_id = "room-fin-1"
    parsed = parse_incident(title="Test finalization", description="Test", service="Payment API")
    ctx = InvestigationRunContext(
        investigation_id=ids[3],
        incident_id=ids[2],
        incident_code="INC-901",
        org_id=ids[0],
        bank_id=ids[1],
        band_room_id=room_id,
        incident_data={"title": "Test finalization", "service": "Payment API", "severity": "high"},
        parsed_incident=parsed,
    )
    ctx.critic_verdict = {"decision_chip": "Review Required", "evaluation": {"match_outcome": "none", "confidence_label": "Insufficient history"}}
    ctx.critic_done.set()
    band.active_runs[room_id] = ctx

    tools = _make_tools(room_id)
    msg = PlatformMessage(
        id="msg-critic-done",
        room_id=room_id,
        content="@Incident Commander done",
        sender_id="agent-safety_critic",
        sender_type="Agent",
        sender_name="Safety & Critic",
        message_type="text",
        metadata={},
        created_at=datetime.now(timezone.utc),
    )

    with patch("app.agents.incident_commander.HindsightService") as mock_hs:
        mock_hs.return_value.retain_incident.side_effect = HindsightUnavailableError("offline")
        await adapters["incident_commander"].on_message(
            msg,
            tools,
            [],
            None,
            None,
            is_session_bootstrap=False,
            room_id=room_id,
        )

    assert ctx.completed_event.is_set()
    assert tools.turn.complete is True


@pytest.mark.asyncio
async def test_memory_investigator_error_forwards_handoff_to_strategist(resilience_db):
    with resilience_db() as db:
        org = Organization(name="Acme", hindsight_bank_id="acme-err")
        db.add(org)
        db.flush()
        inc = Incident(
            org_id=org.id,
            incident_code="INC-902",
            title="Test memory error fallback",
            description="Test",
            severity="high",
            status="investigating",
            service="Payment API",
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(inc)
        db.flush()
        inv = Investigation(org_id=org.id, incident_id=inc.id, band_room_id="room-err-1", status="running")
        db.add(inv)
        db.commit()
        ids = (org.id, org.hindsight_bank_id, inc.id, inv.id)

    band = BandService()
    adapters = build_agent_adapters(band)
    room_id = "room-err-1"
    parsed = parse_incident(title="Test memory error fallback", description="Test", service="Payment API")
    ctx = InvestigationRunContext(
        investigation_id=ids[3],
        incident_id=ids[2],
        incident_code="INC-902",
        org_id=ids[0],
        bank_id=ids[1],
        band_room_id=room_id,
        incident_data={"title": "Test memory error fallback", "service": "Payment API", "severity": "high"},
        parsed_incident=parsed,
    )
    band.active_runs[room_id] = ctx

    tools = _make_tools(room_id)
    msg = PlatformMessage(
        id="msg-cmd-mem",
        room_id=room_id,
        content="@Memory Investigator search",
        sender_id="agent-incident_commander",
        sender_type="Agent",
        sender_name="Incident Commander",
        message_type="text",
        metadata={},
        created_at=datetime.now(timezone.utc),
    )

    with patch("app.agents.memory_investigator.HindsightService") as mock_hs:
        mock_hs.return_value.recall_queries.side_effect = HindsightUnavailableError("timeout")
        await adapters["memory_investigator"].on_message(
            msg,
            tools,
            [],
            None,
            None,
            is_session_bootstrap=False,
            room_id=room_id,
        )

    assert ctx.memory_done.is_set()
    assert tools.turn.complete is True
    with resilience_db() as db:
        events = db.query(AgentEvent).filter(AgentEvent.investigation_id == ids[3]).all()
        assert any(e.event_type == "error" and e.from_agent == "memory_investigator" for e in events)
        assert any(
            e.event_type == "handoff"
            and e.from_agent == "memory_investigator"
            and e.to_agent == "resolution_strategist"
            for e in events
        )


@pytest.mark.asyncio
async def test_startup_watchdog_fails_stalled_investigation_and_restores_status(resilience_db):
    with resilience_db() as db:
        org = Organization(name="Acme", hindsight_bank_id="acme-wd")
        db.add(org)
        db.flush()
        inc = Incident(
            org_id=org.id,
            incident_code="INC-903",
            title="Stalled Band room",
            description="Test",
            severity="high",
            status="investigating",
            service="Payment API",
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(inc)
        db.flush()
        inv = Investigation(org_id=org.id, incident_id=inc.id, band_room_id="room-wd-1", status="running")
        db.add(inv)
        db.commit()
        ids = (org.id, org.hindsight_bank_id, inc.id, inv.id)

    band = BandService()
    parsed = parse_incident(title="Stalled Band room", description="Test", service="Payment API")
    ctx = InvestigationRunContext(
        investigation_id=ids[3],
        incident_id=ids[2],
        incident_code="INC-903",
        org_id=ids[0],
        bank_id=ids[1],
        band_room_id="room-wd-1",
        incident_data={"title": "Stalled Band room", "service": "Payment API", "severity": "high"},
        parsed_incident=parsed,
        previous_status="active",
    )

    band._spawn_startup_watchdog(ctx, timeout_seconds=0.05)
    await asyncio.wait_for(ctx.completed_event.wait(), timeout=2.0)

    with resilience_db() as db:
        inv_row = db.query(Investigation).filter(Investigation.id == ids[3]).first()
        inc_row = db.query(Incident).filter(Incident.id == ids[2]).first()
        events = db.query(AgentEvent).filter(AgentEvent.investigation_id == ids[3]).all()
        assert inv_row is not None and inv_row.status == "failed"
        assert inc_row is not None and inc_row.status == "active"
        assert any(e.event_type == "error" for e in events)
