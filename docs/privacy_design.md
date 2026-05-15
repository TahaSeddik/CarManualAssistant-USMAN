# Privacy & Data Handling Design

A pragmatic note on **what data this system touches, where it goes, and how
long it lives**. This is not a legal document — treat it as a starting point
for the actual DPA / compliance review.

## 1. Data we collect, per turn

| Data                                    | Source           | Sensitivity |
|-----------------------------------------|------------------|-------------|
| `customerId`                            | Client / agent   | Low (internal ID) |
| `message` (free-text)                   | User             | Variable — could contain PII, locations, complaints |
| `image` (dashboard photo)               | User             | Low–medium — may contain reflections, plate numbers if poorly framed |
| `session_id`                            | Server-generated | None |
| Customer name & vehicle list (via API)  | Ali & Sons API   | Medium — personal data |

## 2. Where each piece goes

### Stays inside our process (RAM only)
- Session memory: chosen vehicle, last 20 chat turns, pending query and
  pending image. **In-memory only**, 10-minute sliding TTL, lost on
  restart. Not written to disk.

### Sent to the Ali & Sons API
- `customerId` only. Authenticated with a service account
  (`AUTH_DOMAIN`/`AUTH_USER`/`AUTH_PASS`) over the company network.
- TLS is **not verified** (`verify=False`) because the endpoint uses a
  self-signed cert. This is acceptable on a trusted private network and
  **unacceptable** for any public/internet hop — see §6.

### Sent to OpenAI
Per turn we send to `api.openai.com`:
- System prompt (vehicle brand/model/year, customer first name, promo code,
  recent chat history, retrieved manual chunks).
- The user message verbatim.
- If present, the compressed image as base64 inside a multimodal payload.

Anthropic-style "zero-data-retention" needs to be configured at the OpenAI
account/org level if required by policy — the SDK call itself does not
toggle that.

### Sent to OpenAI Embeddings (offline, ingestion only)
Manual PDF chunks — these are **vendor-supplied owner's manuals**, not
customer data. Sent once at ingestion, not per request.

### Stored on disk
- `backend/vector_db/` — only embedded manual chunks. No customer data.
- `backend/manuals/` — the source PDFs. No customer data.
- Logs — `print()` statements only at the moment. Nothing structured. If
  shipped to a log aggregator, sanitise `message` first.

## 3. Retention

| Data                | Retention                                |
|---------------------|------------------------------------------|
| Session memory      | 10 minutes after last activity (RAM)     |
| Chat history        | Bounded to last 20 turns inside session  |
| Pending image       | Same session lifetime                    |
| Customer API tokens | Per request (re-fetched each call)       |
| OpenAI request logs | Per OpenAI org settings — out of our control |
| Vector DB           | Until manually re-ingested or deleted    |

We do **not** persist customer messages or images anywhere after the
session ends.

## 4. PII surfaces and how they're handled

- **Customer name** — only the *first name* (`first_name()`) is used inside
  the prompt, not the full name.
- **Customer ID** — only the **last 5 digits** are exposed in the
  user-facing promo code (`AS-XXXXX-VIP`).
- **VIN / Chassis number** — present in `booking_payload` so the booking
  system can identify the car. Not shown to the model except as part of
  vehicle context.
- **Images** — compressed before transmission; never written to disk; held
  in session RAM only while waiting on user clarification.

## 5. Access controls (where they exist)

- Customer API call uses a single dedicated service account, credentials
  loaded from `.env` (gitignored). No per-user auth at this layer.
- No auth on `/detect` itself yet — anyone who can reach the FastAPI
  process can submit a `customerId`. This is acceptable only if the
  service runs behind an authenticated gateway or in a trusted network.

## 6. Known privacy / security gaps

1. **`/detect` has no authentication.** Add upstream auth (gateway, mTLS,
   or per-request bearer) before exposing publicly.
2. **CORS is fully open (`*`).** Tighten to known origins.
3. **TLS verification disabled** on the customer API client. Keep this
   strictly internal; never reuse the same `httpx.AsyncClient` for outbound
   internet calls.
4. **Logs are unstructured `print()`s** — anything captured will include
   raw user messages. Add structured logging with a `message` redaction
   policy before shipping logs anywhere persistent.
5. **No rate limiting** — a noisy/malicious caller can both spam OpenAI
   (cost) and probe the customer API (auth lockout). Add a basic per-IP /
   per-customerId limiter.
6. **OpenAI data-handling settings** must be explicitly configured at the
   org level if a no-training / zero-retention guarantee is required.
7. **Session memory is in RAM only** — good for privacy (auto-expires) but
   bad for horizontal scaling. Any move to Redis must repeat the TTL and
   add at-rest encryption if it crosses a trust boundary.

## 7. Hard rules going forward
- Never log a raw `message` or image payload in clear.
- Never persist customer data to disk in this service.
- Never send anything other than the configured corpus chunks + the
  current turn's user content to OpenAI.
- Never reuse the `verify=False` `httpx` client for any non-internal call.
- Treat the promo code as the only customer-visible identifier; do not
  echo full customerId or VIN back to the user.
