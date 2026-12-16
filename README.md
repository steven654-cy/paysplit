# PaySplit — Automated Salary Router

PaySplit is a full-stack salary routing application built with **FastAPI**, **PostgreSQL (Supabase)**, and a **Tailwind CSS + Vanilla JS** frontend deployed on **Vercel**. Users register, verify their email, sign in, configure percentage split rules (`1%–100%`), complete region-routed KYC + live selfie verification, and execute idempotent, integer-kobo double-entry salary splits.

## Key Features

- **Authentication & Email Verification (`/api/auth`)**: Account registration with password + confirm password and show/hide toggles, verification token flow via ZeptoMail SMTP (with fallback link support), and verified-email sign-in.
- **Region-Routed KYC & Liveness (`/api/onboarding`, `backend/app/adapters/kyc.py`)**: Unified KYC status model and region router (`NigeriaDojahKycAdapter` for 11-digit NIN/BVN + live webcam selfie capture; `InternationalDiditKycAdapter` for international paths). Users can configure rules before verification, while disbursements require verification and enforce tiered limits (`₦0` unverified vs. `₦5,000,000` max per split when verified).
- **Split Engine & Double-Entry Ledger (`/api/splits`, `/api/accounts`, `/api/ledger`)**:
  - Integer-kobo arithmetic throughout all calculations and balances.
  - Rule totals from **1% to 100%**, keeping unallocated remainders in the collection/clearing account.
  - Idempotent execution by `reference` so repeated submissions do not double-post ledger entries.
  - Double-entry `journal_entries` and `ledger_lines` (`DEBIT` / `CREDIT`) plus account balance views.

## Project Structure

```text
paysplit/
├── backend/
│   └── app/
│       ├── main.py
│       ├── db.py
│       ├── auth_utils.py
│       ├── adapters/
│       │   └── kyc.py
│       └── routes/
│           ├── auth.py
│           ├── onboarding.py
│           ├── splits.py
│           └── ledger.py
├── frontend/
│   └── index.html
├── TOOL_CHOICES.md
├── pyproject.toml
├── requirements.txt
└── README.md