from fastapi import APIRouter, HTTPException
import psycopg
from app.db import get_connection

router = APIRouter(prefix="/api", tags=["Accounts & Ledger Audit"])


@router.get("/accounts/{user_id}")
def get_user_accounts(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE id = %s;", (user_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="User not found.")

                cur.execute(
                    """
                    SELECT id, user_id, label, account_type, provider_account_ref, balance_kobo, created_at
                    FROM accounts
                    WHERE user_id = %s
                    ORDER BY created_at, id;
                    """,
                    (user_id,),
                )
                rows = cur.fetchall()

        accounts = [
            {
                "id": str(r[0]),
                "user_id": str(r[1]),
                "label": r[2],
                "account_type": r[3],
                "provider_account_ref": r[4],
                "balance_kobo": r[5],
                "created_at": r[6].isoformat() if r[6] else None,
            }
            for r in rows
        ]
        return {"user_id": user_id, "accounts": accounts}
    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to fetch accounts: {exc}")


@router.get("/ledger/{user_id}")
def get_user_ledger(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE id = %s;", (user_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="User not found.")

                # Fetch journal entries that touch any account owned by this user
                cur.execute(
                    """
                    SELECT DISTINCT je.id, je.reference, je.description, je.created_at
                    FROM journal_entries je
                    JOIN ledger_lines ll ON ll.journal_entry_id = je.id
                    JOIN accounts a ON a.id = ll.account_id
                    WHERE a.user_id = %s
                    ORDER BY je.created_at DESC, je.id DESC;
                    """,
                    (user_id,),
                )
                entry_rows = cur.fetchall()

                entries = []
                for je in entry_rows:
                    je_id = str(je[0])
                    cur.execute(
                        """
                        SELECT ll.id, ll.account_id, a.label, a.account_type, ll.direction, ll.amount_kobo, ll.created_at
                        FROM ledger_lines ll
                        JOIN accounts a ON a.id = ll.account_id
                        WHERE ll.journal_entry_id = %s
                        ORDER BY ll.created_at, ll.id;
                        """,
                        (je_id,),
                    )
                    line_rows = cur.fetchall()

                    lines = [
                        {
                            "id": str(lr[0]),
                            "account_id": str(lr[1]),
                            "account_label": lr[2],
                            "account_type": lr[3],
                            "direction": lr[4],
                            "amount_kobo": lr[5],
                            "created_at": lr[6].isoformat() if lr[6] else None,
                        }
                        for lr in line_rows
                    ]

                    total_debit_kobo = sum(
                        x["amount_kobo"] for x in lines if x["direction"] == "DEBIT"
                    )
                    total_credit_kobo = sum(
                        x["amount_kobo"] for x in lines if x["direction"] == "CREDIT"
                    )

                    entries.append(
                        {
                            "journal_entry_id": je_id,
                            "reference": je[1],
                            "description": je[2],
                            "created_at": je[3].isoformat() if je[3] else None,
                            "total_debit_kobo": total_debit_kobo,
                            "total_credit_kobo": total_credit_kobo,
                            "is_balanced": total_debit_kobo == total_credit_kobo,
                            "lines": lines,
                        }
                    )

        return {"user_id": user_id, "journal_entries": entries}
    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise HTTPException(status_code=500, detail=f"Database error: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to fetch ledger: {exc}")