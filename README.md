# PaySplit — Automated Salary Router

PaySplit is a full-stack salary routing application built with **FastAPI**, **PostgreSQL (Supabase)**, and a **Tailwind CSS + Vanilla JS** frontend deployed on **Vercel**. Users can register and verify their email, sign in, configure percentage split rules across savings wallets and beneficiaries, complete KYC verification, and execute idempotent, integer-kobo double-entry salary splits.

## Architecture Overview

- **Backend API (`backend/app/main.py`)**: FastAPI application configuring CORS, `sys.path` resolution for serverless imports, health checks (`/health`), static frontend delivery (`/`), and modular routers:
  - `/api/auth`: User registration, password hashing, email verification token flow, and login (`backend/app/routes/auth.py`, `backend/app/auth_utils.py`).
  - `/api/onboarding`: KYC status synchronization and approval flow (`backend/app/routes/onboarding.py`).
  - `/api/splits`: Split rule creation/listing and split execution (`backend/app/routes/splits.py`).
  - `/api/accounts` & `/api/ledger`: Account balances and double-entry journal history (`backend/app/routes/ledger.py`).
- **Database & Double-Entry Ledger (Supabase PostgreSQL)**:
  - Stores users, accounts (`collection` / `clearing`, `savings`, `beneficiary`), split rules, `journal_entries`, and `ledger_lines` (`DEBIT` / `CREDIT`).
  - Money values are stored and calculated in **integer kobo** (`int`) to avoid floating-point precision drift.
  - Unallocated remainders stay in the collection/clearing account rather than being swept into a rule destination.
  - Duplicate split executions with an existing `reference` return an idempotent replay response without double-posting ledger entries.
  - Split execution enforces verified KYC status on the backend while allowing unverified users to set up rules beforehand.
- **Frontend (`frontend/index.html`)**: Responsive single-page fintech dashboard for authentication, email verification notice, KYC status gating, split rule management, split execution with allocation breakdown, account balances, and ledger history.

## Project Structure

```text
paysplit/
├── backend/
│   └── app/
│       ├── main.py
│       ├── db.py
│       ├── auth_utils.py
│       └── routes/
│           ├── auth.py
│           ├── onboarding.py
│           ├── splits.py
│           └── ledger.py
├── frontend/
│   └── index.html
├── pyproject.toml
├── requirements.txt
└── README.md