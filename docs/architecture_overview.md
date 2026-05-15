# Architecture Overview — AI Car Manual Assistant

## 1. What this product is
A conversational AI service advisor for **Ali & Sons Automotive** (UAE).
The customer (or a service agent on their behalf) sends a message — optionally
with a photo of a dashboard warning light — and gets back a triage answer
grounded in the **official owner's manual** of their specific car.

If the issue is unsafe, complex, or the customer is uncomfortable doing it
themselves, the assistant escalates to a **booking action** with a generated
priority service code.

## 2. End-to-end request flow

```
       ┌─────────────────────┐
       │  Customer / Agent   │
       └──────────┬──────────┘
                  │  customerId + message (+ optional image)
                  ▼
       ┌─────────────────────────────────────────────┐
       │  FastAPI  /detect  (backend/main.py)        │
       │  • session memory (10 min TTL)              │
       │  • image compression (1536px, JPEG q85)     │
       └──────────┬──────────────────────────────────┘
                  │  customerId
                  ▼
       ┌─────────────────────────────────────────────┐
       │  External Ali & Sons API                    │
       │  • POST /api/auth/login   → bearer token    │
       │  • GET  /api/Quantum/customervehicles       │
       │    → list of customer's vehicles            │
       └──────────┬──────────────────────────────────┘
                  │  vehicles[]
                  ▼
       ┌─────────────────────────────────────────────┐
       │  Vehicle selection (backend/agent.py)       │
       │  Deterministic resolver — no LLM call:      │
       │  • "2026 one", "the newer one"              │
       │  • brand/model keywords                     │
       │  • ordinals, raw IDs                        │
       │  → ask user if still ambiguous              │
       └──────────┬──────────────────────────────────┘
                  │  chosen vehicle
                  ▼
       ┌─────────────────────────────────────────────┐
       │  RAG agent (backend/agents/car_agent.py)    │
       │  1. Detect "asking about a different car"   │
       │     using brand keyword map                 │
       │  2. Build query → expand with synonyms      │
       │     (rag/query_expansion.py)                │
       │  3. Pick manual PDF key (fuzzy match on     │
       │     brand/model/year folder + file name)    │
       │  4. Similarity search ChromaDB              │
       │     (rag/manual_search.py)                  │
       │  5. Re-rank chunks (exact match, overlap,   │
       │     tech-keyword bonus)                     │
       │  6. Compute manual confidence: HIGH/MED/LOW │
       │  7. Build system prompt with all context    │
       │  8. Call OpenAI:                            │
       │       text  → gpt-4o-mini                   │
       │       image → gpt-4o                        │
       └──────────┬──────────────────────────────────┘
                  │  answer (may contain [ACTION:BOOK])
                  ▼
       ┌─────────────────────────────────────────────┐
       │  /detect response                           │
       │  • answer (string)                          │
       │  • show_booking_button, booking_payload     │
       │  • vehicle_info, vehicles, customerName     │
       │  • session_id                               │
       └─────────────────────────────────────────────┘
```

## 3. Components

### 3.1 API layer — `backend/main.py`
- Single primary endpoint: `POST /detect` (multipart: customerId, message,
  image, language, session_id).
- Holds an **in-memory session store** keyed by `session_id`:
  - sliding 10-minute TTL,
  - holds chosen vehicle, last 20 history turns, pending query, pending image.
- Resets session when `customerId` changes.
- Compresses uploaded images to 1536px / JPEG q85 (enough fidelity for
  dashboard icons but small enough for GPT-4o).
- Detects `[ACTION:BOOK]` token in the model's answer and converts it to a
  structured `booking_payload`.

### 3.2 Vehicle selector — `backend/agent.py`
- **Not** an LLM call. Pure deterministic rule resolver to keep this cheap
  and predictable. Returns either `{vehicleId}` or `{needClarification: True}`.
- Understands: explicit ID, year ("the 2026 one"), newer/older, brand or
  model token, ordinals ("first/second").

### 3.3 Conversational agent — `backend/agents/car_agent.py`
The bulk of the product logic. Notable behaviours:
- **Context override**: if the user talks about a brand/model that isn't the
  one registered to them (e.g. "I have a Cayenne too"), it switches to that
  car for this turn and prepends a one-time dual-vehicle acknowledgement.
- **Manual confidence tiers** (HIGH / MEDIUM / LOW / NONE) drive how strongly
  the prompt instructs the model to lean on the manual vs general knowledge.
- **Greeting protocol** with explicit priority order
  (gibberish > ongoing chat > override-ack > post-selection > first greeting).
- **Triage tiers** (T1 user-serviceable → T3 immediate professional) and a
  **brand-specific cheatsheet** baked into the system prompt (Porsche has no
  dipstick, VAG needs VCDS, MG iSMART reset, etc.).
- **Booking trigger** is a literal `[ACTION:BOOK]` token the model is told
  to append; the API layer strips it and surfaces a button to the client.

### 3.4 RAG retrieval — `backend/rag/`
- **`manual_search.py`** — wraps Chroma + OpenAI `text-embedding-3-small`,
  one collection per brand (`porsche_manuals`, `audi_manuals`, …), filter by
  `{"vehicle": vehicle_key}` so we never cross-contaminate manuals.
- **`query_expansion.py`** — small static dictionary that bolts on
  automotive synonyms ("ac" → "air conditioning climate control hvac …") and
  brand-specific jargon ("audi" → "MMI virtual cockpit quattro …").

### 3.5 Ingestion pipeline — `backend/data_ingestion/manual_ingest/`
Runs offline to build/refresh the vector DB:
1. `convert_pdf.py` — extract text with PyMuPDF, fall back to OCR if a page
   is image-only.
2. `chunk_text.py` — naive word-based chunker, `chunk_size=500`, `overlap=50`.
3. `embed_store.py` — push chunks into Chroma collection `{brand}_manuals`
   with metadata `{source: vehicle_key}`.
4. `ingest_all.py` — walks `backend/manuals/ali-and-sons/<brand>/*.pdf` and
   ingests everything.

### 3.6 Frontend
Folder exists (`frontend/`, Next.js shell) but the app code is currently
empty / placeholder. Treat the backend `/detect` contract as the source of
truth for whoever builds it.

## 4. External dependencies
- **OpenAI** — `gpt-4o-mini` (text), `gpt-4o` (vision),
  `text-embedding-3-small` (embeddings).
- **Ali & Sons internal API** — customer + vehicle lookup
  (`CUSTOMER_API_BASE` env var).
- **ChromaDB** — persistent vector store on disk (`backend/vector_db/`).

## 5. Why this shape
- **External vehicle list, not local copy**: the dealership already owns the
  customer-vehicle relationship in another system; duplicating it here would
  drift. We just call their API per turn (cached via session).
- **One Chroma collection per brand, vehicle key in metadata**: lets us hard
  scope retrieval to one PDF per turn, so a Tiguan question never pulls from
  a Cayenne manual.
- **Deterministic vehicle selector**: an LLM call here would be slow, costly
  and inconsistent for something as simple as "the newer one".
- **`[ACTION:BOOK]` token instead of a tool/function call**: simpler client
  contract; no risk of tool-call schema drift across models.
