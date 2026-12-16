import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from app.auth_utils import (
    generate_verification_token,
    hash_password,
    send_verification_email,
    verify_password,
)
from app.db import get_connection

router = APIRouter(tags=["auth"])


class RegisterRequest(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)


@router.post("/api/auth/register")
async def register_user(payload: RegisterRequest, request: Request):
    email = payload.email.strip().lower()
    pw_hash = hash_password(payload.password)
    token = generate_verification_token()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE LOWER(email) = %s", (email,))
            if cur.fetchone():
                raise HTTPException(status_code=409, detail="An account with this email already exists.")

            cur.execute(
                """
                INSERT INTO users (full_name, email, password_hash, email_verified, verification_token, kyc_status)
                VALUES (%s, %s, %s, FALSE, %s, 'unverified')
                RETURNING id, full_name, email, email_verified, kyc_status
                """,
                (payload.full_name.strip(), email, pw_hash, token),
            )
            user = cur.fetchone()
        conn.commit()

    configured_base = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
    base_url = configured_base or str(request.base_url).rstrip("/")
    verify_url = f"{base_url}/api/auth/verify?token={token}"
    mail_status = send_verification_email(email, payload.full_name.strip(), verify_url)

    return {
        "user": {
            "id": str(user[0]),
            "full_name": user[1],
            "email": user[2],
            "email_verified": user[3],
            "kyc_status": user[4],
        },
        "verification": mail_status,
        "message": "Account created. Verify your email using the link sent to your inbox before signing in.",
    }


@router.get("/api/auth/verify")
def verify_email(token: str):
    cleaned = token.strip()
    if not cleaned:
        raise HTTPException(status_code=400, detail="Missing verification token.")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET email_verified = TRUE, verification_token = NULL
                WHERE verification_token = %s
                RETURNING id
                """,
                (cleaned,),
            )
            updated = cur.fetchone()
        conn.commit()

    if not updated:
        raise HTTPException(status_code=400, detail="Invalid or already-used verification link.")

    return RedirectResponse(url="/?verified=1", status_code=302)


@router.post("/api/auth/login")
def login_user(payload: LoginRequest):
    email = payload.email.strip().lower()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, full_name, email, password_hash, email_verified, kyc_status
                FROM users
                WHERE LOWER(email) = %s
                """,
                (email,),
            )
            row = cur.fetchone()

    if not row or not verify_password(payload.password, row[3]):
        raise HTTPException(status_code=401, detail="Invalid email or password.")

    user_id, full_name, user_email, _, email_verified, kyc_status = row
    if not email_verified:
        raise HTTPException(
            status_code=403,
            detail="Please verify your email address before signing in.",
        )

    return {
        "user": {
            "id": str(user_id),
            "full_name": full_name,
            "email": user_email,
            "email_verified": email_verified,
            "kyc_status": kyc_status,
        }
    }