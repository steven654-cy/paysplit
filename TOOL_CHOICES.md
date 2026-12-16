
# PaySplit — Tool-Choice & Architecture Writeup

## 1. Backend Framework: FastAPI (Python)
- **Why chosen:** FastAPI provides automatic request validation via Pydantic models, clean router modularization (`auth`, `onboarding`, `splits`, `ledger`), fast development velocity, and straightforward deployment for JSON APIs and health endpoints.
- **Trade-offs:** Serverless cold starts on managed platforms require lightweight startup code and clean import path setup (`sys.path` insertion in `main.py` and root packaging files).

## 2. Database: PostgreSQL on Supabase
- **Why chosen:** Salary routing and double-entry accounting (`journal_entries` and `ledger_lines`) require relational integrity, transactions, and atomic updates across accounts and ledger records. Supabase provides a free managed PostgreSQL instance suitable for rapid prototyping and live deployment.
- **Key correctness choices:** All monetary amounts are handled as integer minor units (kobo) rather than floats, split execution checks for existing `reference` keys to remain idempotent on retries, and unallocated remainders stay in the collection/clearing account.

## 3. Frontend: HTML, Tailwind CSS (CDN), and Vanilla JavaScript
- **Why chosen:** A single-file `frontend/index.html` served directly by FastAPI removes build-step overhead during a tight deadline while delivering a responsive dashboard, tabular numeric formatting (`tabular-nums`), split rule builder, KYC gating cues, and ledger views.
- **Trade-offs:** Keeping everything in one HTML file is fast to ship and deploy, though a multi-file component structure would be preferred for larger long-term codebases.

## 4. Hosting & Deployment: Vercel
- **Why chosen:** Vercel offers a free tier with Git-push deployments and HTTPS URLs, making it straightforward to publish a live demo link for assessment review.
- **Key deployment adjustments:** Added root `pyproject.toml` and `requirements.txt` alongside `sys.path` configuration in `backend/app/main.py` so Python resolves `app.*` modules reliably in the serverless runtime.

## 5. Authentication & Email Verification (Resend + Dev Fallback)
- **Why chosen:** Email verification before login helps ensure account ownership while keeping testing friction low. Integrating Resend supports real transactional email delivery when `RESEND_API_KEY` and `FROM_EMAIL` are configured, while a development fallback link allows immediate end-to-end verification testing in environments without outbound email keys configured.