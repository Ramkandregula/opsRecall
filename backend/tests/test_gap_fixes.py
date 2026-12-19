"""Tests for Gap 1 (low-budget reflect & timeout resilience) and Gap 2 (alert webhook ingestion)."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import session as db_session
from app.db.models import Base
from app.main import app
from app.services.hindsight_service import HindsightService, HindsightUnavailableError


@pytest.fixture()
def api_client():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    db_session._engine = engine
    db_session._SessionLocal = TestingSessionLocal
    yield TestClient(app), TestingSessionLocal
    Base.metadata.drop_all(engine)
    db_session.reset_engine()


def test_hindsight_reflect_query_enforces_timeout():
    async def slow_areflect(**kwargs):
        await asyncio.sleep(0.4)
        return SimpleNamespace(text="late", based_on=None)

    fake_client = SimpleNamespace(
        areflect=AsyncMock(side_effect=slow_areflect),
        aclose=AsyncMock(),
    )
    service = HindsightService(timeout=0.05)

    async def run_check():
        with patch.object(service, "_build_client", return_value=fake_client):
            await service.reflect_query(bank_id="acme-engineering", query="test timeout")

    with pytest.raises(HindsightUnavailableError, match="timed out"):
        asyncio.run(run_check())
    fake_client.aclose.assert_awaited_once()


def test_pattern_detection_uses_low_budget_and_handles_timeout(api_client):
    client, _ = api_client
    demo_auth = client.post("/auth/demo-login").json()
    headers = {"Authorization": f"Bearer {demo_auth['access_token']}"}
    assert client.post("/admin/seed?skip_hindsight=true", headers=headers).status_code == 200

    observed_budgets: list[str] = []

    async def fake_reflect_timeout(self, *, bank_id, query, db=None, org_id=None, budget="mid", context=None):
        observed_budgets.append(budget)
        assert self.timeout <= 20.0
        raise asyncio.TimeoutError("simulated 20s timeout")

    with patch.object(HindsightService, "reflect_query", new=fake_reflect_timeout):
        resp = client.post("/patterns/detect", headers=headers)

    assert resp.status_code == 200
    body = resp.json()
    assert observed_budgets == ["low"]
    assert body["patterns_count"] >= 1
    assert len(body["patterns"]) == body["patterns_count"]
    assert body["hindsight_reflection"] is None
    assert "timeout" in (body["hindsight_error"] or "").lower()


def test_memory_reflect_endpoint_defaults_to_low_budget(api_client):
    client, _ = api_client
    demo_auth = client.post("/auth/demo-login").json()
    headers = {"Authorization": f"Bearer {demo_auth['access_token']}"}

    observed: list[tuple[str, float]] = []

    async def fake_reflect_ok(self, *, bank_id, query, db=None, org_id=None, budget="mid", context=None):
        observed.append((budget, self.timeout))
        return SimpleNamespace(text="Synthesis ok", based_on_memories=[])

    with patch.object(HindsightService, "reflect_query", new=fake_reflect_ok):
        resp = client.post("/memory/reflect", headers=headers, json={"query": "Payment 503 history"})

    assert resp.status_code == 200
    assert observed == [("low", 20.0)]
    assert resp.json()["text"] == "Synthesis ok"


def test_alert_webhooks_parse_sources_isolate_tenants_and_launch_band(api_client):
    client, _ = api_client

    # Authentication is mandatory on webhook ingestion
    unauth = client.post("/incidents/webhooks/alert", json={"title": "Unauth alert"})
    assert unauth.status_code == 401

    demo_auth = client.post("/auth/demo-login").json()
    headers = {"Authorization": f"Bearer {demo_auth['access_token']}"}

    org_b_resp = client.post(
        "/auth/register",
        json={
            "org_name": "Webhook Isolation Org",
            "name": "Morgan",
            "email": "morgan@isolationorg.io",
            "password": "password123",
        },
    )
    assert org_b_resp.status_code in (200, 201), org_b_resp.text
    org_b = org_b_resp.json()
    org_b_headers = {"Authorization": f"Bearer {org_b['access_token']}"}

    # 1. Alertmanager payload with Band unavailable -> still persists 201 and reports honesty status
    am_payload = {
        "alerts": [
            {
                "status": "firing",
                "startsAt": "2026-12-18T10:15:00Z",
                "labels": {
                    "alertname": "PaymentGateway503",
                    "service": "Payment Gateway",
                    "severity": "critical",
                    "version": "v2.4.9",
                },
                "annotations": {
                    "summary": "Payment Gateway returning HTTP 503",
                    "description": "High 5xx spike after pool deployment.",
                    "log_evidence": "ERROR: Connection pool exhausted\nHTTP 503 Service Unavailable",
                },
            }
        ]
    }
    am_res = client.post("/incidents/webhooks/alert", headers=headers, json=am_payload)
    assert am_res.status_code == 201
    am_body = am_res.json()
    assert am_body["detected_source"] == "alertmanager"
    assert am_body["incident"]["service"] == "Payment Gateway"
    assert am_body["incident"]["verification_status"] == "webhook_alert"
    assert am_body["investigation_started"] is False
    assert am_body["investigation_status"] == "band_unavailable"
    assert am_body["band_error"]

    # Tenant B must not see Demo Org's webhook incident
    assert client.get("/incidents", headers=org_b_headers).json() == []

    # 2. PagerDuty payload with Band connected -> auto-launches Band room
    pd_payload = {
        "event": {
            "data": {
                "title": "Auth JWT verification failure spike",
                "urgency": "high",
                "priority": {"summary": "P1"},
                "service": {"summary": "Authentication"},
                "body": {"details": {"description": "HTTP 401 errors after JWKS rotation"}},
            }
        }
    }
    with patch("app.api.incidents.get_band_service") as mock_get_band:
        mock_band = SimpleNamespace(create_room_and_launch=AsyncMock(return_value="room-pd-123"))
        mock_get_band.return_value = mock_band
        pd_res = client.post("/incidents/webhooks/alert", headers=headers, json=pd_payload)

    assert pd_res.status_code == 201
    pd_body = pd_res.json()
    assert pd_body["detected_source"] == "pagerduty"
    assert pd_body["investigation_started"] is True
    assert pd_body["band_room_id"] == "room-pd-123"
    assert pd_body["investigation_id"]

    # 3. Datadog payload with auto_investigate=false
    dd_payload = {
        "title": "Checkout 502 Bad Gateway Monitor",
        "alert_type": "error",
        "body": "Container CrashLoopBackOff on checkout-api",
        "tags": "service:checkout-api,version:v4.2.0,severity:critical",
    }
    dd_res = client.post(
        "/incidents/webhooks/alert?auto_investigate=false",
        headers=headers,
        json=dd_payload,
    )
    assert dd_res.status_code == 201
    dd_body = dd_res.json()
    assert dd_body["detected_source"] == "datadog"
    assert dd_body["incident"]["service"] == "checkout-api"
    assert dd_body["incident"]["severity"] == "critical"
    assert any("v4.2.0" in item for item in dd_body["incident"]["deployment_changes"])
    assert dd_body["investigation_started"] is False
    assert dd_body["investigation_status"] == "not_started"

    # 4. Empty payload rejected cleanly
    bad_res = client.post("/incidents/webhooks/alert", headers=headers, json={})
    assert bad_res.status_code == 422
