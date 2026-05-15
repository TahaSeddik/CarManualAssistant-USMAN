# Module Design

A per-file walkthrough of what each module owns and why. Read this alongside
[architecture_overview.md](architecture_overview.md).

## Backend

### `backend/main.py` — FastAPI entry
Single-file API. Holds:

- `app` (FastAPI) and CORS middleware (open `*` — fine for internal, lock
  down before public exposure).
- `process_and_compress_image(bytes) -> base64`
  - Resizes to max 1536px, JPEG q85. Chosen so dashboard icons remain
    legible to GPT-4o.
- `SESSION_DATA: Dict[str, Dict]` + `get_session(session_id)`
  - In-memory store, sliding 10-minute TTL.
  - Each session keeps: created_at, vehicle, history[], customerId,
    first_greeting_sent, pending_query, pending_image.
  - **Not persistent**, **not multi-process safe** — see Limitations.
- `fetch_auth_token()` / `get_customer_data(customerId)`
  - Two-call dance with the Ali & Sons API: login → list vehicles.
  - `httpx.AsyncClient(verify=False)` — disabled TLS verification, the
    internal API uses a self-signed cert. Don't copy this for any
    external endpoint.
- `POST /detect`
  - Resolves session, fetches customer/vehicles, compresses image.
  - If multiple vehicles and none chosen: defer to selector
    (`select_vehicle_via_llm`), possibly ask user to clarify.
  - On ambiguity, the in-flight query and image are **parked** in the
    session (`pending_query`, `pending_image`) so the next turn can
    resume without losing the original ask.
  - Calls `run_car_agent_rag(...)`.
  - Post-processes the answer: strips `[ACTION:BOOK]`, builds
    `booking_payload`, returns full response.

### `backend/agent.py` — Vehicle selector
Pure function `select_vehicle_via_llm(message, vehicles)`. Despite the
name, this is **not** an LLM call — it's a deterministic rule cascade,
in priority order:

1. Explicit `selected_vehicle_id:XXXX` token (used by the frontend when
   the user clicks a vehicle chip).
2. Raw vehicleId substring in the message.
3. Year match — `"2026"` against vehicles' `year` field.
4. Newer/older terms — `"latest"`, `"newer"`, `"old one"`, etc.
5. Brand or model token match (`"the audi"`, `"q7"`, `"cayenne"`).
6. Ordinal — `"first"`, `"second"`.
7. Fallback → `{needClarification: True}` so the API layer prompts the
   user with a list.

### `backend/agents/car_agent.py` — RAG-driven advisor
The brain. Split into 8 sequential steps inside `run_car_agent_rag(...)`:

1. **Vehicle context setup** — pull brand/model/year from selected vehicle.
2. **Context override detection** — scan recent text for *other* brands
   (`brand_map` is hand-curated: cayenne→porsche, mg7→mg, tiguan→volkswagen,
   etc.). If detected, swap brand/model/year for this turn only and set
   `is_override = True`.
3. **Search query construction** — prefix the user message with the
   vehicle name; for image queries, force a generic dashboard query.
   Pass through `expand_query_smart` for synonyms.
4. **RAG retrieval with confidence scoring** —
   - Skip search for chitchat (`hi`, `thanks`, …) or sub-3-char messages.
   - `find_best_manual_key(brand, model, year)` walks
     `backend/manuals/ali-and-sons/<brand>/` and scores PDF filenames by
     model substring, exact year, and ±2-year fuzz.
   - `search_manual(...)` does similarity search in the right collection.
   - `rerank_chunks_simple(...)` adds boosts for exact phrase match, term
     overlap, and tech keywords. Sets `rerank_score`.
   - `calculate_manual_confidence(...)` buckets the top score into
     HIGH (>20) / MEDIUM (>12) / LOW (>5) / NONE.
   - Picks top 4–6 chunks depending on confidence.
5. **Conversation history formatting** — last 6 turns folded into a block
   the model sees inside the system prompt.
6. **Greeting logic** — explicit priority cascade:
   1. **Gibberish** (consonant clusters, no vowels, single 15-char word) —
      respond with a fixed line, no greeting.
   2. **Ongoing conversation** — never greet again.
   3. **Override on first message** — required dual-vehicle acknowledgement.
   4. **Post-selection** — skip formal greeting, go straight in.
   5. **First ever interaction** — full welcome with vehicle name.
7. **System prompt construction** — one giant string that bundles:
   vehicle context, RAG chunks + confidence label, conversation history,
   greeting rule, image rules, Phase 0–3 protocols (validation, safety,
   helpless-user, triage), brand cheatsheet, escalation template, style
   rules, and the user query itself.
8. **Model selection & API call** —
   - Image present → `gpt-4o`, 550 tokens, multimodal content array.
   - Text only → `gpt-4o-mini`, 500 tokens.
   - `temperature=0.25` for consistency.

### `backend/rag/manual_search.py`
Thin wrapper around Chroma:
- `embedding_function = OpenAIEmbeddings(model="text-embedding-3-small")`.
- One collection per brand (`{brand}_manuals`).
- Hard filter on `{"vehicle": vehicle_key}` — non-negotiable, this is what
  prevents a Cayenne query from returning Tiguan chunks.
- Returns chunks as `{text, page, source, score}`.

> ⚠️ The Chroma `persist_directory` is computed as the *parent* of
> `chroma.sqlite3`, which works only because the ingestion writer used the
> same convention. Don't move the file without updating both sides.

### `backend/rag/query_expansion.py`
Static dictionary `AUTOMOTIVE_EXPANSIONS` mapping short user terms ("ac",
"abs", "tpms", "smoke", …) to a bag of synonyms appended to the search
query. Plus a small brand-specific dictionary (Porsche → "PCM PASM PDK",
Audi → "MMI quattro", etc.). Pure string concat — no API call.

### `backend/data_ingestion/manual_ingest/`
Offline pipeline. Not invoked at request time.

| File | Role |
|------|------|
| `convert_pdf.py` | PyMuPDF text extraction; falls back to OCR if a page is image-only. |
| `chunk_text.py` | Word-based chunker, `chunk_size=500`, `overlap=50`. |
| `embed_store.py` | Persistent Chroma client at `backend/vector_db/`; one collection per brand. |
| `ingest_all.py` | Walks `manuals/ali-and-sons/<brand>/*.pdf` and ingests everything. |

> Note: there is currently no "re-ingest just this one PDF" command.
> If you change a manual you re-run `ingest_all.py` and it will append
> chunks again (no dedupe on `ids` collision behaviour — verify before
> bulk re-runs).

### `backend/api/routes.py` and `backend/llm/openai_client.py`
A separate, **older/simpler** `/chat` endpoint and a plain OpenAI client.
Not wired into the FastAPI app in `main.py`. Treat as legacy/example
unless deliberately re-mounted.

### `backend/manuals/ali-and-sons/`
The PDF corpus, organised as `<brand>/<vehicle_key>.pdf`. The
**filename without `.pdf`** is the `vehicle_key` used in vector DB metadata.
Currently includes: audi, mg, porsche, skoda, volkswagen, xpeng.

### `backend/vector_db/`
Persistent Chroma store (`chroma.sqlite3` + UUID-named subdirectories of
HNSW index files). Gitignored — regenerated from the PDFs via the ingest
pipeline.

## Frontend
`frontend/` is a Next.js skeleton — `app/`, `components/`, `lib/`,
`styles/`, `public/`, `package.json` all present but empty. The product
contract the frontend needs to satisfy is the `/detect` request/response
shape in `main.py`.

## Limitations to know before extending
- **Session store is in-process memory** — won't survive a restart, won't
  work behind a multi-worker uvicorn or multiple replicas. Move to Redis
  before scaling out.
- **CORS is open (`*`)** — fine internally, must be tightened before any
  public deployment.
- **TLS verification disabled on the customer API** (`httpx ... verify=False`)
  — local self-signed cert. Don't propagate this to outbound calls hitting
  the public internet.
- **Brand override and brand cheatsheet are hardcoded** in `car_agent.py`
  and `query_expansion.py`. Adding a brand means editing both files plus
  dropping PDFs into `manuals/ali-and-sons/<brand>/`.
- **Ingestion has no idempotency** — re-running may duplicate chunks.
- **`booking_payload` is built but not posted anywhere** — the actual
  booking integration is left to the frontend / next system.
