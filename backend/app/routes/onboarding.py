from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, EmailStr
import psycopg
from app.db import get_connection
from app.adapters.didit_kyc import create_kyc_session, fetch_kyc_decision

router = APIRouter(prefix="/api/onboarding", tags=["Onboarding & KYC"])


class RegisterRequest(BaseModel):
    full_name: str
    email: EmailStr
    callback_url: str | None = None


@router.post("/register")
def register_user(payload: RegisterRequest):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO users (full_name, email, kyc_status)
                    VALUES (%s, %s, 'pending')
                    RETURNING id, full_name, email, kyc_status;
                    """,
                    (payload.full_name.strip(), payload.email.lower().strip()),
                )
                row = cur.fetchone()
                user_id = str(row[0])

                kyc = create_kyc_session(
                    user_id=user_id,
                    email=row[2],
                    callback_url=payload.callback_url,
                )

                cur.execute(
                    "UPDATE users SET didit_session_id = %s WHERE id = %s;",
                    (kyc["session_id"], user_id),
                )
            conn.commit()

        return {
            "user": {
                "id": user_id,
                "full_name": row[1],
                "email": row[2],
                "kyc_status": row[3],
            },
            "kyc": kyc,
        }
    except psycopg.errors.UniqueViolation:
        raise HTTPException(status_code=409, detail="A user with this email already exists.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Onboarding failed: {exc}")


@router.post("/{user_id}/sync-kyc")
def sync_kyc_status(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT didit_session_id, kyc_status FROM users WHERE id = %s;",
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="User not found.")
                session_id = row[0]
                if not session_id:
                    raise HTTPException(status_code=400, detail="No KYC session attached to user.")

                decision = fetch_kyc_decision(session_id)
                raw = decision["raw_status"]

                if raw == "Approved":
                    mapped = "verified"
                elif raw == "Declined":
                    mapped = "rejected"
                else:
                    mapped = "pending"

                cur.execute(
                    "UPDATE users SET kyc_status = %s WHERE id = %s RETURNING kyc_status;",
                    (mapped, user_id),
                )
                updated_status = cur.fetchone()[0]
            conn.commit()

        return {
            "user_id": user_id,
            "provider_status": raw,
            "kyc_status": updated_status,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to sync KYC status: {exc}")


@router.post("/{user_id}/simulate-approve")
def simulate_kyc_approve(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE users SET kyc_status = 'verified' WHERE id = %s RETURNING id, full_name, email, kyc_status;",
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="User not found.")
            conn.commit()

        return {
            "id": str(row[0]),
            "full_name": row[1],
            "email": row[2],
            "kyc_status": row[3],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Simulation failed: {exc}")