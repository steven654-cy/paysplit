from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
import psycopg
from app.db import get_connection

router = APIRouter(prefix="/api/splits", tags=["Split Rules & Double-Entry Ledger"])


class SplitRuleItem(BaseModel):
    label: str = Field(..., min_length=1)
    account_type: str = Field(..., pattern="^(savings|beneficiary)$")
    split_percent: int = Field(..., gt=0, le=100)


class SaveSplitRulesRequest(BaseModel):
    user_id: str
    rules: list[SplitRuleItem] = Field(..., min_length=1)


class ExecuteSplitRequest(BaseModel):
    user_id: str
    amount_kobo: int = Field(..., gt=0)
    reference: str | None = None


def _get_or_create_account(cur, user_id: str, account_type: str, label: str) -> str:
    cur.execute(
        """
        SELECT id FROM accounts
        WHERE user_id = %s AND account_type = %s AND label = %s;
        """,
        (user_id, account_type, label),
    )
    row = cur.fetchone()
    if row:
        return str(row[0])

    cur.execute(
        """
        INSERT INTO accounts (user_id, label, account_type, balance_kobo)
        VALUES (%s, %s, %s, 0)
        RETURNING id;
        """,
        (user_id, label, account_type),
    )
    return str(cur.fetchone()[0])


@router.post("/rules")
def save_split_rules(payload: SaveSplitRulesRequest):
    total_pct = sum(item.split_percent for item in payload.rules)
    if total_pct <= 0 or total_pct > 100:
        raise HTTPException(
            status_code=400,
            detail=f"Split rule percentages must be between 1 and 100 in total, got {total_pct}.",
        )

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE id = %s;", (payload.user_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="User not found.")

                cur.execute(
                    "DELETE FROM split_rules WHERE user_id = %s;",
                    (payload.user_id,),
                )

                created_rules = []
                for item in payload.rules:
                    clean_label = item.label.strip()
                    target_account_id = _get_or_create_account(
                        cur, payload.user_id, item.account_type, clean_label
                    )
                    cur.execute(
                        """
                        INSERT INTO split_rules (user_id, target_account_id, split_percent)
                        VALUES (%s, %s, %s)
                        RETURNING id, user_id, target_account_id, split_percent;
                        """,
                        (payload.user_id, target_account_id, item.split_percent),
                    )
                    r = cur.fetchone()
                    created_rules.append(
                        {
                            "id": str(r[0]),
                            "user_id": str(r[1]),
                            "target_account_id": str(r[2]),
                            "label": clean_label,
                            "account_type": item.account_type,
                            "split_percent": r[3],
                        }
                    )
            conn.commit()

        return {
            "user_id": payload.user_id,
            "total_percent": total_pct,
            "remainder_stays_in_collection": total_pct < 100,
            "rules": created_rules,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save split rules: {exc}")


@router.get("/rules/{user_id}")
def list_split_rules(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT sr.id, sr.user_id, sr.target_account_id, a.label, a.account_type, sr.split_percent
                    FROM split_rules sr
                    JOIN accounts a ON a.id = sr.target_account_id
                    WHERE sr.user_id = %s
                    ORDER BY sr.created_at, sr.id;
                    """,
                    (user_id,),
                )
                rows = cur.fetchall()

        return {
            "user_id": user_id,
            "rules": [
                {
                    "id": str(r[0]),
                    "user_id": str(r[1]),
                    "target_account_id": str(r[2]),
                    "label": r[3],
                    "account_type": r[4],
                    "split_percent": r[5],
                }
                for r in rows
            ],
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to fetch split rules: {exc}")


@router.post("/execute")
def execute_salary_split(payload: ExecuteSplitRequest):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, kyc_status FROM users WHERE id = %s;",
                    (payload.user_id,),
                )
                user_row = cur.fetchone()
                if not user_row:
                    raise HTTPException(status_code=404, detail="User not found.")
                if user_row[1] != "verified":
                    raise HTTPException(
                        status_code=403,
                        detail="User KYC is not verified yet. Approve KYC before executing a split.",
                    )

                reference = (payload.reference or "").strip() or f"SPLIT-{payload.user_id[:8]}-{payload.amount_kobo}"

                # Idempotency check: if this reference already exists, return without double-executing
                cur.execute(
                    "SELECT id, reference FROM journal_entries WHERE reference = %s;",
                    (reference,),
                )
                existing_je = cur.fetchone()
                if existing_je:
                    return {
                        "journal_entry_id": str(existing_je[0]),
                        "reference": existing_je[1],
                        "idempotent_replay": True,
                        "total_amount_kobo": payload.amount_kobo,
                    }

                cur.execute(
                    """
                    SELECT sr.id, sr.target_account_id, a.label, a.account_type, sr.split_percent
                    FROM split_rules sr
                    JOIN accounts a ON a.id = sr.target_account_id
                    WHERE sr.user_id = %s
                    ORDER BY sr.created_at, sr.id;
                    """,
                    (payload.user_id,),
                )
                rules = cur.fetchall()
                if not rules:
                    raise HTTPException(
                        status_code=400,
                        detail="No split rules found for this user.",
                    )

                # Integer kobo floor allocation per rule; unallocated remainder stays in clearing/collection
                allocations = []
                allocated_so_far = 0
                for rule in rules:
                    pct = rule[4]
                    leg_kobo = (payload.amount_kobo * pct) // 100
                    if allocated_so_far + leg_kobo > payload.amount_kobo:
                        leg_kobo = payload.amount_kobo - allocated_so_far
                    allocations.append(leg_kobo)
                    allocated_so_far += leg_kobo

                remainder_kobo = payload.amount_kobo - allocated_so_far

                clearing_account_id = _get_or_create_account(
                    cur, payload.user_id, "clearing", "Salary Clearing"
                )

                cur.execute(
                    """
                    INSERT INTO journal_entries (reference, description)
                    VALUES (%s, %s)
                    RETURNING id, reference;
                    """,
                    (reference, f"Automated salary split for user {payload.user_id}"),
                )
                je = cur.fetchone()
                journal_entry_id = str(je[0])

                # 1) Debit Salary Clearing for full incoming amount_kobo
                cur.execute(
                    """
                    INSERT INTO ledger_lines (journal_entry_id, account_id, direction, amount_kobo)
                    VALUES (%s, %s, 'DEBIT', %s);
                    """,
                    (journal_entry_id, clearing_account_id, payload.amount_kobo),
                )
                cur.execute(
                    """
                    UPDATE accounts
                    SET balance_kobo = balance_kobo + %s
                    WHERE id = %s;
                    """,
                    (payload.amount_kobo, clearing_account_id),
                )

                # 2) Credit each destination account for its allocated kobo
                legs_summary = []
                for rule, leg_kobo in zip(rules, allocations):
                    dest_account_id = str(rule[1])
                    cur.execute(
                        """
                        INSERT INTO ledger_lines (journal_entry_id, account_id, direction, amount_kobo)
                        VALUES (%s, %s, 'CREDIT', %s);
                        """,
                        (journal_entry_id, dest_account_id, leg_kobo),
                    )
                    cur.execute(
                        """
                        UPDATE accounts
                        SET balance_kobo = balance_kobo + %s
                        WHERE id = %s;
                        """,
                        (leg_kobo, dest_account_id),
                    )
                    legs_summary.append(
                        {
                            "rule_id": str(rule[0]),
                            "target_account_id": dest_account_id,
                            "label": rule[2],
                            "account_type": rule[3],
                            "split_percent": rule[4],
                            "amount_kobo": leg_kobo,
                        }
                    )

            conn.commit()

        return {
            "journal_entry_id": journal_entry_id,
            "reference": je[1],
            "idempotent_replay": False,
            "total_amount_kobo": payload.amount_kobo,
            "allocated_kobo": allocated_so_far,
            "remainder_kobo": remainder_kobo,
            "legs": legs_summary,
        }
    except HTTPException:
        raise
    except psycopg.Error as exc:
        raise HTTPException(status_code=500, detail=f"Ledger database error: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Split execution failed: {exc}")