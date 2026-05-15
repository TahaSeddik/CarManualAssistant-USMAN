# Data Requirements

What data this system needs, where it comes from, what shape it must be in,
and what it produces.

## 1. Inputs at request time

### 1.1 `/detect` request (multipart form)
| Field        | Type        | Required | Notes |
|--------------|-------------|----------|-------|
| `customerId` | string      | yes      | Numeric string. Zero-padded to 10 chars before being sent to the customer API. |
| `message`    | string      | no       | Empty allowed (image-only turns). |
| `image`      | file upload | no       | Compressed server-side to ≤1536px JPEG q85. |
| `language`   | string      | no       | Defaults to `"en"`. Currently only used as a passthrough hint. |
| `session_id` | string      | no       | If empty / `"null"` / missing → server allocates a new UUID. |

### 1.2 External customer-vehicle data (Ali & Sons API)
Fetched per request via:
- `POST {CUSTOMER_API_BASE}/api/auth/login`
- `GET  {CUSTOMER_API_BASE}/api/Quantum/customervehicles?customerId=...`

Used fields from the response:
```
customerId
customerName
vehicles[].Vehicle_ID                  → vehicleId  (fallback "TMP_<idx>")
vehicles[].Vehicle_Brand               → brand
vehicles[].Vehicle_Model_Description   → model
vehicles[].Vehicle_Model_Year          → year       (empty string if "null")
vehicles[].Vehicle_Chassis_Number      → vin
```

Everything else from the customer API is ignored.

## 2. Internal session state
In-memory `SESSION_DATA[session_id]`:
```
{
  created_at:           float (epoch seconds, sliding TTL)
  vehicle:              chosen vehicle dict | None
  history:              [{role, content}, ...]   (last 20 turns)
  customerId:           str | None
  first_greeting_sent:  bool
  pending_query:        str | None  (parked while we wait for vehicle pick)
  pending_image:        base64 str | None
}
```
TTL: **600 seconds** of inactivity. Resets fully when `customerId` changes
within the same `session_id`.

## 3. Static data — owner's manuals

### 3.1 Folder convention
```
backend/manuals/ali-and-sons/
  audi/
    Audi_manual_A3 & S3.pdf
  mg/
    mg_5.pdf
    mg_6.pdf
    mg_gt.pdf
    ...
  porsche/
    2011-Cayenne-Owners-Manual.pdf
    Porsche_911_QSG_MY2023.pdf
  skoda/
    Skoda_Kushaq_Brochure_2025.pdf
  volkswagen/
    2015-volkswagen-tiguan-owners-manual.pdf
    2024-volkswagen-tiguan.pdf
  xpeng/
    X9 RHD User Manual-(2).pdf
```

Rules the code relies on:
- One brand per top-level folder. Brand folder name is matched
  case-insensitively against `Vehicle_Brand`.
- One PDF per vehicle variant. The **filename minus `.pdf`** becomes the
  `vehicle_key` written into Chroma metadata.
- Filename should contain identifiable tokens (model name and ideally year)
  so `find_best_manual_key()` can score it. Year extracted with
  `\b(20\d{2})\b`.

### 3.2 What's currently covered
| Brand | Vehicles in corpus |
|-------|--------------------|
| Audi       | A3/S3 |
| MG         | 5, 6, GT, HS, HS PHEV, RX5, RX8, T60, ZS EV, ZST, MG One |
| Porsche    | 911 (MY2023 QSG), Cayenne (2011) |
| Skoda      | Kushaq 2025 brochure (note: brochure ≠ owner's manual — limited content) |
| Volkswagen | Tiguan 2015, Tiguan 2024 |
| XPeng      | X9 (RHD) |

### 3.3 Vector store layout
```
backend/vector_db/
  chroma.sqlite3
  <uuid>/
    data_level0.bin
    header.bin
    length.bin
    link_lists.bin
    index_metadata.pickle
```
- One Chroma **collection per brand**, named `{brand}_manuals`.
- Each chunk stored with `id = "{vehicle_key}_{i}"` and metadata
  `{"source": vehicle_key}`.
- `manual_search` queries with `filter={"vehicle": vehicle_key}` — so the
  metadata key that filtering relies on must match what was written at
  ingest time. (See known mismatch in §6.)

## 4. Environment variables
| Variable           | Used for |
|--------------------|----------|
| `OPENAI_API_KEY`   | All LLM and embedding calls. |
| `CUSTOMER_API_BASE`| Base URL for Ali & Sons auth + vehicles API. |
| `AUTH_DOMAIN`      | `strDomain` field for the auth POST body. |
| `AUTH_USER`        | `strUsername` for auth. |
| `AUTH_PASS`        | `strPassword` for auth. |

`.env` loaded via `python-dotenv` at app startup. **Never commit `.env`** —
the `.gitignore` already excludes it.

## 5. Outputs

### 5.1 `/detect` response shape
```jsonc
{
  "answer":              "string, already stripped of [ACTION:BOOK]",
  "show_booking_button": true | false,
  "booking_payload":     null | {
    "customer_id":  "...",
    "vehicle_id":   "...",
    "vin":          "...",
    "brand":        "...",
    "model":        "...",
    "promo_code":   "AS-XXXXX-VIP"
  },
  "vehicle_info": { vehicleId, brand, model, year, vin } | null,
  "customerName": "string",
  "customerId":   "string",
  "vehicles":     [ { vehicleId, brand, model, year, vin }, ... ],
  "session_id":   "string"
}
```

### 5.2 Promo / service code
`promo_code = "AS-<last 5 digits of customerId>-VIP"`. Generated server-side
on every request; embedded in the system prompt so the model can quote it,
and copied into `booking_payload`.

## 6. Known data-shape gotchas
- **`metadata.source` vs `filter={"vehicle": ...}`**
  Ingestion writes `metadata = {"source": vehicle_key}` but search filters
  on `{"vehicle": vehicle_key}`. These keys don't match. Either ingestion or
  the search filter is wrong — verify before relying on the per-vehicle
  filter to scope retrieval. (Brand-level collection scoping still works.)
- **Empty `year`** — when the customer API returns the literal string
  `"null"`, we coerce it to `""`. Downstream code must tolerate that.
- **Skoda corpus is a brochure**, not a full owner's manual — manual
  confidence for Skoda queries will be lower than for the other brands.
- **No dedupe at ingest** — re-running `ingest_all.py` may add duplicate
  chunks under new IDs depending on Chroma version behaviour. Drop the
  collection first if you re-ingest.
