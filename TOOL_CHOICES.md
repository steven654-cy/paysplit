# PaySplit — Tool-Choice & Architecture Writeup

## 1. Backend Framework: FastAPI (Python)
- **Why chosen:** FastAPI provides automatic request validation with Pydantic models, clean modular routing (`auth`, `onboarding`, `splits`, `ledger`), fast iteration speed, and clean integration with serverless Python runtimes.
- **Trade-offs:** Serverless cold starts and import path resolution require lightweight startup code and explicit path/packaging setup (`backend/app/main.py`, `requirements.txt`, `pyproject.toml`).

## 2. Database & Double-Entry Ledger: PostgreSQL (Supabase)
- **Why chosen:** Automated salary routing and double-entry accounting (`journal_entries` and `ledger_lines` with `DEBIT` / `CREDIT` postings) require relational integrity and atomic balance updates. Supabase provides a managed PostgreSQL instance for rapid deployment.
- **Key correctness choices:**
  - All monetary values are stored and calculated in **integer kobo** (`int`) to prevent floating-point rounding drift.
  - Split rules sum between **1% and 100%**, with any unallocated remainder left in the collection/clearing account rather than swept into rule destinations.
  - Duplicate split executions sharing an existing `reference` return an idempotent replay response without double-posting ledger entries.

## 3. Region-Routed KYC & Liveness Architecture (`backend/app/adapters/kyc.py`)
- **Why chosen:** A single `BaseKycAdapter` interface and `get_kyc_adapter(country)` region router expose one unified verification model (`unverified`, `pending`, `verified`, `rejected`) and tiered disbursement limits while keeping the split engine, ledger, and scheduling logic provider-agnostic.
- **Regional paths:**
  - **Nigeria (`NG`):** `NigeriaDojahKycAdapter` for 11-digit NIN/BVN lookup and live selfie liveness verification via Dojah sandbox endpoints (`/api/v1/kyc/nin` or `/bvn` and `/api/v1/ml/liveness`), paired with browser `getUserMedia` + `<canvas>` live selfie capture in `frontend/index.html`.
  - **International:** `InternationalDiditKycAdapter` behind the same adapter contract for non-NG regions.
- **Gating & tiered limits:** Users can configure split rules while unverified, but disbursements are gated until verified, with tiered limits (`₦0` unverified vs. `₦5,000,000` max per split once verified).

## 4. Frontend: HTML, Tailwind CSS (CDN), and Vanilla JavaScript
- **Why chosen:** A single-page `frontend/index.html` served directly by FastAPI avoids build-pipeline overhead while supporting show/hide password toggles, password confirmation on registration, live webcam NIN selfie capture, rule building (`1%–100%`), split execution breakdowns, account balances, and ledger history.
- **Trade-offs:** A single HTML file is fast to ship for an assessment MVP, though splitting components into separate modules is better suited for larger long-term codebases.

## 5. Authentication, Email Verification & Hosting: ZeptoMail SMTP & Vercel
- **Why chosen:** Email verification before login confirms account ownership, using ZeptoMail SMTP (`smtplib` SSL) with a fallback verification link when SMTP credentials are not configured in an environment. Vercel provides free Git-push HTTPS hosting for live testing and demos.