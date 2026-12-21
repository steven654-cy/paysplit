from datetime import datetime, timezone
import os
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, EmailStr, Field
from app.auth_utils import (
    generate_reset_token,
    generate_verification_token,
    hash_password,
    send_password_reset_email,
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


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10, max_length=256)
    new_password: str = Field(..., min_length=8, max_length=128)


class UpdateProfileRequest(BaseModel):
    user_id: str
    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr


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


@router.post("/api/auth/forgot-password")
def forgot_password(payload: ForgotPasswordRequest, request: Request):
    email = payload.email.strip().lower()
    token, expires_at = generate_reset_token()
    reset_info = None

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, full_name FROM users WHERE LOWER(email) = %s",
                (email,),
            )
            user = cur.fetchone()
            if user:
                cur.execute(
                    """
                    UPDATE users
                    SET reset_token = %s, reset_token_expires_at = %s
                    WHERE id = %s
                    """,
                    (token, expires_at, user[0]),
                )
                configured_base = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
                base_url = configured_base or str(request.base_url).rstrip("/")
                reset_url = f"{base_url}/?reset_token={token}"
                reset_info = send_password_reset_email(email, user[1] or "there", reset_url)
        conn.commit()

    response = {
        "message": "If an account exists for that email, a password reset link has been sent."
    }
    if reset_info and reset_info.get("reset_url"):
        response["reset_url"] = reset_info["reset_url"]
    return response


@router.post("/api/auth/reset-password")
def reset_password(payload: ResetPasswordRequest):
    cleaned_token = payload.token.strip()
    now_utc = datetime.now(timezone.utc)
    new_hash = hash_password(payload.new_password)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET password_hash = %s, reset_token = NULL, reset_token_expires_at = NULL
                WHERE reset_token = %s
                  AND reset_token_expires_at IS NOT NULL
                  AND reset_token_expires_at > %s
                RETURNING id, email
                """,
                (new_hash, cleaned_token, now_utc),
            )
            updated = cur.fetchone()
        conn.commit()

    if not updated:
        raise HTTPException(
            status_code=400,
            detail="This reset link is invalid or has expired. Please request a new one.",
        )

    return {
        "message": "Your password has been updated. You can now log in.",
        "email": updated[1],
    }


@router.patch("/api/auth/profile")
def update_profile(payload: UpdateProfileRequest, request: Request):
    new_email = payload.email.strip().lower()
    new_name = payload.full_name.strip()

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT email FROM users WHERE id = %s", (payload.user_id,))
            current = cur.fetchone()
            if not current:
                raise HTTPException(status_code=404, detail="User not found.")

            email_changed = (current[0] or "").lower() != new_email
            if email_changed:
                cur.execute(
                    "SELECT id FROM users WHERE LOWER(email) = %s AND id <> %s",
                    (new_email, payload.user_id),
                )
                if cur.fetchone():
                    raise HTTPException(status_code=409, detail="Email is already in use.")

                token = generate_verification_token()
                cur.execute(
                    """
                    UPDATE users
                    SET full_name = %s, email = %s, email_verified = FALSE, verification_token = %s
                    WHERE id = %s
                    RETURNING id, full_name, email, email_verified, kyc_status
                    """,
                    (new_name, new_email, token, payload.user_id),
                )
                updated = cur.fetchone()
                configured_base = os.getenv("APP_BASE_URL", "").strip().rstrip("/")
                base_url = configured_base or str(request.base_url).rstrip("/")
                send_verification_email(new_email, new_name, f"{base_url}/api/auth/verify?token={token}")
            else:
                cur.execute(
                    """
                    UPDATE users
                    SET full_name = %s
                    WHERE id = %s
                    RETURNING id, full_name, email, email_verified, kyc_status
                    """,
                    (new_name, payload.user_id),
                )
                updated = cur.fetchone()
        conn.commit()

    return {
        "email_reverify_required": email_changed,
        "user": {
            "id": str(updated[0]),
            "full_name": updated[1],
            "email": updated[2],
            "email_verified": updated[3],
            "kyc_status": updated[4],
        },
    }