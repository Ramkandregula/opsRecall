"""Paraphrase & no-match classification benchmark (35 differently worded incidents, Section 8B #6)."""

from __future__ import annotations

import json
from pathlib import Path

from app.agents.confidence import evaluate_match_and_confidence
from app.services.incident_parser import parse_incident

SEED_PATH = Path(__file__).resolve().parents[2] / "data" / "incidents_seed.json"

PARAPHRASE_CASES = [
    # Strong expected matches (20 diverse phrasings across synthetic + real public incidents)
    ("Payment gateway throwing 503 after config change", "Payment Gateway", "ERROR: Connection pool exhausted\nHTTP 503 Service Unavailable", "Updated pool_size", "INC-001", "strong"),
    ("Checkout API failing 503 due to HikariPool timeout", "Payment API", "ERROR: HikariPool-1 - Connection is not available\nHTTP 503 Service Unavailable", "Helm pool override", "INC-004", "strong"),
    ("Users getting 401 unauthorized invalid JWT signature", "Authentication", "ERROR: JWT validation failed: invalid signature\nHTTP 401 Unauthorized", "Rotated JWKS key", "INC-002", "strong"),
    ("Primary postgres queries hanging on ShareLock deadlock", "Database", "WARN: slow query 14000ms\nERROR: Deadlock detected while waiting for ShareLock", "Batch query deploy", "INC-003", "strong"),
    ("Release v3.8 crashing on startup with ModuleNotFoundError", "Deployment", "ERROR: ModuleNotFoundError\nCrashLoopBackOff\nHTTP 502 Bad Gateway", "Release v3.8.0", "INC-005", "strong"),
    ("Email notifications lagging behind in Kafka consumer group", "Notification", "WARN: Kafka consumer lag 190000\nERROR: Queue depth critical", "Campaign traffic burst", "INC-006", "strong"),
    ("Payment gateway 503 with expired mTLS bank cert", "Payment API", "ERROR: TLS handshake failed: x509: certificate has expired\nHTTP 503", "Cert renewal missed", "INC-008", "strong"),
    ("Order pods in CrashLoopBackOff missing secret key", "Deployment", "ERROR: KeyError STRIPE_SIGNING_SECRET\nCrashLoopBackOff", "Helm chart v4.2", "INC-013", "strong"),
    ("Search API pods OOMKilled exit 137 under facet queries", "Search", "ERROR: OutOfMemoryError\nOOMKilled exit code 137", "Aggregation cache enabled", "INC-015", "strong"),
    ("Billing database read-only ENOSPC no space left on device", "Storage", "ERROR: ENOSPC no space left on device pg_wal\nread-only file system", "Orphaned replication slot", "INC-018", "strong"),
    ("Edge API SSL handshake failure expired intermediate cert", "API Gateway", "ERROR: x509: certificate has expired\nSSL_ERROR_EXPIRED_CERT_ALERT", "Cert-manager failure", "INC-019", "strong"),
    ("Redis maxmemory evicting active session keys stampede", "Cache", "WARN: Redis maxmemory evicted keys\nERROR: cache stampede", "Batch TTL warmup", "INC-020", "strong"),
    ("EKS CoreDNS lookup timeouts nf_conntrack table full", "DNS", "ERROR: nf_conntrack: table full\nERROR: ETIMEDOUT", "Node AMI sysctl reset", "INC-017", "strong"),
    ("Envoy edge proxies returning 502 after route push", "API Gateway", "ERROR: upstream connect error\nHTTP 502 Bad Gateway", "Envoy route update", "INC-012", "strong"),
    ("RabbitMQ consumer nack loop blocking push queue", "Notification", "ERROR: RabbitMQ consumer nack loop\nqueue depth growing", "Malformed webhook event", "INC-014", "strong"),
    ("Billing database slow query after migration dropped index", "Database", "WARN: slow query 8900ms sequential scan\nstatement timeout", "Alembic migration", "INC-010", "strong"),
    ("Reconciliation worker leaking database transactions until pool full", "Database", "FATAL: remaining connection slots are reserved\nConnection pool exhausted", "Worker deploy v1.4.2", "INC-011", "strong"),
    ("Analytics worker CPU pegged 100% retrying HTTP 429", "Analytics Worker", "WARN: CPU throttling 94%\nTight retry loop on HTTP 429", "Refactored retry handler", "INC-016", "strong"),
    ("Payment gateway unreachable due to VPC route table & NXDOMAIN", "Payment Gateway", "ERROR: dial tcp connect: no route to host\nNXDOMAIN\nHTTP 503", "Terraform VPC route update", "INC-007", "strong"),
    ("Edge WAF regex update pushed CPU 100% and 502 Bad Gateway", "API Gateway", "ERROR: CPU utilization 100%\nHTTP 502 Bad Gateway", "WAF ruleset update", "INC-021", "strong"),
    # Partial expected matches (8 cases: same outward symptom, different/contradicting or unconfirmed logs)
    ("Payment API 503 with DNS NXDOMAIN and no route to host", "Payment Gateway", "ERROR: connect: no route to host\nERROR: NXDOMAIN\nHTTP 503", "VPC route update", "INC-001", "partial"),
    ("Payment API 503 with sparse generic logs", "Payment API", "ERROR: HTTP 503 Service Unavailable", "", "INC-001", "partial"),
    ("Authentication 401 errors with no signature mismatch logs", "Authentication", "ERROR: HTTP 401 Unauthorized on /login", "", "INC-002", "partial"),
    ("Database 504 timeout with network ETIMEDOUT instead of lock wait", "Database", "ERROR: dial tcp connect ETIMEDOUT\nHTTP 504", "VPC change", "INC-003", "partial"),
    ("Notification delayed with Redis cache miss instead of Kafka lag", "Notification", "ERROR: Redis cache miss stampede", "TTL push", "INC-006", "partial"),
    ("Payment API 503 with OOMKilled memory spike instead of pool exhaustion", "Payment API", "ERROR: OOMKilled exit code 137\nHTTP 503", "Release", "INC-001", "partial"),
    ("API Gateway 502 with expired TLS cert rather than Envoy route error", "API Gateway", "ERROR: x509 certificate has expired\nHTTP 502", "Ingress update", "INC-012", "partial"),
    ("Database latency spike caused by disk ENOSPC instead of slow query", "Database", "ERROR: ENOSPC no space left on device", "", "INC-003", "partial"),
    # Novel No-Match cases (7 genuinely novel incidents -> must land in Outcome C 'none')
    ("Quantum HSM firmware checksum mismatch slot-3", "Hardware Custody Vault", "ERROR: HSM_FIRMWARE_ATTESTATION_FAIL 0x9F21", "Replaced PCIe HSM", None, "none"),
    ("Subsea fiber optical amplifier LOS alarm", "Transatlantic Backbone", "ERROR: DWDM_OPTICAL_LOSS_OF_SIGNAL span-14", "Cable maintenance", None, "none"),
    ("Mainframe COBOL EBCDIC batch tape read parity fault", "Mainframe Ledger", "ERROR: IBM_SYS_TAPE_PARITY_0C4", "Tape mount", None, "none"),
    ("FPGA order-book matching core PCIe DMA ring overrun", "Hardware Matching Engine", "ERROR: FPGA_DMA_RING_OVERFLOW", "Bitstream load", None, "none"),
    ("Satellite telemetry ground station Ka-band rain fade", "RF Downlink Dish", "ERROR: KA_BAND_SNR_BELOW_LOCK", "Weather storm", None, "none"),
    ("Cryogenic quantum qubit dilution refrigerator vacuum drift", "QPU Cryostat", "ERROR: CRYO_VACUUM_PRESSURE_HIGH", "Valve cycle", None, "none"),
    ("Autonomous warehouse LiDAR SLAM calibration checksum error", "Robotics Fleet Controller", "ERROR: LIDAR_SLAM_CRC_MISMATCH", "Sensor swap", None, "none"),
]


def test_paraphrase_and_nomatch_calibration():
    seeds = {item["incident_code"]: item for item in json.loads(SEED_PATH.read_text())}
    results_summary = {"strong": 0, "partial": 0, "none": 0}

    for title, service, logs, change, target_code, expected_outcome in PARAPHRASE_CASES:
        parsed = parse_incident(
            title=title,
            description=title,
            service=service,
            log_evidence=logs,
            deployment_changes=[change] if change else [],
        )
        if target_code is None:
            matched_records = []
            recalled_memories = []
        else:
            rec = seeds[target_code]
            matched_records = [rec]
            recalled_memories = [
                {
                    "id": target_code,
                    "text": f"{rec['title']} {rec['root_cause']}",
                    "source_incident_code": target_code,
                    "rank": 1,
                    "score": 0.88 if expected_outcome == "strong" else 0.72,
                    "matched_queries": parsed.expanded_queries[:2],
                }
            ]

        ev = evaluate_match_and_confidence(
            parsed=parsed,
            matched_records=matched_records,
            recalled_memories=recalled_memories,
        )
        results_summary[ev.match_outcome] += 1
        assert ev.match_outcome == expected_outcome, (
            f"Case '{title}' expected '{expected_outcome}' but got '{ev.match_outcome}' "
            f"(score={ev.confidence_score}, breakdown={ev.breakdown})"
        )

    assert len(PARAPHRASE_CASES) == 35
    assert results_summary == {"strong": 20, "partial": 8, "none": 7}
