"""Section 9A Interactive Incident Copilot tests."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, PropertyMock, patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db.models import Base, Incident, Organization
from app.services.copilot_service import handle_copilot_chat, validate_and_strip_citations
from app.services.llm_service import LLMService


@pytest.fixture()
def copilot_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    yield SessionLocal
    Base.metadata.drop_all(engine)


@pytest.mark.asyncio
async def test_copilot_matching_citation_and_empty_and_out_of_scope(copilot_db):
    with copilot_db() as db:
        org = Organization(name="AcmeCloud Technologies", hindsight_bank_id="acme-copilot")
        db.add(org)
        db.flush()
        inc = Incident(
            org_id=org.id,
            incident_code="INC-001",
            title="Payment API returning HTTP 503",
            description="Connection pool exhausted after config deploy",
            severity="critical",
            status="resolved",
            service="Payment API",
            root_cause="pgbouncer pool_size reduced",
            failed_fixes=["Restarting pods failed"],
            successful_resolution="Restored pool_size=40",
            outcome="fixed",
            data_origin="synthetic_demo",
            verification_status="seeded_demo",
        )
        db.add(inc)
        db.commit()
        org_obj = db.query(Organization).filter(Organization.id == org.id).first()

        recall_hit = SimpleNamespace(
            results=[
                SimpleNamespace(
                    id="mem-1",
                    text="INC-001 Payment API HTTP 503: Restarting pods failed; restored pool_size=40.",
                    document_id="INC-001",
                    metadata={"incident_code": "INC-001"},
                    scores=SimpleNamespace(final=0.89, reranker=0.89, semantic=0.85, keyword=0.80),
                    tags=[],
                    entities=[],
                    context="INC-001",
                )
            ]
        )
        recall_empty = SimpleNamespace(results=[])

        with patch("app.services.hindsight_service.Hindsight") as mock_h, patch.object(
            LLMService, "is_configured", new_callable=PropertyMock, return_value=False
        ):
            mock_client = AsyncMock()
            mock_client.arecall.return_value = recall_hit
            mock_h.return_value = mock_client

            # 1. Matching question returns real citation
            r1 = await handle_copilot_chat(
                db,
                org_obj,
                message="Did restarting Payment API work before?",
                incident_id=inc.id,
            )
            assert "INC-001" in r1["cited_incidents"]
            assert r1["recalled_count"] >= 1

            # 2. Out-of-scope question skips Hindsight recall completely
            mock_client.arecall.reset_mock()
            r2 = await handle_copilot_chat(
                db,
                org_obj,
                message="What is the weather forecast and stock price today?",
            )
            assert r2["answer_source"] == "out_of_scope"
            assert r2["recalled_count"] == 0
            assert mock_client.arecall.call_count == 0
            assert "I can help with incidents, logs, deployments" in r2["answer"]

            # 3. Never-recorded question returns "no record in memory"
            mock_client.arecall.return_value = recall_empty
            r3 = await handle_copilot_chat(
                db,
                org_obj,
                message="Have we ever seen a mainframe EBCDIC tape parity incident?",
            )
            assert "no record in memory" in r3["answer"].lower()
            assert r3["cited_incidents"] == []

            # 4. General DevOps knowledge is explicitly labeled
            r4 = await handle_copilot_chat(
                db,
                org_obj,
                message="What is connection pool exhaustion?",
            )
            assert "general knowledge, not from organizational memory" in r4["answer"].lower()
            assert r4["answer_source"] == "general_knowledge"


def test_copilot_strips_hallucinated_citations():
    cleaned, cited = validate_and_strip_citations(
        "Based on INC-001 and fabricated INC-999, pool size was lowered.",
        valid_codes={"INC-001", "INC-004"},
    )
    assert cited == ["INC-001"]
    assert "INC-999" not in cleaned
    assert "[unverified-reference-removed]" in cleaned
