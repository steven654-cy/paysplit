import json
import os
import re
from urllib import parse, request as urlrequest
from urllib.error import HTTPError
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from app.db import get_connection

router = APIRouter(prefix="/api/onboarding", tags=["KYC & Onboarding"])


class SubmitKycPayload(BaseModel):
    country: str = Field(default="NG", min_length=2, max_length=10)
    id_type: str = Field(default="NIN", pattern="^(NIN|BVN)$")
    id_number: str = Field(..., min_length=11, max_length=11)
    liveness_confirmed: bool
    selfie_base64: str = Field(..., min_length=20)


def _http_get_json(url: str, headers: dict, params: dict) -> tuple[bool, dict]:
    query_str = parse.urlencode(params)
    full_url = f"{url}?{query_str}" if query_str else url
    req = urlrequest.Request(full_url, headers=headers, method="GET")
    try:
        with urlrequest.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            return 200 <= resp.status < 300, json.loads(body) if body else {}
    except HTTPError as exc:
        return False, {"status": exc.code}
    except Exception as exc:
        raise RuntimeError(str(exc))


def _http_post_json(url: str, headers: dict, payload_obj: dict) -> tuple[bool, dict]:
    req_headers = {**headers, "Content-Type": "application/json"}
    data_bytes = json.dumps(payload_obj).encode("utf-8")
    req = urlrequest.Request(url, data=data_bytes, headers=req_headers, method="POST")
    try:
        with urlrequest.urlopen(req, timeout=10) as resp:
            body = resp.read().decode("utf-8")
            return 200 <= resp.status < 300, json.loads(body) if body else {}
    except HTTPError as exc:
        return False, {"status": exc.code}
    except Exception as exc:
        raise RuntimeError(str(exc))


@router.post("/{user_id}/submit-kyc")
def submit_kyc_with_liveness(user_id: str, payload: SubmitKycPayload):
    clean_id = payload.id_number.strip()
    if not re.fullmatch(r"\d{11}", clean_id):
        raise HTTPException(
            status_code=400,
            detail=f"{payload.id_type} must be an 11-digit number.",
        )

    if not payload.liveness_confirmed:
        raise HTTPException(
            status_code=400,
            detail="Please confirm the live selfie liveness check before submitting.",
        )

    clean_selfie = payload.selfie_base64.strip()
    if len(clean_selfie) < 20:
        raise HTTPException(
            status_code=400,
            detail="A captured live selfie image is required.",
        )

    app_id = os.getenv("DOJAH_APP_ID", "").strip()
    secret_key = os.getenv("DOJAH_SECRET_KEY", "").strip()
    provider_mode = "validated_capture"

    if app_id and secret_key:
        provider_mode = "dojah_sandbox"
        headers = {"AppId": app_id, "Authorization": secret_key}
        id_path = "nin" if payload.id_type == "NIN" else "bvn"
        try:
            id_ok, _ = _http_get_json(
                f"https://api.dojah.io/api/v1/kyc/{id_path}",
                headers=headers,
                params={id_path: clean_id},
            )
            liveness_ok, _ = _http_post_json(
                "https://api.dojah.io/api/v1/ml/liveness",
                headers=headers,
                payload_obj={"image": clean_selfie},
            )
            if not id_ok or not liveness_ok:
                raise HTTPException(
                    status_code=400,
                    detail="KYC provider verification did not pass. Check your 11-digit NIN and live selfie.",
                )
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"KYC provider check failed: {exc}",
            )

    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE users
                    SET kyc_status = 'verified'
                    WHERE id = %s
                    RETURNING id, kyc_status;
                    """,
                    (user_id,),
                )
                updated = cur.fetchone()
                if not updated:
                    raise HTTPException(status_code=404, detail="User not found.")
            conn.commit()

        return {
            "user_id": str(updated[0]),
            "kyc_status": updated[1],
            "country": payload.country,
            "id_type": payload.id_type,
            "provider_mode": provider_mode,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to update KYC status: {exc}")


@router.post("/{user_id}/sync-kyc")
def sync_kyc_status(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, kyc_status FROM users WHERE id = %s;",
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="User not found.")

        return {
            "user_id": str(row[0]),
            "kyc_status": row[1],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to sync KYC status: {exc}")


@router.post("/{user_id}/simulate-approve")
def approve_kyc_for_testing(user_id: str):
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE users
                    SET kyc_status = 'verified'
                    WHERE id = %s
                    RETURNING id, kyc_status;
                    """,
                    (user_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise HTTPException(status_code=404, detail="User not found.")
            conn.commit()

        return {
            "user_id": str(row[0]),
            "kyc_status": row[1],
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to approve KYC: {exc}")