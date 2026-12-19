"""Investigation, feedback, pattern, deployment risk, copilot, and demo schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentEventResponse(BaseModel):
    id: str
    investigation_id: str
    from_agent: str
    to_agent: str | None = None
    event_type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    band_event_id: str | None = None
    duration_ms: int | None = None
    created_at: datetime

    model_config = {"from_attributes": True}


class RetrievedMemoryResponse(BaseModel):
    id: str
    investigation_id: str
    memory_text: str
    source_incident_code: str | None = None
    rank: int
    score: float | None = None
    hindsight_ref: str | None = None

    model_config = {"from_attributes": True}


class RecommendationResponse(BaseModel):
    id: str
    investigation_id: str
    text: str
    supporting_evidence: list[Any] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    requires_approval: bool
    engineer_decision: str | None = None
    from_memory: bool

    model_config = {"from_attributes": True}


class InvestigationResponse(BaseModel):
    id: str
    org_id: str
    incident_id: str
    band_room_id: str | None = None
    status: str
    started_at: datetime
    completed_at: datetime | None = None
    final_diagnosis: dict[str, Any] | None = None
    match_outcome: str | None = None
    confidence_score: float | None = None
    confidence_label: str | None = None
    confidence_breakdown: dict[str, Any] | None = None
    matched_incident_ids: list[str] = Field(default_factory=list)
    confidence_notes: str | None = None
    agent_events: list[AgentEventResponse] = Field(default_factory=list)
    retrieved_memories: list[RetrievedMemoryResponse] = Field(default_factory=list)
    recommendations: list[RecommendationResponse] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class FeedbackRequest(BaseModel):
    outcome: Literal["fixed", "not_fixed", "partially_fixed"]
    notes: str = ""
    root_cause_confirmed: str | None = None
    successful_resolution: str | None = None
    failed_attempts: list[str] = Field(default_factory=list)
    recommendation_decisions: dict[str, str] = Field(default_factory=dict)


class MemoryRecallRequest(BaseModel):
    query: str = Field(min_length=2)
    budget: Literal["low", "mid", "high"] = "mid"
    max_tokens: int = 2048


class MemoryReflectRequest(BaseModel):
    query: str = Field(min_length=2)
    budget: Literal["low", "mid", "high"] = "low"


class DeploymentAssessRequest(BaseModel):
    service: str = Field(min_length=1, max_length=120)
    change_description: str = Field(min_length=3)
    version: str = Field(min_length=1, max_length=64)


class BeforeAfterRequest(BaseModel):
    incident_id: str | None = None
    title: str | None = None
    service: str | None = None
    description: str | None = None
    log_evidence: str | None = None
    deployment_changes: list[str] = Field(default_factory=list)


class CopilotChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    incident_id: str | None = None
    conversation_id: str | None = None
