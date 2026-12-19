"""Alert webhook normalizer supporting Prometheus Alertmanager, PagerDuty, Datadog, and generic JSON."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

from app.schemas.incident import IncidentCreate

_SEVERITY_MAP: dict[str, str] = {
    "critical": "critical",
    "crit": "critical",
    "sev1": "critical",
    "p1": "critical",
    "page": "critical",
    "fatal": "critical",
    "emergency": "critical",
    "high": "high",
    "error": "high",
    "err": "high",
    "sev2": "high",
    "p2": "high",
    "alert": "high",
    "medium": "medium",
    "warn": "medium",
    "warning": "medium",
    "sev3": "medium",
    "p3": "medium",
    "low": "low",
    "info": "low",
    "informational": "low",
    "sev4": "low",
    "p4": "low",
    "ok": "low",
}


def _map_severity(raw: Any, default: str = "high") -> str:
    if raw is None:
        return default
    token = str(raw).strip().lower()
    return _SEVERITY_MAP.get(token, default)


def _parse_iso_dt(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if text.startswith("0001-01-01"):
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except ValueError:
        return None


def _ensure_str_list(val: Any) -> list[str]:
    if not val:
        return []
    if isinstance(val, list):
        return [str(item).strip() for item in val if str(item).strip()]
    if isinstance(val, str):
        return [part.strip() for part in val.splitlines() if part.strip()]
    return [str(val).strip()]


def _clamp_title(raw: str, fallback: str) -> str:
    clean = (raw or "").strip() or fallback
    if len(clean) < 3:
        clean = f"Alert: {clean}"
    return clean[:300]


def _clamp_description(raw: str, title: str, service: str) -> str:
    clean = (raw or "").strip()
    if len(clean) < 5:
        clean = f"Webhook alert triggered for {service}: {title}"
    return clean


def _detect_source(payload: dict[str, Any], requested: str) -> str:
    if requested != "auto":
        return requested
    alerts = payload.get("alerts")
    if isinstance(alerts, list) and alerts:
        return "alertmanager"
    if isinstance(payload.get("event"), dict) or isinstance(payload.get("incident"), dict):
        return "pagerduty"
    messages = payload.get("messages")
    if isinstance(messages, list) and messages and isinstance(messages[0], dict) and "incident" in messages[0]:
        return "pagerduty"
    if any(k in payload for k in ("alert_type", "alert_title", "alert_status", "org", "snapshot")) or (
        isinstance(payload.get("tags"), (str, list)) and ("title" in payload or "event_title" in payload)
    ):
        return "datadog"
    return "generic"


def _parse_alertmanager(payload: dict[str, Any]) -> IncidentCreate:
    alerts = payload.get("alerts")
    if not isinstance(alerts, list) or not alerts:
        raise ValueError("Alertmanager webhook requires a non-empty 'alerts' list")

    firing = [a for a in alerts if isinstance(a, dict) and str(a.get("status", "")).lower() == "firing"]
    primary = firing[0] if firing else alerts[0]
    if not isinstance(primary, dict):
        raise ValueError("Malformed alert entry in Alertmanager payload")

    labels = {**(payload.get("commonLabels") or {}), **(primary.get("labels") or {})}
    annotations = {**(payload.get("commonAnnotations") or {}), **(primary.get("annotations") or {})}

    service = str(
        labels.get("service")
        or labels.get("app")
        or labels.get("job")
        or labels.get("namespace")
        or "platform-service"
    ).strip()[:120]
    alertname = str(labels.get("alertname") or "ProductionAlert").strip()
    severity = _map_severity(labels.get("severity") or labels.get("priority"), default="high")

    title = _clamp_title(
        str(annotations.get("summary") or f"{alertname} firing on {service}"),
        fallback=f"{alertname} on {service}",
    )
    label_summary = ", ".join(f"{k}={v}" for k, v in sorted(labels.items()) if v)
    desc_raw = str(annotations.get("description") or annotations.get("summary") or "")
    if label_summary:
        desc_raw = f"{desc_raw}\nLabels: {label_summary}".strip()
    description = _clamp_description(desc_raw, title, service)

    error_msgs = _ensure_str_list(annotations.get("error") or labels.get("error"))
    if not error_msgs:
        error_msgs = [title]

    deploys = _ensure_str_list(annotations.get("deployment_changes") or annotations.get("recent_deploy"))
    for key in ("version", "revision", "deployment", "commit"):
        if labels.get(key):
            deploys.append(f"Alert label {key}={labels[key]}")

    log_parts = [
        str(annotations.get("log_evidence") or annotations.get("log_excerpt") or "").strip(),
        f"[Alertmanager:{primary.get('status', 'firing')}] alert={alertname} service={service} severity={severity}",
    ]
    if annotations.get("description"):
        log_parts.append(str(annotations["description"]))
    log_evidence = "\n".join(p for p in log_parts if p)

    return IncidentCreate(
        title=title,
        description=description,
        severity=severity,  # type: ignore[arg-type]
        service=service,
        occurred_at=_parse_iso_dt(primary.get("startsAt")),
        error_messages=error_msgs,
        log_evidence=log_evidence,
        deployment_changes=deploys,
        verification_status="webhook_alert",
        source_url=primary.get("generatorURL") or payload.get("externalURL"),
        data_origin="synthetic_demo",
    )


def _parse_pagerduty(payload: dict[str, Any]) -> IncidentCreate:
    if isinstance(payload.get("event"), dict) and isinstance(payload["event"].get("data"), dict):
        inc_obj = payload["event"]["data"]
    elif isinstance(payload.get("incident"), dict):
        inc_obj = payload["incident"]
    elif isinstance(payload.get("messages"), list) and payload["messages"]:
        inc_obj = (payload["messages"][0] or {}).get("incident") or payload["messages"][0]
    else:
        raise ValueError("PagerDuty payload missing 'event.data', 'incident', or 'messages'")

    service_val = inc_obj.get("service")
    if isinstance(service_val, dict):
        service = str(service_val.get("summary") or service_val.get("name") or "pagerduty-service")
    else:
        service = str(service_val or payload.get("service") or "pagerduty-service")
    service = service.strip()[:120]

    priority_obj = inc_obj.get("priority") if isinstance(inc_obj.get("priority"), dict) else {}
    sev_raw = priority_obj.get("summary") or priority_obj.get("name") or inc_obj.get("severity") or inc_obj.get("urgency")
    severity = _map_severity(sev_raw, default="high")
    if str(inc_obj.get("urgency", "")).lower() == "high" and severity == "high" and "p1" in str(inc_obj.get("title", "")).lower():
        severity = "critical"

    title = _clamp_title(
        str(inc_obj.get("title") or inc_obj.get("summary") or ""),
        fallback=f"PagerDuty alert on {service}",
    )

    body_obj = inc_obj.get("body") if isinstance(inc_obj.get("body"), dict) else {}
    custom_details = body_obj.get("details") if isinstance(body_obj.get("details"), dict) else {}
    if not custom_details and isinstance(inc_obj.get("custom_details"), dict):
        custom_details = inc_obj["custom_details"]

    desc_raw = str(
        inc_obj.get("description")
        or custom_details.get("description")
        or (body_obj.get("details") if isinstance(body_obj.get("details"), str) else "")
        or f"PagerDuty incident triggered on {service}: {title}"
    )
    description = _clamp_description(desc_raw, title, service)

    log_evidence = str(
        custom_details.get("log_evidence")
        or custom_details.get("logs")
        or (json.dumps(custom_details, indent=2) if custom_details else desc_raw)
    )
    deploys = _ensure_str_list(custom_details.get("deployment_changes") or custom_details.get("release"))
    errors = _ensure_str_list(custom_details.get("error_messages") or custom_details.get("error")) or [title]

    return IncidentCreate(
        title=title,
        description=description,
        severity=severity,  # type: ignore[arg-type]
        service=service,
        occurred_at=_parse_iso_dt(inc_obj.get("created_at")),
        error_messages=errors,
        log_evidence=log_evidence,
        deployment_changes=deploys,
        verification_status="webhook_alert",
        source_url=inc_obj.get("html_url"),
        data_origin="synthetic_demo",
    )


def _parse_datadog(payload: dict[str, Any]) -> IncidentCreate:
    raw_tags = payload.get("tags")
    if isinstance(raw_tags, str):
        tags = [t.strip() for t in re.split(r"[,\s]+", raw_tags) if t.strip()]
    elif isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = []

    tag_kv: dict[str, str] = {}
    for tag in tags:
        if ":" in tag:
            k, v = tag.split(":", 1)
            tag_kv[k.strip().lower()] = v.strip()

    service = str(
        tag_kv.get("service")
        or payload.get("service")
        or payload.get("host")
        or "datadog-monitored-service"
    ).strip()[:120]

    severity = _map_severity(
        tag_kv.get("severity") or tag_kv.get("priority") or payload.get("priority") or payload.get("alert_type"),
        default="high",
    )
    title = _clamp_title(
        str(payload.get("title") or payload.get("alert_title") or payload.get("event_title") or ""),
        fallback=f"Datadog monitor alert on {service}",
    )
    body = str(payload.get("body") or payload.get("text") or "").strip()
    description = _clamp_description(body, title, service)

    deploys = _ensure_str_list(payload.get("deployment_changes"))
    for key in ("version", "deploy", "release", "commit"):
        if tag_kv.get(key):
            deploys.append(f"Datadog tag {key}:{tag_kv[key]}")

    log_evidence = str(
        payload.get("log_evidence")
        or (f"[Datadog:{payload.get('alert_type', 'alert')}] {body}\nTags: {', '.join(tags)}".strip())
    )
    errors = _ensure_str_list(payload.get("error_messages")) or [title]

    return IncidentCreate(
        title=title,
        description=description,
        severity=severity,  # type: ignore[arg-type]
        service=service,
        occurred_at=_parse_iso_dt(payload.get("occurred_at") or payload.get("date")),
        error_messages=errors,
        log_evidence=log_evidence,
        deployment_changes=deploys,
        verification_status="webhook_alert",
        source_url=payload.get("link") or payload.get("event_url"),
        data_origin="synthetic_demo",
    )


def _parse_generic(payload: dict[str, Any]) -> IncidentCreate:
    title_raw = str(payload.get("title") or payload.get("summary") or payload.get("alertname") or "").strip()
    desc_raw = str(payload.get("description") or payload.get("message") or payload.get("details") or "").strip()
    if not title_raw and not desc_raw:
        raise ValueError("Webhook payload must include alert details (e.g. 'alerts', 'event', 'title', or 'description')")

    service = str(payload.get("service") or payload.get("app") or "production-service").strip()[:120]
    severity = _map_severity(payload.get("severity") or payload.get("priority"), default="high")
    title = _clamp_title(title_raw, fallback=f"Alert on {service}")
    description = _clamp_description(desc_raw, title, service)

    return IncidentCreate(
        title=title,
        description=description,
        severity=severity,  # type: ignore[arg-type]
        service=service,
        occurred_at=_parse_iso_dt(payload.get("occurred_at") or payload.get("timestamp")),
        error_messages=_ensure_str_list(payload.get("error_messages") or payload.get("errors")) or [title],
        log_evidence=str(payload.get("log_evidence") or payload.get("logs") or desc_raw or ""),
        deployment_changes=_ensure_str_list(payload.get("deployment_changes")),
        aliases=_ensure_str_list(payload.get("aliases")),
        pattern_tags=_ensure_str_list(payload.get("pattern_tags")),
        verification_status="webhook_alert",
        source_url=payload.get("source_url") or payload.get("url"),
        data_origin="synthetic_demo",
    )


_PARSERS = {
    "alertmanager": _parse_alertmanager,
    "pagerduty": _parse_pagerduty,
    "datadog": _parse_datadog,
    "generic": _parse_generic,
}


def normalize_alert_webhook(
    payload: dict[str, Any],
    source: str = "auto",
) -> tuple[str, IncidentCreate]:
    """Normalize an incoming monitoring webhook JSON body into an IncidentCreate object."""
    if not isinstance(payload, dict) or not payload:
        raise ValueError("Webhook body must be a non-empty JSON object")
    detected = _detect_source(payload, source)
    parser = _PARSERS.get(detected)
    if parser is None:
        raise ValueError(f"Unsupported webhook source '{source}'")
    return detected, parser(payload)
