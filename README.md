# PaySplit — Automated Salary Splitter

PaySplit is a full-stack salary-splitting fintech application built with **FastAPI**, **PostgreSQL (Supabase)**, **Didit Sandbox KYC**, and a **Tailwind CSS** frontend. Users register, verify KYC, configure percentage-based split rules summing to **100%**, and execute incoming salaries in **integer kobo** through an atomic **double-entry ledger** (`journal_entries` and `ledger_lines`).

---

## Key Features

- **User Onboarding & KYC Flow:** Register new users and support Didit Sandbox KYC verification workflows (including simulated approval for rapid testing).
- **Percentage Split Rules:** Define destination rules (`savings` or `beneficiary`) validated to sum to exactly `100%`.
- **Integer Kobo Precision:** Amounts are handled in integer kobo (`1 Naira = 100 kobo`) to avoid floating-point rounding errors, with remainders assigned deterministically so allocations always sum to the incoming salary.
- **Double-Entry Ledger:** Every salary split posts a `journal_entries` record with balanced `'DEBIT'` and `'CREDIT'` `ledger_lines` and updates `accounts.balance_kobo`.
- **Balances & Audit Endpoints:** Inspect live account balances and full journal entries with balance verification (`is_balanced`).
- **Frontend UI:** Single-page `frontend/index.html` served directly by FastAPI, featuring a landing page, split-screen onboarding view, and live splitter & ledger workspace with automatic API origin detection.

---

## Project Structure

```text
paysplit/
├── backend/
│   ├── app/
│   │   ├── adapters/
│   │   │   └── didit_kyc.py
│   │   ├── routes/
│   │   │   ├── ledger.py
│   │   │   ├── onboarding.py
│   │   │   └── splits.py
│   │   ├── db.py
│   │   └── main.py
│   ├── requirements.txt
│   └── .env              # Local secrets (do not commit)
├── frontend/
│   └── index.html
├── .gitignore
└── README.md