"""Importers and normalizers for public incident postmortems and real log datasets.

Preserves strict data-origin honesty:
- Log-only datasets (e.g., Rootly Apache/OpenSSH logs) NEVER invent a root cause;
  they set verification_status='log_only_unverified_cause' and root_cause=None.
- Public postmortems retain source_url and verification_status='verified_public_postmortem'.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

ROOTLY_BASE_RAW = "https://raw.githubusercontent.com/Rootly-AI-Labs/logs-dataset/main"


def validate_incident_record(record: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a single incident record to match the OpsRecall incidents table."""
    required = ("incident_code", "title", "description", "service", "data_origin", "verification_status")
    for key in required:
        if not record.get(key):
            raise ValueError(f"Incident {record.get('incident_code', '<unknown>')} missing required field '{key}'")

    if record["data_origin"] not in {"real_public", "synthetic_demo"}:
        raise ValueError(f"Invalid data_origin '{record['data_origin']}' on {record['incident_code']}")

    if record["data_origin"] == "real_public" and not record.get("source_url"):
        raise ValueError(f"real_public incident {record['incident_code']} must include source_url")

    defaults: dict[str, Any] = {
        "severity": "high",
        "status": "resolved" if record.get("successful_resolution") else "active",
        "occurred_at": "2026-01-15T10:00:00Z",
        "resolved_at": None,
        "error_messages": [],
        "log_evidence": "",
        "deployment_changes": [],
        "root_cause": None,
        "investigation_steps": [],
        "failed_fixes": [],
        "successful_resolution": None,
        "engineer_feedback": None,
        "outcome": "fixed" if record.get("successful_resolution") else "unknown",
        "related_incident_ids": [],
        "pattern_tags": [],
        "aliases": [],
        "match_status": "pending",
        "no_prior_match": False,
    }
    merged = {**defaults, **record}
    return merged


def parse_rootly_apache_logs(
    log_text: str,
    *,
    incident_code: str,
    title: str = "Apache HTTP Server error burst observed in production logs",
    source_url: str = "https://github.com/Rootly-AI-Labs/logs-dataset",
) -> dict[str, Any]:
    """Convert raw Rootly Apache error log lines into an honest log-only incident record."""
    lines = [line.strip() for line in log_text.splitlines() if line.strip()][:25]
    errors = [line for line in lines if any(k in line.lower() for k in ("error", "emerg", "crit", "500", "503", "denied"))][:6]
    if not errors:
        errors = lines[:4]
    return validate_incident_record(
        {
            "incident_code": incident_code,
            "title": title,
            "description": (
                "Real Apache HTTP server error log excerpt imported from Rootly AI Labs logs-dataset. "
                "Logs capture runtime errors and worker/client failures; root cause is not established from logs alone."
            ),
            "severity": "medium",
            "status": "active",
            "service": "Apache Web Server",
            "aliases": ["apache", "httpd", "web proxy", "edge http"],
            "error_messages": errors,
            "log_evidence": "\n".join(lines),
            "root_cause": None,
            "successful_resolution": None,
            "outcome": "unknown",
            "pattern_tags": ["apache_logs", "http_errors", "log_only"],
            "data_origin": "real_public",
            "verification_status": "log_only_unverified_cause",
            "source_url": source_url,
        }
    )


def parse_rootly_openssh_logs(
    log_text: str,
    *,
    incident_code: str,
    title: str = "OpenSSH authentication failures and invalid-user brute probes",
    source_url: str = "https://github.com/Rootly-AI-Labs/logs-dataset",
) -> dict[str, Any]:
    """Convert raw Rootly OpenSSH log lines into an honest log-only incident record."""
    lines = [line.strip() for line in log_text.splitlines() if line.strip()][:25]
    errors = [
        line
        for line in lines
        if any(k in line.lower() for k in ("failed password", "invalid user", "authentication failure", "disconnected", "error"))
    ][:6]
    if not errors:
        errors = lines[:4]
    return validate_incident_record(
        {
            "incident_code": incident_code,
            "title": title,
            "description": (
                "Real OpenSSH daemon authentication and connection error log excerpt imported from Rootly AI Labs logs-dataset. "
                "Root cause requires host/network investigation and is not inferred solely from log lines."
            ),
            "severity": "medium",
            "status": "active",
            "service": "OpenSSH Bastion",
            "aliases": ["sshd", "ssh", "bastion", "authentication"],
            "error_messages": errors,
            "log_evidence": "\n".join(lines),
            "root_cause": None,
            "successful_resolution": None,
            "outcome": "unknown",
            "pattern_tags": ["openssh_logs", "auth_failures", "log_only"],
            "data_origin": "real_public",
            "verification_status": "log_only_unverified_cause",
            "source_url": source_url,
        }
    )


def convert_opensre_record(record: dict[str, Any], *, incident_code: str) -> dict[str, Any]:
    """Normalize an OpenSRE trajectory record into the OpsRecall incident schema."""
    is_real = str(record.get("source", "")).lower() == "real"
    company = record.get("source_company") or "External Infrastructure"
    category = str(record.get("true_category") or "incident").strip()
    trap_actions = [f"Avoid trap action: {t}" for t in (record.get("trap_actions") or [])]
    return validate_incident_record(
        {
            "incident_code": incident_code,
            "title": f"[{company}] {category.replace('_', ' ').title()} incident",
            "description": str(record.get("incident", "")),
            "severity": "high",
            "status": "resolved" if record.get("answer") else "active",
            "service": str(company),
            "aliases": [company.lower(), category],
            "error_messages": [str(record.get("incident", ""))[:200]],
            "root_cause": str(record.get("answer") or ""),
            "failed_fixes": trap_actions,
            "successful_resolution": str(record.get("answer") or ""),
            "outcome": "fixed" if record.get("answer") else "unknown",
            "pattern_tags": [category, "opensre"],
            "data_origin": "real_public" if is_real else "synthetic_demo",
            "verification_status": "verified_public_postmortem" if is_real else "synthetic_benchmark",
            "source_url": record.get("source_url") or "https://huggingface.co/datasets/w3joe/opensre",
        }
    )


def convert_logchain_record(record: dict[str, Any], *, incident_code: str) -> dict[str, Any]:
    """Normalize an annotated Logchain incident record into the OpsRecall incident schema."""
    logs = record.get("logs") or record.get("log_evidence") or ""
    if isinstance(logs, list):
        logs = "\n".join(str(x) for x in logs)
    return validate_incident_record(
        {
            "incident_code": incident_code,
            "title": str(record.get("title") or f"Logchain annotated incident {incident_code}"),
            "description": str(record.get("description") or record.get("summary") or "Annotated system failure from Logchain."),
            "severity": str(record.get("severity") or "high"),
            "status": "resolved" if record.get("resolution") else "active",
            "service": str(record.get("service") or record.get("component") or "Microservice Cluster"),
            "error_messages": list(record.get("errors") or []),
            "log_evidence": str(logs),
            "root_cause": record.get("root_cause"),
            "successful_resolution": record.get("resolution"),
            "outcome": "fixed" if record.get("resolution") else "unknown",
            "pattern_tags": list(record.get("tags") or ["logchain"]),
            "data_origin": "real_public",
            "verification_status": "public_annotated_dataset",
            "source_url": str(record.get("source_url") or "https://github.com/chxmq/logchain"),
        }
    )


def parse_awesome_postmortem_markdown(markdown_text: str, *, start_index: int = 1) -> list[dict[str, Any]]:
    """Extract incident links and summaries from awesome-incident-postmortem markdown bullets."""
    items: list[dict[str, Any]] = []
    link_re = re.compile(r"[-*]\s+\[([^\]]+)\]\((https?://[^)]+)\)(?:\s*[-:]\s*(.*))?")
    idx = start_index
    for line in markdown_text.splitlines():
        m = link_re.search(line)
        if not m:
            continue
        title, url, tail = m.group(1).strip(), m.group(2).strip(), (m.group(3) or "").strip()
        items.append(
            validate_incident_record(
                {
                    "incident_code": f"PUB-{idx:03d}",
                    "title": title[:280],
                    "description": tail or f"Publicly documented engineering incident postmortem: {title}",
                    "severity": "high",
                    "status": "resolved",
                    "service": title.split()[0] if title else "External Service",
                    "root_cause": tail or None,
                    "outcome": "unknown" if not tail else "fixed",
                    "pattern_tags": ["public_postmortem"],
                    "data_origin": "real_public",
                    "verification_status": "verified_public_postmortem",
                    "source_url": url,
                }
            )
        )
        idx += 1
    return items


def fetch_rootly_samples(output_dir: Path) -> list[dict[str, Any]]:
    """Download sample slices of Rootly Apache and OpenSSH logs from GitHub."""
    output_dir.mkdir(parents=True, exist_ok=True)
    imported: list[dict[str, Any]] = []
    counter = 1
    with httpx.Client(timeout=15.0, follow_redirects=True) as client:
        for folder, kind in (("apache", "apache"), ("openssh", "openssh")):
            try:
                listing = client.get(f"https://api.github.com/repos/Rootly-AI-Labs/logs-dataset/contents/{folder}")
                if listing.status_code != 200:
                    continue
                files = [
                    f
                    for f in listing.json()
                    if isinstance(f, dict)
                    and f.get("download_url")
                    and str(f.get("name", "")).lower().endswith(".log")
                ]
                for file_info in files[:2]:
                    name = str(file_info.get("name", ""))
                    if kind == "apache" and "access" in name.lower():
                        # Prefer error logs for incident scenarios, still allow fallback if only error/access
                        if any("error" in str(f.get("name", "")).lower() for f in files):
                            continue
                    resp = client.get(file_info["download_url"])
                    if resp.status_code != 200 or not resp.text.strip():
                        continue
                    sample_text = "\n".join(resp.text.splitlines()[:40])
                    raw_out = output_dir / f"rootly_{kind}_{counter}.log"
                    raw_out.write_text(sample_text, encoding="utf-8")
                    code = f"LOG-{counter:03d}"
                    source_url = file_info.get("html_url") or f"https://github.com/Rootly-AI-Labs/logs-dataset/tree/main/{folder}"
                    if kind == "apache":
                        imported.append(parse_rootly_apache_logs(sample_text, incident_code=code, source_url=source_url))
                    else:
                        imported.append(parse_rootly_openssh_logs(sample_text, incident_code=code, source_url=source_url))
                    counter += 1
            except httpx.HTTPError:
                continue
    return imported


def main() -> None:
    parser = argparse.ArgumentParser(description="Import and normalize public incident data into OpsRecall JSON.")
    parser.add_argument("--source", choices=["rootly", "opensre", "logchain", "awesome"], required=True)
    parser.add_argument("--input", type=Path, help="Path to local input JSON/JSONL/log/markdown file")
    parser.add_argument("--output", type=Path, required=True, help="Output normalized JSON file")
    parser.add_argument("--fetch", action="store_true", help="Fetch sample files directly from public GitHub URLs")
    args = parser.parse_args()

    records: list[dict[str, Any]] = []
    if args.source == "rootly" and args.fetch:
        records = fetch_rootly_samples(args.output.parent)
    elif args.input is not None:
        raw_text = args.input.read_text(encoding="utf-8")
        if args.source == "rootly":
            if "sshd" in raw_text.lower() or "openssh" in args.input.name.lower():
                records = [parse_rootly_openssh_logs(raw_text, incident_code="LOG-001")]
            else:
                records = [parse_rootly_apache_logs(raw_text, incident_code="LOG-001")]
        elif args.source == "opensre":
            data = json.loads(raw_text) if raw_text.strip().startswith("[") else [json.loads(l) for l in raw_text.splitlines() if l.strip()]
            records = [convert_opensre_record(item, incident_code=f"OSRE-{i:03d}") for i, item in enumerate(data, start=1)]
        elif args.source == "logchain":
            data = json.loads(raw_text) if raw_text.strip().startswith("[") else [json.loads(l) for l in raw_text.splitlines() if l.strip()]
            records = [convert_logchain_record(item, incident_code=f"LCHN-{i:03d}") for i, item in enumerate(data, start=1)]
        elif args.source == "awesome":
            records = parse_awesome_postmortem_markdown(raw_text)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(records, indent=2), encoding="utf-8")
    print(f"Wrote {len(records)} normalized records to {args.output}")


if __name__ == "__main__":
    main()
