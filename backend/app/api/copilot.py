"""Interactive AI Incident Copilot API endpoints."""

from __future__ import annotations

import json

from fastapi import APIRouter, Depends, Query
from sqlalchemy import asc, desc
from sqlalchemy.orm import Session
from sse_starlette.sse import EventSourceResponse

from app.db.models import CopilotMessage, Organization
from app.db.session import get_db
from app.schemas.investigation import CopilotChatRequest
from app.services.auth_service import get_current_org
from app.services.copilot_service import handle_copilot_chat

router = APIRouter(prefix="/copilot", tags=["copilot"])


@router.post("/chat")
async def copilot_chat(
    payload: CopilotChatRequest,
    stream: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    result = await handle_copilot_chat(
        db,
        current_org,
        message=payload.message,
        incident_id=payload.incident_id,
        conversation_id=payload.conversation_id,
    )
    if not stream:
        return result

    async def sse_gen():
        answer = result["answer"]
        words = answer.split(" ")
        for idx in range(0, len(words), 6):
            chunk = " ".join(words[idx : idx + 6]) + (" " if idx + 6 < len(words) else "")
            yield {"event": "token", "data": json.dumps({"token": chunk})}
        yield {"event": "done", "data": json.dumps(result)}

    return EventSourceResponse(sse_gen())


@router.get("/conversations")
def list_copilot_conversations(
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    rows = (
        db.query(CopilotMessage)
        .filter(CopilotMessage.org_id == current_org.id)
        .order_by(desc(CopilotMessage.created_at))
        .limit(100)
        .all()
    )
    seen: dict[str, dict] = {}
    for row in rows:
        if row.conversation_id not in seen:
            seen[row.conversation_id] = {
                "conversation_id": row.conversation_id,
                "incident_id": row.incident_id,
                "last_message": row.content[:140],
                "updated_at": row.created_at,
            }
    return list(seen.values())


@router.get("/conversations/{conversation_id}")
def get_copilot_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    current_org: Organization = Depends(get_current_org),
):
    rows = (
        db.query(CopilotMessage)
        .filter(
            CopilotMessage.org_id == current_org.id,
            CopilotMessage.conversation_id == conversation_id,
        )
        .order_by(asc(CopilotMessage.created_at))
        .all()
    )
    return {
        "conversation_id": conversation_id,
        "messages": [
            {
                "id": r.id,
                "role": r.role,
                "content": r.content,
                "cited_incidents": r.cited_incidents,
                "answer_source": r.answer_source,
                "recalled_count": r.recalled_count,
                "confidence_label": r.confidence_label,
                "created_at": r.created_at,
            }
            for r in rows
        ],
    }
