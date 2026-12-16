from datetime import datetime, timezone
import json
import uuid
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import get_connection

router = APIRouter(prefix="/api/splits", tags=["Splits & Routing"])

MAX_VERIFIED_SPLIT_KOBO = 500_000_000  # ₦5,000,000 per split for verified users


class SplitRuleItem(BaseModel):
    label: str = Field(..., min_length=1, max_length=100)
    account_type: str = Field(..., pattern="^(savings|beneficiary)$")
    split_percent: int = Field(..., ge=1, le=100)


class SaveSplitRulesPayload(BaseModel):
    user_id: str
    rules: list[SplitRuleItem] = Field(..., min_length=1)


class ExecuteSplitPayload(BaseModel):
    user_id: str
    amount_kobo: int = Field(..., gt=0)
    reference: str | None = Field(default=None, max_length=120)


def _ensure_user_accounts(cur, user_id: str) -> dict[str, dict]:
    """Ensure collection/clearing and savings accounts exist and return them keyed by type."""
    cur.execute(
        """
        SELECT id, account_type, label, balance_kobo, provider_account_ref
        FROM accounts
        WHERE user_id = %s;
        """,
        (user_id,),
    )
    rows = cur.fetchall()
    by_type: dict[str, dict] = {}
    for r in rows:
        acct = {
            "id": str(r[0]),
            "account_type": r[1],
            "label": r[2],
            "balance_kobo": int(r[3] or 0),
            "provider_account_ref": r[4],
        }
        if r[1] not in by_type:
            by_type[r[1]] = acct

    if "collection" not in by_type and "clearing" not in by_type:
        coll_id = str(uuid.uuid4())
        ref = f"CLR-{user_id[:8].upper()}"
        cur.execute(
            """
            INSERT INTO accounts (id, user_id, account_type, label, balance_kobo, provider_account_ref)
            VALUES (%s, %s, 'collection', 'Collection / Clearing Wallet', 0, %s)
            RETURNING id, account_type, label, balance_kobo, provider_account_ref;
            """,
            (coll_id, user_id, ref),
        )
        created = cur.fetchone()
        by_type["collection"] = {
            "id": str(created[0]),
            "account_type": created[1],
            "label": created[2],
            "balance_kobo": int(created[3] or 0),
            "provider_account_ref": created[4],
        }

    if "savings" not in by_type:
        sav_id = str(uuid.uuid4())
        cur.execute(
            """
            INSERT INTO accounts (id, user_id, account_type, label, balance_kobo)
            VALUES (%s, %s, 'savings', 'Automated Savings Wallet', 0)
            RETURNING id, account_type, label, balance_kobo, provider_account_ref;
            """,
            (sav_id, user_id),
        )
        created = cur.fetchone()
        by_type["savings"] = {
            "id": str(created[0]),
            "account_type": created[1],
            "label": created[2],
            "balance_kobo": int(created[3] or 0),
            "provider_account_ref": created[4],
        }

    return by_type


@router.get("/rules/{user_id}")
def list_split_rules(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, label, account_type, split_percent
                    FROM split_rules
                    WHERE user_id = %s
                    ORDER BY created_at ASC, id ASC;
                    """,
                    (user_id,),
                )
                rows = cur.fetchall()

        rules = [
            {
                "id": str(r[0]),
                "label": r[1],
                "account_type": r[2],
                "split_percent": int(r[3]),
            }
            for r in rows
        ]
        total_percent = sum(item["split_percent"] for item in rules)
        return {
            "user_id": user_id,
            "rules": rules,
            "total_percent": total_percent,
            "unallocated_percent": max(0, 100 - total_percent),
        }
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to load split rules: {exc}")


@router.post("/rules")
def save_split_rules(payload: SaveSplitRulesPayload):
    total_percent = sum(item.split_percent for item in payload.rules)
    if total_percent < 1 or total_percent > 100:
        raise HTTPException(
            status_code=400,
            detail=f"Split rules must sum between 1% and 100% (got {total_percent}%).",
        )

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM users WHERE id = %s;", (payload.user_id,))
                if not cur.fetchone():
                    raise HTTPException(status_code=404, detail="User not found.")

                _ensure_user_accounts(cur, payload.user_id)

                cur.execute("DELETE FROM split_rules WHERE user_id = %s;", (payload.user_id,))

                saved = []
                for rule in payload.rules:
                    rule_id = str(uuid.uuid4())
                    clean_label = rule.label.strip()
                    cur.execute(
                        """
                        INSERT INTO split_rules (id, user_id, label, account_type, split_percent)
                        VALUES (%s, %s, %s, %s, %s)
                        RETURNING id, label, account_type, split_percent;
                        """,
                        (rule_id, payload.user_id, clean_label, rule.account_type, rule.split_percent),
                    )
                    row = cur.fetchone()
                    saved.append(
                        {
                            "id": str(row[0]),
                            "label": row[1],
                            "account_type": row[2],
                            "split_percent": int(row[3]),
                        }
                    )
            conn.commit()

        return {
            "user_id": payload.user_id,
            "rules": saved,
            "total_percent": total_percent,
            "unallocated_percent": 100 - total_percent,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save split rules: {exc}")


@router.post("/execute")
def execute_split(payload: ExecuteSplitPayload):
    amount_kobo = int(payload.amount_kobo)
    if amount_kobo <= 0:
        raise HTTPException(status_code=400, detail="Amount must be greater than 0 kobo.")

    reference = (payload.reference or "").strip() or f"SPLIT-{uuid.uuid4().hex[:12].upper()}"

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                # 1. Idempotency check by reference
                cur.execute(
                    """
                    SELECT id, reference, description, metadata_json, created_at
                    FROM journal_entries
                    WHERE reference = %s;
                    """,
                    (reference,),
                )
                existing = cur.fetchone()
                if existing:
                    replay_payload = {}
                    if existing[3]:
                        try:
                            replay_payload = json.loads(existing[3]) if isinstance(existing[3], str) else existing[3]
                        except Exception:
                            replay_payload = {}
                    return {
                        **replay_payload,
                        "idempotent_replay": True,
                        "reference": existing[1],
                        "journal_entry_id": str(existing[0]),
                    }

                # 2. Fetch user and enforce KYC verification + tiered limit
                cur.execute(
                    "SELECT id, kyc_status FROM users WHERE id = %s FOR UPDATE;",
                    (payload.user_id,),
                )
                user_row = cur.fetchone()
                if not user_row:
                    raise HTTPException(status_code=404, detail="User not found.")

                kyc_status = (user_row[1] or "unverified").lower()
                if kyc_status != "verified":
                    raise HTTPException(
                        status_code=403,
                        detail="KYC verification is required before executing a salary split.",
                    )

                if amount_kobo > MAX_VERIFIED_SPLIT_KOBO:
                    raise HTTPException(
                        status_code=400,
                        detail="Amount exceeds verified tier limit of ₦5,000,000 per split.",
                    )

                # 3. Load active split rules (1% - 100%)
                cur.execute(
                    """
                    SELECT id, label, account_type, split_percent
                    FROM split_rules
                    WHERE user_id = %s
                    ORDER BY created_at ASC, id ASC;
                    """,
                    (payload.user_id,),
                )
                rule_rows = cur.fetchall()
                if not rule_rows:
                    raise HTTPException(
                        status_code=400,
                        detail="Configure at least one split rule before executing a split.",
                    )

                rules = [
                    {
                        "id": str(r[0]),
                        "label": r[1],
                        "account_type": r[2],
                        "split_percent": int(r[3]),
                    }
                    for r in rule_rows
                ]
                total_percent = sum(r["split_percent"] for r in rules)
                if total_percent < 1 or total_percent > 100:
                    raise HTTPException(
                        status_code=400,
                        detail=f"Saved split rules must total between 1% and 100% (currently {total_percent}%).",
                    )

                # 4. Compute integer-kobo allocations; unallocated remainder stays in collection/clearing
                accounts_by_type = _ensure_user_accounts(cur, payload.user_id)
                collection_acct = accounts_by_type.get("collection") or accounts_by_type.get("clearing")
                savings_acct = accounts_by_type["savings"]

                legs = []
                allocated_kobo = 0

                for rule in rules:
                    leg_kobo = (amount_kobo * rule["split_percent"]) // 100
                    allocated_kobo += leg_kobo

                    if rule["account_type"] == "savings":
                        target_acct = savings_acct
                    else:
                        ben_id = str(uuid.uuid4())
                        ben_ref = f"BEN-{reference[-8:]}-{rule['id'][:6].upper()}"
                        cur.execute(
                            """
                            INSERT INTO accounts (id, user_id, account_type, label, balance_kobo, provider_account_ref)
                            VALUES (%s, %s, 'beneficiary', %s, 0, %s)
                            RETURNING id, account_type, label, balance_kobo, provider_account_ref;
                            """,
                            (ben_id, payload.user_id, rule["label"], ben_ref),
                        )
                        created_ben = cur.fetchone()
                        target_acct = {
                            "id": str(created_ben[0]),
                            "account_type": created_ben[1],
                            "label": created_ben[2],
                            "balance_kobo": int(created_ben[3] or 0),
                            "provider_account_ref": created_ben[4],
                        }

                    legs.append(
                        {
                            "rule_id": rule["id"],
                            "label": rule["label"],
                            "account_type": rule["account_type"],
                            "account_id": target_acct["id"],
                            "split_percent": rule["split_percent"],
                            "amount_kobo": leg_kobo,
                        }
                    )

                remainder_kobo = amount_kobo - allocated_kobo

                # 5. Create double-entry journal entry and balanced ledger lines
                journal_id = str(uuid.uuid4())
                description = f"Salary split ({reference})"
                now_iso = datetime.now(timezone.utc).isoformat()

                result_summary = {
                    "reference": reference,
                    "journal_entry_id": journal_id,
                    "user_id": payload.user_id,
                    "total_amount_kobo": amount_kobo,
                    "allocated_kobo": allocated_kobo,
                    "remainder_kobo": remainder_kobo,
                    "legs": legs,
                    "idempotent_replay": False,
                    "created_at": now_iso,
                }

                cur.execute(
                    """
                    INSERT INTO journal_entries (id, user_id, reference, description, metadata_json)
                    VALUES (%s, %s, %s, %s, %s);
                    """,
                    (journal_id, payload.user_id, reference, description, json.dumps(result_summary)),
                )

                # Credit collection/clearing for incoming salary, then debit routed allocations
                cur.execute(
                    """
                    INSERT INTO ledger_lines (id, journal_entry_id, account_id, direction, amount_kobo)
                    VALUES (%s, %s, %s, 'CREDIT', %s);
                    """,
                    (str(uuid.uuid4()), journal_id, collection_acct["id"], amount_kobo),
                )
                cur.execute(
                    """
                    UPDATE accounts
                    SET balance_kobo = balance_kobo + %s
                    WHERE id = %s;
                    """,
                    (remainder_kobo, collection_acct["id"]),
                )

                for leg in legs:
                    if leg["amount_kobo"] <= 0:
                        continue
                    cur.execute(
                        """
                        INSERT INTO ledger_lines (id, journal_entry_id, account_id, direction, amount_kobo)
                        VALUES (%s, %s, %s, 'DEBIT', %s);
                        """,
                        (str(uuid.uuid4()), journal_id, leg["account_id"], leg["amount_kobo"]),
                    )
                    cur.execute(
                        """
                        UPDATE accounts
                        SET balance_kobo = balance_kobo + %s
                        WHERE id = %s;
                        """,
                        (leg["amount_kobo"], leg["account_id"]),
                    )

            conn.commit()

        return result_summary
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Split execution failed: {exc}")