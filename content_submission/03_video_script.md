# 3-Minute Demo Video Script & YouTube Titles (Prompt 4 / Prompt 5)

## 5 High-Performing YouTube Titles
1. My AI Agent Kept Suggesting the Wrong Fix Until I Added Hindsight Memory
2. Same HTTP 503 Error, Totally Different Root Cause (Agent Memory Test)
3. Before vs After Giving Five On-Call AI Agents Long-Term Memory
4. Why Your Incident Copilot Hallucinates Past Outages (And How I Fixed It)
5. I Built a 5-Agent Incident Commander With Hindsight—Here’s What Broke First

---

## 3-Minute Screen-Recorded Demo Script

**My name:** [YOUR NAME]

---

### 1. Quick Intro (0:00 – 0:30)
**[ON SCREEN]** Show `README.md` architecture diagram briefly, then switch to the running OpsRecall **Overview** dashboard at `http://localhost:5173` showing `Retained in Hindsight: 40`, `Band AI Agents: 5 / 5`, and `Hindsight Bank: Online`.

> **Narration:**
> "Hey everyone, I’m [YOUR NAME]. When an API throws 503 at 2 AM, most AI assistants give you generic boilerplate—and worse, they don’t remember what actually failed in your stack last month. So I built **OpsRecall**—an incident commander powered by **Hindsight** for organizational memory and **Band AI** to coordinate five specialist agents in real time."

---

### 2. Show the Problem (0:30 – 1:00)
**[ON SCREEN]** Open **Memory Impact: Before vs After** (`frontend/src/components/BeforeAfterView.tsx`), showing the `Payment API returning HTTP 503 after config change` scenario (`Connection pool exhausted`, `Database connection timeout after 3000ms`), and scroll over the **Before Memory / Generic AI** left panel (`0 memories used`). Also briefly show `backend/app/api/demo.py` lines 99–117 in editor.

> **Narration:**
> "Look at what happens without memory. Using the exact same underlying model in `backend/app/api/demo.py`, when it has zero access to company history, it tells you the standard textbook response: check health, restart pods, verify DB connections. In our past outage `INC-001`, restarting pods actually failed within 30 seconds because the connection pool config was the bottleneck—and sometimes a 503 isn’t even the database at all, it’s a bad VPC route or DNS failure."

---

### 3. Live Demo — Retain, Recall, Before/After & Multi-Agent Room (1:00 – 2:30)
**[ON SCREEN — Terminal cue, 1:00–1:20]** Show terminal commands running:
`docker compose up -d --wait postgres hindsight-db && docker compose up -d hindsight`
`cd backend && ../.venv/bin/python -m scripts.seed_incidents`
Show `backend/app/services/hindsight_service.py` (`format_incident_for_hindsight` lines 46–92, `retain_incident` line 183, `recall_queries` line 247).

> **Narration:**
> "In `hindsight_service.py`, we retain resolved incidents into an org-isolated Hindsight bank—explicitly saving `FAILED RESOLUTION ATTEMPTS` alongside verified fixes. Let’s watch what happens live."

**[ON SCREEN — Before vs After & Memory Explorer cue, 1:20–1:45]**
Click **Run Live Before vs After** (`POST /demo/before-after`) and highlight the **After Memory / OpsRecall** right column (live Hindsight memories count displayed) citing `INC-001` and warning against blind restarts. Switch quickly to **Memory Explorer -> B. Memory Retrieval**, type `api 503`, and click **Hindsight Recall** (`POST /memory/recall`) to show ranked memories and real Hindsight scores.

> **Narration:**
> "Now look at the right side—same LLM, same model, now grounded with Hindsight recalls. It immediately cites `INC-001`, warns that restarting pods failed before, and avoids `INC-004` scaling mistakes."

**[ON SCREEN — Incident Center, AI Agent Room & Root Cause Analysis cue, 1:45–2:30]**
Open **Incident Center**, click **Payment API 503**, and click **Create & Investigate with Band AI** (`POST /incidents` + `POST /incidents/{id}/investigate`). Watch **AI Agent Room** live handoffs across `Incident Commander`, `Memory Investigator`, `Log Analyst`, `Resolution Strategist`, and `Safety & Critic` (`17` persisted Band events). Briefly open `backend/app/agents/confidence.py` lines 211–226 (`contradiction_penalty = -0.25`) and click **Open RCA & Confirm Fix** to show the **Engineer Verification & Feedback** loop (`POST /investigations/{id}/feedback`).

> **Narration:**
> "When a real incident comes in, `Incident Commander` dispatches `Memory Investigator` to query Hindsight while `Log Analyst` inspects current logs. Then `confidence.py` checks if current log signals actually match history—if logs contradict the old cause, it triggers a `-0.25` contradiction penalty and downgrades to Partial Match instead of repeating an old fix blindly. Once the engineer verifies the fix in Root Cause Analysis, feedback retains straight back into Hindsight for the next outage."

---

### 4. One Key Takeaway (2:30 – 3:00)
**[ON SCREEN]** Show `backend/app/agents/resolution_strategist.py` lines 152–159 (`_strategist_lock` barrier) alongside **Incident Copilot** answering `"Did restarting work before?"` with real `INC-*` citation badges.

> **Narration:**
> "What surprised me most building this wasn’t retrieval—it was concurrency and evidence verification. Our log parser finished in 400 milliseconds while Hindsight memory queries took tens of seconds, causing a deadlock until we gated the strategist lock behind both specialist signals. Giving agents memory via Hindsight only pays off when they also check whether yesterday’s fix fits today’s logs—and record what failed along the way."
