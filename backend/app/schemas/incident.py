"""Incident API schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class IncidentCreate(BaseModel):
    title: str = Field(min_length=3, max_length=300)
    description: str = Field(min_length=5)
    severity: Literal["critical", "high", "medium", "low"] = "high"
    service: str = Field(min_length=1, max_length=120)
    occurred_at: datetime | None = None
    error_messages: list[str] = Field(default_factory=list)
    log_evidence: str | None = None
    deployment_changes: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    pattern_tags: list[str] = Field(default_factory=list)
    data_origin: Literal["real_public", "synthetic_demo"] = "synthetic_demo"
    verification_status: str = "engineer_submitted"
    source_url: str | None = None
    incident_code: str | None = None


class IncidentResponse(BaseModel):
    id: str
    org_id: str
    incident_code: str
    title: str
    description: str
    severity: str
    status: str
    service: str
    occurred_at: datetime
    resolved_at: datetime | None = None
    error_messages: list[str] = Field(default_factory=list)
    log_evidence: str | None = None
    deployment_changes: list[str] = Field(default_factory=list)
    root_cause: str | None = None
    investigation_steps: list[str] = Field(default_factory=list)
    failed_fixes: list[str] = Field(default_factory=list)
    successful_resolution: str | None = None
    engineer_feedback: str | None = None
    outcome: str
    related_incident_ids: list[str] = Field(default_factory=list)
    pattern_tags: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    data_origin: str
    verification_status: str
    source_url: str | None = None
    retained_in_hindsight: bool
    hindsight_ref: str | None = None
    match_status: str
    match_confidence_label: str | None = None
    no_prior_match: bool
    created_at: datetime
    updated_at: datetime
    latest_investigation_id: str | None = None

    model_config = {"from_attributes": True}


class IncidentDetailResponse(IncidentResponse):
    investigations: list[dict[str, Any]] = Field(default_factory=list)
    postmortem: dict[str, Any] | None = None


class AlertWebhookResponse(BaseModel):
    accepted: bool = True
    detected_source: str
    incident: IncidentResponse
    investigation_started: bool
    investigation_status: str
    investigation_id: str | None = None
    band_room_id: str | None = None
    band_error: str | None = None
