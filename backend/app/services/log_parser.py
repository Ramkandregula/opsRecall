"""Structured log parser extracting technical signals and chart series."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

SIGNAL_PATTERNS: dict[str, list[str]] = {
    "connection_pool_exhaustion": [
        "connection pool exhausted",
        "pool exhausted",
        "too many connections",
        "remaining connection slots",
        "pool timeout",
        "timeout waiting for connection",
        "hikaripool",
        "max_connections",
        "pgbouncer",
        "pool_size",
        "cannot acquire connection",
    ],
    "db_latency_or_lock": [
        "slow query",
        "query duration",
        "deadlock",
        "lock wait timeout",
        "statement timeout",
        "database latency",
        "sequential scan",
        "replication lag",
    ],
    "db_connection_timeout": [
        "database connection timeout",
        "could not connect to server",
        "db timeout",
        "psycopg",
        "connection to database lost",
    ],
    "network_connectivity": [
        "no route to host",
        "network is unreachable",
        "dns resolution failed",
        "nxdomain",
        "temporary failure in name resolution",
        "packet loss",
        "enetunreach",
        "ehostunreach",
        "etimedout",
        "bgp",
        "nat gateway",
        "vpc peering",
        "upstream connect error",
        "upstream connect error or disconnect/reset",
        "route mismatch",
        "connection reset by peer",
        "dial tcp",
    ],
    "http_503_unavailable": [
        "503",
        "service unavailable",
        "no healthy upstream",
        "gateway down",
        "bad gateway",
        "502",
        "504",
        "gateway timeout",
    ],
    "auth_token_failure": [
        "401",
        "403",
        "invalid signature",
        "jwt",
        "token expired",
        "signing key",
        "jwks",
        "unauthorized",
        "authentication failure",
        "invalid user",
        "failed password",
        "sshd",
    ],
    "deployment_regression": [
        "crashloopbackoff",
        "modulenotfounderror",
        "importerror",
        "keyerror",
        "undefined method",
        "nomethoderror",
        "schema mismatch",
        "migration failed",
        "imagepullbackoff",
        "exit code 1)",
        "exit code: 1",
        "dependency",
        "incompatible version",
        "missing secret",
    ],
    "queue_backlog": [
        "consumer lag",
        "queue depth",
        "dead letter",
        "dlq",
        "broker unavailable",
        "kafka",
        "rabbitmq",
        "sqs",
        "delivery delay",
        "worker starved",
    ],
    "memory_cpu_saturation": [
        "out of memory",
        "oomkilled",
        "java.lang.outofmemoryerror",
        "gc overhead",
        "heap",
        "cpu throttling",
        "high cpu",
        "cpu utilization",
        "cpu 100%",
        "load average",
        "memory limit",
    ],
    "disk_exhaustion": [
        "no space left on device",
        "enospc",
        "disk full",
        "read-only file system",
        "inode",
        "100% full",
    ],
    "ssl_certificate_expiry": [
        "certificate has expired",
        "x509",
        "tls handshake",
        "ssl_error",
        "certificate verify failed",
        "notafter",
    ],
    "cache_failure": [
        "redis",
        "memcached",
        "cache miss",
        "maxmemory",
        "evicted keys",
        "cache stampede",
    ],
}

TIMESTAMP_RE = re.compile(
    r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?|\d{2}:\d{2}:\d{2}|\[\d{2}/[A-Za-z]{3}/\d{4}:\d{2}:\d{2}:\d{2})"
)
HTTP_STATUS_RE = re.compile(r"\b(400|401|403|404|408|429|500|502|503|504)\b")
LEVEL_RE = re.compile(r"\b(CRITICAL|FATAL|ERROR|ERR|WARN|WARNING|INFO|DEBUG)\b", re.IGNORECASE)


@dataclass
class LogAnalysisResult:
    total_lines: int
    error_lines: int
    warning_lines: int
    detected_signals: list[str]
    signal_counts: dict[str, int]
    http_status_counts: dict[str, int]
    error_counts_by_type: list[dict[str, Any]]
    error_rate_series: list[dict[str, Any]]
    sample_error_lines: list[str]
    evidence_summary: str
    raw_matches: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "total_lines": self.total_lines,
            "error_lines": self.error_lines,
            "warning_lines": self.warning_lines,
            "detected_signals": self.detected_signals,
            "signal_counts": self.signal_counts,
            "http_status_counts": self.http_status_counts,
            "error_counts_by_type": self.error_counts_by_type,
            "error_rate_series": self.error_rate_series,
            "sample_error_lines": self.sample_error_lines,
            "evidence_summary": self.evidence_summary,
        }


def analyze_logs(
    log_text: str | None,
    error_messages: list[str] | None = None,
    deployment_changes: list[str] | None = None,
) -> LogAnalysisResult:
    """Parse raw logs and error messages into structured technical signals and chart series."""
    combined_lines: list[str] = []
    if log_text:
        combined_lines.extend(line.strip() for line in log_text.splitlines() if line.strip())
    if error_messages:
        for err in error_messages:
            if err and err.strip() and err.strip() not in combined_lines:
                combined_lines.append(err.strip())

    signal_counts: Counter[str] = Counter()
    http_counts: Counter[str] = Counter()
    raw_matches: dict[str, list[str]] = defaultdict(list)
    bucket_totals: dict[str, int] = defaultdict(int)
    bucket_errors: dict[str, int] = defaultdict(int)
    sample_error_lines: list[str] = []
    error_lines = 0
    warning_lines = 0

    for idx, line in enumerate(combined_lines):
        lower = line.lower()
        level_match = LEVEL_RE.search(line)
        level = level_match.group(1).upper() if level_match else ""
        is_error = level in {"CRITICAL", "FATAL", "ERROR", "ERR"} or any(
            tok in lower for tok in ("error", "exception", "failed", "exhausted", "timeout", "503", "502", "504", "500")
        )
        is_warn = level in {"WARN", "WARNING"}

        if is_error:
            error_lines += 1
            if len(sample_error_lines) < 8:
                sample_error_lines.append(line[:240])
        elif is_warn:
            warning_lines += 1

        ts_match = TIMESTAMP_RE.search(line)
        if ts_match:
            raw_ts = ts_match.group(1).lstrip("[")
            bucket = raw_ts[-8:-3] if len(raw_ts) >= 8 else raw_ts
        else:
            bucket = f"T+{idx + 1}"
        bucket_totals[bucket] += 1
        if is_error:
            bucket_errors[bucket] += 1

        for code in HTTP_STATUS_RE.findall(line):
            http_counts[code] += 1

        for signal_name, patterns in SIGNAL_PATTERNS.items():
            for pat in patterns:
                if pat in lower:
                    signal_counts[signal_name] += 1
                    if len(raw_matches[signal_name]) < 3:
                        raw_matches[signal_name].append(line[:200])
                    break

    detected_signals = [sig for sig, _ in signal_counts.most_common()]

    error_counts_by_type = [
        {
            "type": sig.replace("_", " ").title(),
            "signal": sig,
            "count": count,
        }
        for sig, count in signal_counts.most_common(6)
    ]
    if not error_counts_by_type and error_lines > 0:
        error_counts_by_type = [{"type": "General Errors", "signal": "general_error", "count": error_lines}]

    error_rate_series = []
    for bucket in list(bucket_totals.keys())[:12]:
        tot = bucket_totals[bucket]
        errs = bucket_errors[bucket]
        rate = round((errs / tot) * 100, 1) if tot else 0.0
        error_rate_series.append(
            {
                "time": bucket,
                "errors": errs,
                "total": tot,
                "rate": rate,
            }
        )

    changes_note = (
        f" Recent changes noted: {', '.join(deployment_changes[:3])}."
        if deployment_changes
        else ""
    )
    if detected_signals:
        top_signals = ", ".join(s.replace("_", " ") for s in detected_signals[:4])
        evidence_summary = (
            f"Analyzed {len(combined_lines)} log lines ({error_lines} errors, {warning_lines} warnings). "
            f"Primary technical signals: {top_signals}.{changes_note}"
        )
    elif combined_lines:
        evidence_summary = (
            f"Analyzed {len(combined_lines)} log lines ({error_lines} errors, {warning_lines} warnings). "
            f"No specific known failure signature matched.{changes_note}"
        )
    else:
        evidence_summary = f"No log lines provided for analysis.{changes_note}"

    return LogAnalysisResult(
        total_lines=len(combined_lines),
        error_lines=error_lines,
        warning_lines=warning_lines,
        detected_signals=detected_signals,
        signal_counts=dict(signal_counts),
        http_status_counts=dict(http_counts),
        error_counts_by_type=error_counts_by_type,
        error_rate_series=error_rate_series,
        sample_error_lines=sample_error_lines,
        evidence_summary=evidence_summary,
        raw_matches=dict(raw_matches),
    )
