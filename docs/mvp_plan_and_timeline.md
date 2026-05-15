# MVP Plan & Status

A pragmatic "what's built, what's half-built, what's next" view.
Written from the current state of the repo rather than from any external
schedule.

## 1. MVP scope (what we promised)

A single conversational endpoint that, given a UAE customer's ID, can:
1. Identify which of their vehicles they're asking about.
2. Answer a triage question grounded in that vehicle's owner's manual.
3. Look at a photo of a dashboard warning light and explain it.
4. Detect critical / out-of-scope situations and surface a **Book Service**
   action with a priority code.

Out of scope for MVP:
- Booking the appointment itself (we only emit the payload).
- Persistent user accounts / chat history.
- Multilingual responses beyond best-effort.
- Self-service manual upload by dealers.

## 2. Status by capability

| Capability                             | Status        | Where it lives |
|----------------------------------------|---------------|----------------|
| `POST /detect` endpoint                | ✅ done       | `backend/main.py` |
| Session memory (10-min TTL)            | ✅ done (in-memory) | `backend/main.py` |
| Customer/vehicle lookup (Ali & Sons)   | ✅ done       | `backend/main.py` |
| Deterministic vehicle selector         | ✅ done       | `backend/agent.py` |
| Image compression for GPT-4o           | ✅ done       | `backend/main.py` |
| RAG over owner's manuals               | ✅ done       | `backend/rag/`, `backend/agents/car_agent.py` |
| Manual ingestion pipeline (PDF→Chroma) | ✅ done       | `backend/data_ingestion/manual_ingest/` |
| Brand override detection               | ✅ done       | `backend/agents/car_agent.py` |
| Manual confidence scoring (H/M/L/N)    | ✅ done       | `backend/agents/car_agent.py` |
| Triage tiers + brand cheatsheet prompt | ✅ done       | `backend/agents/car_agent.py` |
| `[ACTION:BOOK]` token → booking_payload | ✅ done      | `backend/main.py` |
| Actual booking submission              | ❌ not built  | (handed off to FE / next system) |
| Frontend chat UI                       | ❌ skeleton only | `frontend/` |
| Multi-language replies                 | ⚠️ best-effort via system prompt | — |
| Persistence (Redis / DB)               | ❌ not built  | — |

## 3. Manual corpus status

Already ingested into Chroma:

| Brand       | Manuals | Notes |
|-------------|---------|-------|
| Audi        | A3/S3   | One PDF only — limits coverage. |
| MG          | 11 PDFs | Best-covered brand. |
| Porsche     | 911 MY2023 QSG, Cayenne 2011 | 911 file is a Quick Start Guide, not full manual. |
| Skoda       | Kushaq 2025 brochure | Brochure, not owner's manual — low retrieval depth. |
| Volkswagen  | Tiguan 2015, Tiguan 2024 | |
| XPeng       | X9 RHD  | |

Gaps to close as content arrives: a real Porsche 911 owner's manual, a
Skoda owner's manual (replacing the brochure), broader Audi range.

## 4. What's risky / needs hardening before public launch

### Stability
1. **Session store is in-process** — single worker only. Move to Redis with
   the same key schema; the existing `get_session()` boundary makes this a
   small change.
2. **`metadata.source` vs `filter={"vehicle": ...}` mismatch** in
   `manual_search.py` vs `embed_store.py`. Fix before claiming "manual
   scoped to this vehicle" reliably works (today brand-scoping carries it).
3. **Ingest is not idempotent** — drop the collection before re-running, or
   add a "delete by vehicle_key" step.

### Security
4. **CORS is `*`** — lock to known origins.
5. **`httpx ... verify=False`** for the customer API — internal self-signed
   cert. Don't reuse that client for outbound public calls.
6. **`.env` discipline** — already in `.gitignore`; double-check before any
   new clone is pushed.

### Product polish
7. **Frontend** — the Next.js scaffold is empty. Either build the chat UI
   here or hand the `/detect` contract to whoever owns the FE.
8. **Booking integration** — `booking_payload` is emitted but no system
   consumes it yet.
9. **Multi-language replies** — works in practice via the system prompt but
   has no language-specific routing or evaluation.

## 5. Suggested next slice (small, high value)

1. Fix the Chroma metadata key mismatch (one-line change in either
   `embed_store.py` or `manual_search.py`) and re-ingest.
2. Add a small re-ingest CLI: `python ingest_all.py --brand porsche --reset`
   so content updates don't pollute the store.
3. Move sessions to Redis (15-line change; `get_session()` already isolates
   it).
4. Wire the frontend to `/detect` — minimum: customer ID input,
   message + image upload, vehicle selector chip list, booking button.
5. Owner of the booking system: define and call the booking API when
   `show_booking_button=True`.

Tackling those gets the MVP from "demo" to "ready for an internal pilot".
