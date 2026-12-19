"""Unit tests for public dataset importers ensuring honest data_origin and verification_status."""

from __future__ import annotations

from scripts.import_public_data import (
    convert_logchain_record,
    convert_opensre_record,
    parse_awesome_postmortem_markdown,
    parse_rootly_apache_logs,
    parse_rootly_openssh_logs,
)


def test_rootly_log_importers_do_not_invent_root_cause():
    apache_rec = parse_rootly_apache_logs(
        "[Wed Jan 29 00:36:30 2024] [authz_core:error] AH01630: client denied by server configuration",
        incident_code="LOG-001",
    )
    assert apache_rec["data_origin"] == "real_public"
    assert apache_rec["verification_status"] == "log_only_unverified_cause"
    assert apache_rec["root_cause"] is None
    assert apache_rec["outcome"] == "unknown"

    ssh_rec = parse_rootly_openssh_logs(
        "Dec 10 06:55:46 LabSZ sshd[24200]: Failed password for invalid user admin from 1.2.3.4",
        incident_code="LOG-002",
    )
    assert ssh_rec["data_origin"] == "real_public"
    assert ssh_rec["verification_status"] == "log_only_unverified_cause"
    assert ssh_rec["root_cause"] is None


def test_opensre_logchain_and_awesome_importers():
    osre = convert_opensre_record(
        {
            "incident": "Alert fired: 504 Gateway Timeout on checkout-api",
            "source": "real",
            "source_company": "Cloudflare",
            "source_url": "https://blog.cloudflare.com/example",
            "true_category": "cpu_saturation",
            "trap_actions": ["flush_redis_cache"],
            "answer": "Thread pool exhaustion from malformed header rollout",
        },
        incident_code="OSRE-001",
    )
    assert osre["data_origin"] == "real_public"
    assert osre["failed_fixes"] == ["Avoid trap action: flush_redis_cache"]

    lchn = convert_logchain_record(
        {
            "title": "Kafka broker partition stall",
            "service": "Notification",
            "root_cause": "Under-replicated partitions after disk saturation",
            "resolution": "Cleared stale WAL segments and reassigned partitions",
        },
        incident_code="LCHN-001",
    )
    assert lchn["data_origin"] == "real_public"
    assert lchn["outcome"] == "fixed"

    md_items = parse_awesome_postmortem_markdown(
        "- [GitHub Oct 2018 Outage](https://github.blog/example) - MySQL split-brain partition"
    )
    assert len(md_items) == 1
    assert md_items[0]["source_url"] == "https://github.blog/example"
