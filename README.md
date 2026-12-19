# OpsRecall — The Self-Learning AI Incident Commander

> **Your engineering team's memory never goes offline.**

OpsRecall is an incident intelligence platform that accumulates organizational experience in **Hindsight** long-term memory and orchestrates five specialized agents over **Band AI** rooms. Most incident tools tell engineers what is happening *now*; OpsRecall also knows what happened *before*, what failed in past attempts, and what evidence confirms whether a prior fix actually applies.

---

## Architecture

```mermaid
flowchart LR
    UI["React + Tailwind + Recharts UI<br/>(Orchestra Agent Room, Memory Explorer, Before vs After, Copilot)"]
    API["FastAPI Backend<br/>(Auth, Tenant Isolation, SSE/WS Stream)"]
    PG[("PostgreSQL<br/>Incidents, Investigations, Agent Events, Patterns, Feedback")]
    BAND["Band AI Multi-Agent Room<br/>(@mentions, tool_call/tool_result/thought/task events)"]
    HS["Hindsight Memory Engine<br/>(retain, recall, reflect per org bank)"]
    LLM["Configurable LLM API<br/>(OpenAI / Gemini / Anthropic)"]

    UI <-->|REST + SSE/WS| API
    API <--> PG
    API <--> BAND
    BAND -->|"1. Commander"| BAND
    BAND -->|"2. Memory Investigator"| HS
    BAND -->|"3. Log Analyst"| API
    BAND -->|"4. Resolution Strategist"| LLM
    BAND -->|"5. Safety & Critic"| API
    API -->|"Feedback / No-Match Retain"| HS
```

### Why Band AI and Hindsight Are Both Essential (The Delete Test)

1. **Band AI (`backend/app/services/band_service.py`, `backend/app/agents/*.py`):**
   - Each investigation opens a dedicated Band chat room (`band_room_id`) and connects all 5 agents (`Incident Commander`, `Memory Investigator`, `Log Analyst`, `Resolution Strategist`, `Safety & Critic`) via `band-sdk` (`Agent` + `SimpleAdapter` + `AsyncRestClient`).
   - All inter-agent handoffs travel as real Band `@mention` messages and Band `ChatEventRequest` events (`task`, `thought`, `tool_call`, `tool_result`, `error`), persisted with their Band receipt IDs (`band_event_id`) to `agent_events`.
   - **Delete Test:** If Band is removed or unreachable, `POST /incidents/{id}/investigate` returns HTTP 503 (`BandUnavailableError`) rather than faking agent handoffs.

2. **Hindsight (`backend/app/services/hindsight_service.py`):**
   - Each organization gets an isolated Hindsight memory bank (e.g., `acme-engineering` for `AcmeCloud Technologies`).
   - `Memory Investigator` runs multi-query expanded `arecall` + `areflect` via `hindsight-client` without hardcoding answers.
   - Failed fixes (`failed_fixes`) are explicitly retained alongside successful fixes so OpsRecall warns engineers away from ineffective mitigations (e.g., pod restarts during DB pool exhaustion).
   - Unmatched incidents (Outcome C / `no_prior_match`) are immediately retained in Hindsight as new experiences; engineer confirmation via `POST /investigations/{id}/feedback` re-retains the confirmed root cause and resolution.
   - **Delete Test:** If Hindsight is removed, OpsRecall loses its organizational memory and surfaces an honest connectivity error rather than fabricating memories.

---

## Core Capabilities

- **5-Agent Collaborative Band Pipeline:** Dependent handoffs from `Incident Commander` → (`Memory Investigator` + `Log Analyst`) → `Resolution Strategist` → `Safety & Critic` → `Incident Commander`.
- **Same Error ≠ Same Root Cause:** Automatically checks whether current log signals confirm or contradict historical causes (e.g., `INC-005` Payment 503 pool exhaustion vs `INC-006` Payment 503 DNS/network failure -> downgraded to **Partial Match** with contradicting signals highlighted).
- **Strong / Partial / No-Match Classification & Transparent Confidence:** Computes explainable breakdown (`retrieval_strength`, `symptom_error_overlap`, `log_evidence_alignment`, `context_alignment`, `pattern_support`, `contradiction_penalty`, `critic_adjustment`) and shows numeric Hindsight scores only when Hindsight provides them.
- **Orchestra AI Agent Room:** Live SSE/WebSocket pipeline view with glowing glassmorphism agent cards, animated handoff connectors (click any link to inspect the transferred Band payload), Recharts log charts, and Band execution trace.
- **Memory Explorer:** Inspect historical memories (with `data_origin`, `verification_status`, `source_url`, and failed fixes), current investigation recalls, and organizational learning patterns.
- **Memory Impact (Before vs After):** Live side-by-side comparison running the **exact same underlying LLM** without Hindsight vs with real recalled Hindsight memories.
- **Deployment Risk Advisor (Advisory Only):** Evaluates proposed deployments against historical incidents without auto-blocking.
- **Automatic SRE Postmortems & Scoped Incident Copilot:** Generates blameless postmortems and answers incident questions with fresh Hindsight recalls and strict citation stripping.

---

## Data Honesty & Labelling Policy

- Every incident carries `data_origin` (`real_public` | `synthetic_demo`) and `verification_status`.
- **20 `synthetic_demo` incidents (`INC-001`–`INC-020`):** Crafted demo scenarios covering payment 503s, auth failures, DB latency/pool leaks, failed deploys, queue lag, OOM/CPU, DNS/conntrack, disk ENOSPC, TLS expiry, and Redis stampedes.
- **20 `real_public` incidents (`INC-021`–`INC-040`):**
  - 18 verified public engineering postmortems (Cloudflare, GitHub, Slack, GitLab, Fastly, AWS, Discord, Datadog, Google SRE Workbook) preserving exact `source_url` links.
  - 2 real Apache and OpenSSH production log excerpts imported from [Rootly-AI-Labs/logs-dataset](https://github.com/Rootly-AI-Labs/logs-dataset), tagged `verification_status: "log_only_unverified_cause"` with `root_cause: null` (never inventing causes from raw logs alone).

---

## Local Setup

### 1. Configure Environment

```bash
cp .env.example .env
# Fill in:
# - LLM_API_KEY (and LLM_PROVIDER / LLM_MODEL)
# - HINDSIGHT_API_LLM_API_KEY (for local docker Hindsight container)
# - BAND_USER_API_KEY (or the 5 BAND_*_AGENT_ID and BAND_*_API_KEY pairs)
```

### 2. Run Everything via Docker Compose

```bash
docker compose up --build -d
```

Services:
- Frontend: `http://localhost:5173`
- Backend API & OpenAPI Docs: `http://localhost:8000/docs`
- Hindsight Server: `http://localhost:8888`
- PostgreSQL: `localhost:5432`

### 3. Local Development (Without Full Docker App Containers)

```bash
# Backend
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
alembic upgrade head
python scripts/seed_incidents.py
uvicorn app.main:app --reload --port 8000

# Frontend
cd frontend
npm install
npm run dev
```

---

## PostgreSQL Database Maintenance

All migrations live under `backend/alembic/`. Maintenance scripts live in `backend/scripts/`:

- **Apply Migrations:**
  ```bash
  cd backend && alembic upgrade head
  ```
- **Seed Demo Organization (`AcmeCloud Technologies`, bank `acme-engineering`):**
  ```bash
  cd backend && python scripts/seed_incidents.py
  ```
- **Reset Demo Workspace to Known Baseline:**
  ```bash
  cd backend && python scripts/reset_demo.py
  ```
- **Backup / Export Incidents to JSON:**
  ```bash
  cd backend && python scripts/db_maintenance.py export --output ../data/backup_incidents.json
  ```
- **Import Incidents from JSON (validated):**
  ```bash
  cd backend && python scripts/db_maintenance.py import --input ../data/custom_incidents.json
  ```
- **Import Public Logs/Postmortems (`rootly`, `opensre`, `logchain`, `awesome`):**
  ```bash
  cd backend && python scripts/import_public_data.py --source rootly --fetch --output ../data/real_public/rootly_logs.json
  ```
- **Inspect DB Row Counts:**
  ```bash
  cd backend && python scripts/db_maintenance.py stats
  ```

---

## Judge Walkthrough

1. Open `http://localhost:5173` — the app auto-authenticates into the preloaded **AcmeCloud Technologies** demo workspace (`40` seeded incidents).
2. Go to **Incident Center**, pick a sample scenario (e.g., **Payment API 503** or **Payment 503 (Network Mismatch)** or **Novel Incident (No Match)**) or paste your own logs, and click **Create & Investigate with Band AI**.
3. Watch the 5 Band agents collaborate in the **AI Agent Room** (click any glowing connector line to inspect the Band handoff payload).
4. Open **Root Cause Analysis** to inspect the transparent confidence breakdown, verify whether the prior fix applies, and submit **Confirm Fix** (which re-retains the outcome in Hindsight).
5. On a **No Match** incident, click **Run similar incident** to observe the newly retained memory immediately match on the second run.
6. Explore **Memory Explorer**, **Memory Impact (Before vs After)**, **Deployment Risk**, **Learning Analytics**, and **Incident Copilot**.

---

## Automated Tests

```bash
cd backend
pytest -v
```

Test suites cover:
- `tests/test_phase0_foundation.py`: Health, JWT demo auth, 5-agent Band room handoffs + Hindsight integration.
- `tests/test_memory_demonstration.py`: Empty bank → retain → recall → recurring pattern progression, engineer feedback re-retention loop, and `INC-005` vs `INC-006` same-error-different-cause downgrade.
- `tests/test_paraphrase_matching.py`: 35-case paraphrase & novel no-match calibration benchmark (`20` strong, `8` partial, `7` no-match).
- `tests/test_copilot.py`: Grounded citations, stripped hallucinated INC IDs, out-of-scope rejection without Hindsight recall, and general-knowledge labeling.
- `tests/test_importers.py`: Honest `data_origin` and `verification_status` enforcement for Rootly/OpenSRE/Logchain/Awesome importers.
- `tests/test_api_end_to_end.py`: Idempotent seeding, demo reset, org tenant isolation, Band delete-test 503 honesty, advisory deployment risk, postmortems, and analytics.
# opsRecall
OpsRecall is a self-learning AI Incident Commander powered by Band AI (5 agents) and Hindsight memory. It checks live logs and alert webhooks against past outages, flags failed fixes and log contradictions, and retains confirmed fixes into team memory.
