# Logistics, Vehicle Master & PDI — Project Overview

> Source: end-of-session recap covering OEM import, Vehicle Master design, Logistics
> module restructure, insurance claim flow, and the PDI save/complete redesign.
> This document explains **what the system does**, **the theory behind the business
> terms** (PDI, Supply Chain, OEM, PO, VIN, etc.), **how the modules connect**,
> **what was settled**, and **what is still risky**.

---

## 1. Domain Theory — What These Words Actually Mean

Before reading the architecture, it helps to fix the vocabulary. This is a
**car dealership / distributor system** (DMS = Dealer Management System).
The flow physically is: *factory → ship → port → parking yard → showroom → customer*.
The software mirrors that flow.

### 1.1 OEM (Original Equipment Manufacturer)
The actual car maker (Toyota, Nissan, BMW, etc.). The dealership does **not**
build vehicles — it **imports** them from the OEM. Each OEM sends its own Excel
file format describing what's in a shipment. That's why the project decided:

- **No dynamic Excel template stored in DB.**
- Each brand has its **own static parser/template** on the frontend.
- User picks the brand first, then the right parser is applied.

### 1.2 Supply Chain (in this DMS)
"Supply Chain" here is the **entry point for inbound vehicles**. It is the
module where:

1. The OEM Excel is uploaded.
2. The brand is chosen → parser is selected.
3. A **Shipment** is created.
4. A **Purchase Order (PO)** is auto-generated.
5. Vehicles are written to the **Vehicle Master**.

Conceptually: Supply Chain owns *"a batch of cars just arrived from the OEM"*.
Logistics owns *"now move those cars around"*.

### 1.3 Vehicle Master
The single, authoritative record of every vehicle the company owns. It is
deliberately **separate from Logistics** so other modules (Sales, Service,
F&I, Warranty) can also use vehicles without going through Logistics.

Key business rules locked in:
- Only **two prices** stored: `PurchasePrice`, `SellingPrice`.
- `VehicleId` itself acts as the **Stock ID** — no separate stock number.
- Vehicle does **not** store `VesselName` directly; it stores `ShipmentId`
  and joins to the shipment for vessel info.

### 1.4 PO (Purchase Order)
The legal/financial document that says *"we are buying these cars from
this OEM"*. The agreed PO structure:

- **One PO header per import/shipment.**
- **PO lines grouped by model** (e.g. one line for 12× Camry, one line for
  8× Corolla).
- Each **VIN** (vehicle) links to the correct PO line.

Tables:
- `Vehicle_PoHeaders`
- `Vehicle_PoLines`
- `Vehicle_Master` (each row references one `Vehicle_PoLine`)

### 1.5 VIN / Chassis Number
The unique 17-character identifier stamped on every car. Used as the natural
key everywhere — search, claims, transfers, PDI, etc. In this codebase the
field is called **ChassisNumber**.

### 1.6 Shipment / Vessel
A **vessel** is the ship that brought the cars. A **shipment** is the
business record of *"this batch arrived on this vessel"*. One shipment can
contain many vehicles from many PO lines.

### 1.7 PDI (Pre-Delivery Inspection)
A formal physical inspection performed before a vehicle leaves the
dealership's custody for the next location (transfer, customer, showroom).
Two things are recorded:

1. **Checklist** — a list of items (lights, tyres, fluids, paintwork…)
   each marked Pass / Fail.
2. **Damages** — any visible damage, marked on a car diagram with photos,
   description, and a repair amount.

The final status of a PDI is one of:
- `PENDING` — still being filled out / saved as draft.
- `PASSED` — completed, no failed items and no damage.
- `FAILED` — completed, but at least one failed checklist item **or** at
  least one damage record.

**Business rule (final form):**
> Any failed checklist item **OR** any damage record → status must be FAILED.

If the user completes a PDI with **no checklist and no damage**, that is
explicitly allowed and treated as PASSED.

### 1.8 Transfer Request
The internal movement of one or more vehicles between two locations
(parking yard → showroom, branch → branch, etc.). Each transfer has a list
of vehicles. Each transferred vehicle should have its **own** PDI tied to
**that** transfer (this is the design correction explained in §5.3).

### 1.9 Insurance Claim
When a PDI reveals damage that happened during transit (sea, port, yard),
the dealership files a claim with the marine/transit insurer. The
**vehicles in the claim are the FAILED PDI vehicles**, and the claim
report exports their damage records + repair amounts.

---

## 2. High-Level Architecture

```
        ┌────────────────────┐
        │  OEM Excel Upload  │   ← Supply Chain entry point
        └─────────┬──────────┘
                  │ static brand parser (frontend)
                  ▼
        ┌────────────────────┐
        │ Create Shipment    │
        │ + auto-PO header   │
        │ + PO lines by model│
        └─────────┬──────────┘
                  │
                  ▼
        ┌────────────────────┐
        │  Vehicle Master    │  ← single source of truth for vehicles
        │  (VIN, model,      │
        │   purchase price,  │
        │   PO line link,    │
        │   shipment link)   │
        └─────────┬──────────┘
                  │  shared with → Sales, Service, F&I, Warranty
                  ▼
        ┌────────────────────┐
        │ Logistics Module   │  ← only adds movement context
        │  - Vessel detail   │
        │  - Deliveries page │ ← only place transfers are created
        │  - Transfers       │
        │  - PDI inspections │
        │  - Insurance claim │
        └────────────────────┘
```

### Module ownership (locked in during the session)
| Concern                              | Owner            |
|--------------------------------------|------------------|
| OEM upload + parsing                 | Supply Chain     |
| Vehicle creation / pricing           | Vehicle Master   |
| Vessel & shipment context            | Logistics        |
| Creating transfers                   | **Deliveries page only** |
| PDI per transferred vehicle          | Logistics / PDI  |
| Insurance claim & damage export      | Logistics        |

---

## 3. Supply Chain → Vehicle Master Flow (Inbound)

1. User opens Supply Chain → **Upload OEM Excel**.
2. User picks the brand → frontend chooses the matching **static parser**.
3. Backend creates:
   - 1 × `Vehicle_PoHeader` (one per import/shipment)
   - N × `Vehicle_PoLine` (one per model, with quantity)
   - M × `Vehicle_Master` rows (one per VIN, linked to its PO line and shipment)
4. Vehicles are now visible system-wide (Sales, F&I, etc.).
5. A **"Integrate to Oracle"** button exists on the Purchase Orders page
   (currently a placeholder — Oracle ERP push is not wired yet).

### Why this matters
Earlier, vehicle data only lived inside Logistics. That meant Sales/Service
had to reach into a transport module to see what cars the company owned —
the wrong direction of dependency. Vehicle Master fixes that.

### Relevant files
- `server-dotnet/SQLQuery/VehicleMaster_Drop_All.sql`
- `server-dotnet/SQLQuery/VehicleMaster_Tables_Setup.sql`
- `server-dotnet/SQLQuery/VehicleMaster_StoredProcedures.sql`
- `server-dotnet/src/DmsApi.Web/Controllers/VehicleMasterController.cs`
- Frontend: Vehicle Master service / Redux slice / pages / routes

### Known DTO/SP gotchas fixed
- Mismatch between `PoLineNumber` (DTO) and `LineNumber` (SP).
- `LineCount` mismatch on PO detail.
- PO detail SP returned **multiple result sets** — controller falls back
  to direct SQL for that screen.

---

## 4. Logistics Module — What Changed

### 4.1 Vessel detail page is now read-only for transfers
**Removed from this page:**
- Creating a transfer request for a single vehicle.
- Creating a bulk transfer request.
- The transfer request modal/selection flow.

**Reason:** transfers are a delivery concern, not a vessel concern.
All transfers are now created from the **Deliveries page only**.

### 4.2 PDI report opens inline
Old behaviour: clicking "View Report" on the insurance claim flow opened
a new browser tab. Now it opens **inside the same screen** as a
**read-only PDI report modal** showing:
- Vehicle info
- Inspection summary
- Grouped checklist results
- Damage records
- Photos
- Notes

### 4.3 Insurance claim JSON casing bug (fixed)
Symptom: claim creation failed silently or stored garbage.

Root cause chain:
- Frontend sent **camelCase** JSON.
- C# default serialization emitted **PascalCase**.
- SQL JSON paths expected **camelCase**.

Fix: force camelCase serialization in `VesselController.cs`.

---

## 5. Transfer / Delivery / PDI Flow

This was the most problematic area. Treat this section as the source of
truth for *how it should work* end-to-end.

### 5.1 Transfer cancellation rules (agreed)

| Action                              | Effect                                          |
|-------------------------------------|--------------------------------------------------|
| Cancel **one** vehicle in transfer  | Vehicle → `AT_PARKING`, becomes available again |
| Cancel **whole** transfer           | All its vehicles → `AT_PARKING`                  |
| Cancel transfer that has PDIs       | Those PDIs must be cancelled too                 |
| Remove a vehicle after transport arranged | **Not allowed**                            |

What was implemented:
- Per-row remove action in transfer detail.
- Backend SP to remove a single vehicle from a transfer.
- Cancel-whole-transfer SP updated to also cancel its PDIs.

### 5.2 The "old PDI showing in a new transfer" bug

**Reproduction:**
1. Create transfer A with VIN X.
2. Complete PDI for VIN X.
3. Cancel transfer A.
4. Create transfer B with the same VIN X.
5. Transfer B incorrectly shows **"View Report"** for that old PDI.

**Root cause:** `Logistics_PDIInspections` did not originally know which
transfer it belonged to. PDI lookup was effectively **VIN-based**, so a
cancelled transfer's PDI still surfaced when the same VIN appeared in a
new transfer.

**Short-term fix applied:** when a transfer is cancelled, also cancel its
PDI rows by matching `ChassisNumber` against the cancelled transfer's
vehicle list (`Logistics_StoredProcedures.sql`).

**Proper long-term fix (planned):**
- Add `TransferRequestId` column to `Logistics_PDIInspections`
  (in `Logistics_Tables_Setup.sql`).
- Make PDI lookup **transfer-scoped**, not VIN-scoped.
- Backfill existing rows.

> Several compile errors happened during this work because of wrong
> assumed column names (`RequestId` vs `TransferRequestId`). Confirm the
> actual schema before touching this again.

### 5.3 Insurance claim report export (Excel)
Required columns on the export from the claim modal:
- Chassis Number
- Brand / Model
- Damage Report (text summary of selected damage data)
- Repair Amount (AED)

Source data: **failed PDI vehicles** in the shipment + their damage records.

**Implementation notes:**
- The first attempt injected the Download button via DOM manipulation —
  recognised as fragile.
- **Intended final state:** proper React JSX button in the modal
  footer/actions, export driven by React state + damage data, no DOM
  scraping.

---

## 6. PDI Save / Complete — Final Design

This was the longest-running pain point. The conclusion was to **stop
patching symptoms** and switch to a clean atomic submit.

### 6.1 Symptoms that were observed
- Too many API calls fired while user was editing the damage tab.
- Modal refreshed mid-edit; checklist selections reset.
- First **Save** sometimes did not persist damage (second save worked).
- **Complete** sometimes left status as `PENDING`.
- Saved markers / text / images sometimes did not reappear correctly.
- Images sometimes could not be attached after draft changes.

### 6.2 What was tried (and rejected)
- Added a guard so server fetches didn't overwrite local checklist state —
  helped checklist reset, didn't fix the rest.
- **Monkey-patched** `pdiApi` methods in `logisticsApi.ts` to queue damage
  add/update/delete/photo locally and flush on save. This caused
  `inspectionId is not defined` crashes and broke image attachment.
  **Marked as a bad direction — do not revive.**

### 6.3 Business-rule fix actually applied
In `sp_logistics_pdi_complete`:
- Compute `HasDamage` from actual damage records.
- Final status:
  - `FAILED` if `FailedItems > 0` **OR** `HasDamage = 1`
  - else `PASSED`
- Backfill: old completed inspections that had damage but were stored as
  `PASSED` are corrected.

### 6.4 Final agreed behaviour

| Action     | Persists data | Editable after? | Status outcome                                                        |
|------------|---------------|-----------------|------------------------------------------------------------------------|
| **Save**   | ✅ everything | ✅ yes          | stays `PENDING`                                                        |
| **Complete** | ✅ everything | ❌ locked     | `FAILED` if any failed checklist item or any damage; else `PASSED`     |

Rules:
- **No API calls while the user is editing** markers, images, or checklist.
- First Complete must save everything **and** complete correctly in one go.
- Completing with no checklist and no damage is allowed → `PASSED`.

### 6.5 Recommended implementation (the "end-state" plan)

1. **One** new backend endpoint for the PDI modal submit
   (likely `POST /api/pdi/{id}/submit?action=save|complete`).
2. **Multipart** request: JSON payload (checklist + damages + deleted IDs
   + updated IDs) **+ image files** in the same request.
3. Backend runs a **single transactional orchestration SP** that:
   - upserts checklist results
   - upserts damages
   - deletes damages by ID list
   - stores uploaded images
   - if `action=complete`, sets status using the rule in §6.3
4. Frontend keeps all edits **local** in component state.
5. Modal rehydrates from the **response** of save/complete — no extra
   GETs needed afterwards.

This replaces the chatty per-action endpoints currently used.

---

## 7. Key Files (quick reference)

### Backend / SQL
- `server-dotnet/SQLQuery/Logistics_Tables_Setup.sql`
- `server-dotnet/SQLQuery/Logistics_StoredProcedures.sql`
- `server-dotnet/SQLQuery/VehicleMaster_Tables_Setup.sql`
- `server-dotnet/SQLQuery/VehicleMaster_StoredProcedures.sql`
- `server-dotnet/src/DmsApi.Web/Controllers/VesselController.cs`
- `server-dotnet/src/DmsApi.Web/Controllers/TransferRequestController.cs`
- `server-dotnet/src/DmsApi.Web/Controllers/PdiController.cs`
- `server-dotnet/src/DmsApi.Web/Controllers/VehicleMasterController.cs`

### Frontend
- `src/pages/Logistics/VesselHeaders/VesselHeaderDetail.tsx`
- `src/pages/Logistics/Transfers/TransferDetail.tsx`
- `src/pages/Logistics/Transfers/PdiInspectionModal.tsx`
- `src/services/logisticsApi.ts`
- `src/redux/logistics/logisticsSlice.ts`
- Vehicle Master pages / services / slice / routes

---

## 8. Status Board

### Done / settled
- Vehicle Master architecture (separate from Logistics).
- One PO header per shipment, PO lines grouped by model, VIN → PO line link.
- Only `PurchasePrice` and `SellingPrice` on vehicle; `VehicleId` is stock ID.
- Vehicles store `ShipmentId`, not `VesselName`.
- Vessel detail page no longer creates transfers.
- PDI report opens inline (same screen) instead of new tab.
- Insurance claim JSON casing bug fixed (camelCase end-to-end).
- Transfer cancel/remove rules implemented (vehicle → `AT_PARKING`).
- PDI completion business rule fixed: damage forces `FAILED`.
- Backfill of mis-classified old PDIs.
- "Integrate to Oracle" placeholder on PO page.

### Still risky / pending
- **PDI atomic submit endpoint** — designed but **not implemented**.
  Live save/complete is still chatty and the source of remaining bugs.
- **`TransferRequestId` on `Logistics_PDIInspections`** — proper schema
  fix not finished. Current cancellation matching by `ChassisNumber` is
  a workaround.
- **Insurance claim export button** — needs to move from DOM injection to
  a proper React JSX button in the modal.
- **Oracle integration** on PO page — currently a placeholder only.
- First-save reliability and image rehydration in PDI modal — partially
  mitigated, not fully resolved until §6.5 lands.

---

## 9. If You Are Picking This Up Cold

Read in this order:
1. §1 (vocabulary) — without this nothing else makes sense.
2. §2 (architecture) — see how modules connect.
3. §3 (inbound flow) — how a car enters the system.
4. §5 (transfer/PDI rules) — the operational core.
5. §6 (PDI redesign) — **the next piece of work to actually build**.
6. §8 (status board) — what to trust, what to redo.
