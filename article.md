# What Happened When Hindsight Disagreed With Current Server Logs

At 2:14 AM, our Payment Gateway started returning HTTP 503, and my incident agent confidently recommended bumping the database connection pool because that fix had worked twice last month. Meanwhile, current logs showed the database pool sitting idle while `dial tcp 10.42.8.19:8443: connect: no route to host` and `NXDOMAIN` flooded stderr.

Same error code, completely wrong root cause. That failure forced me to build **OpsRecall** around an uncomfortable premise: giving an on-call agent long-term memory is only half the job—the other half is proving whether yesterday's memory actually fits tonight's logs.

## What OpsRecall Does and How It Hangs Together

Most incident tooling treats every outage as amnesiac text generation: paste logs into an LLM, get a generic five-step checklist, and watch engineers repeat the same failed restarts from six months ago. We built OpsRecall so an engineering team accumulates operational memory without retraining weights or maintaining brittle fine-tuning pipelines.

Here is the stack inside this repository:

- **API and storage (`backend/`):** A FastAPI service backed by PostgreSQL (`incidents`, `investigations`, `agent_events`, `patterns`, `deployments`, and `feedback` tables), isolated strictly by `org_id`.
- **Long-term memory (`backend/app/services/hindsight_service.py`):** Per-organization memory banks managed through [Hindsight on GitHub](https://github.com/vectorize-io/hindsight) using `hindsight-client` (`acreate_bank`, `aretain`, `arecall`, and `areflect`).
- **Five specialized agents (`backend/app/agents/*.py`):** `Incident Commander`, `Memory Investigator`, `Log Analyst`, `Resolution Strategist`, and `Safety & Critic`, coordinating inside dedicated real-time rooms via `band-sdk` and streaming persisted `agent_events` to a React frontend (`frontend/`).
- **Reasoning layer (`backend/app/services/llm_service.py`):** Model-agnostic async wrapper supporting OpenAI, Gemini, or Anthropic for strategy synthesis, interactive copilot chat, and live side-by-side comparisons.

Instead of fine-tuning after every postmortem, learning happens in [Hindsight](https://hindsight.vectorize.io/): resolved incidents, failed attempts, and newly observed novel outages are retained into the organization's bank and retrieved dynamically on future incidents.

## Why Retrieval Alone Is Dangerous During an Outage

When I first wired vector/hybrid retrieval into incident triage, everything looked great on synthetic happy paths. An outage returned `HTTP 503` on `Payment Gateway`, Hindsight surfaced historical incidents `INC-001` and `INC-004` with high relevance scores, and the model copied the past remediation plan cleanly.

Then I ran two deliberately conflicting `HTTP 503` incidents past it:

- **`INC-005` (historical):** Payment API `503 Service Unavailable` caused by `Connection pool exhausted` after a `pgbouncer` config push. Restarting pods had failed; restoring pool settings fixed it.
- **`INC-006` (current):** Payment Gateway `503 Service Unavailable` immediately after a Terraform VPC route-table update, with `connect: no route to host` and `NXDOMAIN` in current logs.

Without log verification, historical memory became an anchor bias trap. Both incidents shared the same service, the same HTTP status code, and the phrase `"deployment change"`. A naive RAG prompt saw the past fix and prescribed touching database pool settings during a DNS and routing outage.

## Storing Failed Fixes and Penalizing Contradictions

To fix this, I changed both **what** we retain into [agent memory](https://vectorize.io/what-is-agent-memory) and **how** candidate memories are scored against live telemetry.

First, in `backend/app/services/hindsight_service.py`, `format_incident_for_hindsight()` writes failed attempts explicitly alongside root causes and service aliases so retrieval surfaces negative lessons instead of burying them in narrative prose:

```python
    lines = [
        f"Incident Record: {code} | Title: {title}",
        f"Service: {service} (Also known as / aliases: {alias_str})",
        f"Occurred At: {occurred_at} | Severity: {severity} | Status: {status} | Outcome: {outcome}",
        f"Symptoms & Description: {description}",
        f"Error Messages & Signatures: {error_str}",
        f"Recent Deployment / Config Changes: {changes_str}",
        f"Log Evidence Excerpt: {logs[:1200] if logs else 'None'}",
        f"Root Cause: {root_cause}",
        f"FAILED RESOLUTION ATTEMPTS (do not repeat blindly): {failed_str}",
        f"Successful Resolution / Verified Fix: {resolution}",
        f"Engineer Feedback & Lessons: {feedback or 'None yet'}",
    ]
```

Second, `Memory Investigator` and `Log Analyst` run in parallel inside the room, and `confidence.py` runs an explicit verification check before anything can become a Strong Match. Generic status signals like `http_503_unavailable` are stripped before comparing historical root-cause categories (`CAUSE_TO_SIGNALS`) against current log signals:

```python
    specific_curr_signals = curr_signals - {"http_503_unavailable"}
    if expected_signals and specific_curr_signals:
        if expected_signals & specific_curr_signals:
            log_evidence_confirmed = True
            log_evidence_alignment = 0.25
            matched_sigs = ", ".join(s.replace("_", " ") for s in sorted(expected_signals & specific_curr_signals))
            what_matches.append(f"Current logs confirm expected root-cause signals: {matched_sigs}")
        else:
            # Same error symptom (e.g. 503) but current logs point to a DIFFERENT cause!
            contradiction_detected = True
            contradiction_penalty = -0.25
            curr_sig_str = ", ".join(s.replace("_", " ") for s in sorted(specific_curr_signals))
            exp_sig_str = ", ".join(s.replace("_", " ") for s in sorted(expected_signals))
            what_does_not_match.append(
                f"Root cause mismatch: historical incident pointed to [{exp_sig_str}], "
                f"but current logs indicate [{curr_sig_str}]"
            )
```

If `expected_signals` from history says `connection_pool_exhaustion` while `specific_curr_signals` says `network_connectivity`, `contradiction_detected` flips `True`, a `-0.25` penalty drops the composite score, and the classification is forced down from `strong` to `partial`. The `Safety & Critic` agent then gates any disruptive recommendation behind explicit engineer approval and preserves the uncertainty note: *"Related, not confirmed."*

## The Painful Debugging Bugs Along the Way

Running real multi-agent rooms against an external memory service exposed bugs that clean unit doubles never caught.

The nastiest one was a 60-second barrier deadlock in `ResolutionStrategistAdapter`. Both `Log Analyst` and `Memory Investigator` post handoffs to `Resolution Strategist`. `Log Analyst` parses regex/log lines locally in roughly `400ms`. `Memory Investigator` calls `HindsightService.recall_queries()` followed by `reflect_query()`, which occasionally took `66` seconds end-to-end when the backing LLM spiked.

My initial code let `Resolution Strategist` grab `_strategist_triggered = True` on the very first handoff from `Log Analyst` and block on `asyncio.wait_for(..., timeout=60.0)`. At 60.0s, it raised `TimeoutError`. Worse, `_strategist_triggered` stayed `True`, so six seconds later when `Memory Investigator` arrived with 70 recalled memory items, `Resolution Strategist` silently discarded the handoff as a duplicate.

Checking the barrier **before** acquiring the one-shot lock eliminated the deadlock completely:

```python
        async with ctx._strategist_lock:
            if ctx._strategist_triggered:
                await tools.no_reply("Strategist already triggered for this room")
                return
            if not (ctx.memory_done.is_set() and ctx.logs_done.is_set()):
                await tools.no_reply("Waiting for sibling specialist to complete before drafting strategy")
                return
            ctx._strategist_triggered = True
```

Whichever specialist finishes first yields immediately without holding an open socket turn, and the second arrival triggers synthesis once both `memory_done` and `logs_done` are set.

Two smaller issues showed up in integration testing:

- **Async client teardown (`hindsight_service.py` and `llm_service.py`):** Treating `Hindsight` as an `async with` context manager failed because it uses `.aclose()` rather than `__aenter__`/`__aexit__`, and unclosed `AsyncOpenAI` pools raised `RuntimeError: Event loop is closed`. Calling `.aclose()` / `.close()` inside `finally` fixed both.
- **PostgreSQL column sizing:** SQLite stored `"Elevated risk — Review recommended"` (34 chars) in `String(32)`, whereas PostgreSQL rejected it with `StringDataRightTruncation` until migrated.

## Before vs After: Same Model, Different Memory

To measure whether organizational history actually changes diagnosis quality, `POST /demo/before-after` in `backend/app/api/demo.py` runs the **exact same LLM** twice concurrently—once blind, and once grounded with recalled Hindsight memories:

```python
    before_output, after_output = await asyncio.gather(
        llm.complete(before_system, incident_prompt, max_tokens=700),
        llm.complete(
            after_system,
            f"{incident_prompt}\n\nRECALLED ORGANIZATIONAL MEMORY (Hindsight bank '{current_org.hindsight_bank_id}'):\n{memory_context}",
            max_tokens=700,
        ),
    )
```

On a Payment Gateway HTTP 503 incident with `Connection pool exhausted` in logs:

- **Before Hindsight (0 memories):** The model produced a generic three-phase troubleshooting list—check service health, restart pods, verify DB timeouts, and tune configuration.
- **After Hindsight (60 recalled items across `INC-001`, `INC-004`, `INC-007`, `INC-008`):** The same model immediately called out `INC-001` as a prior config-push match, explicitly warned **not** to waste time restarting pods (which re-saturated in 30 seconds during `INC-001`), noted scaling out workers failed in `INC-004`, and still ruled out `INC-007`/`INC-008` based on current log evidence.

That contrast exposed an edge case in `backend/app/services/copilot_service.py`: query expansion returned 77 memory items, pushing `"restarting pods alone failed"` from `INC-001` past the initial top-6 slice. Ranking query-term overlap before slicing `[:10]` recovered the warning, while `validate_and_strip_citations()` strips any ungrounded `INC-XXX` reference.

## Honest Limitations and Lessons Learned

Running against live memory and model providers made four lessons clear:

1. **Store failed fixes as first-class records.** Knowing what *did not* work saves more MTTR than generic runbooks.
2. **Never let semantic similarity outrank log contradictions.** Matching status codes are still false positives when current logs point elsewhere; enforce contradiction penalties and a critic step.
3. **Never block coordinator turns on slower siblings.** Log parsing takes milliseconds while Hindsight `reflect` takes tens of seconds; dispatch only after both completion signals fire.
4. **Add timeouts and backoff to bulk retention.** Retaining 40 incident timelines hits transient `503`/`429` spikes; we increased client timeouts to `90s–120s`, added retries, and fail loudly (`503`) instead of faking memories if Hindsight is down.

Treating organizational memory as verifiable evidence—backed by Hindsight for recall and a critic to challenge it—beats stuffing larger prompts every time.
