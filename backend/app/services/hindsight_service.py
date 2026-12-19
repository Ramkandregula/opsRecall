"""Hindsight organizational memory service wrapping hindsight-client."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from hindsight_client import Hindsight
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.models import MemoryLog

logger = logging.getLogger(__name__)


class HindsightUnavailableError(RuntimeError):
    """Raised when Hindsight cannot be reached or returns a fatal error."""


@dataclass
class RecalledMemoryItem:
    id: str
    text: str
    document_id: str | None
    source_incident_code: str | None
    rank: int
    score: float | None
    scores_detail: dict[str, float | None] = field(default_factory=dict)
    metadata: dict[str, str] = field(default_factory=dict)
    tags: list[str] = field(default_factory=list)
    entities: list[str] = field(default_factory=list)
    context: str | None = None
    matched_queries: list[str] = field(default_factory=list)


@dataclass
class ReflectResult:
    text: str
    based_on_memories: list[dict[str, Any]] = field(default_factory=list)


def format_incident_for_hindsight(incident: dict[str, Any]) -> str:
    """Format an incident with rich multi-phrasing symptoms, aliases, and failed fixes."""
    code = incident.get("incident_code", "INC-UNKNOWN")
    title = incident.get("title", "")
    service = incident.get("service", "")
    aliases = incident.get("aliases") or []
    severity = incident.get("severity", "")
    status = incident.get("status", "")
    outcome = incident.get("outcome", "unknown")
    occurred_at = incident.get("occurred_at", "")
    description = incident.get("description", "")
    errors = incident.get("error_messages") or []
    logs = incident.get("log_evidence") or ""
    changes = incident.get("deployment_changes") or []
    root_cause = incident.get("root_cause") or "Not yet confirmed"
    steps = incident.get("investigation_steps") or []
    failed_fixes = incident.get("failed_fixes") or []
    resolution = incident.get("successful_resolution") or "None confirmed yet"
    feedback = incident.get("engineer_feedback") or ""
    tags = incident.get("pattern_tags") or []
    origin = incident.get("data_origin", "synthetic_demo")
    verification = incident.get("verification_status", "unverified")

    alias_str = ", ".join(str(a) for a in aliases) if aliases else "None"
    error_str = "; ".join(str(e) for e in errors) if errors else "None recorded"
    changes_str = "; ".join(str(c) for c in changes) if changes else "None recorded"
    steps_str = " -> ".join(str(s) for s in steps) if steps else "None recorded"
    failed_str = "; ".join(str(f) for f in failed_fixes) if failed_fixes else "None recorded"
    tags_str = ", ".join(str(t) for t in tags) if tags else "None"

    lines = [
        f"Incident Record: {code} | Title: {title}",
        f"Service: {service} (Also known as / aliases: {alias_str})",
        f"Occurred At: {occurred_at} | Severity: {severity} | Status: {status} | Outcome: {outcome}",
        f"Data Origin: {origin} | Verification Status: {verification}",
        f"Symptoms & Description: {description}",
        f"Error Messages & Signatures: {error_str}",
        f"Recent Deployment / Config Changes: {changes_str}",
        f"Log Evidence Excerpt: {logs[:1200] if logs else 'None'}",
        f"Root Cause: {root_cause}",
        f"Investigation Steps Taken: {steps_str}",
        f"FAILED RESOLUTION ATTEMPTS (do not repeat blindly): {failed_str}",
        f"Successful Resolution / Verified Fix: {resolution}",
        f"Engineer Feedback & Lessons: {feedback or 'None yet'}",
        f"Pattern Tags: {tags_str}",
    ]
    return "\n".join(lines)


class HindsightService:
    """Wrapper around Hindsight Python SDK with per-org isolation and memory logging."""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 30.0,
    ) -> None:
        settings = get_settings()
        self.base_url = (base_url or settings.hindsight_base_url).rstrip("/")
        self.api_key = api_key if api_key is not None else (settings.hindsight_api_key or None)
        self.timeout = timeout

    def _build_client(self) -> Hindsight:
        return Hindsight(
            base_url=self.base_url,
            api_key=self.api_key if self.api_key else None,
            timeout=self.timeout,
        )

    def _log_memory_action(
        self,
        db: Session | None,
        org_id: str | None,
        action: str,
        summary: str,
        result_count: int,
    ) -> None:
        if db is None or org_id is None:
            return
        entry = MemoryLog(
            org_id=org_id,
            action=action,
            query_or_summary=summary[:2000],
            result_count=result_count,
        )
        db.add(entry)
        db.flush()

    async def check_health(self) -> dict[str, Any]:
        client = self._build_client()
        try:
            ver = await asyncio.wait_for(client.aget_version(), timeout=5.0)
            return {
                "connected": True,
                "base_url": self.base_url,
                "version": getattr(ver, "api_version", None) or getattr(ver, "version", "ok"),
                "error": None,
            }
        except Exception as exc:
            return {
                "connected": False,
                "base_url": self.base_url,
                "version": None,
                "error": str(exc),
            }
        finally:
            await client.aclose()

    async def ensure_bank(self, bank_id: str, name: str) -> None:
        client = self._build_client()
        try:
            await client.acreate_bank(
                bank_id=bank_id,
                name=name,
                retain_mission=(
                    "Extract incident codes, affected services, error signatures, triggers, "
                    "confirmed root causes, FAILED fix attempts, successful resolutions, and "
                    "preventive lessons accurately without inventing unconfirmed causes."
                ),
                reflect_mission=(
                    "Analyze historical production incidents, recurring root causes, failed fixes "
                    "to avoid, and evidence-backed resolutions. Cite exact incident codes."
                ),
                enable_text_search=True,
                enable_temporal_retrieval=True,
                enable_graph_retrieval=True,
                enable_reranking=True,
            )
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            raise HindsightUnavailableError(
                f"Failed to initialize Hindsight bank '{bank_id}' at {self.base_url}: {detail}"
            ) from exc
        finally:
            await client.aclose()

    async def retain_incident(
        self,
        *,
        bank_id: str,
        incident: dict[str, Any],
        db: Session | None = None,
        org_id: str | None = None,
        update_mode: str = "replace",
    ) -> str:
        code = str(incident.get("incident_code") or incident.get("id"))
        content = format_incident_for_hindsight(incident)
        occurred = incident.get("occurred_at")
        if isinstance(occurred, datetime):
            ts_val: datetime | str | None = occurred.astimezone(timezone.utc).isoformat()
        elif isinstance(occurred, str) and occurred.strip():
            ts_val = occurred
        else:
            ts_val = datetime.now(timezone.utc).isoformat()

        metadata = {
            "incident_code": code,
            "service": str(incident.get("service", "")),
            "outcome": str(incident.get("outcome", "unknown")),
            "status": str(incident.get("status", "active")),
            "data_origin": str(incident.get("data_origin", "synthetic_demo")),
            "verification_status": str(incident.get("verification_status", "unverified")),
        }
        tags = [str(t) for t in (incident.get("pattern_tags") or []) if t]
        if incident.get("no_prior_match"):
            tags.append("no_prior_match")
        if incident.get("service"):
            tags.append(f"service:{str(incident['service']).lower().replace(' ', '_')}")

        client = self._build_client()
        try:
            await client.aretain(
                bank_id=bank_id,
                content=content,
                timestamp=ts_val,
                context=f"Incident {code} on {incident.get('service', 'unknown')}",
                document_id=code,
                metadata=metadata,
                tags=tags or None,
                update_mode=update_mode,
                retain_async=False,
            )
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            raise HindsightUnavailableError(
                f"Hindsight retain failed for {code} in bank '{bank_id}': {detail}"
            ) from exc
        finally:
            await client.aclose()

        self._log_memory_action(
            db,
            org_id,
            "retain",
            f"Retained {code} ({incident.get('service', '')}): {incident.get('title', '')}",
            1,
        )
        return f"{bank_id}:{code}"

    async def recall_queries(
        self,
        *,
        bank_id: str,
        queries: list[str],
        db: Session | None = None,
        org_id: str | None = None,
        budget: str = "mid",
        max_tokens: int = 3072,
        include_entities: bool = True,
        tags: list[str] | None = None,
    ) -> list[RecalledMemoryItem]:
        cleaned_queries = [q.strip() for q in queries if q and q.strip()]
        if not cleaned_queries:
            return []

        client = self._build_client()
        try:
            raw_responses = await asyncio.gather(
                *[
                    asyncio.wait_for(
                        client.arecall(
                            bank_id=bank_id,
                            query=q,
                            budget=budget,
                            max_tokens=max_tokens,
                            include_entities=include_entities,
                            tags=tags,
                        ),
                        timeout=self.timeout,
                    )
                    for q in cleaned_queries
                ],
                return_exceptions=True,
            )
            valid_pairs: list[tuple[str, Any]] = []
            errors: list[BaseException] = []
            for q, resp in zip(cleaned_queries, raw_responses):
                if isinstance(resp, BaseException):
                    errors.append(resp)
                    logger.warning("Hindsight recall query failed in bank '%s' (%s): %s", bank_id, q[:80], resp)
                else:
                    valid_pairs.append((q, resp))
            if not valid_pairs:
                first_err = errors[0] if errors else RuntimeError("Unknown recall failure")
                detail = str(first_err) or type(first_err).__name__
                raise HindsightUnavailableError(
                    f"Hindsight recall failed in bank '{bank_id}': {detail}"
                ) from first_err
        except HindsightUnavailableError:
            raise
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            raise HindsightUnavailableError(
                f"Hindsight recall failed in bank '{bank_id}': {detail}"
            ) from exc
        finally:
            await client.aclose()

        merged: dict[str, RecalledMemoryItem] = {}
        for q, resp in valid_pairs:
            results = getattr(resp, "results", None) or []
            for idx, item in enumerate(results, start=1):
                meta = dict(getattr(item, "metadata", None) or {})
                doc_id = getattr(item, "document_id", None)
                inc_code = meta.get("incident_code") or (doc_id if doc_id and str(doc_id).startswith("INC-") else None)
                dedup_key = inc_code or doc_id or getattr(item, "id", None) or item.text[:120]

                scores_obj = getattr(item, "scores", None)
                real_score: float | None = None
                scores_detail: dict[str, float | None] = {}
                if scores_obj is not None:
                    final_val = getattr(scores_obj, "final", None)
                    if final_val is not None:
                        real_score = float(final_val)
                    scores_detail = {
                        "final": float(final_val) if final_val is not None else None,
                        "reranker": float(scores_obj.reranker) if getattr(scores_obj, "reranker", None) is not None else None,
                        "semantic": float(scores_obj.semantic) if getattr(scores_obj, "semantic", None) is not None else None,
                        "keyword": float(scores_obj.keyword) if getattr(scores_obj, "keyword", None) is not None else None,
                    }

                existing = merged.get(dedup_key)
                if existing is None:
                    merged[dedup_key] = RecalledMemoryItem(
                        id=str(getattr(item, "id", dedup_key)),
                        text=item.text,
                        document_id=doc_id,
                        source_incident_code=inc_code,
                        rank=idx,
                        score=real_score,
                        scores_detail=scores_detail,
                        metadata=meta,
                        tags=list(getattr(item, "tags", None) or []),
                        entities=list(getattr(item, "entities", None) or []),
                        context=getattr(item, "context", None),
                        matched_queries=[q],
                    )
                else:
                    if q not in existing.matched_queries:
                        existing.matched_queries.append(q)
                    if real_score is not None and (existing.score is None or real_score > existing.score):
                        existing.score = real_score
                        existing.scores_detail = scores_detail
                    if idx < existing.rank:
                        existing.rank = idx
                    if len(item.text) > len(existing.text):
                        existing.text = item.text

        ordered = sorted(
            merged.values(),
            key=lambda m: (
                -(m.score if m.score is not None else -1.0),
                -len(m.matched_queries),
                m.rank,
            ),
        )
        for rank_idx, item in enumerate(ordered, start=1):
            item.rank = rank_idx

        self._log_memory_action(
            db,
            org_id,
            "recall",
            " | ".join(cleaned_queries[:4]),
            len(ordered),
        )
        return ordered

    async def reflect_query(
        self,
        *,
        bank_id: str,
        query: str,
        db: Session | None = None,
        org_id: str | None = None,
        budget: str = "mid",
        context: str | None = None,
    ) -> ReflectResult:
        client = self._build_client()
        try:
            resp = await asyncio.wait_for(
                client.areflect(
                    bank_id=bank_id,
                    query=query,
                    budget=budget,
                    context=context,
                    include_facts=True,
                ),
                timeout=self.timeout,
            )
        except asyncio.TimeoutError as exc:
            raise HindsightUnavailableError(
                f"Hindsight reflect timed out after {self.timeout:.0f}s in bank '{bank_id}'."
            ) from exc
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            raise HindsightUnavailableError(
                f"Hindsight reflect failed in bank '{bank_id}': {detail}"
            ) from exc
        finally:
            await client.aclose()

        based_on = []
        raw_based_on = getattr(resp, "based_on", None)
        if raw_based_on is not None:
            memories = getattr(raw_based_on, "memories", None) or []
            for mem in memories:
                based_on.append(
                    {
                        "id": getattr(mem, "id", None),
                        "text": getattr(mem, "text", None),
                        "type": getattr(mem, "type", None),
                    }
                )

        self._log_memory_action(
            db,
            org_id,
            "reflect",
            query,
            len(based_on),
        )
        return ReflectResult(text=resp.text, based_on_memories=based_on)
