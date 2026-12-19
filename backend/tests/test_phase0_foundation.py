"""Phase 0 verification: FastAPI health, auth, and end-to-end Band -> Hindsight agent pipeline."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from band.core.types import PlatformMessage
from band.testing import FakeAgentTools
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agents import build_agent_adapters
from app.db import session as db_session
from app.db.models import AgentEvent, Base, Incident, Investigation, Organization, RetrievedMemory
from app.main import app
from app.services.band_service import BandAgentSpec, BAND_AGENT_SPECS, BandService, InvestigationRunContext
from app.services.incident_parser import parse_incident


@pytest.fixture()
def test_db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    # Override global session factory so adapters & API share the exact same in-memory DB
    db_session._engine = engine
    db_session._SessionLocal = TestingSessionLocal

    yield TestingSessionLocal

    Base.metadata.drop_all(engine)
    db_session.reset_engine()


def test_health_and_demo_auth(test_db):
    client = TestClient(app)
    res = client.get("/health")
    assert res.status_code == 200
    body = res.json()
    assert body["database"]["connected"] is True

    auth_res = client.post("/auth/demo-login")
    assert auth_res.status_code == 200
    auth_data = auth_res.json()
    assert auth_data["access_token"]
    assert auth_data["user"]["hindsight_bank_id"] == "acme-engineering"

    me_res = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {auth_data['access_token']}"},
    )
    assert me_res.status_code == 200
    assert me_res.json()["email"] == "engineer@acmecloud.dev"


@pytest.mark.asyncio
async def test_band_to_hindsight_five_agent_handoff(test_db):
    """Verify dependent 5-agent Band room handoffs flow through Band adapters + Hindsight."""
    with test_db() as db:
        org = Organization(name="AcmeCloud Technologies", hindsight_bank_id="acme-engineering")
        db.add(org)
        db.flush()

        hist = Incident(
            org_id=org.id,
            incident_code="INC-001",
            title="Payment API returning HTTP 503 after config change",
            description="Checkout requests fail with 503 Service Unavailable and database connection pool exhaustion.",
            severity="critical",
            status="resolved",
            service="Payment API",
            aliases=["Payment Gateway"],
            error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
            deployment_changes=["Updated pgbouncer pool_size config"],
            root_cause="Database connection pool exhaustion after deployment configuration change.",
            failed_fixes=["Restarting the payment service pods failed to resolve the outage"],
            successful_resolution="Restored previous connection pool settings and verified DB max_connections.",
            outcome="fixed",
            pattern_tags=["connection_pool", "http_503"],
            data_origin="synthetic_demo",
            verification_status="seeded_demo",
            retained_in_hindsight=True,
        )
        curr = Incident(
            org_id=org.id,
            incident_code="INC-101",
            title="Payment API returning HTTP 503",
            description="Payment Gateway returning HTTP 503 after config push",
            severity="critical",
            status="investigating",
            service="Payment Gateway",
            error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
            log_evidence="2026-12-16T10:01:00 ERROR: Connection pool exhausted\n2026-12-16T10:01:05 ERROR: HTTP 503 Service Unavailable",
            deployment_changes=["Updated payment DB pool configuration"],
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add_all([hist, curr])
        db.flush()

        inv = Investigation(org_id=org.id, incident_id=curr.id, band_room_id="room-band-001", status="running")
        db.add(inv)
        db.commit()
        org_id, bank_id, curr_id, inv_id = org.id, org.hindsight_bank_id, curr.id, inv.id

    band = BandService()
    adapters = build_agent_adapters(band)
    band.attach_adapters(adapters)

    # Set up Band FakeAgentTools per role so send_message dispatches into the target agent adapter!
    tools_by_role: dict[str, FakeAgentTools] = {}
    room_id = "room-band-001"
    participants = [
        {"id": f"agent-{role}", "name": spec.display_name, "handle": f"acme/{role}", "type": "Agent", "role": "member", "status": "active"}
        for role, spec in BAND_AGENT_SPECS.items()
    ]
    for role in BAND_AGENT_SPECS:
        t = FakeAgentTools(room_id=room_id, participants=participants)
        tools_by_role[role] = t

    parsed = parse_incident(
        title="Payment API returning HTTP 503",
        description="Payment Gateway returning HTTP 503 after config push",
        service="Payment Gateway",
        log_evidence="2026-12-16T10:01:00 ERROR: Connection pool exhausted\n2026-12-16T10:01:05 ERROR: HTTP 503 Service Unavailable",
        error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
        deployment_changes=["Updated payment DB pool configuration"],
    )
    ctx = InvestigationRunContext(
        investigation_id=inv_id,
        incident_id=curr_id,
        incident_code="INC-101",
        org_id=org_id,
        bank_id=bank_id,
        band_room_id=room_id,
        incident_data={"title": "Payment API returning HTTP 503", "service": "Payment Gateway", "severity": "critical"},
        parsed_incident=parsed,
    )
    band.active_runs[room_id] = ctx

    # Hook send_band_handoff_and_record to actually deliver the message over our in-memory Band room bus
    delivered_tasks: list[asyncio.Task] = []
    orig_handoff = band.send_band_handoff_and_record

    async def route_handoff(*, tools, ctx, from_agent, to_agent_role, content, ui_payload=None, duration_ms=None):
        res = await orig_handoff(
            tools=tools,
            ctx=ctx,
            from_agent=from_agent,
            to_agent_role=to_agent_role,
            content=content,
            ui_payload=ui_payload,
            duration_ms=duration_ms,
        )
        msg = PlatformMessage(
            id=res["band_event_id"] or f"msg-{from_agent}-{to_agent_role}",
            room_id=room_id,
            content=res["payload"]["content"],
            sender_id=f"agent-{from_agent}",
            sender_type="Agent",
            sender_name=BAND_AGENT_SPECS[from_agent].display_name,
            message_type="text",
            metadata={},
            created_at=datetime.now(timezone.utc),
        )
        task = asyncio.create_task(
            adapters[to_agent_role].on_message(
                msg,
                tools_by_role[to_agent_role],
                [],
                None,
                None,
                is_session_bootstrap=False,
                room_id=room_id,
            )
        )
        delivered_tasks.append(task)
        return res

    band.send_band_handoff_and_record = route_handoff

    mock_recall_resp = SimpleNamespace(
        results=[
            SimpleNamespace(
                id="mem-1",
                text="Incident Record: INC-001 | Payment API HTTP 503 | Root Cause: Database connection pool exhaustion.",
                document_id="INC-001",
                metadata={"incident_code": "INC-001", "service": "Payment API", "outcome": "fixed"},
                scores=SimpleNamespace(final=0.91, reranker=0.90, semantic=0.88, keyword=0.85),
                tags=["connection_pool"],
                entities=["Payment API"],
                context="Incident INC-001",
            )
        ]
    )
    mock_reflect_resp = SimpleNamespace(
        text="INC-001 matches payment API 503 caused by connection pool exhaustion. Restarting pods previously failed.",
        based_on=None,
    )

    with patch("app.services.hindsight_service.Hindsight") as mock_hindsight_cls:
        mock_client = AsyncMock()
        mock_client.arecall.return_value = mock_recall_resp
        mock_client.areflect.return_value = mock_reflect_resp
        mock_hindsight_cls.return_value = mock_client

        trigger_msg = PlatformMessage(
            id="msg-init",
            room_id=room_id,
            content="@Incident Commander Investigate INC-101",
            sender_id="human-1",
            sender_type="User",
            sender_name="Maya Lin",
            message_type="text",
            metadata={},
            created_at=datetime.now(timezone.utc),
        )
        await adapters["incident_commander"].on_message(
            trigger_msg,
            tools_by_role["incident_commander"],
            [],
            None,
            None,
            is_session_bootstrap=True,
            room_id=room_id,
        )
        await asyncio.wait_for(ctx.completed_event.wait(), timeout=10.0)
        if delivered_tasks:
            await asyncio.gather(*delivered_tasks, return_exceptions=True)

    with test_db() as db:
        inv_row = db.query(Investigation).filter(Investigation.id == inv_id).first()
        assert inv_row is not None
        assert inv_row.status == "completed"
        assert inv_row.match_outcome == "strong"
        assert inv_row.confidence_score is not None and inv_row.confidence_score >= 0.72
        assert "INC-001" in inv_row.matched_incident_ids

        events = db.query(AgentEvent).filter(AgentEvent.investigation_id == inv_id).all()
        handoffs = [(e.from_agent, e.to_agent) for e in events if e.event_type == "handoff"]
        assert ("incident_commander", "memory_investigator") in handoffs
        assert ("incident_commander", "log_analyst") in handoffs
        assert ("memory_investigator", "resolution_strategist") in handoffs
        assert ("log_analyst", "resolution_strategist") in handoffs
        assert ("resolution_strategist", "safety_critic") in handoffs
        assert ("safety_critic", "incident_commander") in handoffs

        recalled = db.query(RetrievedMemory).filter(RetrievedMemory.investigation_id == inv_id).all()
        assert len(recalled) >= 1
        assert recalled[0].source_incident_code == "INC-001"
