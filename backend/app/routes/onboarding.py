import re
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.adapters.kyc import get_kyc_adapter
from app.db import get_connection

router = APIRouter(prefix="/api/onboarding", tags=["KYC & Onboarding"])

TIER_LIMITS_KOBO = {
    "unverified": 0,
    "pending": 0,
    "rejected": 0,
    "verified": 500_000_000,  # ₦5,000,000 max disbursement per split once verified
}


class SubmitKycPayload(BaseModel):
    country: str = Field(default="NG", min_length=2, max_length=10)
    id_type: str = Field(default="NIN", pattern="^(NIN|BVN)$")
    id_number: str = Field(..., min_length=11, max_length=11)
    liveness_confirmed: bool
    selfie_base64: str = Field(..., min_length=20)


@router.get("/{user_id}/kyc-status")
def get_unified_kyc_status(user_id: str):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, kyc_status FROM users WHERE id = %s;", (user_id,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="User not found.")

    status = row[1] or "unverified"
    return {
        "user_id": str(row[0]),
        "kyc_status": status,
        "can_disburse": status == "verified",
        "can_configure_rules": True,
        "max_disbursement_kobo": TIER_LIMITS_KOBO.get(status, 0),
    }


@router.post("/{user_id}/submit-kyc")
def submit_kyc_with_liveness(user_id: str, payload: SubmitKycPayload):
    clean_id = payload.id_number.strip()
    if payload.country.upper() == "NG" and not re.fullmatch(r"\d{11}", clean_id):
        raise HTTPException(
            status_code=400,
            detail=f"{payload.id_type} must be an 11-digit number.",
        )

    if not payload.liveness_confirmed or len(payload.selfie_base64.strip()) < 20:
        raise HTTPException(
            status_code=400,
            detail="Live selfie capture and liveness confirmation are required.",
        )

    adapter = get_kyc_adapter(payload.country)
    try:
        result = adapter.verify_identity_and_liveness(
            user_id=user_id,
            id_type=payload.id_type,
            id_number=clean_id,
            selfie_base64=payload.selfie_base64.strip(),
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"KYC provider check failed: {exc}")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET kyc_status = %s
                WHERE id = %s
                RETURNING id, kyc_status;
                """,
                (result.status, user_id),
            )
            updated = cur.fetchone()
            if not updated:
                raise HTTPException(status_code=404, detail="User not found.")
        conn.commit()

    if result.status != "verified":
        raise HTTPException(
            status_code=400,
            detail=result.reason or "Identity and liveness verification failed.",
        )

    return {
        "user_id": str(updated[0]),
        "kyc_status": updated[1],
        "can_disburse": True,
        "max_disbursement_kobo": TIER_LIMITS_KOBO["verified"],
        "region": payload.country.upper(),
        "provider": result.provider,
        "verification_reference": result.reference,
    }


@router.post("/{user_id}/sync-kyc")
def sync_kyc_status(user_id: str):
    return get_unified_kyc_status(user_id)