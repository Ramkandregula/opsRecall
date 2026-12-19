"""Required memory demonstration, learning loop, persistence, and INC-005 vs INC-006 tests."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from band.core.types import PlatformMessage
from band.testing import FakeAgentTools
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.agents import build_agent_adapters
from app.db import session as db_session
from app.db.models import Base, Incident, Investigation, Organization, Pattern, User
from app.services.auth_service import create_access_token, hash_password
from app.services.band_service import BAND_AGENT_SPECS, BandService, InvestigationRunContext
from app.services.incident_parser import parse_incident
from app.services.pattern_service import detect_patterns


@pytest.fixture()
def memory_db():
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


class InMemoryHindsightDouble:
    """In-memory Hindsight protocol double storing retained docs per bank_id for multi-step tests."""

    def __init__(self):
        self.banks: dict[str, dict[str, dict]] = {}

    def make_client(self):
        double = self

        class _Client:
            async def aclose(self):
                return None

            async def acreate_bank(self, bank_id: str, **kwargs):
                double.banks.setdefault(bank_id, {})
                return SimpleNamespace(bank_id=bank_id)

            async def aretain(self, bank_id: str, content: str, document_id: str | None = None, metadata=None, tags=None, **kwargs):
                bank = double.banks.setdefault(bank_id, {})
                doc_key = document_id or f"doc-{len(bank) + 1}"
                bank[doc_key] = {
                    "id": doc_key,
                    "text": content,
                    "document_id": doc_key,
                    "metadata": dict(metadata or {}),
                    "tags": list(tags or []),
                }
                return SimpleNamespace(success=True, bank_id=bank_id, items_count=1)

            async def arecall(self, bank_id: str, query: str, **kwargs):
                bank = double.banks.get(bank_id, {})
                q_words = {w.lower() for w in query.split() if len(w) > 2}
                scored = []
                for item in bank.values():
                    text_words = {w.lower().strip(".,:;()[]") for w in item["text"].split() if len(w) > 2}
                    overlap = len(q_words & text_words)
                    if overlap >= 2:
                        score = min(0.98, round(0.45 + 0.08 * overlap, 3))
                        scored.append(
                            SimpleNamespace(
                                id=item["id"],
                                text=item["text"],
                                document_id=item["document_id"],
                                metadata=item["metadata"],
                                scores=SimpleNamespace(final=score, reranker=score, semantic=score, keyword=score),
                                tags=item["tags"],
                                entities=[],
                                context=item["document_id"],
                            )
                        )
                scored.sort(key=lambda r: r.scores.final, reverse=True)
                return SimpleNamespace(results=scored[:5])

            async def areflect(self, bank_id: str, query: str, **kwargs):
                bank = double.banks.get(bank_id, {})
                summary = f"Reflected across {len(bank)} stored experiences in bank '{bank_id}'."
                return SimpleNamespace(text=summary, based_on=None)

        return _Client()


async def _run_band_investigation(
    *,
    test_db,
    org_id: str,
    bank_id: str,
    incident_row: Incident,
    hindsight_double: InMemoryHindsightDouble,
) -> Investigation:
    with test_db() as db:
        inv = Investigation(
            org_id=org_id,
            incident_id=incident_row.id,
            band_room_id=f"room-{incident_row.incident_code}",
            status="running",
        )
        db.add(inv)
        db.commit()
        inv_id = inv.id

    band = BandService()
    adapters = build_agent_adapters(band)
    band.attach_adapters(adapters)

    room_id = f"room-{incident_row.incident_code}"
    participants = [
        {
            "id": f"agent-{role}",
            "name": spec.display_name,
            "handle": f"acme/{role}",
            "type": "Agent",
            "role": "member",
            "status": "active",
        }
        for role, spec in BAND_AGENT_SPECS.items()
    ]
    tools_by_role = {
        role: FakeAgentTools(room_id=room_id, participants=participants)
        for role in BAND_AGENT_SPECS
    }

    parsed = parse_incident(
        title=incident_row.title,
        description=incident_row.description,
        service=incident_row.service,
        log_evidence=incident_row.log_evidence,
        error_messages=incident_row.error_messages or [],
        deployment_changes=incident_row.deployment_changes or [],
        aliases=incident_row.aliases or [],
    )
    ctx = InvestigationRunContext(
        investigation_id=inv_id,
        incident_id=incident_row.id,
        incident_code=incident_row.incident_code,
        org_id=org_id,
        bank_id=bank_id,
        band_room_id=room_id,
        incident_data={
            "title": incident_row.title,
            "description": incident_row.description,
            "service": incident_row.service,
            "severity": incident_row.severity,
            "log_evidence": incident_row.log_evidence,
            "error_messages": incident_row.error_messages or [],
            "deployment_changes": incident_row.deployment_changes or [],
            "pattern_tags": incident_row.pattern_tags or [],
        },
        parsed_incident=parsed,
    )
    band.active_runs[room_id] = ctx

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
        delivered_tasks.append(
            asyncio.create_task(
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
        )
        return res

    band.send_band_handoff_and_record = route_handoff

    with patch("app.services.hindsight_service.Hindsight", side_effect=lambda **kw: hindsight_double.make_client()):
        trigger = PlatformMessage(
            id=f"init-{incident_row.incident_code}",
            room_id=room_id,
            content=f"@Incident Commander Investigate {incident_row.incident_code}",
            sender_id="human-1",
            sender_type="User",
            sender_name="Maya Lin",
            message_type="text",
            metadata={},
            created_at=datetime.now(timezone.utc),
        )
        await adapters["incident_commander"].on_message(
            trigger,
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
        return db.query(Investigation).filter(Investigation.id == inv_id).first()


@pytest.mark.asyncio
async def test_three_interaction_memory_progression_and_feedback_loop(memory_db):
    """
    Tests Section 12 required flow:
    1st interaction (empty bank) -> no prior history, retained immediately as new incident.
    Confirm resolution -> re-retained with root cause & fix.
    2nd interaction -> recalls 1st incident!
    3rd interaction -> recognizes recurring organizational pattern!
    """
    hindsight_double = InMemoryHindsightDouble()

    with memory_db() as db:
        org = Organization(name="AcmeCloud Technologies", hindsight_bank_id="acme-test-bank")
        db.add(org)
        db.flush()
        user = User(
            org_id=org.id,
            name="Maya",
            email="maya@acme.dev",
            role="admin",
            password_hash=hash_password("pass1234"),
        )
        db.add(user)
        inc1 = Incident(
            org_id=org.id,
            incident_code="INC-029",
            title="Payment API returning HTTP 503 after pool config change",
            description="Checkout endpoints returning HTTP 503 and connection pool exhausted errors.",
            severity="critical",
            status="active",
            service="Payment API",
            error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
            log_evidence="ERROR: Connection pool exhausted\nERROR: HTTP 503 Service Unavailable",
            deployment_changes=["Reduced pgbouncer pool_size to 8"],
            pattern_tags=["connection_pool", "http_503"],
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(inc1)
        db.commit()
        org_id, bank_id, inc1_id = org.id, org.hindsight_bank_id, inc1.id

    # 1st interaction: empty Hindsight bank -> Outcome C (no match) + immediate retention
    inv1 = await _run_band_investigation(
        test_db=memory_db,
        org_id=org_id,
        bank_id=bank_id,
        incident_row=inc1,
        hindsight_double=hindsight_double,
    )
    assert inv1.match_outcome == "none"
    assert inv1.confidence_label == "Insufficient history"
    assert inv1.confidence_score is None
    assert "Not from organizational memory" in inv1.final_diagnosis["recommended_investigation_steps"][0]["step"]
    assert "INC-029" in hindsight_double.banks[bank_id]

    # Engineer confirms fix -> updates DB and re-retains full experience in Hindsight
    from fastapi.testclient import TestClient
    from app.main import app

    client = TestClient(app)
    token = create_access_token(user.id, org_id, user.email, user.role)
    with patch("app.services.hindsight_service.Hindsight", side_effect=lambda **kw: hindsight_double.make_client()):
        fb_res = client.post(
            f"/investigations/{inv1.id}/feedback",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "outcome": "fixed",
                "notes": "Restored pgbouncer pool_size=40; restarting pods alone failed.",
                "root_cause_confirmed": "Database connection pool exhaustion after pgbouncer config change",
                "successful_resolution": "Restored previous connection pool settings (pool_size=40)",
                "failed_attempts": ["Restarting payment-api pods failed"],
            },
        )
    assert fb_res.status_code == 200
    assert fb_res.json()["retained_in_hindsight"] is True

    # 2nd interaction (cross-session persistence): recalls INC-029!
    with memory_db() as db:
        inc2 = Incident(
            org_id=org_id,
            incident_code="INC-030",
            title="Payment Gateway HTTP 503 after config push",
            description="Checkout failing with HTTP 503 and database connection pool exhausted.",
            severity="critical",
            status="active",
            service="Payment Gateway",
            error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
            log_evidence="ERROR: Connection pool exhausted\nERROR: HTTP 503 Service Unavailable",
            deployment_changes=["Updated pgbouncer pool_size setting"],
            pattern_tags=["connection_pool", "http_503"],
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(inc2)
        db.commit()

    inv2 = await _run_band_investigation(
        test_db=memory_db,
        org_id=org_id,
        bank_id=bank_id,
        incident_row=inc2,
        hindsight_double=hindsight_double,
    )
    assert inv2.match_outcome == "strong"
    assert "INC-029" in inv2.matched_incident_ids
    assert any("Restarting" in s for s in inv2.final_diagnosis["previously_failed_approaches"])

    # 3rd interaction: detects recurring organizational pattern across incidents!
    with memory_db() as db:
        inc3 = Incident(
            org_id=org_id,
            incident_code="INC-031",
            title="Payment API connection exhaustion again",
            description="Pool exhausted after Helm config update",
            severity="high",
            status="resolved",
            service="Payment API",
            pattern_tags=["connection_pool", "http_503"],
            deployment_changes=["Helm pool_size override"],
            successful_resolution="Adjusted pool limits",
            outcome="fixed",
            data_origin="synthetic_demo",
            verification_status="engineer_confirmed",
        )
        db.add(inc3)
        db.commit()
        org_obj = db.query(Organization).filter(Organization.id == org_id).first()

        with patch("app.services.hindsight_service.Hindsight", side_effect=lambda **kw: hindsight_double.make_client()):
            pat_res = await detect_patterns(db, org_obj)
        assert pat_res["patterns_count"] >= 1
        assert any(p["occurrence_count"] >= 3 for p in pat_res["patterns"])


@pytest.mark.asyncio
async def test_same_error_different_cause_inc005_vs_inc006(memory_db):
    """
    INC-005 (Payment API 503, connection pool exhaustion) vs INC-006 (Payment API 503, network connectivity).
    Must NOT produce Outcome A (strong); must downgrade to Outcome B (partial) with contradiction explanation!
    """
    hindsight_double = InMemoryHindsightDouble()

    with memory_db() as db:
        org = Organization(name="AcmeCloud Technologies", hindsight_bank_id="acme-diff-cause")
        db.add(org)
        db.flush()

        hist = Incident(
            org_id=org.id,
            incident_code="INC-005",
            title="Payment API HTTP 503 due to connection pool exhaustion",
            description="Payment API returned HTTP 503 Service Unavailable with DB connection pool exhausted.",
            severity="critical",
            status="resolved",
            service="Payment API",
            aliases=["Payment Gateway"],
            error_messages=["ERROR: Connection pool exhausted", "HTTP 503 Service Unavailable"],
            deployment_changes=["Reduced pgbouncer pool_size"],
            root_cause="Database connection pool exhaustion",
            failed_fixes=["Restarting pods failed"],
            successful_resolution="Restored connection pool settings",
            outcome="fixed",
            pattern_tags=["connection_pool", "http_503"],
            data_origin="synthetic_demo",
            verification_status="seeded_demo",
            retained_in_hindsight=True,
        )
        db.add(hist)
        db.flush()

        # Seed INC-005 in Hindsight double
        await hindsight_double.make_client().aretain(
            bank_id=org.hindsight_bank_id,
            document_id="INC-005",
            content=(
                "Incident Record: INC-005 | Title: Payment API HTTP 503 due to connection pool exhaustion\n"
                "Service: Payment API (Payment Gateway)\n"
                "Symptoms: HTTP 503 Service Unavailable Connection pool exhausted\n"
                "Root Cause: Database connection pool exhaustion\n"
                "Successful Resolution: Restored connection pool settings"
            ),
            metadata={"incident_code": "INC-005", "service": "Payment API", "outcome": "fixed"},
        )

        curr = Incident(
            org_id=org.id,
            incident_code="INC-006",
            title="Payment API returning HTTP 503",
            description="Payment Gateway returning HTTP 503 Service Unavailable to checkout clients.",
            severity="critical",
            status="active",
            service="Payment Gateway",
            error_messages=["HTTP 503 Service Unavailable", "ERROR: connect: no route to host"],
            log_evidence=(
                "2026-12-16T11:12:10Z ERROR payment-gateway: dial tcp 10.42.8.19:8443: connect: no route to host\n"
                "2026-12-16T11:12:12Z ERROR payment-gateway: DNS resolution failed (NXDOMAIN)\n"
                "2026-12-16T11:12:18Z ERROR payment-gateway: HTTP 503 Service Unavailable"
            ),
            deployment_changes=["Applied Terraform VPC route-table update"],
            data_origin="synthetic_demo",
            verification_status="engineer_submitted",
        )
        db.add(curr)
        db.commit()
        org_id, bank_id = org.id, org.hindsight_bank_id

    inv = await _run_band_investigation(
        test_db=memory_db,
        org_id=org_id,
        bank_id=bank_id,
        incident_row=curr,
        hindsight_double=hindsight_double,
    )
    assert inv.match_outcome == "partial"
    assert inv.confidence_breakdown["contradiction_penalty"] < 0
    assert "INC-005" in inv.matched_incident_ids
    assert any("different root cause" in f.lower() or "mismatch" in f.lower() for f in inv.final_diagnosis["risk_flags"] + inv.final_diagnosis["what_does_not_match"])
    assert "not" in inv.final_diagnosis["uncertainty_note"].lower()
