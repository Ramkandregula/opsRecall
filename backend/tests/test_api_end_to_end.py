"""End-to-end API tests: seed idempotency, reset, org isolation, delete-test honesty, deployment risk, postmortem."""

from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import session as db_session
from app.db.models import Base, Incident
from app.main import app


@pytest.fixture()
def api_client():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db_session._engine = engine
    db_session._SessionLocal = TestingSessionLocal
    yield TestClient(app), TestingSessionLocal
    Base.metadata.drop_all(engine)
    db_session.reset_engine()


def test_seed_reset_org_isolation_and_honesty_gates(api_client):
    client, session_factory = api_client

    # Demo login
    demo_auth = client.post("/auth/demo-login").json()
    demo_headers = {"Authorization": f"Bearer {demo_auth['access_token']}"}

    # Idempotent seed (skip hindsight when running offline unit tests)
    s1 = client.post("/admin/seed?skip_hindsight=true", headers=demo_headers)
    assert s1.status_code == 200
    assert s1.json()["inserted"] == 40

    s2 = client.post("/admin/seed?skip_hindsight=true", headers=demo_headers)
    assert s2.status_code == 200
    assert s2.json()["inserted"] == 0
    assert s2.json()["existing_skipped"] == 40

    # Verify real_public vs synthetic_demo counts
    incidents = client.get("/incidents", headers=demo_headers).json()
    assert len(incidents) == 40
    assert sum(1 for i in incidents if i["data_origin"] == "real_public") == 20
    assert sum(1 for i in incidents if i["data_origin"] == "synthetic_demo") == 20

    # Tenant isolation: Register Org B and verify it sees 0 of AcmeCloud's incidents
    org_b = client.post(
        "/auth/register",
        json={
            "org_name": "BetaCorp Ops",
            "name": "Alex",
            "email": "alex@betacorp.io",
            "password": "securepassword",
        },
    ).json()
    org_b_headers = {"Authorization": f"Bearer {org_b['access_token']}"}
    assert client.get("/incidents", headers=org_b_headers).json() == []

    # Delete-test honesty: when Band is not connected, investigate returns 503 instead of faking Band events
    first_inc_id = incidents[0]["id"]
    inv_res = client.post(f"/incidents/{first_inc_id}/investigate", headers=demo_headers)
    assert inv_res.status_code == 503

    # Advisory Deployment Risk assessment
    dep_res = client.post(
        "/deployments/assess",
        headers=demo_headers,
        json={
            "service": "Payment Gateway",
            "change_description": "Database connection pool increased",
            "version": "2.4.1",
        },
    )
    assert dep_res.status_code == 200
    dep_body = dep_res.json()
    assert dep_body["advisory_only"] is True
    assert dep_body["auto_block"] is False
    assert "Elevated risk" in dep_body["risk_level"]
    assert any("INC-001" in c or "INC-004" in c for c in dep_body["matched_incident_codes"])

    # Automatic postmortem generation
    pm_res = client.post(f"/incidents/{first_inc_id}/postmortem", headers=demo_headers)
    assert pm_res.status_code == 200
    assert "Postmortem Report" in pm_res.json()["content_markdown"]

    # Overview & Learning analytics
    ov = client.get("/analytics/overview", headers=demo_headers)
    assert ov.status_code == 200
    assert ov.json()["stats"]["total_incidents"] == 40
    assert ov.json()["stats"]["ai_agents_count"] == 5

    lr = client.get("/analytics/learning", headers=demo_headers)
    assert lr.status_code == 200
    assert lr.json()["patterns_discovered"] >= 1

    # Demo reset restores clean baseline; verify 503 investigate on newly created incident preserves 'active' status
    temp_inc = client.post(
        "/incidents",
        headers=demo_headers,
        json={
            "title": "Temporary test incident",
            "description": "Should be cleared by reset",
            "service": "Temp",
        },
    )
    assert temp_inc.status_code == 201
    temp_id = temp_inc.json()["id"]
    temp_inv = client.post(f"/incidents/{temp_id}/investigate", headers=demo_headers)
    assert temp_inv.status_code == 503
    assert client.get(f"/incidents/{temp_id}", headers=demo_headers).json()["status"] == "active"
    assert len(client.get("/incidents", headers=demo_headers).json()) == 41
    rst = client.post("/admin/reset-demo?skip_hindsight=true", headers=demo_headers)
    assert rst.status_code == 200
    assert len(client.get("/incidents", headers=demo_headers).json()) == 40
